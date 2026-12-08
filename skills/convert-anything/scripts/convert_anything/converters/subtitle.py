"""Subtitle conversion between SubRip (SRT) and WebVTT (VTT)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .base import Converter, ConvertContext, register

_TIME = re.compile(
    r"(?P<h>\d{1,3}):(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{1,3})\s*-->\s*"
    r"(?P<h2>\d{1,3}):(?P<m2>\d{2}):(?P<s2>\d{2})[.,](?P<ms2>\d{1,3})"
)
_SHORT_TIME = re.compile(
    r"(?P<m>\d{1,3}):(?P<s>\d{2})[.,](?P<ms>\d{1,3})\s*-->\s*"
    r"(?P<m2>\d{1,3}):(?P<s2>\d{2})[.,](?P<ms2>\d{1,3})"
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


def _parse_time(line: str) -> tuple[int, int] | None:
    match = _TIME.search(line)
    if match:
        return (
            _millis(int(match["h"]), int(match["m"]), int(match["s"]), int(match["ms"].ljust(3, "0"))),
            _millis(int(match["h2"]), int(match["m2"]), int(match["s2"]), int(match["ms2"].ljust(3, "0"))),
        )
    match = _SHORT_TIME.search(line)
    if match:
        return (
            _millis(0, int(match["m"]), int(match["s"]), int(match["ms"].ljust(3, "0"))),
            _millis(0, int(match["m2"]), int(match["s2"]), int(match["ms2"].ljust(3, "0"))),
        )
    return None


def parse_subtitles(text: str) -> list[Cue]:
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


class SubtitleConverter(Converter):
    name = "subtitle-convert"
    sources = frozenset({"srt", "vtt"})
    targets = frozenset({"srt", "vtt", "txt", "md"})
    cost = 2
    note = "Convert between SRT and WebVTT, or export plain cue text"

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        cues = parse_subtitles(source.read_text(encoding="utf-8-sig", errors="replace"))
        suffix = target.suffix.lower()
        if suffix in {".txt", ".md"}:
            target.write_text("\n\n".join(cue.text for cue in cues), encoding="utf-8")
            return
        vtt = suffix == ".vtt"
        lines = ["WEBVTT", ""] if vtt else []
        for index, cue in enumerate(cues, 1):
            if not vtt:
                lines.append(str(index))
            lines.append(cue.stamp(vtt))
            lines.append(cue.text)
            lines.append("")
        target.write_text("\n".join(lines), encoding="utf-8")


register(SubtitleConverter())
