"""Raster image conversions backed by Pillow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from .base import Converter, ConvertContext, register

_PILLOW_FORMAT = {
    "png": "PNG",
    "jpg": "JPEG",
    "webp": "WEBP",
    "bmp": "BMP",
    "gif": "GIF",
    "tiff": "TIFF",
    "ico": "ICO",
    "pdf": "PDF",
    "ppm": "PPM",
    "pgm": "PPM",
    "pbm": "PPM",
    "tga": "TGA",
}

# SVG and PDF are handled by dedicated converters because Pillow cannot read them.
_IMAGE_FORMATS = frozenset(
    {"png", "jpg", "webp", "bmp", "gif", "tiff", "ico", "ppm", "pgm", "pbm", "tga"}
)


class ImageConverter(Converter):
    name = "pillow-image"
    sources = frozenset(_IMAGE_FORMATS)
    targets = frozenset(set(_IMAGE_FORMATS) | {"pdf"})
    cost = 2
    requires = ("pillow",)
    note = "Resize, rotate, grayscale and re-encode raster images"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        dst = target.suffix.lower().lstrip(".")
        with Image.open(source) as original:
            image = ImageOps.exif_transpose(original)
            if getattr(image, "n_frames", 1) > 1:
                image.seek(0)
                image = image.convert("RGBA")
            if ctx.flag("grayscale"):
                image = ImageOps.grayscale(image)
            rotation = ctx.number("rotate", 0)
            if rotation:
                image = image.rotate(rotation, expand=True)
            width = int(ctx.number("width", 0))
            height = int(ctx.number("height", 0))
            scale = ctx.number("scale", 0)
            if width or height or scale:
                current_w, current_h = image.size
                if scale:
                    width, height = int(current_w * scale), int(current_h * scale)
                width = width or int(current_h and current_w * (height / current_h))
                height = height or int(current_w and current_h * (width / current_w))
                image = image.resize((max(1, width), max(1, height)), Image.Resampling.LANCZOS)

            if dst in {"jpg", "pdf"} and image.mode not in {"RGB", "L"}:
                background = Image.new("RGB", image.size, "white")
                if image.mode in {"RGBA", "LA", "P"}:
                    alpha = image.convert("RGBA").getchannel("A")
                    background.paste(image.convert("RGBA"), mask=alpha)
                else:
                    background.paste(image.convert("RGB"))
                image = background
            if dst == "gif" and image.mode not in {"P", "L"}:
                image = image.convert("P", palette=Image.Palette.ADAPTIVE)
            if dst == "ico" and max(image.size) > 256:
                image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            if dst == "ppm":
                image = image.convert("RGB")
            elif dst == "pgm":
                image = image.convert("L")
            elif dst == "pbm":
                image = image.convert("1")
            elif dst == "tga" and image.mode == "CMYK":
                image = image.convert("RGB")

            kwargs: dict[str, object] = {}
            if dst in {"jpg", "webp"}:
                kwargs["quality"] = int(ctx.number("quality", 90))
            if dst == "pdf":
                kwargs["resolution"] = ctx.number("dpi", 100.0)
            image.save(target, format=_PILLOW_FORMAT[dst], **kwargs)


register(ImageConverter())
