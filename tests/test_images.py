# SPDX-License-Identifier: GPL-3.0-or-later
"""Image checks: type by the first bytes, size in bytes, dimensions read from the header.
The test files are built by hand (headers only), so no imaging library is needed."""
import struct
import unittest
import zlib

from ada.images import MAX_IMAGE_BYTES, MAX_IMAGES, MAX_PIXELS, ImageError, check_image, image_info


def png(width=40, height=30):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = (b"\0" + bytes(3 * min(width, 64))) * min(height, 64)  # the header is what counts
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def jpeg(width=40, height=30, app_bytes=0):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0\1\1\0\0\1\0\1\0\0"
    app1 = b"\xff\xe1" + struct.pack(">H", app_bytes + 2) + bytes(app_bytes) if app_bytes else b""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, height, width, 3) + b"\1\x11\0\2\x11\1\3\x11\1"
    return b"\xff\xd8" + app0 + app1 + sof + b"\xff\xda\0\x08\1\1\0\0\x3f\0" + bytes(20) + b"\xff\xd9"


def webp(kind="lossy", width=40, height=30):
    if kind == "lossy":
        body = b"VP8 " + struct.pack("<I", 10) + b"\x10\0\0" + b"\x9d\x01\x2a" + struct.pack("<HH", width, height)
    elif kind == "lossless":
        bits = (width - 1) | ((height - 1) << 14)
        body = b"VP8L" + struct.pack("<I", 5) + b"\x2f" + struct.pack("<I", bits)
    else:  # extended header: the canvas size
        body = (b"VP8X" + struct.pack("<I", 10) + b"\0\0\0\0" + (width - 1).to_bytes(3, "little")
                + (height - 1).to_bytes(3, "little"))
    body += bytes(10)
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


class InfoTests(unittest.TestCase):
    def test_png(self):
        self.assertEqual(image_info(png()), ("image/png", 40, 30))

    def test_jpeg(self):
        self.assertEqual(image_info(jpeg()), ("image/jpeg", 40, 30))

    def test_jpeg_with_a_big_segment_before_the_frame(self):
        self.assertEqual(image_info(jpeg(64, 48, app_bytes=3000)), ("image/jpeg", 64, 48))

    def test_webp_lossy_lossless_and_extended(self):
        for kind in ("lossy", "lossless", "extended"):
            self.assertEqual(image_info(webp(kind, 41, 29)), ("image/webp", 41, 29), kind)

    def test_other_types_are_refused_whatever_they_pretend(self):
        for data in (b"GIF89a" + b"\0" * 40, b"%PDF-1.4" + b"\0" * 40, b"<svg></svg>", b"MZ" + b"\0" * 40,
                     b"BM" + b"\0" * 60, b"II*\0" + b"\0" * 60):
            with self.assertRaises(ImageError):
                image_info(data)

    def test_not_bytes_or_empty(self):
        for data in (None, "text", b"", 5, ["x"]):
            with self.assertRaises(ImageError):
                image_info(data)

    def test_cut_files_are_refused_not_crashed(self):
        for data in (png(), jpeg(), webp("lossy"), webp("lossless"), webp("extended")):
            for cut in range(1, 40):
                try:
                    image_info(data[:cut])
                except ImageError:
                    pass  # refused: fine; anything else would fail this test

    def test_garbage_after_the_magic_bytes(self):
        for magic in (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF\0\0\0\0WEBP"):
            for tail in (b"", b"\0" * 50, b"\xff" * 50, bytes(range(256))):
                try:
                    image_info(magic + tail)
                except ImageError:
                    pass

    def test_too_many_pixels(self):
        with self.assertRaises(ImageError):
            image_info(png(10000, 10000))  # 100 megapixels
        self.assertEqual(image_info(png(7000, 7000))[1:], (7000, 7000))  # 49 MP: still fine
        with self.assertRaises(ImageError):
            image_info(jpeg(10000, 10000))
        with self.assertRaises(ImageError):
            image_info(webp("extended", 10000, 10000))

    def test_zero_size_is_refused(self):
        header = bytearray(png())
        struct.pack_into(">II", header, 16, 0, 30)
        with self.assertRaises(ImageError):
            image_info(bytes(header))


class CheckTests(unittest.TestCase):
    def test_good_image(self):
        self.assertEqual(check_image(png()), "image/png")

    def test_five_megabytes_is_the_limit(self):
        data = png()
        self.assertEqual(check_image(data + b"\0" * (MAX_IMAGE_BYTES - len(data))), "image/png")
        with self.assertRaises(ImageError):
            check_image(data + b"\0" * (MAX_IMAGE_BYTES - len(data) + 1))

    def test_limits(self):
        self.assertEqual(MAX_IMAGES, 4)
        self.assertEqual(MAX_PIXELS, 50_000_000)


if __name__ == "__main__":
    unittest.main()
