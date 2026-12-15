# SPDX-License-Identifier: GPL-3.0-or-later
"""Encrypted storage (SQLCipher) for chats and the memory text.

No GTK imports here. The whole database file is encrypted with the owner's
passphrase; no key is ever stored. If SQLCipher is missing we stop: we never
fall back to a plain, unencrypted SQLite file.
"""
import hashlib
import json
import os
import threading
import time

try:
    from sqlcipher3 import dbapi2 as _db
except ImportError:  # pragma: no cover
    _db = None

from ada.memory import MAX_BASE, MAX_NOTES, MAX_SUMMARY, Memories

MIN_PASSPHRASE = 12
MAX_PASSPHRASE = 1000
MAX_TITLE = 200
MAX_MESSAGE = 1024 * 1024
MAX_MEMORY = MAX_NOTES
ROLES = ("user", "assistant", "system")
# Each HTTP approval is bound to the exact address saved with it.
SETTINGS = ("ollama_url", "searxng_url", "ollama_http_ok", "searxng_http_ok",
            "web_search", "auto_memory", "answer_length", "zoom", "answer_font")
MAX_SETTING = 500
_SCHEMA_VERSION = 1

_MSG_NO_CIPHER = "SQLCipher is missing or not active. ADA does not store anything unencrypted."
_MSG_BAD_PASSPHRASE = f"The passphrase must be {MIN_PASSPHRASE} to {MAX_PASSPHRASE} characters long."
_MSG_RAW_KEY = "The passphrase must not start with x' (SQLCipher would read it as a ready-made key)."
_MSG_FILE = "The database file cannot be created or protected. Check permissions and free space."
_MSG_WRONG = "Wrong passphrase, or the file is not an ADA database."
_MSG_CLOSED = "The database is closed."
_MSG_BAD_DATA = "Invalid data."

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
                conn.executescript("BEGIN;" + _SCHEMA
                                   + f"INSERT INTO meta VALUES ('schema', '{_SCHEMA_VERSION}');"
                                   + "INSERT INTO memory VALUES (1, ''); COMMIT;")
            else:
                names = {t[0] for t in tables}
                if not {"meta", "chats", "messages", "memory"} <= names:
                    raise StoreError(_MSG_WRONG)
                row = conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
                if not row or row[0] != str(_SCHEMA_VERSION) \
                        or not conn.execute("SELECT 1 FROM memory WHERE id = 1").fetchone():
                    raise StoreError(_MSG_WRONG)
        except StoreError:
            self._abort(path, new)
            raise
        except _db.Error:
            self._abort(path, new)
            raise StoreError(_MSG_WRONG) from None

    def _abort(self, path, new):
        self.close()
        if new:  # do not leave an empty file behind
            try:
                os.remove(path)
            except OSError:
                pass

    def close(self):
        with self._lock:
            conn, self._conn = self._conn, None
        if conn is not None:
            conn.close()

    def _run(self, sql, args=(), write=False, one=False, then=None):
        """Run one statement (and optionally a second one, `then`, in the same
        transaction), commit if `write`."""
        with self._lock:
            if self._conn is None:
                raise StoreError(_MSG_CLOSED)
            try:
                cur = self._conn.execute(sql, args)
                rows = cur.fetchone() if one else cur.fetchall()
                last = cur.lastrowid
                if then:
                    self._conn.execute(*then)
                if write:
                    self._conn.commit()
                return rows, last
            except _db.Error:
                self._conn.rollback()
                raise StoreError(_MSG_BAD_DATA) from None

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

    def add_message(self, chat_id, role, content):
        if role not in ROLES:
            raise StoreError(_MSG_BAD_DATA)
        now = time.time()
        _, msg_id = self._run("INSERT INTO messages (chat_id, role, content, created) VALUES (?, ?, ?, ?)",
                              (chat_id, role, _text(content, MAX_MESSAGE, empty_ok=True), now), write=True,
                              then=("UPDATE chats SET updated = ? WHERE id = ?", (now, chat_id)))
        return msg_id

    def get_messages(self, chat_id):
        """[{"role", "content"}] oldest first, ready for ollama.ChatStream."""
        rows, _ = self._run("SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        return [{"role": r, "content": c} for r, c in rows]

    def get_memories(self):
        with self._lock:
            if self._conn is None:
                raise StoreError(_MSG_CLOSED)
            try:
                return _read_memories(self._conn)
            except _db.Error:
                raise StoreError(_MSG_BAD_DATA) from None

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
        with self._lock:
            conn = self._conn
            if conn is None:
                raise StoreError(_MSG_CLOSED)
            try:
                conn.execute("BEGIN IMMEDIATE")
                current = _read_memories(conn)
                if expected and (current.notes, current.base) != (expected.notes, expected.base):
                    conn.rollback()
                    raise StoreError("Memory changed. Reopen Memory before saving your edits.")
                if notes is not None and notes != current.notes:
                    conn.execute("UPDATE memory SET text=? WHERE id=1", (notes,))
                    if not current.covered or not notes.startswith(current.notes[:current.covered]):
                        discard_summary = True
                if discard_summary:
                    conn.execute("DELETE FROM meta WHERE key='memory:summary'")
                if base is not None and base != current.base:
                    conn.execute("INSERT OR REPLACE INTO meta VALUES ('memory:base', ?)", (base,))
                conn.commit()
            except _db.Error:
                conn.rollback()
                raise StoreError(_MSG_BAD_DATA) from None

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
