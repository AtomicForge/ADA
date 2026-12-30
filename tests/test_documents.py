# SPDX-License-Identifier: GPL-3.0-or-later
"""The text of .txt, .docx and .odt files, and hostile files."""
import io
import unittest
import zipfile

from ada import documents
from ada.documents import (MAX_DOC_BYTES, MSG_BIG, MSG_BROKEN, MSG_EMPTY, MSG_LONG, MSG_TEXT, DocumentError,
                           extract_text)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
ODF = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
       'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"')


def archive(member, xml, method=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as z:
        z.writestr(member, xml)
    return out.getvalue()


def docx(body, head=""):
    return archive("word/document.xml",
                   f'{head}<w:document xmlns:w="{W}" xmlns:mc="{MC}"><w:body>{body}</w:body></w:document>')


def odt(body, head=""):
    return archive("content.xml", f"{head}<office:document-content {ODF}><office:body><office:text>{body}"
                                  "</office:text></office:body></office:document-content>")


class DocumentTests(unittest.TestCase):
    def refused(self, name, data, message=MSG_BROKEN):
        with self.assertRaises(DocumentError) as cm:
            extract_text(name, data)
        self.assertEqual(str(cm.exception), message)

    def test_txt(self):
        self.assertEqual(extract_text("a.TXT", "\ufeffÄpfel\r\nzwei\rdrei\n".encode()), "Äpfel\nzwei\ndrei")
        for bad in (b"\xff\xfe\x00", b"a\x00b"):
            self.refused("a.txt", bad, MSG_TEXT)
        self.refused("a.txt", b" \n ", MSG_EMPTY)

    def test_docx(self):
        data = docx('<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr><w:r><w:t>Hello </w:t></w:r>'
                    '<w:r><w:t>World</w:t><w:tab/><w:t>x</w:t><w:br/><w:t>y</w:t></w:r>'
                    '<w:del><w:r><w:delText>DELETED</w:delText></w:r></w:del>'
                    '<w:moveFrom><w:r><w:t>MOVED</w:t></w:r></w:moveFrom>'
                    '<w:r><w:instrText>FIELD</w:instrText></w:r></w:p>'
                    '<mc:AlternateContent><mc:Choice><w:p><w:r><w:t>box</w:t></w:r></w:p></mc:Choice>'
                    '<mc:Fallback><w:p><w:r><w:t>box</w:t></w:r></w:p></mc:Fallback></mc:AlternateContent>')
        self.assertEqual(extract_text("a.docx", data), "Hello World\tx\ny\nbox")

    def test_odt(self):
        data = odt('<text:tracked-changes><text:p>DELETED</text:p></text:tracked-changes>\n  '
                   '<text:h>Title</text:h>\n  <text:p>a<text:s text:c="3"/>b<text:tab/>c<text:line-break/>'
                   '<text:span>d</text:span><office:annotation><text:p>COMMENT</text:p></office:annotation> e</text:p>')
        self.assertEqual(extract_text("a.odt", data), "Title\na   b\tc\nd e")

    def test_hostile_and_broken_files(self):
        bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        outside = '<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]>'
        for head in (bomb, outside):
            self.refused("a.docx", docx("<w:p><w:r><w:t>&a;</w:t></w:r></w:p>", head))
            self.refused("a.odt", odt("<text:p>&a;</text:p>", head))
        utf16 = f'<?xml version="1.0" encoding="UTF-16"?>{bomb}<x>&b;</x>'.encode("utf-16")
        self.refused("a.docx", archive("word/document.xml", utf16))
        for name, data in (("a.docx", b"not a zip"), ("a.docx", odt("<text:p>x</text:p>")),
                           ("a.docx", archive("word/document.xml", "<open>")),
                           ("a.docx", archive("word/document.xml", "<a/>", zipfile.ZIP_BZIP2)),
                           ("a.doc", b"old word"), ("a.odt", odt('<text:p><text:s text:c="x"/></text:p>'))):
            with self.subTest(name=name, data=data[:20]):
                self.refused(name, data)
        encrypted = bytearray(docx("<w:p/>"))
        encrypted[encrypted.index(b"PK\x01\x02") + 8] |= 1
        self.refused("a.docx", bytes(encrypted))

    def test_limits(self):
        self.refused("a.txt", b"x" * (MAX_DOC_BYTES + 1), MSG_BIG)
        self.refused("a.txt", b"x" * 40001, MSG_LONG)
        self.assertEqual(len(extract_text("a.txt", b"x" * 40000)), 40000)
        self.refused("a.docx", docx("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % ("x" * 40001)), MSG_LONG)
        self.refused("a.odt", odt('<text:p><text:s text:c="999999999999"/></text:p>'), MSG_LONG)
        huge = archive("word/document.xml", b"<a>" + b" " * (documents.MAX_XML_BYTES + 1) + b"</a>")
        self.assertLess(len(huge), 100_000)  # a small file that unpacks to a lot
        self.refused("a.docx", huge)


if __name__ == "__main__":
    unittest.main()
