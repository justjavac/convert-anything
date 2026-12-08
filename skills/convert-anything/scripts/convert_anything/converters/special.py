"""Cross-domain bridges: text to picture, pictures to text, and SVG rasterizing."""

from __future__ import annotations

import html
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .base import Converter, ConvertContext, register

_RASTER = frozenset({"png", "jpg", "webp", "bmp"})
_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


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
        font = _font(font_size)
        lines = text.splitlines() or [""]
        padding = 16
        line_height = font_size + 8
        width = int(ctx.number("width", 0)) or max(
            320, max(int(font.getlength(line)) for line in lines) + padding * 2
        )
        height = int(ctx.number("height", 0)) or len(lines) * line_height + padding * 2
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        for index, line in enumerate(lines):
            draw.text((padding, padding + index * line_height), line, fill="black", font=font)
        kwargs = {"quality": int(ctx.number("quality", 90))} if ext in {"jpg", "webp"} else {}
        image.save(target, **kwargs)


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

        command = ["tesseract", str(source), "stdout"]
        if ctx.options.get("lang"):
            command += ["-l", ctx.options["lang"]]
        process = subprocess.run(command, capture_output=True, text=True)
        if process.returncode != 0:
            raise RuntimeError(process.stderr.strip() or "Tesseract failed")
        target.write_text(process.stdout, encoding="utf-8")


for _converter in (TextToImage(), ImageToText(), SvgToImage(), OcrImageToText()):
    register(_converter)
