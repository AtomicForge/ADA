# SPDX-License-Identifier: GPL-3.0-or-later
"""Encrypted storage (SQLCipher) for chats and the memory text.

No GTK imports here. The whole database file is encrypted with the owner's
passphrase; no key is ever stored. If SQLCipher is missing we stop: we never
fall back to a plain, unencrypted SQLite file.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager, suppress

try:
    from sqlcipher3 import dbapi2 as _db
except ImportError:  # pragma: no cover
    _db = None

from ada.images import MAX_IMAGES, ImageError, check_image
from ada.memory import MAX_BASE, MAX_NOTES, MAX_SUMMARY, Memories

MIN_PASSPHRASE = 12
MAX_PASSPHRASE = 1000
MAX_TITLE = 200
MAX_MESSAGE = 1024 * 1024
MAX_MEMORY = MAX_NOTES
ROLES = ("user", "assistant", "system")
# Each HTTP approval is bound to the exact address saved with it.
SETTINGS = ("ollama_url", "searxng_url", "ollama_http_ok", "searxng_http_ok",
            "web_search", "auto_memory", "answer_length", "zoom", "answer_font", "default_model")
MAX_SETTING = 500
MAX_ATTACHMENTS = 4  # images and documents together, per message
MAX_NAME = 100  # shown file name
MAX_DOC_CHARS = 40_000  # extracted document text, all documents of one message together
MAX_PROFILE_NAME = 40
# One database per profile. The file names say nothing: the first one is ada.db, later ones are random.
_PROFILE_FILE = re.compile(r"ada\.db|profile-[0-9a-f]{16}\.db")
_SCHEMA_VERSION = 2

_MSG_NO_CIPHER = "SQLCipher is missing or not active. ADA does not store anything unencrypted."
_MSG_BAD_PASSPHRASE = f"The passphrase must be {MIN_PASSPHRASE} to {MAX_PASSPHRASE} characters long."
_MSG_RAW_KEY = "The passphrase must not start with x' (SQLCipher would read it as a ready-made key)."
_MSG_FILE = "The database file cannot be created or protected. Check permissions and free space."
_MSG_WRONG = "Wrong passphrase, or the file is not an ADA database."
_MSG_CLOSED = "The database is closed."
_MSG_BAD_DATA = "Invalid data."
_MSG_NAME = f"Enter a profile name of at most {MAX_PROFILE_NAME} characters."
_MSG_TAKEN = "This passphrase already opens a profile. Choose a different one."

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE chats (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL,
    created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX messages_chat ON messages(chat_id, id);
CREATE TABLE memory (id INTEGER PRIMARY KEY CHECK (id = 1), text TEXT NOT NULL);
"""
# Schema 2: files the owner attached to a message (an image, or the text taken from a document).
# They live only here, inside the encrypted database, and go away with the message.
_ATTACHMENTS = """
CREATE TABLE attachments (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('image', 'document')),
    name TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE INDEX attachments_message ON attachments(message_id, id);
"""
_MIGRATE_2 = "BEGIN;" + _ATTACHMENTS + "UPDATE meta SET value = '2' WHERE key = 'schema'; COMMIT;"


class StoreError(Exception):
    """Any storage problem. The message is safe to show to the user."""


def _check_passphrase(passphrase):
    if not (isinstance(passphrase, str) and MIN_PASSPHRASE <= len(passphrase) <= MAX_PASSPHRASE
            and "\x00" not in passphrase):
        raise StoreError(_MSG_BAD_PASSPHRASE)
    try:
        passphrase.encode("utf-8")  # lone surrogates cannot be encoded
    except UnicodeEncodeError:
        raise StoreError(_MSG_BAD_PASSPHRASE) from None
    if passphrase.lower().startswith("x'"):  # SQLCipher's raw-key format skips the key derivation
        raise StoreError(_MSG_RAW_KEY)


def _text(value, limit, empty_ok=False):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value \
            or not (value.strip() or empty_ok):
        raise StoreError(_MSG_BAD_DATA)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise StoreError(_MSG_BAD_DATA) from None
    return value


def _attachments(items):
    """Check what the owner attached: [{"kind": "image" | "document", "name": str, "data": bytes}].
    Returns [(kind, name, mime, data)]. An image is judged by its first bytes, a document is
    already extracted UTF-8 text."""
    if not isinstance(items, (list, tuple)) or len(items) > MAX_ATTACHMENTS:
        raise StoreError(_MSG_BAD_DATA)
    checked, images, chars = [], 0, 0
    for item in items:
        if not isinstance(item, dict):
            raise StoreError(_MSG_BAD_DATA)
        kind, name, data = item.get("kind"), item.get("name", ""), item.get("data")
        if not isinstance(data, (bytes, bytearray)) or not data or not isinstance(name, str) \
                or not name.isprintable():
            raise StoreError(_MSG_BAD_DATA)
        _text(name, MAX_NAME, empty_ok=True)
        data = bytes(data)
        if kind == "image":
            images += 1
            if images > MAX_IMAGES:
                raise StoreError(_MSG_BAD_DATA)
            try:
                mime = check_image(data)
            except ImageError as exc:
                raise StoreError(str(exc)) from None
        elif kind == "document":
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                raise StoreError(_MSG_BAD_DATA) from None
            chars += len(_text(text, MAX_DOC_CHARS))
            if chars > MAX_DOC_CHARS:
                raise StoreError(_MSG_BAD_DATA)
            mime = "text/plain"
        else:
            raise StoreError(_MSG_BAD_DATA)
        checked.append((kind, name, mime, data))
    return checked


def _valid_summary(summary):
    return (isinstance(summary, str) and 0 < len(summary) <= MAX_SUMMARY and summary.endswith("\n")
            and all(line.startswith("- ") and line.isprintable() for line in summary[:-1].split("\n")))


def _read_memories(conn):
    """A single consistent read. A pre-profile database simply has no extra keys."""
    notes, base, cached = conn.execute(
        "SELECT text, (SELECT value FROM meta WHERE key='memory:base'), "
        "(SELECT value FROM meta WHERE key='memory:summary') FROM memory WHERE id=1"
    ).fetchone()
    if cached:
        try:
            length, digest, summary = json.loads(cached)
            if (type(length) is int and 0 < length <= len(notes)
                    and _valid_summary(summary)
                    and hashlib.sha256(notes[:length].encode()).hexdigest() == digest):
                return Memories(notes, base or "", summary, length)
        except (ValueError, TypeError, RecursionError):
            pass  # damaged or obsolete cache: use the original notes
    return Memories(notes, base or "")


class Store:
    """One open, unlocked database. Safe to use from several threads."""

    def __init__(self, path, passphrase):
        """Open the database, or create it if the file does not exist yet."""
        if _db is None:
            raise StoreError(_MSG_NO_CIPHER)
        _check_passphrase(passphrase)
        path = os.fspath(path)
        self.path = path
        try:
            exists = os.path.exists(path)
            new = not exists or os.path.getsize(path) == 0  # an empty file: a start that was interrupted
            if not exists:  # private from the first byte
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            os.chmod(path, 0o600)  # also tightens an old or restored file
        except OSError:
            raise StoreError(_MSG_FILE) from None
        self._lock = threading.Lock()
        self._conn = None
        try:
            conn = _db.connect(path, check_same_thread=False)
            self._conn = conn
            conn.execute("PRAGMA key = '%s'" % passphrase.replace("'", "''"))
            version = conn.execute("PRAGMA cipher_version").fetchone()
            if not version or not version[0]:
                raise StoreError(_MSG_NO_CIPHER)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("PRAGMA temp_store = MEMORY")  # temporary files are not encrypted
            tables = conn.execute("SELECT name FROM sqlite_master").fetchall()  # fails if the key is wrong
            if new:  # one transaction: all or nothing
                conn.executescript("BEGIN;" + _SCHEMA + _ATTACHMENTS
                                   + f"INSERT INTO meta VALUES ('schema', '{_SCHEMA_VERSION}');"
                                   + "INSERT INTO memory VALUES (1, ''); COMMIT;")
            else:
                names = {t[0] for t in tables}
                if not {"meta", "chats", "messages", "memory"} <= names:
                    raise StoreError(_MSG_WRONG)
                row = conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
                if not row or row[0] not in ("1", str(_SCHEMA_VERSION)) \
                        or (row[0] != "1" and "attachments" not in names) \
                        or not conn.execute("SELECT 1 FROM memory WHERE id = 1").fetchone():
                    raise StoreError(_MSG_WRONG)
                if row[0] == "1":  # a database from before attachments: one transaction, all or nothing
                    conn.executescript(_MIGRATE_2)
        except StoreError:
            self._abort(path, new)
            raise
        except _db.Error:
            self._abort(path, new)
            raise StoreError(_MSG_WRONG) from None

    def _abort(self, path, new):
        self.close()
        if new:  # do not leave an empty file behind
            with suppress(OSError):
                os.remove(path)

    def close(self):
        with self._lock:
            conn, self._conn = self._conn, None
        if conn is not None:
            conn.close()

    @contextmanager
    def _transaction(self, write=False):
        """Keep the lock through commit or rollback, including a failed commit."""
        with self._lock:
            conn = self._conn
            if conn is None:
                raise StoreError(_MSG_CLOSED)
            try:
                yield conn
                if write:
                    conn.commit()
            except _db.Error:
                conn.rollback()
                raise StoreError(_MSG_BAD_DATA) from None
            except BaseException:
                conn.rollback()
                raise

    def _run(self, sql, args=(), write=False, one=False):
        with self._transaction(write) as conn:
            cur = conn.execute(sql, args)
            return (cur.fetchone() if one else cur.fetchall()), cur.lastrowid

    def profile_name(self):
        """The name of this profile, encrypted like everything else. Empty: the first profile."""
        row, _ = self._run("SELECT value FROM meta WHERE key = 'profile:name'", one=True)
        return row[0] if row else ""

    def set_profile_name(self, name):
        name = name.strip() if isinstance(name, str) else ""
        if not name or not name.isprintable() or len(name) > MAX_PROFILE_NAME:
            raise StoreError(_MSG_NAME)
        self._run("INSERT OR REPLACE INTO meta (key, value) VALUES ('profile:name', ?)", (name,), write=True)

    def delete(self, passphrase):
        """Remove this profile and nothing else, for good. Needs its passphrase once more."""
        Store(self.path, passphrase).close()  # wrong passphrase: raises, nothing changes
        self.close()
        try:
            for suffix in ("-journal", "-wal", "-shm", ""):
                with suppress(FileNotFoundError):
                    os.remove(self.path + suffix)
        except OSError:
            raise StoreError("The profile file could not be removed.") from None

    def create_chat(self, title, model):
        now = time.time()
        _, chat_id = self._run("INSERT INTO chats (title, model, created, updated) VALUES (?, ?, ?, ?)",
                               (_text(title, MAX_TITLE), _text(model, 200), now, now), write=True)
        return chat_id

    def list_chats(self):
        """[(id, title, model, updated)] newest first."""
        rows, _ = self._run("SELECT id, title, model, updated FROM chats ORDER BY updated DESC, id DESC")
        return rows

    def rename_chat(self, chat_id, title):
        self._run("UPDATE chats SET title = ? WHERE id = ?", (_text(title, MAX_TITLE), chat_id), write=True)

    def delete_chat(self, chat_id):
        self._run("DELETE FROM chats WHERE id = ?", (chat_id,), write=True)

    def add_message(self, chat_id, role, content, attachments=()):
        """Save a message. Only the owner's messages (role "user") can have attachments
        (see `_attachments`); the message, its attachments and the chat's timestamp are saved
        together or not at all."""
        if role not in ROLES:
            raise StoreError(_MSG_BAD_DATA)
        content = _text(content, MAX_MESSAGE, empty_ok=True)
        items = _attachments(attachments) if attachments else []
        if items and role != "user":
            raise StoreError(_MSG_BAD_DATA)
        now = time.time()
        with self._transaction(write=True) as conn:
            cur = conn.execute("INSERT INTO messages (chat_id, role, content, created) VALUES (?, ?, ?, ?)",
                               (chat_id, role, content, now))
            for kind, name, mime, data in items:
                conn.execute("INSERT INTO attachments (message_id, kind, name, mime, data) VALUES (?, ?, ?, ?, ?)",
                             (cur.lastrowid, kind, name, mime, data))
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?", (now, chat_id))
            return cur.lastrowid

    def get_messages(self, chat_id):
        """[{"role", "content"}] oldest first, ready for ollama.ChatStream."""
        rows, _ = self._run("SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        return [{"role": r, "content": c} for r, c in rows]

    def list_messages(self, chat_id):
        """For showing a chat: [{"id", "role", "content", "attachments": [{"id", "kind", "name", "mime"}]}],
        oldest first. The attachments' data is not read here (see get_attachment)."""
        rows, _ = self._run("SELECT id, role, content FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        found, _ = self._run("SELECT a.message_id, a.id, a.kind, a.name, a.mime FROM attachments a "
                             "JOIN messages m ON m.id = a.message_id WHERE m.chat_id = ? ORDER BY a.id", (chat_id,))
        by_message = {}
        for message_id, att_id, kind, name, mime in found:
            by_message.setdefault(message_id, []).append({"id": att_id, "kind": kind, "name": name, "mime": mime})
        return [{"id": i, "role": r, "content": c, "attachments": by_message.get(i, [])} for i, r, c in rows]

    def get_attachment(self, attachment_id):
        """{"kind", "name", "mime", "data"} of one attachment, or StoreError if there is none."""
        row, _ = self._run("SELECT kind, name, mime, data FROM attachments WHERE id = ?", (attachment_id,), one=True)
        if row is None:
            raise StoreError(_MSG_BAD_DATA)
        return {"kind": row[0], "name": row[1], "mime": row[2], "data": bytes(row[3])}

    def get_messages_full(self, chat_id):
        """The chat for one request to the model: [{"role", "content", "images": [bytes],
        "documents": [(name, text)]}], oldest first. See attach.to_request."""
        rows, _ = self._run("SELECT id, role, content FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        found, _ = self._run("SELECT a.message_id, a.kind, a.name, a.data FROM attachments a "
                             "JOIN messages m ON m.id = a.message_id WHERE m.chat_id = ? ORDER BY a.id", (chat_id,))
        out = {i: {"role": r, "content": c, "images": [], "documents": []} for i, r, c in rows}
        for message_id, kind, name, data in found:
            if kind == "image":
                out[message_id]["images"].append(bytes(data))
            else:
                out[message_id]["documents"].append((name, bytes(data).decode("utf-8", "replace")))
        return [out[i] for i, _, _ in rows]

    def get_memories(self):
        with self._transaction() as conn:
            return _read_memories(conn)

    def get_memory(self):
        return self.get_memories().notes

    def get_base_memory(self):
        return self.get_memories().base

    def set_memory(self, text):
        self.save_memories(notes=_text(text, MAX_MEMORY, empty_ok=True))

    def set_base_memory(self, text):
        self.save_memories(base=_text(text, MAX_BASE, empty_ok=True))

    def save_memories(self, *, notes=None, base=None, expected=None, discard_summary=False):
        """Commit both editor fields together. Reject stale edits instead of overwriting newer facts."""
        if notes is not None:
            _text(notes, MAX_MEMORY, empty_ok=True)
        if base is not None:
            _text(base, MAX_BASE, empty_ok=True)
        with self._transaction(write=True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = _read_memories(conn)
            if expected and (current.notes, current.base) != (expected.notes, expected.base):
                raise StoreError("Memory changed. Reopen Memory before saving your edits.")
            if notes is not None and notes != current.notes:
                conn.execute("UPDATE memory SET text=? WHERE id=1", (notes,))
                if not current.covered or not notes.startswith(current.notes[:current.covered]):
                    discard_summary = True
            if discard_summary:
                conn.execute("DELETE FROM meta WHERE key='memory:summary'")
            if base is not None and base != current.base:
                conn.execute("INSERT OR REPLACE INTO meta VALUES ('memory:base', ?)", (base,))

    def save_summary(self, snapshot, covered, summary):
        """Only the disposable cache is writable here, never the originals or the profile."""
        if (not _valid_summary(summary) or type(covered) is not int
                or not snapshot.covered < covered <= len(snapshot.notes)):
            raise StoreError(_MSG_BAD_DATA)
        digest = hashlib.sha256(snapshot.notes[:covered].encode()).hexdigest()
        value = json.dumps([covered, digest, summary], ensure_ascii=False)
        # A concurrent edit invalidates the job. Appends after the covered prefix
        # remain visible verbatim, but can wait until the next turn for compaction.
        rows, _ = self._run("INSERT OR REPLACE INTO meta(key,value) "
                            "SELECT 'memory:summary', ? FROM memory WHERE id=1 AND text=? RETURNING key",
                            (value, snapshot.notes), write=True)
        return bool(rows)

    def get_setting(self, name, default=""):
        if name not in SETTINGS:
            raise StoreError(_MSG_BAD_DATA)
        row, _ = self._run("SELECT value FROM meta WHERE key = ?", ("setting:" + name,), one=True)
        return row[0] if row else default

    def set_setting(self, name, value):
        self.set_settings({name: value})

    def set_settings(self, values):
        """Validate all settings, then change them in one SQLite statement."""
        if not values or any(name not in SETTINGS for name in values):
            raise StoreError(_MSG_BAD_DATA)
        args = []
        for name, value in values.items():
            args.extend(("setting:" + name, _text(value, MAX_SETTING, empty_ok=True)))
        placeholders = ", ".join(["(?, ?)"] * len(values))
        self._run("INSERT OR REPLACE INTO meta (key, value) VALUES " + placeholders, args, write=True)


def profile_files(folder):
    """The databases in the data folder. An empty file (an interrupted start) is no profile."""
    try:
        paths = [os.path.join(folder, n) for n in os.listdir(folder) if _PROFILE_FILE.fullmatch(n)]
        return sorted(p for p in paths if os.path.isfile(p) and os.path.getsize(p))
    except OSError:
        raise StoreError(_MSG_FILE) from None


def unlock(folder, passphrase):
    """Open the profile that this passphrase belongs to. Nothing is listed or named without one."""
    failure = StoreError(_MSG_WRONG)
    for path in profile_files(folder):
        try:
            return Store(path, passphrase)
        except StoreError as exc:  # another profile's file; a damaged one must not block the others
            if str(exc) != _MSG_WRONG:
                failure = exc
    raise failure


def create_profile(folder, passphrase, name=""):
    """A new, separate database. Each profile needs its own passphrase, as it selects the profile."""
    _check_passphrase(passphrase)
    existing = profile_files(folder)
    name = name.strip()
    if (existing and not name) or len(name) > MAX_PROFILE_NAME or not name.isprintable():
        raise StoreError(_MSG_NAME)
    if existing:
        try:
            unlock(folder, passphrase).close()
        except StoreError as exc:
            if str(exc) != _MSG_WRONG:
                raise  # a profile could not be checked: its passphrase might be this one
        else:
            raise StoreError(_MSG_TAKEN)
    path = os.path.join(folder, "ada.db")
    if path in existing:
        path = os.path.join(folder, f"profile-{secrets.token_hex(8)}.db")
    store = Store(path, passphrase)
    if name:
        try:
            store.set_profile_name(name)
        except StoreError:
            store.close()
            with suppress(OSError):
                os.remove(path)
            raise
    return store
