"""Raster image conversions backed by Pillow.

The format list is derived from what the installed Pillow build can actually
read and write, so optional codecs (AVIF, JPEG 2000, QOI, HEIC via pillow-heif)
appear automatically on machines that have them and never advertise a route that
would fail at runtime.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from .. import pdfwrite
from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

# Pillow plugin name -> canonical format name used by the router.
_PILLOW_CANONICAL = {
    "PNG": "png",
    "JPEG": "jpg",
    "WEBP": "webp",
    "BMP": "bmp",
    "GIF": "gif",
    "TIFF": "tiff",
    "ICO": "ico",
    "PDF": "pdf",
    "PPM": "ppm",
    "TGA": "tga",
    "JPEG2000": "jp2",
    "QOI": "qoi",
    "PCX": "pcx",
    "SGI": "sgi",
    "DDS": "dds",
    "ICNS": "icns",
    "AVIF": "avif",
    "HEIF": "heic",
    "EPS": "eps",
    "XBM": "xbm",
    "XPM": "xpm",
    "PSD": "psd",
    "CUR": "cur",
    "FLI": "fli",
    "IM": "im",
    "MSP": "msp",
    "FITS": "fits",
    "DCX": "dcx",
    "BLP": "blp",
    "GBR": "gbr",
}

# Canonical format -> Pillow plugin name, where they differ.
_SAVE_PLUGIN = {canonical: plugin for plugin, canonical in _PILLOW_CANONICAL.items()}
_SAVE_PLUGIN.update({"pgm": "PPM", "pbm": "PPM", "heic": "HEIF"})

_ALPHA_CAPABLE = frozenset({"png", "webp", "avif", "tiff", "jp2", "qoi", "heic", "gif"})


def _register_heif() -> None:
    """Enable HEIC/HEIF support when pillow-heif is installed."""
    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except Exception:  # pragma: no cover - optional dependency
        return


def _capabilities() -> tuple[frozenset[str], frozenset[str]]:
    _register_heif()
    Image.init()
    readable = {_PILLOW_CANONICAL[name] for name in Image.OPEN if name in _PILLOW_CANONICAL}
    writable = {_PILLOW_CANONICAL[name] for name in Image.SAVE if name in _PILLOW_CANONICAL}
    # Pillow decodes EPS that contains an embedded TIFF preview, but arbitrary
    # PostScript needs Ghostscript on PATH. Advertising EPS as a source would
    # create routes that fail at runtime on most machines; keep it output-only.
    readable.discard("eps")
    # One PPM plugin handles P1-P6, so pgm/pbm follow the ppm capability.
    if "ppm" in readable:
        readable |= {"pgm", "pbm"}
    if "ppm" in writable:
        writable |= {"pgm", "pbm"}
    return frozenset(readable), frozenset(writable)


READABLE, WRITABLE = _capabilities()


class ImageConverter(Converter):
    name = "pillow-image"
    sources = READABLE
    targets = WRITABLE
    cost = 2
    requires = ("pillow",)
    note = "Resize, rotate, grayscale and re-encode raster images with Pillow"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        dst = ctx.target_ext(target)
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

            if dst == "pdf" and ctx.flag("lossless"):
                target.write_bytes(
                    pdfwrite.build_pdf(
                        [pdfwrite.ImagePage(image=image.convert("RGB"))], title=source.stem
                    )
                )
                return

            if dst in {"jpg", "pdf"} and image.mode not in {"RGB", "L"}:
                image = _flatten(image)
            if dst in {"gif", "blp"} and image.mode not in {"P", "L"}:
                image = image.convert("P", palette=Image.Palette.ADAPTIVE)
            if dst == "ico" and max(image.size) > 256:
                image = image.copy()
                image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            if dst == "ppm":
                image = image.convert("RGB")
            elif dst == "pgm":
                image = image.convert("L")
            elif dst in {"pbm", "xbm"}:
                # 1-bit formats reject RGBA/RGB; convert explicitly so the
                # generic save fallback never has to guess a valid mode.
                image = image.convert("1")
            elif dst == "tga" and image.mode == "CMYK":
                image = image.convert("RGB")

            kwargs: dict[str, object] = {}
            if dst in {"jpg", "webp", "avif", "heic"}:
                kwargs["quality"] = int(ctx.number("quality", 90))
            if dst == "pdf":
                kwargs["resolution"] = ctx.number("dpi", 100.0)
            _save(image, target, dst, kwargs)


def _flatten(image: Image.Image) -> Image.Image:
    background = Image.new("RGB", image.size, "white")
    if image.mode in {"RGBA", "LA", "P"}:
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.getchannel("A"))
    else:
        background.paste(image.convert("RGB"))
    return background


def _save(image: Image.Image, target: Path, dst: str, kwargs: dict[str, object]) -> None:
    plugin = _SAVE_PLUGIN.get(dst, dst.upper())
    try:
        image.save(target, format=plugin, **kwargs)
        return
    except (OSError, ValueError) as first:
        # Some plugins reject a mode or size they cannot encode; retry once with
        # the mode the encoder expects instead of failing the whole conversion.
        fallback = "P" if dst == "blp" else ("RGBA" if dst in _ALPHA_CAPABLE else "RGB")
        try:
            image.convert(fallback).save(target, format=plugin, **kwargs)
            return
        except (OSError, ValueError) as second:
            raise ConversionFailed(
                f"Cannot encode {dst}: {first}; retry as {fallback} failed: {second}"
            ) from second


register(ImageConverter())
