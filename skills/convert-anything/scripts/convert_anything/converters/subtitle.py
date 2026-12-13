"""Subtitle conversion across SRT, WebVTT, ASS/SSA, SBV, LRC, TTML, SubViewer and SAMI."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .base import Converter, ConvertContext, register
from ..errors import ConversionFailed

_TIME = re.compile(
    r"(?P<h>\d{1,3}):(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{1,3})\s*-->\s*"
    r"(?P<h2>\d{1,3}):(?P<m2>\d{2}):(?P<s2>\d{2})[.,](?P<ms2>\d{1,3})"
)
_SHORT_TIME = re.compile(
    r"(?P<m>\d{1,3}):(?P<s>\d{2})[.,](?P<ms>\d{1,3})\s*-->\s*"
    r"(?P<m2>\d{1,3}):(?P<s2>\d{2})[.,](?P<ms2>\d{1,3})"
)
_ASS_TIME = re.compile(r"(?P<h>\d{1,3}):(?P<m>\d{2}):(?P<s>\d{2})[.:](?P<cs>\d{1,3})")
_SBV_TIME = re.compile(
    r"(?P<h>\d{1,3}):(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{1,3})\s*,\s*"
    r"(?P<h2>\d{1,3}):(?P<m2>\d{2}):(?P<s2>\d{2})[.,](?P<ms2>\d{1,3})"
)
_LRC_TIME = re.compile(r"\[(?P<m>\d{1,3}):(?P<s>\d{2})(?:[.:](?P<cs>\d{1,3}))?\]")
# SubViewer uses [hh:mm:ss.cc] or [hh:mm:ss.cc,hh:mm:ss.cc] prefixes.
_SUB_TIME = re.compile(
    r"\[(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<c>\d{1,2})"
    r"(?:\s*,\s*(?P<h2>\d{1,2}):(?P<m2>\d{2}):(?P<s2>\d{2})[.,](?P<c2>\d{1,2}))?\]"
)
# SAMI/SMI uses <SYNC Start=milliseconds> markers.
_SMI_SYNC = re.compile(r"<SYNC\b[^>]*?\bStart\s*=\s*(\d+)\b[^>]*>", re.IGNORECASE)
_SUB_HEADERS = frozenset(
    {
        "[INFORMATION]", "[END]", "[TITLE]", "[AUTHOR]", "[SOURCE]",
        "[PRIVACY]", "[FILEPATH]", "[DELAY]", "[CD TRACK]", "[COMMENT]",
    }
)


@dataclass
class Cue:
    start: int
    end: int
    text: str

    def stamp(self, vtt: bool) -> str:
        def fmt(value: int) -> str:
            hours, value = divmod(value, 3_600_000)
            minutes, value = divmod(value, 60_000)
            seconds, millis = divmod(value, 1000)
            sep = "." if vtt else ","
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"

        return f"{fmt(self.start)} --> {fmt(self.end)}"


def _millis(hours: int, minutes: int, seconds: int, millis: int) -> int:
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def _centis(value: str) -> int:
    digits = value.ljust(3, "0")[:3]
    return int(digits)


def _parse_time(line: str) -> tuple[int, int] | None:
    match = _TIME.search(line)
    if match:
        return (
            _millis(int(match["h"]), int(match["m"]), int(match["s"]), _centis(match["ms"])),
            _millis(int(match["h2"]), int(match["m2"]), int(match["s2"]), _centis(match["ms2"])),
        )
    match = _SHORT_TIME.search(line)
    if match:
        return (
            _millis(0, int(match["m"]), int(match["s"]), _centis(match["ms"])),
            _millis(0, int(match["m2"]), int(match["s2"]), _centis(match["ms2"])),
        )
    return None


def _parse_ass_time(value: str) -> int | None:
    match = _ASS_TIME.search(value)
    if not match:
        return None
    return _millis(int(match["h"]), int(match["m"]), int(match["s"]), _centis(match["cs"]))


def _clean_ass(text: str) -> str:
    text = re.sub(r"\{[^}]*\}", "", text)
    return text.replace("\\N", "\n").replace("\\n", "\n").strip()


def _parse_srt_vtt(text: str) -> list[Cue]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if lines[0].strip().upper().startswith("WEBVTT"):
            lines = lines[1:]
        elif lines[0].strip().isdigit():
            lines = lines[1:]
        if not lines:
            continue
        times = next((_parse_time(line) for line in lines if "-->" in line), None)
        if times is None:
            continue
        index = next(i for i, line in enumerate(lines) if "-->" in line)
        cue_text = "\n".join(lines[index + 1:]).strip()
        if cue_text:
            cues.append(Cue(times[0], times[1], cue_text))
    return cues


def _parse_ass(text: str) -> list[Cue]:
    fields: list[str] = []
    cues: list[Cue] = []
    for line in text.replace("\r\n", "\n").splitlines():
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("format:") and "start" in lower and "end" in lower:
            fields = [part.strip().lower() for part in stripped.split(":", 1)[1].split(",")]
            continue
        if not lower.startswith("dialogue:"):
            continue
        payload = stripped.split(":", 1)[1].lstrip()
        if fields:
            parts = payload.split(",", len(fields) - 1)
            record = dict(zip(fields, parts))
            start = _parse_ass_time(record.get("start", ""))
            end = _parse_ass_time(record.get("end", ""))
            cue_text = record.get("text", "")
        else:
            parts = payload.split(",", 9)
            if len(parts) < 10:
                continue
            start = _parse_ass_time(parts[1])
            end = _parse_ass_time(parts[2])
            cue_text = parts[9]
        if start is None or end is None:
            continue
        cue_text = _clean_ass(cue_text)
        if cue_text:
            cues.append(Cue(start, end, cue_text))
    return cues


def _parse_sbv(text: str) -> list[Cue]:
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = [line for line in block.splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        match = _SBV_TIME.search(lines[0])
        if not match:
            continue
        start = _millis(int(match["h"]), int(match["m"]), int(match["s"]), _centis(match["ms"]))
        end = _millis(int(match["h2"]), int(match["m2"]), int(match["s2"]), _centis(match["ms2"]))
        cues.append(Cue(start, end, "\n".join(lines[1:]).strip()))
    return cues


def _parse_lrc(text: str) -> list[Cue]:
    entries: list[tuple[int, str]] = []
    for line in text.replace("\r\n", "\n").splitlines():
        stamps = list(_LRC_TIME.finditer(line))
        if not stamps:
            continue
        body = line[stamps[-1].end():].strip()
        if not body:
            continue
        for stamp in stamps:
            start = _millis(0, int(stamp["m"]), int(stamp["s"]), _centis(stamp["cs"] or "0"))
            entries.append((start, body))
    entries.sort(key=lambda item: item[0])
    cues: list[Cue] = []
    for index, (start, body) in enumerate(entries):
        end = entries[index + 1][0] if index + 1 < len(entries) else start + 3000
        if end <= start:
            end = start + 1000
        cues.append(Cue(start, end, body))
    return cues


def _parse_sub(text: str) -> list[Cue]:
    cues: list[Cue] = []
    current: tuple[int, int] | None = None
    body: list[str] = []

    def flush() -> None:
        if current and body:
            joined = "\n".join(body).strip()
            if joined:
                cues.append(Cue(current[0], current[1], joined))
        body.clear()

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw.strip()
        if not line or line.upper() in _SUB_HEADERS:
            continue
        match = _SUB_TIME.match(line)
        if current is None and match is None and line.startswith("["):
            # SubViewer metadata such as [INFORMATION] blocks.
            continue
        if current is None and match is None and ":" in line:
            # SubViewer metadata such as TITLE:... or AUTHOR:...
            continue
        if match:
            flush()
            start = _millis(
                int(match["h"]), int(match["m"]), int(match["s"]),
                _centis(match["c"]),
            )
            end = (
                _millis(
                    int(match["h2"]), int(match["m2"]), int(match["s2"]),
                    _centis(match["c2"]),
                )
                if match["h2"] else 0
            )
            current = (start, end)
            remainder = line[match.end():].strip()
            if remainder:
                body.append(remainder)
        elif current is not None:
            body.append(line)
    flush()
    for index, cue in enumerate(cues):
        if cue.end <= cue.start:
            cue.end = cues[index + 1].start if index + 1 < len(cues) else cue.start + 3000
            if cue.end <= cue.start:
                cue.end = cue.start + 1000
    return cues


def _strip_smi_tags(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).replace("\xa0", " ").strip()


def _parse_smi(text: str) -> list[Cue]:
    markers = list(_SMI_SYNC.finditer(text))
    segments: list[tuple[int, str]] = []
    for index, marker in enumerate(markers):
        stop = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        segments.append(
            (int(marker.group(1)), _strip_smi_tags(text[marker.end():stop]))
        )
    cues: list[Cue] = []
    for index, (start, body) in enumerate(segments):
        if not body:
            # SAMI uses an empty &nbsp; marker to close the previous cue.
            continue
        end = next(
            (
                next_start
                for next_start, _ in segments[index + 1:]
                if next_start > start
            ),
            start + 3000,
        )
        cues.append(Cue(start, end, body))
    return cues


_TTML_NS = "{http://www.w3.org/ns/ttml}"
_TTML_TIME = re.compile(
    r"^(?:(?P<h>\d+):)?(?P<m>\d{1,2}):(?P<s>\d{2})(?:[.,](?P<ms>\d{1,3}))?$"
)


def _ttml_millis(value: str | None) -> int | None:
    if not value:
        return None
    value = value.strip()
    match = _TTML_TIME.match(value)
    if match:
        hours = int(match["h"] or 0)
        minutes = int(match["m"])
        if hours:
            minutes += hours * 60
        return _millis(0, minutes, int(match["s"]), _centis(match["ms"] or "0"))
    frames = re.fullmatch(r"(\d+(?:\.\d+)?)f", value)
    if frames:
        return int(float(frames.group(1)) * (1000 / 30))
    ticks = re.fullmatch(r"(\d+(?:\.\d+)?)t", value)
    if ticks:
        return int(float(ticks.group(1)) * (1000 / 1000))
    offset = re.fullmatch(r"(\d+(?:\.\d+)?)ms", value)
    if offset:
        return int(float(offset.group(1)))
    return None


def _parse_ttml(text: str) -> list[Cue]:
    root = ET.fromstring(text)
    cues: list[Cue] = []
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag != "p":
            continue
        start = _ttml_millis(element.get("begin"))
        end = _ttml_millis(element.get("end"))
        if start is None:
            continue
        if end is None or end <= start:
            duration = _ttml_millis(element.get("dur")) or 3000
            end = start + duration
        body = "".join(element.itertext()).strip()
        if body:
            cues.append(Cue(start, end, body))
    return cues


def _write_ttml(cues: list[Cue]) -> str:
    def stamp(value: int) -> str:
        hours, value = divmod(value, 3_600_000)
        minutes, value = divmod(value, 60_000)
        seconds, millis = divmod(value, 1000)
        # TTML clock-time: hh:mm:ss.mmm (an optional trailing 's' is legal but
        # less widely accepted, so emit the plain form for interoperability).
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<tt xmlns="{_TTML_NS[1:-1]}" xml:lang="en">',
        "  <body>",
        "    <div>",
    ]
    for cue in cues:
        body = (
            cue.text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>")
        )
        lines.append(
            f'      <p begin="{stamp(cue.start)}" end="{stamp(cue.end)}">{body}</p>'
        )
    lines += ["    </div>", "  </body>", "</tt>"]
    return "\n".join(lines) + "\n"


def parse_subtitles(text: str, fmt: str = "srt") -> list[Cue]:
    fmt = fmt.lower().lstrip(".")
    if fmt in {"ass", "ssa"}:
        return _parse_ass(text)
    if fmt == "sbv":
        return _parse_sbv(text)
    if fmt == "lrc":
        return _parse_lrc(text)
    if fmt == "ttml":
        return _parse_ttml(text)
    if fmt in {"sub", "subviewer"}:
        return _parse_sub(text)
    if fmt in {"smi", "sami"}:
        return _parse_smi(text)
    return _parse_srt_vtt(text)


def _ass_stamp(value: int) -> str:
    hours, value = divmod(value, 3_600_000)
    minutes, value = divmod(value, 60_000)
    seconds, millis = divmod(value, 1000)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{millis // 10:02d}"


def _write_ass(cues: list[Cue], ssa: bool) -> str:
    lines = ["[Script Info]", f"ScriptType: {'v4.00' if ssa else 'v4.00+'}", "PlayResX: 384", "PlayResY: 288", ""]
    if ssa:
        lines += [
            "[V4 Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, TertiaryColour, "
            "BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, AlphaLevel, Encoding",
            "Style: Default,Arial,20,16777215,255,0,0,0,0,1,2,2,2,10,10,10,0,1",
            "",
            "[Events]",
            "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
        prefix = "Marked=0"
    else:
        lines += [
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,"
            "100,100,0,0,1,2,2,2,10,10,10,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
        prefix = "0"
    for cue in cues:
        text = cue.text.replace("\n", "\\N")
        lines.append(
            f"Dialogue: {prefix},{_ass_stamp(cue.start)},{_ass_stamp(cue.end)},Default,,0,0,0,,{text}"
        )
    return "\n".join(lines) + "\n"


def _write_sbv(cues: list[Cue]) -> str:
    def stamp(value: int) -> str:
        hours, value = divmod(value, 3_600_000)
        minutes, value = divmod(value, 60_000)
        seconds, millis = divmod(value, 1000)
        return f"{hours}:{minutes:02d}:{seconds:02d}.{millis:03d}"

    blocks = [f"{stamp(cue.start)},{stamp(cue.end)}\n{cue.text}" for cue in cues]
    return "\n\n".join(blocks) + "\n"


def _write_lrc(cues: list[Cue]) -> str:
    lines = []
    for cue in cues:
        minutes, value = divmod(cue.start, 60_000)
        seconds, millis = divmod(value, 1000)
        flat = cue.text.replace("\n", " ")
        lines.append(f"[{minutes:02d}:{seconds:02d}.{millis // 10:02d}]{flat}")
    return "\n".join(lines) + "\n"


def _sub_stamp(value: int) -> str:
    hours, value = divmod(value, 3_600_000)
    minutes, value = divmod(value, 60_000)
    seconds, millis = divmod(value, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis // 10:02d}"


def _write_sub(cues: list[Cue]) -> str:
    lines = ["[INFORMATION]", "TITLE:convert-anything", ""]
    for cue in cues:
        lines.append(f"[{_sub_stamp(cue.start)},{_sub_stamp(cue.end)}]")
        lines.extend(cue.text.split("\n"))
    return "\n".join(lines) + "\n"


def _write_smi(cues: list[Cue]) -> str:
    lines = ["<SAMI>", "<HEAD>", "<TITLE>convert-anything</TITLE>", "</HEAD>", "<BODY>"]
    for cue in cues:
        body = html.escape(cue.text).replace("\n", "<BR>")
        lines.append(f'<SYNC Start={cue.start}><P Class=ENCC>{body}')
        lines.append(f'<SYNC Start={cue.end}><P Class=ENCC>&nbsp;')
    lines += ["</BODY>", "</SAMI>"]
    return "\n".join(lines) + "\n"


class SubtitleConverter(Converter):
    name = "subtitle-convert"
    sources = frozenset({"srt", "vtt", "ass", "ssa", "sbv", "lrc", "ttml", "sub", "smi"})
    targets = frozenset(
        {"srt", "vtt", "ass", "ssa", "sbv", "lrc", "ttml", "sub", "smi", "txt", "md"}
    )
    cost = 2
    note = (
        "Convert between SRT, WebVTT, ASS/SSA, SBV, LRC, TTML, SubViewer and SAMI, "
        "or export plain cue text"
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        cues = parse_subtitles(source.read_text(encoding="utf-8-sig", errors="replace"), fmt)
        if not cues:
            raise ConversionFailed(
                f"No subtitle cues parsed from {source.name} as '{fmt}'. "
                "Check the file content or pass the correct --from format."
            )
        suffix = ctx.target_ext(target)
        if suffix in {"txt", "md"}:
            target.write_text("\n\n".join(cue.text for cue in cues), encoding="utf-8")
            return
        if suffix in {"ass", "ssa"}:
            target.write_text(_write_ass(cues, ssa=suffix == "ssa"), encoding="utf-8")
            return
        if suffix == "sbv":
            target.write_text(_write_sbv(cues), encoding="utf-8")
            return
        if suffix == "lrc":
            target.write_text(_write_lrc(cues), encoding="utf-8")
            return
        if suffix == "ttml":
            target.write_text(_write_ttml(cues), encoding="utf-8")
            return
        if suffix == "sub":
            target.write_text(_write_sub(cues), encoding="utf-8")
            return
        if suffix == "smi":
            target.write_text(_write_smi(cues), encoding="utf-8")
            return
        vtt = suffix == "vtt"
        lines = ["WEBVTT", ""] if vtt else []
        for index, cue in enumerate(cues, 1):
            if not vtt:
                lines.append(str(index))
            lines.append(cue.stamp(vtt))
            lines.append(cue.text)
            lines.append("")
        target.write_text("\n".join(lines), encoding="utf-8")


register(SubtitleConverter())
