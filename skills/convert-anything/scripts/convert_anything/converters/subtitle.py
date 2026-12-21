"""Subtitle conversion across SRT, WebVTT, ASS/SSA, SBV, LRC, TTML, SubViewer, SAMI, USF, MPL2, MicroDVD and SCC."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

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


# -- MPL2 ----------------------------------------------------------------

_MPL2_LINE = re.compile(r"^\[(\d+)\]\[(\d+)\]\s*(.*)$")


def _parse_mpl2(text: str) -> list[Cue]:
    cues: list[Cue] = []
    for raw in text.replace("\r\n", "\n").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _MPL2_LINE.match(line)
        if not match:
            continue
        start = int(match.group(1)) * 100
        end = int(match.group(2)) * 100
        body = match.group(3).replace("|", "\n").strip()
        if body:
            cues.append(Cue(start, end, body))
    return cues


def _write_mpl2(cues: list[Cue]) -> str:
    lines = [
        f"[{round(cue.start / 100)}][{round(cue.end / 100)}]{cue.text.replace(chr(10), '|')}"
        for cue in cues
        if cue.text.strip()
    ]
    if not lines:
        raise ConversionFailed("no subtitle cues to write")
    return "\n".join(lines) + "\n"


# -- MicroDVD ------------------------------------------------------------

_MICRODVD_LINE = re.compile(r"^\{(\d+)\}\{(\d+)\}(.*)$")
_MICRODVD_TAG = re.compile(r"\{[A-Za-z]:[^}]*\}")


def _parse_microdvd(text: str, fps: float = 25.0) -> list[Cue]:
    if fps <= 0:
        fps = 25.0
    cues: list[Cue] = []
    first = True
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _MICRODVD_LINE.match(line)
        if not match:
            continue
        start_frame = int(match.group(1))
        end_frame = int(match.group(2))
        body = match.group(3)
        if first:
            first = False
            # A leading {1}{1}25.000 line declares the frame rate.
            if start_frame == 1 and end_frame == 1:
                try:
                    declared = float(body.strip())
                except ValueError:
                    declared = 0.0
                if 0.1 <= declared <= 240:
                    fps = declared
                    continue
        body = _MICRODVD_TAG.sub("", body).replace("|", "\n").strip()
        if not body:
            continue
        start = round(start_frame * 1000 / fps)
        end = max(round(end_frame * 1000 / fps), start)
        cues.append(Cue(start, end, body))
    return cues


def _write_microdvd(cues: list[Cue], fps: float = 25.0) -> str:
    if fps <= 0:
        fps = 25.0
    lines = [f"{{1}}{{1}}{fps:.3f}"]
    for cue in cues:
        body = cue.text.strip()
        if not body:
            continue
        start = round(cue.start * fps / 1000)
        end = max(round(cue.end * fps / 1000), start + 1)
        lines.append(f"{{{start}}}{{{end}}}{body.replace(chr(10), '|')}")
    if len(lines) <= 1:
        raise ConversionFailed("no subtitle cues to write")
    return "\n".join(lines) + "\n"


# -- SCC (Scenarist Closed Caption, CEA-608) -----------------------------

_CEA608_CHAR = {
    0x2A: "\u00e1", 0x5C: "\u00e9", 0x5E: "\u00ed", 0x5F: "\u00f3",
    0x60: "\u00fa", 0x7B: "\u00e7", 0x7C: "\u00f7", 0x7D: "\u00d1",
    0x7E: "\u00f1", 0x7F: "\u2588",
}
_SCC_STAMP = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})[:;](\d{2})$")


def _scc_millis(stamp: str) -> int:
    match = _SCC_STAMP.match(stamp.strip())
    if not match:
        raise ConversionFailed(f"invalid SCC timecode: {stamp!r}")
    hours, minutes, seconds, frames = (int(match.group(index)) for index in range(1, 5))
    return ((hours * 3600 + minutes * 60 + seconds) * 1000) + round(frames * 1000 / 30)


def _scc_stamp(value: int) -> str:
    total_frames = round(max(0, value) * 30 / 1000)
    frames = total_frames % 30
    total_seconds = total_frames // 30
    seconds = total_seconds % 60
    minutes = (total_seconds // 60) % 60
    hours = total_seconds // 3600
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"


def _parse_scc(text: str) -> list[Cue]:
    cues: list[Cue] = []
    memory: list[str] = [""]
    displayed = ""
    start: int | None = None
    last_time = 0
    previous_control: tuple[int, int] | None = None

    def change(timestamp: int, value: str) -> None:
        nonlocal displayed, start
        value = value.strip()
        if value == displayed:
            return
        if displayed and start is not None:
            cues.append(Cue(start, max(timestamp, start + 1), displayed))
        displayed = value
        start = timestamp if value else None

    for raw in text.replace("\r\n", "\n").splitlines():
        line = raw.strip()
        if not line or line.upper().startswith("SCENARIST_SCC"):
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        try:
            timestamp = _scc_millis(parts[0])
        except ConversionFailed:
            continue
        last_time = max(last_time, timestamp)
        for word in parts[1].split():
            if len(word) != 4 or not re.fullmatch(r"[0-9A-Fa-f]{4}", word):
                continue
            value = int(word, 16)
            b1 = (value >> 8) & 0x7F
            b2 = value & 0x7F
            if b1 in (0x14, 0x15):
                control = (b1, b2)
                if control == previous_control:
                    continue
                previous_control = control
                if b2 in (0x20, 0x2E):  # RCL / ENM
                    memory = [""]
                elif b2 == 0x2C:  # EDM (erase displayed memory)
                    change(timestamp, "")
                elif b2 == 0x2F:  # EOC (end of caption, swap buffers)
                    change(timestamp, "\n".join(part for part in memory if part.strip()))
                    memory = [""]
                elif b2 == 0x2D:  # CR
                    memory.append("")
                elif b2 == 0x21 and memory and memory[-1]:  # BS
                    memory[-1] = memory[-1][:-1]
                continue
            if b1 < 0x20:
                # PAC / mid-row codes and other non-printing control pairs.
                previous_control = None
                continue
            previous_control = None
            chunk = "".join(
                _CEA608_CHAR.get(byte, chr(byte))
                for byte in (b1, b2)
                if byte in _CEA608_CHAR or byte >= 0x20
            )
            if chunk:
                if not memory:
                    memory = [""]
                memory[-1] += chunk
    if displayed and start is not None:
        cues.append(Cue(start, max(last_time + 2000, start + 1000), displayed))
    return cues


def _scc_parity(byte: int) -> int:
    byte &= 0x7F
    return byte | (0x80 if bin(byte).count("1") % 2 == 0 else 0)


def _scc_word(b1: int, b2: int) -> str:
    return f"{_scc_parity(b1):02x}{_scc_parity(b2):02x}"


def _write_scc(cues: list[Cue]) -> str:
    lines = ["Scenarist_SCC V1.0", ""]
    for cue in cues:
        text_value = re.sub(r"\s+", " ", cue.text.replace("\n", " ")).strip().upper()
        if not text_value:
            continue
        words = [
            _scc_word(0x14, 0x20), _scc_word(0x14, 0x20),
            _scc_word(0x14, 0x2E), _scc_word(0x14, 0x2E),
        ]
        for index in range(0, len(text_value), 2):
            chunk = text_value[index:index + 2]
            b1 = ord(chunk[0]) if ord(chunk[0]) < 128 else 0x3F
            b2 = ord(chunk[1]) if len(chunk) > 1 and ord(chunk[1]) < 128 else 0x20
            words.append(_scc_word(b1, b2))
        words += [_scc_word(0x14, 0x2F), _scc_word(0x14, 0x2F)]
        lines.append(f"{_scc_stamp(cue.start)}\t{' '.join(words)}")
        lines.append(
            f"{_scc_stamp(cue.end)}\t{_scc_word(0x14, 0x2C)} {_scc_word(0x14, 0x2C)}"
        )
    if len(lines) <= 2:
        raise ConversionFailed("no subtitle cues to write")
    return "\n".join(lines) + "\n"


def parse_subtitles(text: str, fmt: str = "srt", fps: float = 25.0) -> list[Cue]:
    fmt = fmt.lower().lstrip(".")
    if fmt in {"ass", "ssa"}:
        return _parse_ass(text)
    if fmt == "sbv":
        return _parse_sbv(text)
    if fmt == "lrc":
        return _parse_lrc(text)
    if fmt == "mpl2":
        return _parse_mpl2(text)
    if fmt == "microdvd":
        return _parse_microdvd(text, fps)
    if fmt == "scc":
        return _parse_scc(text)
    if fmt == "ttml":
        return _parse_ttml(text)
    if fmt == "usf":
        return _parse_usf(text)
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


# -- USF (Universal Subtitle Format) -------------------------------------

_USF_TIME = re.compile(
    r"^(?:(?P<h>\d{1,3}):)?(?P<m>\d{1,2}):(?P<s>\d{2})(?:[.,:](?P<frac>\d{1,3}))?$"
)


def _usf_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _usf_time(value: str) -> int | None:
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    match = _USF_TIME.match(text)
    if not match:
        return None
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m"))
    seconds = int(match.group("s"))
    fraction = match.group("frac") or "0"
    millis = int(fraction.ljust(3, "0")[:3])
    return ((hours * 3600 + minutes * 60 + seconds) * 1000) + millis


def _parse_usf(text: str) -> list[Cue]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid USF XML: {exc}") from exc
    if _usf_local(root.tag) != "usf":
        raise ConversionFailed("USF root element must be <USF>")
    cues: list[Cue] = []
    for element in root.iter():
        if _usf_local(element.tag) != "event":
            continue
        attrs = {key.lower(): value for key, value in element.attrib.items()}
        start = _usf_time(attrs.get("start", ""))
        stop = _usf_time(attrs.get("stop", ""))
        if start is None or stop is None:
            raise ConversionFailed("USF event requires Start and Stop attributes")
        texts: list[str] = []
        for child in element.iter():
            if _usf_local(child.tag) == "text":
                body = "".join(child.itertext()).strip()
                if body:
                    texts.append(body)
        if not texts:
            body = "".join(element.itertext()).strip()
            if body:
                texts.append(body)
        if texts:
            cues.append(Cue(start, max(stop, start), "\n".join(texts)))
    if not cues:
        raise ConversionFailed("USF document has no subtitle events")
    return cues


def _usf_stamp(value: int) -> str:
    hours, value = divmod(max(0, value), 3_600_000)
    minutes, value = divmod(value, 60_000)
    seconds, millis = divmod(value, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def _write_usf(cues: list[Cue]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<USF>",
        '  <Generator Name="convert-anything"/>',
        "  <Styles>",
        '    <Style Name="Default">',
        '      <Font Name="Arial" Size="20"/>',
        "    </Style>",
        "  </Styles>",
        "  <Events>",
    ]
    count = 0
    for cue in cues:
        body = cue.text.strip()
        if not body:
            continue
        lines.append(
            f'    <Event Start="{_usf_stamp(cue.start)}" Stop="{_usf_stamp(cue.end)}" Style="Default">'
        )
        for line in body.splitlines():
            lines.append(f"      <Text>{_xml_escape(line)}</Text>")
        lines.append("    </Event>")
        count += 1
    if not count:
        raise ConversionFailed("no subtitle cues to write")
    lines += ["  </Events>", "</USF>"]
    return "\n".join(lines) + "\n"


class SubtitleConverter(Converter):
    name = "subtitle-convert"
    sources = frozenset({"srt", "vtt", "ass", "ssa", "sbv", "lrc", "ttml", "sub", "smi", "usf", "mpl2", "scc", "microdvd"})
    targets = frozenset(
        {"srt", "vtt", "ass", "ssa", "sbv", "lrc", "ttml", "sub", "smi", "usf", "mpl2", "scc", "microdvd", "txt", "md"}
    )
    cost = 2
    note = (
        "Convert between SRT, WebVTT, ASS/SSA, SBV, LRC, TTML, SubViewer, SAMI, USF, MPL2, MicroDVD and SCC, "
        "or export plain cue text (MicroDVD uses fps=25 by default)"
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        fmt = ctx.source_ext(source)
        fps = ctx.number("fps", 25.0)
        cues = parse_subtitles(source.read_text(encoding="utf-8-sig", errors="replace"), fmt, fps)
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
        if suffix == "usf":
            target.write_text(_write_usf(cues), encoding="utf-8")
            return
        if suffix == "mpl2":
            target.write_text(_write_mpl2(cues), encoding="utf-8")
            return
        if suffix == "microdvd":
            target.write_text(_write_microdvd(cues, fps), encoding="utf-8")
            return
        if suffix == "scc":
            target.write_text(_write_scc(cues), encoding="utf-8")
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
