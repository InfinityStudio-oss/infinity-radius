"""Validation for tenant-uploaded raster images (captive portal logos).

The content type is decided from the file's own bytes — never from the
filename or the browser's declared MIME type — and only three raster
formats are accepted. SVG is rejected on purpose: it is XML that can carry
script. Dimensions are read from the format headers, so a file whose
header lies about being an image fails here instead of being stored.

Deliberately dependency-free (no Pillow): we only need the header, and
not decoding the pixel data means a crafted image cannot exploit a
decoder bug on the server.
"""

import struct
from dataclasses import dataclass

MAX_LOGO_BYTES = 512 * 1024
MIN_DIMENSION = 16
MAX_DIMENSION = 2048


class ImageValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ImageInfo:
    content_type: str
    width: int
    height: int


def _png(data: bytes) -> ImageInfo | None:
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24:
        return None
    if data[12:16] != b"IHDR":
        raise ImageValidationError("Malformed PNG")
    width, height = struct.unpack(">II", data[16:24])
    return ImageInfo("image/png", width, height)


# Start-of-frame markers that carry dimensions (excludes DHT/JPG/DAC).
_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg(data: bytes) -> ImageInfo | None:
    if not data.startswith(b"\xff\xd8"):
        return None
    i = 2
    length = len(data)
    while i + 4 <= length:
        if data[i] != 0xFF:
            raise ImageValidationError("Malformed JPEG")
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        (segment_length,) = struct.unpack(">H", data[i + 2 : i + 4])
        if segment_length < 2:
            raise ImageValidationError("Malformed JPEG")
        if marker in _SOF_MARKERS:
            if i + 9 > length:
                break
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return ImageInfo("image/jpeg", width, height)
        i += 2 + segment_length
    raise ImageValidationError("JPEG has no image frame")


def _webp(data: bytes) -> ImageInfo | None:
    if len(data) < 30 or data[0:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    chunk = data[12:16]
    if chunk == b"VP8 ":
        if data[23:26] != b"\x9d\x01\x2a":
            raise ImageValidationError("Malformed WebP")
        width, height = struct.unpack("<HH", data[26:30])
        return ImageInfo("image/webp", width & 0x3FFF, height & 0x3FFF)
    if chunk == b"VP8L":
        if data[20] != 0x2F:
            raise ImageValidationError("Malformed WebP")
        bits = int.from_bytes(data[21:25], "little")
        return ImageInfo("image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    if chunk == b"VP8X":
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return ImageInfo("image/webp", width, height)
    raise ImageValidationError("Unsupported WebP variant")


def inspect_logo(data: bytes) -> ImageInfo:
    """Returns the verified type and size of a logo, or raises
    ImageValidationError with a message safe to show the uploader."""
    if not data:
        raise ImageValidationError("The file is empty")
    if len(data) > MAX_LOGO_BYTES:
        raise ImageValidationError("Logos must be 512 KB or smaller")
    info = _png(data) or _jpeg(data) or _webp(data)
    if info is None:
        raise ImageValidationError("Upload a PNG, JPEG or WebP image")
    if not (MIN_DIMENSION <= info.width <= MAX_DIMENSION) or not (
        MIN_DIMENSION <= info.height <= MAX_DIMENSION
    ):
        raise ImageValidationError(
            f"Logos must be between {MIN_DIMENSION} and {MAX_DIMENSION} pixels on each side"
        )
    return info
