"""Minimal PDF writer for text and full-page images.

The engine needs to turn plain text into a PDF without pulling in a PDF
toolchain. Pillow can write PDFs, but it always encodes pages as JPEG, which
looks blurry for text and makes the text non-selectable. This module writes a
small, valid PDF instead:

* Latin-1 text pages use the built-in Helvetica font, so the text stays
  selectable and the file stays tiny.
* Pages that cannot be expressed in WinAnsi (CJK, emoji, ...) are rendered with
  Pillow and embedded as a lossless Flate-compressed image.

The output is a classic PDF 1.4 file with a catalog, a page tree, a font
resource and a cross-reference table.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from itertools import chain
from typing import Iterable

from PIL import Image

A4_WIDTH = 595
A4_HEIGHT = 842


def can_encode(text: str) -> bool:
    """True when *text* fits the WinAnsi (cp1252) encoding of the base font."""
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def _escape(text: str) -> bytes:
    out = bytearray()
    for byte in text.encode("cp1252", errors="replace"):
        if byte in (0x28, 0x29, 0x5C):  # ( ) backslash
            out += b"\\" + bytes([byte])
        elif byte < 0x20 or byte > 0x7E:
            out += b"\\%03o" % byte
        else:
            out.append(byte)
    return bytes(out)


@dataclass
class TextPage:
    lines: list[str]
    font_size: float = 11.0
    leading: float = 15.0
    margin: float = 56.0
    width: float = A4_WIDTH
    height: float = A4_HEIGHT


@dataclass
class ImagePage:
    image: Image.Image
    width: float = A4_WIDTH
    height: float = A4_HEIGHT
    margin: float = 0.0


def _text_stream(page: TextPage) -> bytes:
    parts = [b"BT", f"/F1 {page.font_size:.2f} Tf".encode(), f"{page.leading:.2f} TL".encode()]
    first_baseline = page.height - page.margin - page.font_size
    parts.append(f"{page.margin:.2f} {first_baseline:.2f} Td".encode())
    for index, line in enumerate(page.lines):
        if index:
            parts.append(b"T*")
        parts.append(b"(" + _escape(line) + b") Tj")
    parts.append(b"ET")
    return b"\n".join(parts)


def _image_stream(page: ImagePage) -> tuple[bytes, dict[str, object]]:
    image = page.image.convert("RGB")
    available_w = page.width - page.margin * 2
    available_h = page.height - page.margin * 2
    scale = min(available_w / image.width, available_h / image.height)
    draw_w = image.width * scale
    draw_h = image.height * scale
    offset_x = (page.width - draw_w) / 2
    offset_y = (page.height - draw_h) / 2
    raw = zlib.compress(image.tobytes(), 9)
    stream = (
        f"q {draw_w:.2f} 0 0 {draw_h:.2f} {offset_x:.2f} {offset_y:.2f} cm /Im0 Do Q".encode()
    )
    meta = {
        "width": image.width,
        "height": image.height,
        "raw": raw,
        "stream": stream,
    }
    return stream, meta


def build_pdf(pages: Iterable[TextPage | ImagePage], title: str = "") -> bytes:
    """Assemble pages into a single PDF document.

    Pages are consumed lazily, so a caller can yield rasterized pages one at a
    time instead of holding every page image in memory.
    """
    iterator = iter(pages)
    first = next(iterator, None)
    if first is None:
        first = TextPage(lines=[""])
    stream_of_pages = chain([first], iterator)

    objects: list[bytes] = []  # index 0 is object 1

    def add(payload: bytes) -> int:
        objects.append(payload)
        return len(objects)

    catalog_num = add(b"")  # placeholder, filled after the page tree is known
    pages_num = add(b"")
    font_num = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )

    page_nums: list[int] = []
    for page in stream_of_pages:
        if isinstance(page, ImagePage):
            stream, meta = _image_stream(page)
            image_num = add(
                (
                    f"<< /Type /XObject /Subtype /Image /Width {meta['width']} "
                    f"/Height {meta['height']} /ColorSpace /DeviceRGB "
                    f"/BitsPerComponent 8 /Filter /FlateDecode "
                    f"/Length {len(meta['raw'])} >>\nstream\n"
                ).encode()
                + meta["raw"]
                + b"\nendstream"
            )
            content = stream
            xobject = f"/XObject << /Im0 {image_num} 0 R >>"
        else:
            content = _text_stream(page)
            xobject = ""
        content_num = add(
            f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"
        )
        page_nums.append(
            add(
                (
                    f"<< /Type /Page /Parent {pages_num} 0 R "
                    f"/MediaBox [0 0 {page.width:.2f} {page.height:.2f}] "
                    f"/Resources << /Font << /F1 {font_num} 0 R >> {xobject} >> "
                    f"/Contents {content_num} 0 R >>"
                ).encode()
            )
        )

    kids = " ".join(f"{number} 0 R" for number in page_nums)
    objects[pages_num - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_nums)} >>".encode()
    )
    objects[catalog_num - 1] = f"<< /Type /Catalog /Pages {pages_num} 0 R >>".encode()

    info = ""
    if title:
        info = f"<< /Title ({_escape(title).decode('latin-1')}) /Producer (convert-anything) >>"
    info_num = add(info.encode("latin-1")) if info else 0

    buffer = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, payload in enumerate(objects, 1):
        offsets.append(len(buffer))
        buffer += f"{number} 0 obj\n".encode() + payload + b"\nendobj\n"

    xref_offset = len(buffer)
    count = len(objects) + 1
    buffer += f"xref\n0 {count}\n".encode()
    buffer += b"0000000000 65535 f \n"
    for offset in offsets:
        buffer += f"{offset:010d} 00000 n \n".encode()
    trailer = f"<< /Size {count} /Root {catalog_num} 0 R"
    if info_num:
        trailer += f" /Info {info_num} 0 R"
    trailer += " >>"
    buffer += f"trailer\n{trailer}\nstartxref\n{xref_offset}\n%%EOF\n".encode()
    return bytes(buffer)
