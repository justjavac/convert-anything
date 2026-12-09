"""Cross-domain bridges: text to picture, text to PDF, pictures to text, SVG."""

from __future__ import annotations

import html
import re
from pathlib import Path

from PIL import Image, ImageDraw

from .. import pdfwrite
from ..errors import ConversionFailed
from ..fonts import load_font
from .base import Converter, ConvertContext, register

_RASTER = frozenset({"png", "jpg", "webp", "bmp"})
_TOKENS = re.compile(r"\s+|[A-Za-z0-9_'\u2019\-]+|.", re.S)


def wrap_line(line: str, font, max_width: float) -> list[str]:
    """Greedy word wrap that keeps Latin words intact and splits CJK per character."""
    if max_width <= 0 or not line:
        return [line]
    lines: list[str] = []
    current = ""
    for token in _TOKENS.findall(line):
        if font.getlength(current + token) <= max_width:
            current += token
            continue
        if current.strip():
            lines.append(current.rstrip())
            current = "" if token.isspace() else token
            if token.isspace() or font.getlength(current) <= max_width:
                continue
        # A single token wider than the line: fall back to per-character breaks.
        current = ""
        for char in token:
            if font.getlength(current + char) <= max_width:
                current += char
            else:
                lines.append(current)
                current = char
    lines.append(current.rstrip())
    return lines or [""]


def _layout(text: str, font, max_width: float) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines() or [""]:
        lines.extend(wrap_line(raw, font, max_width))
    return lines


class TextToImage(Converter):
    name = "text-to-image"
    sources = frozenset({"@text"})
    targets = frozenset(_RASTER | {"svg"})
    cost = 4
    requires = ("pillow",)
    note = "Render text into a PNG/JPEG/WebP image or an SVG document"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        text = source.read_text(encoding="utf-8", errors="replace")
        ext = ctx.target_ext(target)
        if ext == "svg":
            font_size = int(ctx.number("font_size", 16))
            lines = text.splitlines() or [""]
            width = int(ctx.number("width", max(320, max(len(line) for line in lines) * font_size)))
            height = int(ctx.number("height", len(lines) * (font_size + 6) + 20))
            body = "".join(
                f'<text x="10" y="{font_size + i * (font_size + 6)}" '
                f'font-family="monospace" font-size="{font_size}px">{html.escape(line)}</text>'
                for i, line in enumerate(lines)
            )
            target.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
                f'<rect width="100%" height="100%" fill="white"/>{body}</svg>',
                encoding="utf-8",
            )
            return

        font_size = int(ctx.number("font_size", 20))
        font = load_font(font_size, text, path=ctx.options.get("font"))
        padding = 16
        line_height = font_size + 8
        requested_width = int(ctx.number("width", 0))
        lines = (
            _layout(text, font, requested_width - padding * 2)
            if requested_width
            else (text.splitlines() or [""])
        )
        width = requested_width or max(
            320, max(int(font.getlength(line)) for line in lines) + padding * 2
        )
        height = int(ctx.number("height", 0)) or len(lines) * line_height + padding * 2
        if height > 20000:
            raise ConversionFailed(
                f"Rendered image would be {height}px tall; convert to PDF instead "
                "or pass -o width= to wrap the text"
            )
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        for index, line in enumerate(lines):
            draw.text((padding, padding + index * line_height), line, fill="black", font=font)
        kwargs = {"quality": int(ctx.number("quality", 90))} if ext in {"jpg", "webp"} else {}
        image.save(target, **kwargs)


class TextToPdf(Converter):
    name = "text-to-pdf"
    sources = frozenset({"@text"})
    targets = frozenset({"pdf"})
    cost = 5
    requires = ("pillow",)
    note = "Lay text out as A4 PDF pages; Latin text stays selectable"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        text = source.read_text(encoding="utf-8", errors="replace")
        if ctx.source_ext(source) == "md":
            from .text import markdown_to_text

            text = markdown_to_text(text)
        font_size = float(ctx.number("font_size", 11))
        margin = float(ctx.number("margin", 56))
        leading = float(ctx.number("leading", round(font_size * 1.4, 2)))
        if pdfwrite.can_encode(text):
            pages = self._text_pages(text, font_size, leading, margin)
        else:
            pages = self._image_pages(text, font_size, margin)
            ctx.notes.append(
                "Text contains non-Latin-1 characters (CJK, emoji, ...), so pages "
                "were rasterized: the PDF looks correct but its text is not selectable."
            )
        title = ctx.options.get("title") or source.stem
        target.write_bytes(pdfwrite.build_pdf(pages, title=title))

    @staticmethod
    def _text_pages(text: str, font_size: float, leading: float, margin: float):
        usable = pdfwrite.A4_WIDTH - margin * 2
        # Helvetica averages ~0.52 em per character; good enough for line breaking.
        per_line = max(8, int(usable / (font_size * 0.52)))
        rows = max(1, int((pdfwrite.A4_HEIGHT - margin * 2) / leading))
        lines: list[str] = []
        for raw in text.splitlines() or [""]:
            chunk = raw.rstrip()
            if not chunk:
                lines.append("")
                continue
            while len(chunk) > per_line:
                cut = chunk.rfind(" ", 0, per_line) or per_line
                lines.append(chunk[:cut].rstrip())
                chunk = chunk[cut:].lstrip()
            lines.append(chunk)
        pages = []
        for start in range(0, max(len(lines), 1), rows):
            pages.append(
                pdfwrite.TextPage(
                    lines=lines[start:start + rows] or [""],
                    font_size=font_size,
                    leading=leading,
                    margin=margin,
                )
            )
        return pages or [pdfwrite.TextPage(lines=[""])]

    @staticmethod
    def _image_pages(text: str, font_size: float, margin: float):
        """Yield rasterized pages one at a time to bound peak memory."""
        scale = 150 / 72
        width = int(pdfwrite.A4_WIDTH * scale)
        height = int(pdfwrite.A4_HEIGHT * scale)
        scaled_margin = margin * scale
        scaled_size = int(font_size * scale)
        leading = int(scaled_size * 1.4)
        font = load_font(scaled_size, text)
        lines = _layout(text, font, width - scaled_margin * 2)
        rows = max(1, int((height - scaled_margin * 2) // leading))
        for start in range(0, max(len(lines), 1), rows):
            page = Image.new("RGB", (width, height), "white")
            draw = ImageDraw.Draw(page)
            for index, line in enumerate(lines[start:start + rows]):
                draw.text(
                    (scaled_margin, scaled_margin + index * leading),
                    line,
                    fill="black",
                    font=font,
                )
            yield pdfwrite.ImagePage(image=page)


class ImageToText(Converter):
    name = "image-to-ascii"
    sources = frozenset({"png", "jpg", "webp", "bmp", "gif", "tiff"})
    targets = frozenset({"txt", "md", "log"})
    cost = 7
    requires = ("pillow",)
    note = "Render an image as ASCII art (grayscale downsample)"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        chars = ctx.options.get("charset", " .:-=+*#%@")
        columns = int(ctx.number("width", 80))
        with Image.open(source) as original:
            image = original.convert("L")
            ratio = image.height / max(image.width, 1)
            rows = max(1, int(columns * ratio * 0.5))
            image = image.resize((columns, rows))
            pixels = list(
                image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
            )
        lines = []
        for row in range(rows):
            chunk = pixels[row * columns:(row + 1) * columns]
            lines.append("".join(chars[min(len(chars) - 1, value * len(chars) // 256)] for value in chunk))
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class SvgToImage(Converter):
    name = "svg-rasterize"
    sources = frozenset({"svg"})
    targets = frozenset(_RASTER)
    cost = 5
    note = "Rasterize SVG with resvg-py or CairoSVG (optional dependency)"

    def available(self) -> bool:
        from ..deps import status

        states = status()
        return states.get("resvg_py", False) or states.get("cairosvg", False)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        from io import BytesIO

        from ..deps import MissingDependency, status

        ext = ctx.target_ext(target)
        states = status()
        png_bytes: bytes
        if states.get("resvg_py"):
            import resvg_py

            kwargs: dict[str, object] = {"svg_path": str(source)}
            if ctx.options.get("width"):
                kwargs["width"] = int(ctx.options["width"])
            if ctx.options.get("height"):
                kwargs["height"] = int(ctx.options["height"])
            png_bytes = resvg_py.svg_to_bytes(**kwargs)
        elif states.get("cairosvg"):
            import cairosvg

            kwargs: dict[str, object] = {}
            if ctx.options.get("width"):
                kwargs["output_width"] = int(ctx.options["width"])
            if ctx.options.get("height"):
                kwargs["output_height"] = int(ctx.options["height"])
            png_bytes = cairosvg.svg2png(url=str(source), **kwargs)
        else:
            raise MissingDependency("resvg_py", "python -m pip install resvg-py")

        if ext == "png":
            target.write_bytes(png_bytes)
            return
        with Image.open(BytesIO(png_bytes)) as rendered:
            rendered.convert("RGB").save(target, format=ext.upper())


class OcrImageToText(Converter):
    name = "ocr-image-to-text"
    sources = frozenset({"png", "jpg", "webp", "bmp", "tiff"})
    targets = frozenset({"txt", "md"})
    cost = 6
    requires = ("tesseract",)
    note = "Optional OCR bridge using a locally installed Tesseract binary"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        import subprocess

        from ..deps import tesseract_bin

        binary = tesseract_bin() or "tesseract"
        command = [binary, str(source), "stdout"]
        if ctx.options.get("lang"):
            command += ["-l", ctx.options["lang"]]
        process = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if process.returncode != 0:
            detail = (process.stderr or "").strip()
            raise ConversionFailed(f"Tesseract failed: {detail or 'no output'}")
        target.write_text(process.stdout, encoding="utf-8")


for _converter in (TextToImage(), TextToPdf(), ImageToText(), SvgToImage(), OcrImageToText()):
    register(_converter)
