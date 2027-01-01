"""Audio, video and frame conversions driven by ffmpeg."""

from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path

from .base import Converter, ConvertContext, register
from ..deps import ffmpeg_bin
from ..errors import ConversionFailed

_AUDIO_CODEC = {
    "mp3": "libmp3lame",
    "wav": "pcm_s16le",
    "flac": "flac",
    "aac": "aac",
    "m4a": "aac",
    "ogg": "libvorbis",
    "opus": "libopus",
    "wma": "wmav2",
    "aiff": "pcm_s16be",
    "ac3": "ac3",
    "eac3": "eac3",
    "m4b": "aac",
    "caf": "pcm_s16le",
    "amr": "libopencore_amrnb",
    "wv": "wavpack",
    "mka": "flac",
    "tta": "tta",
    "mp2": "mp2",
    "au": "pcm_s16be",
    "gsm": "libgsm",
    "voc": "pcm_s16le",
    "alac": "alac",
    "g722": "g722",
    "spx": "libspeex",
}

_AUDIO_CONTAINER = {
    "ac3": "ac3",
    "eac3": "eac3",
    "m4b": "ipod",
    "caf": "caf",
    "amr": "amr",
    "wv": "wv",
    "mka": "matroska",
    "tta": "tta",
    "mp2": "mp2",
    "au": "au",
    "gsm": "gsm",
    "voc": "voc",
    "alac": "ipod",
    "g722": "g722",
    "spx": "ogg",
}

_VIDEO_CODEC = {
    "mp4": ("libx264", "aac"),
    "mov": ("libx264", "aac"),
    "mkv": ("libx264", "aac"),
    "webm": ("libvpx-vp9", "libopus"),
    "avi": ("mpeg4", "libmp3lame"),
    "flv": ("flv1", "libmp3lame"),
    "wmv": ("wmv2", "wmav2"),
    "m4v": ("libx264", "aac"),
    "ts": ("libx264", "aac"),
    "ogv": ("libtheora", "libvorbis"),
    "3gp": ("libx264", "aac"),
    "vob": ("mpeg2video", "ac3"),
    "m2ts": ("libx264", "aac"),
    "asf": ("wmv2", "wmav2"),
    "f4v": ("libx264", "aac"),
    "mpg": ("mpeg2video", "mp2"),
    "m1v": ("mpeg1video", "mp2"),
    "m2v": ("mpeg2video", "mp2"),
    "h261": ("h261", "mp2"),
    "h263": ("h263", "mp2"),
    "h264": ("libx264", "aac"),
    "hevc": ("libx265", "aac"),
}

_VIDEO_CONTAINER = {
    "m4v": "mp4",
    "ts": "mpegts",
    "ogv": "ogg",
    "3gp": "3gp",
    "vob": "vob",
    "m2ts": "mpegts",
    "asf": "asf",
    "f4v": "f4v",
    "mpg": "mpeg",
    "m1v": "mpeg1video",
    "m2v": "mpeg2video",
    "h261": "h261",
    "h263": "h263",
    "h264": "h264",
    "hevc": "hevc",
}

_FASTSTART = frozenset({"mp4", "mov", "m4v"})

_IMAGE_TARGETS = frozenset({"png", "jpg", "webp", "bmp"})


def _ffmpeg(args: list[str]) -> None:
    binary = ffmpeg_bin()
    if not binary:
        raise ConversionFailed("ffmpeg was not found on PATH")
    command = [binary, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args]
    # ffmpeg writes UTF-8 diagnostics; decoding with the locale codec corrupts
    # non-ASCII paths on Windows (cp936/cp1252).
    process = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if process.returncode != 0:
        detail = (process.stderr or "").strip().splitlines()[-6:]
        raise ConversionFailed("ffmpeg failed: " + " | ".join(detail))


@lru_cache(maxsize=None)
def _ffmpeg_has_encoder(name: str) -> bool:
    """Return whether the resolved ffmpeg binary can encode with ``name``."""
    binary = ffmpeg_bin()
    if not binary:
        return False
    try:
        process = subprocess.run(
            [binary, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:  # pragma: no cover - broken binary
        return False
    if process.returncode != 0:
        return False
    pattern = re.compile(rf"(?m)^\s*\S+\s+{re.escape(name)}(?:\s|$)")
    return bool(pattern.search(process.stdout))


def _drop_unavailable_audio_targets(pairs: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Remove targets whose encoder is missing from the current ffmpeg build.

    Standard MIDI Files are parsed structurally by ``mid-meta`` but ffmpeg
    cannot encode MIDI, so ``mid`` must never be advertised as an ffmpeg target.
    """
    filtered = {(source, target) for source, target in pairs if target != "mid"}
    if _ffmpeg_has_encoder("libspeex"):
        return filtered
    return {(source, target) for source, target in filtered if target != "spx"}


def _audio_args(target: str, ctx: ConvertContext) -> list[str]:
    codec = ctx.options.get("codec") or _AUDIO_CODEC.get(target, "libmp3lame")
    args = ["-vn", "-c:a", codec]
    if ctx.options.get("bitrate") and target not in {"wav", "flac", "aiff", "caf", "wv", "au", "voc", "alac", "g722", "spx"}:
        args += ["-b:a", ctx.options["bitrate"]]
    if target == "gsm":
        # libgsm only accepts 8 kHz mono input.
        args += ["-ar", "8000", "-ac", "1"]
    elif target == "g722":
        # G.722 operates on 16 kHz mono input.
        args += ["-ar", "16000", "-ac", "1"]
    elif target == "spx":
        # libspeex encodes narrowband audio at 8 kHz mono.
        args += ["-ar", "8000", "-ac", "1"]
    elif target == "amr":
        args += ["-ar", ctx.options.get("sample_rate", "8000"), "-ac", ctx.options.get("channels", "1")]
    else:
        if ctx.options.get("sample_rate"):
            args += ["-ar", ctx.options["sample_rate"]]
        if ctx.options.get("channels"):
            args += ["-ac", ctx.options["channels"]]
    if target in _AUDIO_CONTAINER:
        args += ["-f", _AUDIO_CONTAINER[target]]
    return args


class AudioToAudio(Converter):
    name = "ffmpeg-audio"
    sources = frozenset({"@audio"})
    targets = frozenset({"@audio"})
    cost = 3
    requires = ("ffmpeg",)
    note = "Re-encode between mp3, mp2, gsm, alac, g722, spx, wav, voc, flac, aac, m4a, ogg, opus, wma, aiff and au"

    def capability_pairs(self) -> set[tuple[str, str]]:
        # Some ffmpeg builds (notably macOS Homebrew) omit libspeex. Drop only
        # the spx target in that case instead of disabling all audio codecs.
        return _drop_unavailable_audio_targets(super().capability_pairs())

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _ffmpeg(["-i", str(source), *_audio_args(ctx.target_ext(target), ctx), str(target)])


class VideoToVideo(Converter):
    name = "ffmpeg-video"
    sources = frozenset({"@video"})
    targets = frozenset({"@video"})
    cost = 3
    requires = ("ffmpeg",)
    note = "Transcode video containers and codecs (including m1v/m2v/h261/h263/h264/hevc); supports scale, fps, crf, bitrate, vcodec, acodec, no_audio"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        ext = ctx.target_ext(target)
        vcodec, acodec = _VIDEO_CODEC.get(ext, ("libx264", "aac"))
        vcodec = ctx.options.get("vcodec") or vcodec
        acodec = ctx.options.get("acodec") or acodec
        args = ["-i", str(source)]
        filters: list[str] = []
        width = int(ctx.number("width", 0))
        height = int(ctx.number("height", 0))
        if width or height:
            w = width or -2
            h = height or -2
            filters.append(f"scale={w}:{h}")
        elif ext in {"h261", "h263"}:
            # H.261/H.263 encoders only accept fixed picture sizes (QCIF/CIF/...).
            # 176x144 (QCIF) is supported by both, so use it as the safe default.
            filters.append("scale=176:144")
        if filters:
            args += ["-vf", ",".join(filters)]
        if ctx.options.get("fps"):
            args += ["-r", ctx.options["fps"]]
        elif ext in {"m1v", "m2v", "h261", "h263"}:
            # Raw MPEG elementary streams only accept the broadcast frame rates.
            args += ["-r", "25"]
        args += ["-c:v", vcodec, "-pix_fmt", "yuv420p"]
        if ctx.options.get("crf") and vcodec in {"libx264", "libvpx-vp9"}:
            args += ["-crf", str(int(ctx.number("crf", 23)))]
        elif ctx.options.get("bitrate"):
            args += ["-b:v", ctx.options["bitrate"]]
        if ctx.flag("no_audio") or ext in {"m1v", "m2v", "h261", "h263", "h264", "hevc"}:
            args += ["-an"]
        else:
            args += ["-c:a", acodec]
        if ext in _FASTSTART:
            args += ["-movflags", "+faststart"]
        if ext in _VIDEO_CONTAINER:
            args += ["-f", _VIDEO_CONTAINER[ext]]
        args.append(str(target))
        _ffmpeg(args)


class VideoToAudio(Converter):
    name = "ffmpeg-extract-audio"
    sources = frozenset({"@video"})
    targets = frozenset({"@audio"})
    cost = 4
    requires = ("ffmpeg",)
    note = "Extract or transcode the audio track of a video"

    def capability_pairs(self) -> set[tuple[str, str]]:
        return _drop_unavailable_audio_targets(super().capability_pairs())

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        ext = ctx.target_ext(target)
        args = ["-i", str(source)]
        if ctx.options.get("start"):
            args += ["-ss", ctx.options["start"]]
        if ctx.options.get("duration"):
            args += ["-t", ctx.options["duration"]]
        _ffmpeg(args + [*_audio_args(ext, ctx), str(target)])


class VideoToImage(Converter):
    name = "ffmpeg-frame"
    sources = frozenset({"@video"})
    targets = frozenset(_IMAGE_TARGETS | {"gif"})
    cost = 5
    requires = ("ffmpeg",)
    note = "Extract one frame, or render a short clip as an animated GIF"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        ext = ctx.target_ext(target)
        args = []
        if ctx.options.get("start"):
            args += ["-ss", ctx.options["start"]]
        elif ext != "gif":
            args += ["-ss", str(ctx.number("time", 0.0))]
        args += ["-i", str(source)]
        width = int(ctx.number("width", 0))
        height = int(ctx.number("height", 0))
        scale = f"scale={width or -2}:{height or -2}," if width or height else ""
        if ext == "gif":
            fps = str(ctx.number("fps", 10.0))
            duration = str(ctx.number("duration", 3.0))
            filter_complex = (
                f"{scale}fps={fps},split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
            )
            args += [
                "-t", duration,
                "-filter_complex", filter_complex,
                "-loop", "0",
                str(target),
            ]
        else:
            args += ["-frames:v", "1"]
            if scale:
                args += ["-vf", scale.rstrip(",")]
            args += [str(target)]
        _ffmpeg(args)


class ImageToVideo(Converter):
    name = "ffmpeg-image-to-video"
    sources = frozenset(_IMAGE_TARGETS)
    targets = frozenset({"@video"})
    cost = 6
    requires = ("ffmpeg",)
    note = "Turn a still image into a video clip of a given duration"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fps = str(ctx.number("fps", 25.0))
        duration = str(ctx.number("duration", 3.0))
        ext = ctx.target_ext(target)
        vcodec, acodec = _VIDEO_CODEC.get(ext, ("libx264", "aac"))
        args = [
            "-loop", "1", "-framerate", fps, "-i", str(source),
            "-t", duration, "-c:v", vcodec, "-pix_fmt", "yuv420p",
            "-r", fps,
        ]
        if ctx.flag("no_audio"):
            args += ["-an"]
        else:
            args += ["-c:a", acodec]
        if ext in _FASTSTART:
            args += ["-movflags", "+faststart"]
        if ext in _VIDEO_CONTAINER:
            args += ["-f", _VIDEO_CONTAINER[ext]]
        args.append(str(target))
        _ffmpeg(args)


class AudioToImage(Converter):
    name = "ffmpeg-waveform"
    sources = frozenset({"@audio"})
    targets = frozenset({"png", "jpg"})
    cost = 8
    requires = ("ffmpeg",)
    note = "Render an audio waveform as a static image"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        width = int(ctx.number("width", 1200))
        height = int(ctx.number("height", 400))
        colors = ctx.options.get("color", "white")
        _ffmpeg(
            [
                "-i", str(source),
                "-filter_complex", f"showwavespic=s={width}x{height}:colors={colors}",
                "-frames:v", "1",
                str(target),
            ]
        )


class PdfToImage(Converter):
    name = "ffmpeg-pdf-frame"
    sources = frozenset({"pdf"})
    targets = frozenset({"png", "jpg"})
    cost = 9
    requires = ("ffmpeg",)
    note = "Last-resort PDF rasterizer for ffmpeg builds that ship a PDF decoder"

    def available(self) -> bool:
        # Stock ffmpeg builds have no PDF demuxer, so this bridge is almost
        # always unusable; pdf-render (pypdfium2) is the supported path. Keep it
        # only for builds that do provide one, detected once per process.
        from ..deps import ffmpeg_bin

        binary = ffmpeg_bin()
        if not binary:
            return False
        try:
            process = subprocess.run(
                [binary, "-hide_banner", "-demuxers"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError:  # pragma: no cover - broken binary
            return False
        return " pdf" in process.stdout

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        args = ["-i", str(source)]
        if ctx.options.get("page"):
            args += ["-ss", str(ctx.number("page", 1.0) - 1)]
        args += ["-frames:v", "1"]
        width = int(ctx.number("width", 0))
        if width:
            args += ["-vf", f"scale={width}:-2"]
        _ffmpeg(args + [str(target)])


for _converter in (
    AudioToAudio(),
    VideoToVideo(),
    VideoToAudio(),
    VideoToImage(),
    ImageToVideo(),
    AudioToImage(),
    PdfToImage(),
):
    register(_converter)
