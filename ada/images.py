# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks for images the owner attaches: type, size and dimensions.

No GTK imports here. The file header is read in plain Python, so an image decoder (the
thumbnail in ADA, the model in Ollama) only sees a file that passed these checks.
"""
import struct

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES = 4  # per message
MAX_PIXELS = 50_000_000
MIME_TYPES = ("image/jpeg", "image/png", "image/webp")

MSG_TYPE = "Only JPEG, PNG and WebP images are accepted."
MSG_BIG = "An image can be at most 5 MB."
MSG_PIXELS = "The image is too large (more than 50 megapixels)."
MSG_BROKEN = "The image file is damaged."
_SOF = frozenset(set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC})  # JPEG start-of-frame markers


class ImageError(Exception):
    """The message is safe to show to the owner."""


def _png_size(data):
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise ImageError(MSG_BROKEN)
    return struct.unpack(">II", data[16:24])


def _jpeg_size(data):
    i, n = 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            raise ImageError(MSG_BROKEN)
        marker = data[i + 1]
        if marker == 0xFF:  # padding
            i += 1
        elif marker == 0x01 or 0xD0 <= marker <= 0xD8:  # markers without a length
            i += 2
        elif marker in (0xD9, 0xDA):  # end of image, or the picture data begins: no size found
            break
        else:
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if length < 2:
                break
            if marker in _SOF:
                if i + 9 > n:
                    break
                height, width = struct.unpack(">HH", data[i + 5:i + 9])
                return width, height
            i += 2 + length
    raise ImageError(MSG_BROKEN)


def _webp_size(data):
    if len(data) < 30:
        raise ImageError(MSG_BROKEN)
    kind = data[12:16]
    if kind == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":  # lossy
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if kind == b"VP8L" and data[20] == 0x2F:  # lossless
        bits = struct.unpack("<I", data[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X":  # extended: the canvas size
        return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    raise ImageError(MSG_BROKEN)


def image_info(data):
    """(mime type, width, height) of a JPEG, PNG or WebP file, read from its header only.
    The type comes from the first bytes, never from the file name."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ImageError(MSG_BROKEN)
    data = bytes(data)
    if data[:3] == b"\xff\xd8\xff":
        mime, size = "image/jpeg", _jpeg_size
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        mime, size = "image/png", _png_size
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime, size = "image/webp", _webp_size
    else:
        raise ImageError(MSG_TYPE)
    width, height = size(data)
    if width < 1 or height < 1:
        raise ImageError(MSG_BROKEN)
    if width * height > MAX_PIXELS:
        raise ImageError(MSG_PIXELS)
    return mime, width, height


def check_image(data):
    """The mime type of an image that is allowed (type, size in bytes, dimensions), else ImageError."""
    if isinstance(data, (bytes, bytearray)) and len(data) > MAX_IMAGE_BYTES:
        raise ImageError(MSG_BIG)
    return image_info(data)[0]
