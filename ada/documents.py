# SPDX-License-Identifier: GPL-3.0-or-later
"""The text of a .txt, .docx or .odt file the owner attaches. Only the text is kept.

No GTK imports. A document is untrusted: nothing is unpacked to disk, only the one XML file with
the text is read, up to a size limit, and XML with a DTD is refused (no entity bombs, no external
files). Headers, footers, comments, deleted (tracked) text and .docx footnotes are not read.
"""
import io
import os
import zipfile
from xml.parsers import expat

from ada.store import MAX_DOC_CHARS

SUFFIXES = (".txt", ".docx", ".odt")
MAX_DOC_BYTES = 5 * 1024 * 1024  # the file
MAX_XML_BYTES = 10 * 1024 * 1024  # the unpacked text part of a .docx or .odt

MSG_BIG = "A document can be at most 5 MB."
MSG_LONG = f"The documents of one message can have at most {MAX_DOC_CHARS:,} characters of text."
MSG_BROKEN = "The document is damaged, protected, too complex or not a real .docx or .odt file."
MSG_TEXT = "The text file is not UTF-8 text."
MSG_EMPTY = "The document contains no text."
MSG_PDF = "PDF files are not supported."

_WORD = ("http://schemas.openxmlformats.org/wordprocessingml/2006/main",
         "http://purl.oclc.org/ooxml/wordprocessingml/main")
_ODF = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
# Left out with everything inside: formatting, second copies, deleted text and comments.
_SKIP = {f"{space} {tag}" for space in _WORD for tag in ("pPr", "rPr", "del", "moveFrom")} | {
    "http://schemas.openxmlformats.org/markup-compatibility/2006 Fallback",
    f"{_ODF} tracked-changes", "urn:oasis:names:tc:opendocument:xmlns:office:1.0 annotation"}
_CHARS = {"tab": "\t", "br": "\n", "cr": "\n", "line-break": "\n", "noBreakHyphen": "-"}


class DocumentError(Exception):
    """The message is safe to show to the owner."""


def _xml_text(xml, odt):
    spaces = (_ODF,) if odt else _WORD
    wanted = ("p", "h") if odt else ("t",)  # elements whose character data is text
    pieces, size, skip, inside = [], 0, 0, 0

    def add(text):
        nonlocal size
        size += len(text)
        if size > MAX_DOC_CHARS:
            raise DocumentError(MSG_LONG)
        pieces.append(text)

    def start(name, attributes):
        nonlocal skip, inside
        if skip or name in _SKIP:
            skip += 1
            return
        space, _, tag = name.rpartition(" ")
        if space not in spaces:
            return
        if tag in wanted:
            inside += 1
        elif tag in _CHARS:
            add(_CHARS[tag])
        elif odt and tag == "s":  # several spaces; the count comes from the file
            add(" " * max(0, min(int(attributes.get(f"{_ODF} c", 1)), MAX_DOC_CHARS + 1)))

    def end(name):
        nonlocal skip, inside
        if skip:
            skip -= 1
            return
        space, _, tag = name.rpartition(" ")
        if space not in spaces:
            return
        if tag in wanted:
            inside -= 1
        if tag in ("p", "h"):
            add("\n")

    def characters(text):
        if inside and not skip:
            add(text)

    def doctype(*_):
        raise DocumentError(MSG_BROKEN)

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartDoctypeDeclHandler = doctype
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = characters
    parser.Parse(xml, True)
    return "".join(pieces)


def _office_text(data, odt):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("content.xml" if odt else "word/document.xml")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or info.flag_bits & 1:
                raise DocumentError(MSG_BROKEN)
            with archive.open(info) as part:
                xml = part.read(MAX_XML_BYTES + 1)  # never more, whatever the header claims
        if len(xml) > MAX_XML_BYTES:
            raise DocumentError(MSG_BROKEN)
        return _xml_text(xml, odt)
    except DocumentError:
        raise
    except Exception:  # a broken or hostile file can fail in many ways; none may crash ADA
        raise DocumentError(MSG_BROKEN) from None


def extract_text(name, data):
    """The plain text of the file, or DocumentError. The type comes from the suffix of the name."""
    suffix = os.path.splitext(name)[1].lower()
    if len(data) > MAX_DOC_BYTES:
        raise DocumentError(MSG_BIG)
    if suffix == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentError(MSG_TEXT) from None
        if "\x00" in text:
            raise DocumentError(MSG_TEXT)
    elif suffix in SUFFIXES:
        text = _office_text(data, suffix == ".odt")
    else:
        raise DocumentError(MSG_BROKEN)
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise DocumentError(MSG_EMPTY)
    if len(text) > MAX_DOC_CHARS:
        raise DocumentError(MSG_LONG)
    return text
