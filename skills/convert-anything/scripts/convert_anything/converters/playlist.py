"""Playlist and cue-sheet formats: M3U, PLS, XSPF and CUE.

M3U and PLS are line-oriented playlists, XSPF is an XML playlist and CUE is a
CD-image cue sheet. All convert to/from JSON, CSV and TSV; M3U and PLS share
an entry model (``duration``, ``title``, ``path``) so they exchange data
through JSON. Standard library only; malformed input raises ConversionFailed.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as _xml_escape, quoteattr as _xml_quoteattr

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_ENTRIES = 200_000


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _delimited(rows: list[dict[str, object]], delimiter: str = ",") -> str:
    import csv
    import io

    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    fields = fields or ["value"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _stringify(row.get(key, "")) for key in fields})
    return buffer.getvalue().replace("\r\n", "\n")


def _from_delimited(text: str, delimiter: str = ",") -> list[dict[str, str]]:
    import csv
    import io

    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def _number(value: object) -> str:
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (ValueError, TypeError) as exc:
        raise ConversionFailed(f"invalid numeric value: {value!r}") from exc
    if numeric.is_integer():
        return str(int(numeric))
    return f"{numeric:.6g}"


def _duration(value: object) -> int | float | None:
    if value in (None, ""):
        return None
    try:
        numeric = float(str(value))
    except ValueError as exc:
        raise ConversionFailed(f"invalid playlist duration: {value!r}") from exc
    return int(numeric) if numeric.is_integer() else numeric


def _entries_from_value(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        for key in ("entries", "tracks", "items", "rows"):
            nested = value.get(key)
            if isinstance(nested, list):
                value = nested
                break
        else:
            if "path" in value or "file" in value or "location" in value:
                value = [value]
            else:
                raise ConversionFailed("playlist JSON needs an entry list")
    if not isinstance(value, list):
        raise ConversionFailed("playlist JSON must be a list of entries")
    entries: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("playlist entry must be an object")
        path = _stringify(
            item.get("path", item.get("file", item.get("location", "")))
        ).strip()
        if not path:
            raise ConversionFailed("playlist entry requires a path")
        raw_duration = item.get("duration", item.get("length"))
        entries.append(
            {
                "duration": _duration(raw_duration),
                "title": _stringify(item.get("title", "")).strip(),
                "path": path,
            }
        )
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("playlist entry limit exceeded")
    if not entries:
        raise ConversionFailed("no playlist entries to write")
    return entries


# -- M3U / M3U8 ----------------------------------------------------------

def _parse_m3u(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    pending: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            payload = line[len("#EXTINF:"):]
            duration_text, _, title = payload.partition(",")
            pending = {
                "duration": _duration(duration_text.strip()),
                "title": title.strip(),
            }
            continue
        if line.startswith("#"):
            continue
        entry: dict[str, object] = {"duration": None, "title": "", "path": line}
        if pending is not None:
            entry.update(pending)
            pending = None
        entries.append(entry)
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("playlist entry limit exceeded")
    if pending is not None:
        raise ConversionFailed("M3U EXTINF header is not followed by a path")
    if not entries:
        raise ConversionFailed("no playlist entries found")
    return entries


def _write_m3u(entries: list[dict[str, object]]) -> str:
    lines = ["#EXTM3U"]
    for entry in entries:
        path = str(entry["path"])
        duration = entry.get("duration")
        title = str(entry.get("title", "") or "")
        if duration is not None or title:
            rendered = "-1" if duration is None else _number(duration)
            lines.append(f"#EXTINF:{rendered},{title}")
        lines.append(path)
    return "\n".join(lines) + "\n"


class M3uConverter(Converter):
    name = "m3u-convert"
    sources = frozenset({"m3u", "json", "csv", "tsv"})
    targets = frozenset({"m3u", "json", "csv", "tsv"})
    cost = 3
    note = "Convert M3U/M3U8 playlists to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("m3u", "json", "csv", "tsv")
        for target in ("m3u", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "m3u":
            entries = _parse_m3u(_read_text(source))
        elif src == "json":
            try:
                entries = _entries_from_value(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            entries = _entries_from_value(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "m3u":
            _write_text(target, _write_m3u(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


# -- PLS -----------------------------------------------------------------

def _parse_pls(text: str) -> list[dict[str, object]]:
    values: dict[str, str] = {}
    in_playlist = False
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_playlist = line[1:-1].strip().lower() == "playlist"
            continue
        if not in_playlist or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip().lower()] = value.strip()
    indices: set[int] = set()
    for key in values:
        match = re.fullmatch(r"(?:file|title|length)(\d+)", key)
        if match:
            indices.add(int(match.group(1)))
    if not indices:
        raise ConversionFailed("PLS playlist has no entries")
    entries: list[dict[str, object]] = []
    for index in sorted(indices):
        path = values.get(f"file{index}", "").strip()
        if not path:
            raise ConversionFailed(f"PLS entry {index} has no File{index}")
        entries.append(
            {
                "duration": _duration(values.get(f"length{index}", "").strip()),
                "title": values.get(f"title{index}", "").strip(),
                "path": path,
            }
        )
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("playlist entry limit exceeded")
    return entries


def _write_pls(entries: list[dict[str, object]]) -> str:
    lines = ["[playlist]", f"NumberOfEntries={len(entries)}"]
    for index, entry in enumerate(entries, start=1):
        lines.append(f"File{index}={entry['path']}")
        if entry.get("title"):
            lines.append(f"Title{index}={entry['title']}")
        if entry.get("duration") is not None:
            lines.append(f"Length{index}={_number(entry['duration'])}")
    lines.append("Version=2")
    return "\n".join(lines) + "\n"


class PlsConverter(Converter):
    name = "pls-convert"
    sources = frozenset({"pls", "json", "csv", "tsv"})
    targets = frozenset({"pls", "json", "csv", "tsv"})
    cost = 3
    note = "Convert PLS playlists to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("pls", "json", "csv", "tsv")
        for target in ("pls", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pls":
            entries = _parse_pls(_read_text(source))
        elif src == "json":
            try:
                entries = _entries_from_value(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            entries = _entries_from_value(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "pls":
            _write_text(target, _write_pls(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


# -- XSPF ----------------------------------------------------------------

_XSPF_NS = "http://xspf.org/ns/0/"


def _xspf_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _parse_xspf(text: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid XSPF XML: {exc}") from exc
    if _xspf_local(root.tag) != "playlist":
        raise ConversionFailed("XSPF root element must be <playlist>")
    title = ""
    tracks: list[dict[str, Any]] = []
    for element in root:
        tag = _xspf_local(element.tag)
        if tag == "title":
            title = (element.text or "").strip()
        elif tag == "tracklist":
            for track in element:
                if _xspf_local(track.tag) != "track":
                    continue
                item: dict[str, Any] = {"location": "", "title": "", "duration": ""}
                for child in track:
                    child_tag = _xspf_local(child.tag)
                    text_value = (child.text or "").strip()
                    if child_tag == "location":
                        item["location"] = text_value
                    elif child_tag == "title":
                        item["title"] = text_value
                    elif child_tag == "creator":
                        item["creator"] = text_value
                    elif child_tag == "duration":
                        try:
                            item["duration"] = int(text_value)
                        except ValueError as exc:
                            raise ConversionFailed(
                                f"invalid XSPF duration: {text_value!r}"
                            ) from exc
                if not item["location"]:
                    raise ConversionFailed("XSPF track requires a location")
                tracks.append(item)
                if len(tracks) > _MAX_ENTRIES:
                    raise ConversionFailed("playlist entry limit exceeded")
    if not tracks:
        raise ConversionFailed("XSPF playlist has no tracks")
    return {"title": title, "tracks": tracks}


def _xspf_document(value: object) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("tracks"), list):
        title = _stringify(value.get("title", "")).strip()
        raw_tracks = value["tracks"]
    elif isinstance(value, list):
        title = ""
        raw_tracks = value
    elif isinstance(value, dict) and ("location" in value or "path" in value):
        title = ""
        raw_tracks = [value]
    else:
        raise ConversionFailed("XSPF JSON needs a document with tracks or a track list")
    if not isinstance(raw_tracks, list) or not raw_tracks:
        raise ConversionFailed("XSPF playlist has no tracks")
    tracks: list[dict[str, Any]] = []
    for item in raw_tracks:
        if not isinstance(item, dict):
            raise ConversionFailed("XSPF track must be an object")
        location = _stringify(item.get("location", item.get("path", ""))).strip()
        if not location:
            raise ConversionFailed("XSPF track requires a location")
        raw_duration = item.get("duration")
        duration: int | str = ""
        if raw_duration not in (None, ""):
            try:
                duration = int(float(str(raw_duration)))
            except ValueError as exc:
                raise ConversionFailed(f"invalid XSPF duration: {raw_duration!r}") from exc
        track: dict[str, Any] = {
            "location": location,
            "title": _stringify(item.get("title", "")).strip(),
            "duration": duration,
        }
        creator = _stringify(item.get("creator", "")).strip()
        if creator:
            track["creator"] = creator
        tracks.append(track)
    return {"title": title, "tracks": tracks}


def _write_xspf(document: dict[str, Any]) -> str:
    ET.register_namespace("", _XSPF_NS)
    ns = "{" + _XSPF_NS + "}"
    root = ET.Element(ns + "playlist", {"version": "1"})
    if document.get("title"):
        ET.SubElement(root, ns + "title").text = str(document["title"])
    track_list = ET.SubElement(root, ns + "trackList")
    for track in document["tracks"]:
        element = ET.SubElement(track_list, ns + "track")
        ET.SubElement(element, ns + "location").text = str(track["location"])
        if track.get("title"):
            ET.SubElement(element, ns + "title").text = str(track["title"])
        if track.get("creator"):
            ET.SubElement(element, ns + "creator").text = str(track["creator"])
        if track.get("duration") not in (None, ""):
            ET.SubElement(element, ns + "duration").text = str(track["duration"])
    try:
        ET.indent(root, space="  ")
    except AttributeError:
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class XspfConverter(Converter):
    name = "xspf-convert"
    sources = frozenset({"xspf", "json", "csv", "tsv"})
    targets = frozenset({"xspf", "json", "csv", "tsv"})
    cost = 3
    note = "Convert XSPF playlists to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("xspf", "json", "csv", "tsv")
        for target in ("xspf", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "xspf":
            document = _parse_xspf(_read_text(source))
        elif src == "json":
            try:
                document = _xspf_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = _xspf_document(rows)
        if dst == "xspf":
            _write_text(target, _write_xspf(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(
                target,
                _delimited(document["tracks"], "\t" if dst == "tsv" else ","),
            )


# -- CUE -----------------------------------------------------------------

_CUE_INDEX = re.compile(r"^\d{1,3}:\d{2}:\d{2}$")


def _cue_quoted(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('\\"', '"')
    return value


def _parse_cue(text: str) -> dict[str, Any]:
    document: dict[str, Any] = {"title": "", "performer": "", "genre": "", "file": "", "file_type": "WAVE", "tracks": []}
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("REM "):
            rest = line[4:].strip()
            if rest.upper().startswith("GENRE "):
                document["genre"] = rest[6:].strip()
            continue
        if upper.startswith("TRACK "):
            parts = line.split()
            if len(parts) < 3:
                raise ConversionFailed(f"invalid CUE TRACK line: {line!r}")
            try:
                number = int(parts[1])
            except ValueError as exc:
                raise ConversionFailed(f"invalid CUE track number: {parts[1]!r}") from exc
            current = {
                "number": number,
                "type": parts[2].upper(),
                "title": "",
                "performer": "",
                "index01": "",
            }
            tracks = document["tracks"]
            if isinstance(tracks, list):
                tracks.append(current)
            if len(tracks) > _MAX_ENTRIES:
                raise ConversionFailed("playlist entry limit exceeded")
            continue
        if upper.startswith("TITLE "):
            value = _cue_quoted(line[6:])
            if current is None:
                document["title"] = value
            else:
                current["title"] = value
            continue
        if upper.startswith("PERFORMER "):
            value = _cue_quoted(line[10:])
            if current is None:
                document["performer"] = value
            else:
                current["performer"] = value
            continue
        if upper.startswith("FILE "):
            match = re.match(r'^FILE\s+(?:"([^"]*)"|(\S+))(?:\s+(\S+))?\s*$', line, re.IGNORECASE)
            if not match:
                raise ConversionFailed(f"invalid CUE FILE line: {line!r}")
            document["file"] = match.group(1) if match.group(1) is not None else match.group(2)
            if match.group(3):
                document["file_type"] = match.group(3).upper()
            continue
        if upper.startswith("INDEX "):
            if current is None:
                raise ConversionFailed("CUE INDEX before any TRACK")
            parts = line.split()
            if len(parts) < 3:
                raise ConversionFailed(f"invalid CUE INDEX line: {line!r}")
            index_number, time_value = parts[1], parts[2]
            if not _CUE_INDEX.fullmatch(time_value):
                raise ConversionFailed(f"invalid CUE index time: {time_value!r}")
            if index_number == "01":
                current["index01"] = time_value
            elif index_number == "00":
                current["index00"] = time_value
            continue
    tracks = document["tracks"]
    if not tracks:
        raise ConversionFailed("CUE sheet has no tracks")
    return document


def _cue_document(value: object) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("tracks"), list):
        title = _stringify(value.get("title", "")).strip()
        performer = _stringify(value.get("performer", "")).strip()
        genre = _stringify(value.get("genre", "")).strip()
        file_name = _stringify(value.get("file", "")).strip()
        file_type = _stringify(value.get("file_type", "")).strip().upper() or "WAVE"
        raw_tracks = value["tracks"]
    elif isinstance(value, list):
        title = performer = genre = file_name = ""
        file_type = "WAVE"
        raw_tracks = value
    else:
        raise ConversionFailed("CUE JSON needs a document with tracks or a track list")
    if not isinstance(raw_tracks, list) or not raw_tracks:
        raise ConversionFailed("CUE sheet has no tracks")
    tracks: list[dict[str, Any]] = []
    for item in raw_tracks:
        if not isinstance(item, dict):
            raise ConversionFailed("CUE track must be an object")
        try:
            number = int(str(item.get("number", len(tracks) + 1)))
        except ValueError as exc:
            raise ConversionFailed(f"invalid CUE track number: {item.get('number')!r}") from exc
        index01 = _stringify(item.get("index01", item.get("index", ""))).strip()
        if index01 and not _CUE_INDEX.fullmatch(index01):
            raise ConversionFailed(f"invalid CUE index time: {index01!r}")
        track: dict[str, Any] = {
            "number": number,
            "type": _stringify(item.get("type", "")).strip().upper() or "AUDIO",
            "title": _stringify(item.get("title", "")).strip(),
            "performer": _stringify(item.get("performer", "")).strip(),
            "index01": index01,
        }
        index00 = _stringify(item.get("index00", "")).strip()
        if index00:
            if not _CUE_INDEX.fullmatch(index00):
                raise ConversionFailed(f"invalid CUE index time: {index00!r}")
            track["index00"] = index00
        if not file_name:
            file_name = _stringify(item.get("file", "")).strip()
        if not title:
            title = _stringify(item.get("album_title", "")).strip()
        if not performer:
            performer = _stringify(item.get("album_performer", "")).strip()
        if not genre:
            genre = _stringify(item.get("genre", "")).strip()
        tracks.append(track)
    return {
        "title": title,
        "performer": performer,
        "genre": genre,
        "file": file_name,
        "file_type": file_type,
        "tracks": tracks,
    }


def _write_cue(document: dict[str, Any]) -> str:
    lines: list[str] = []
    if document.get("genre"):
        lines.append(f"REM GENRE {document['genre']}")
    if document.get("performer"):
        lines.append(f'PERFORMER "{document["performer"]}"')
    if document.get("title"):
        lines.append(f'TITLE "{document["title"]}"')
    if document.get("file"):
        lines.append(f'FILE "{document["file"]}" {document.get("file_type") or "WAVE"}')
    for track in document["tracks"]:
        lines.append(f"  TRACK {int(track['number']):02d} {track.get('type', 'AUDIO')}")
        if track.get("title"):
            lines.append(f'    TITLE "{track["title"]}"')
        if track.get("performer"):
            lines.append(f'    PERFORMER "{track["performer"]}"')
        if track.get("index00"):
            lines.append(f"    INDEX 00 {track['index00']}")
        if track.get("index01"):
            lines.append(f"    INDEX 01 {track['index01']}")
    return "\n".join(lines) + "\n"


def _cue_rows(document: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for track in document["tracks"]:
        rows.append(
            {
                "number": track["number"],
                "type": track.get("type", "AUDIO"),
                "title": track.get("title", ""),
                "performer": track.get("performer", ""),
                "index01": track.get("index01", ""),
                "file": document.get("file", ""),
                "file_type": document.get("file_type", "WAVE"),
                "album_title": document.get("title", ""),
                "album_performer": document.get("performer", ""),
                "genre": document.get("genre", ""),
            }
        )
    return rows


class CueConverter(Converter):
    name = "cue-convert"
    sources = frozenset({"cue", "json", "csv", "tsv"})
    targets = frozenset({"cue", "json", "csv", "tsv"})
    cost = 3
    note = "Convert CUE sheet documents to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("cue", "json", "csv", "tsv")
        for target in ("cue", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "cue":
            document = _parse_cue(_read_text(source))
        elif src == "json":
            try:
                document = _cue_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            document = _cue_document(rows)
        if dst == "cue":
            _write_text(target, _write_cue(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_cue_rows(document), "\t" if dst == "tsv" else ","))


# -- ASX -----------------------------------------------------------------

def _playlist_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _asx_duration(value: str) -> int | float | None:
    text = value.strip()
    if not text:
        return None
    if text.lower().startswith("value:"):
        text = text[6:].strip()
    if ":" in text:
        parts = text.split(":")
        try:
            numbers = [float(part) for part in parts]
        except ValueError as exc:
            raise ConversionFailed(f"invalid ASX duration: {value!r}") from exc
        if len(numbers) == 3:
            seconds = numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
        elif len(numbers) == 2:
            seconds = numbers[0] * 60 + numbers[1]
        else:
            raise ConversionFailed(f"invalid ASX duration: {value!r}")
    else:
        try:
            seconds = float(text)
        except ValueError as exc:
            raise ConversionFailed(f"invalid ASX duration: {value!r}") from exc
    return int(seconds) if seconds.is_integer() else round(seconds, 3)


def _parse_asx(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid ASX XML: {exc}") from exc
    if _playlist_local(root.tag) != "asx":
        raise ConversionFailed("ASX root element must be <asx>")
    entries: list[dict[str, object]] = []
    for element in root.iter():
        if _playlist_local(element.tag) != "entry":
            continue
        title = ""
        path = ""
        duration: int | float | None = None
        for child in list(element):
            tag = _playlist_local(child.tag)
            if tag == "title":
                title = (child.text or "").strip()
            elif tag == "ref":
                path = (child.get("href") or "").strip() or path
            elif tag == "entryref":
                path = path or (child.get("href") or "").strip()
            elif tag == "duration":
                raw = (child.text or "").strip() or (child.get("value") or "").strip()
                duration = _asx_duration(raw)
        if not path:
            raise ConversionFailed("ASX entry requires a <ref href>")
        entries.append({"duration": duration, "title": title, "path": path})
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("playlist entry limit exceeded")
    if not entries:
        raise ConversionFailed("ASX playlist has no entries")
    return entries


def _write_asx(entries: list[dict[str, object]]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<asx version="3.0">',
        "  <title>convert-anything</title>",
    ]
    for entry in entries:
        lines.append("  <entry>")
        if entry.get("title"):
            lines.append(f"    <title>{_xml_escape(_stringify(entry['title']))}</title>")
        lines.append(f"    <ref href={_xml_quoteattr(_stringify(entry['path']))}/>")
        duration = entry.get("duration")
        if duration not in (None, ""):
            seconds = float(duration)  # type: ignore[arg-type]
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            remaining = seconds - hours * 3600 - minutes * 60
            lines.append(f'    <duration value="{hours:02d}:{minutes:02d}:{remaining:06.3f}"/>')
        lines.append("  </entry>")
    lines.append("</asx>")
    return "\n".join(lines) + "\n"


class AsxConverter(Converter):
    name = "asx-convert"
    sources = frozenset({"asx", "json", "csv", "tsv"})
    targets = frozenset({"asx", "json", "csv", "tsv"})
    cost = 3
    note = "Convert ASX XML playlists to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("asx", "json", "csv", "tsv")
        for target in ("asx", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "asx":
            entries = _parse_asx(_read_text(source))
        elif src == "json":
            try:
                entries = _entries_from_value(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            entries = _entries_from_value(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "asx":
            _write_text(target, _write_asx(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


# -- WPL -----------------------------------------------------------------

def _parse_wpl(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid WPL XML: {exc}") from exc
    if _playlist_local(root.tag) != "wpl":
        raise ConversionFailed("WPL root element must be <wpl>")
    entries: list[dict[str, object]] = []
    for element in root.iter():
        if _playlist_local(element.tag) != "media":
            continue
        path = (element.get("src") or element.get("href") or "").strip()
        if not path:
            continue
        title = (element.get("title") or "").strip()
        raw_duration = element.get("duration")
        duration = _duration(raw_duration) if raw_duration not in (None, "") else None
        entries.append({"duration": duration, "title": title, "path": path})
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("playlist entry limit exceeded")
    if not entries:
        raise ConversionFailed("WPL playlist has no media entries")
    return entries


def _write_wpl(entries: list[dict[str, object]]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<wpl version="1.0">',
        "  <head><title>convert-anything</title></head>",
        "  <body>",
        "    <seq>",
    ]
    for entry in entries:
        attrs = [f"src={_xml_quoteattr(_stringify(entry['path']))}"]
        if entry.get("title"):
            attrs.append(f"title={_xml_quoteattr(_stringify(entry['title']))}")
        if entry.get("duration") not in (None, ""):
            attrs.append(f"duration={_xml_quoteattr(_stringify(entry['duration']))}")
        lines.append("      <media " + " ".join(attrs) + "/>")
    lines += ["    </seq>", "  </body>", "</wpl>"]
    return "\n".join(lines) + "\n"


class WplConverter(Converter):
    name = "wpl-convert"
    sources = frozenset({"wpl", "json", "csv", "tsv"})
    targets = frozenset({"wpl", "json", "csv", "tsv"})
    cost = 3
    note = "Convert Windows Media Player WPL playlists to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("wpl", "json", "csv", "tsv")
        for target in ("wpl", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "wpl":
            entries = _parse_wpl(_read_text(source))
        elif src == "json":
            try:
                entries = _entries_from_value(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            entries = _entries_from_value(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "wpl":
            _write_text(target, _write_wpl(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


# -- SMIL ----------------------------------------------------------------

_AUDIO_HINTS = (
    ".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a", ".aac", ".wma",
    ".opus", ".aiff", ".aif", ".mid", ".midi",
)


def _smil_duration(value: str) -> int | float | None:
    text = value.strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered.endswith("ms"):
        try:
            seconds = float(text[:-2]) / 1000.0
        except ValueError as exc:
            raise ConversionFailed(f"invalid SMIL duration: {value!r}") from exc
    elif lowered.endswith("s"):
        try:
            seconds = float(text[:-1])
        except ValueError as exc:
            raise ConversionFailed(f"invalid SMIL duration: {value!r}") from exc
    elif ":" in text:
        parts = text.split(":")
        try:
            numbers = [float(part) for part in parts]
        except ValueError as exc:
            raise ConversionFailed(f"invalid SMIL duration: {value!r}") from exc
        if len(numbers) == 3:
            seconds = numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
        elif len(numbers) == 2:
            seconds = numbers[0] * 60 + numbers[1]
        else:
            raise ConversionFailed(f"invalid SMIL duration: {value!r}")
    else:
        try:
            seconds = float(text)
        except ValueError as exc:
            raise ConversionFailed(f"invalid SMIL duration: {value!r}") from exc
    return int(seconds) if seconds.is_integer() else round(seconds, 3)


def _parse_smil(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid SMIL XML: {exc}") from exc
    if _playlist_local(root.tag) != "smil":
        raise ConversionFailed("SMIL root element must be <smil>")
    entries: list[dict[str, object]] = []
    for element in root.iter():
        if _playlist_local(element.tag) not in {"audio", "video", "ref", "media"}:
            continue
        path = (element.get("src") or "").strip()
        if not path:
            continue
        title = (element.get("title") or "").strip()
        if not title:
            for child in list(element):
                if _playlist_local(child.tag) == "title":
                    title = "".join(child.itertext()).strip()
                    break
        raw_duration = element.get("dur") or element.get("duration")
        duration = (
            _smil_duration(raw_duration)
            if raw_duration not in (None, "")
            else None
        )
        entries.append({"duration": duration, "title": title, "path": path})
        if len(entries) > _MAX_ENTRIES:
            raise ConversionFailed("playlist entry limit exceeded")
    if not entries:
        raise ConversionFailed("SMIL playlist has no media entries")
    return entries


def _write_smil(entries: list[dict[str, object]]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<smil xmlns="http://www.w3.org/ns/SMIL">',
        "  <body>",
        "    <seq>",
    ]
    for entry in entries:
        path = _stringify(entry["path"])
        lowered = path.lower().split("?", 1)[0]
        tag = "audio" if lowered.endswith(_AUDIO_HINTS) else "video"
        attrs = [f"src={_xml_quoteattr(path)}"]
        if entry.get("title"):
            attrs.append(f"title={_xml_quoteattr(_stringify(entry['title']))}")
        duration = entry.get("duration")
        if duration not in (None, ""):
            attrs.append(f'dur="{_number(duration)}s"')
        lines.append(f"      <{tag} " + " ".join(attrs) + "/>")
    lines += ["    </seq>", "  </body>", "</smil>"]
    return "\n".join(lines) + "\n"


class SmilConverter(Converter):
    name = "smil-convert"
    sources = frozenset({"smil", "json", "csv", "tsv"})
    targets = frozenset({"smil", "json", "csv", "tsv"})
    cost = 3
    note = "Convert SMIL multimedia playlists to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("smil", "json", "csv", "tsv")
        for target in ("smil", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "smil":
            entries = _parse_smil(_read_text(source))
        elif src == "json":
            try:
                entries = _entries_from_value(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            entries = _entries_from_value(
                _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            )
        if dst == "smil":
            _write_text(target, _write_smil(entries))
        elif dst == "json":
            _write_text(target, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(entries, "\t" if dst == "tsv" else ","))


# -- Winamp B4S ----------------------------------------------------------

def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _parse_b4s(text: str) -> list[dict[str, object]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ConversionFailed(f"invalid B4S XML: {exc}") from exc
    if _local_name(root.tag).lower() != "winampxml":
        raise ConversionFailed("B4S playlist requires a WinampXML root")
    entries: list[dict[str, object]] = []
    for node in root.iter():
        if _local_name(node.tag).lower() != "entry":
            continue
        attrs = {key.lower(): value for key, value in node.attrib.items()}
        path = attrs.get("playstring", "")
        if not path:
            continue
        entry: dict[str, object] = {"path": path}
        title = attrs.get("name") or attrs.get("title")
        if title:
            entry["title"] = title
        length = attrs.get("length")
        if length and length.isdigit():
            entry["duration"] = int(length)
        entries.append(entry)
    if not entries:
        raise ConversionFailed("B4S playlist has no entries")
    return entries


def _write_b4s(entries: list[dict[str, object]]) -> str:
    lines = [
        "<WinampXML>",
        f'  <playlist num_entries="{len(entries)}" label="Playlist">',
    ]
    for entry in entries:
        path = _stringify(entry.get("path", ""))
        if not path:
            continue
        attrs = [f'Playstring={_xml_quoteattr(path)}']
        title = _stringify(entry.get("title", ""))
        if title:
            attrs.append(f'Name={_xml_quoteattr(title)}')
        duration = entry.get("duration")
        if duration is not None:
            attrs.append(f'Length={_xml_quoteattr(_number(duration))}')
        lines.append("    <entry " + " ".join(attrs) + " />")
    lines.extend(["  </playlist>", "</WinampXML>"])
    return "\n".join(lines) + "\n"


class B4sConverter(Converter):
    name = "b4s-convert"
    sources = frozenset({"b4s", "json", "csv", "tsv", "m3u"})
    targets = frozenset({"b4s", "json", "csv", "tsv", "md", "txt", "m3u"})
    cost = 3
    note = "Convert Winamp B4S playlists to/from JSON, CSV, TSV, Markdown, text and M3U"
    pairs = frozenset(
        (source, target)
        for source in ("b4s", "json", "csv", "tsv", "m3u")
        for target in ("b4s", "json", "csv", "tsv", "md", "txt", "m3u")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "b4s":
            entries = _parse_b4s(_read_text(source))
        elif src == "json":
            entries = _entries_from_value(_report.read_json(source, "B4S JSON"))
        elif src == "m3u":
            entries = _parse_m3u(_read_text(source))
        else:
            entries = _entries_from_value(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "b4s":
            _write_text(target, _write_b4s(entries))
        elif dst == "m3u":
            _write_text(target, _write_m3u(entries))
        else:
            _report.write_report(target, entries, dst, title="Winamp B4S playlist")


# -- Music Player Daemon (MPD) playlist -----------------------------------

_MPD_KINDS = ("file", "directory", "playlist")


def _parse_mpd(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        kind = key.strip().lower()
        if kind not in _MPD_KINDS or not value.strip():
            continue
        entries.append({"kind": kind, "path": value.strip(), "title": "", "duration": None})
    if not entries:
        raise ConversionFailed("no MPD file/directory/playlist entries found")
    return entries


def _write_mpd(entries: list[dict[str, object]]) -> str:
    lines = ["#MPD playlist"]
    for entry in entries:
        kind = str(entry.get("kind", "file") or "file").lower()
        if kind not in _MPD_KINDS:
            kind = "file"
        path = str(entry.get("path", entry.get("file", entry.get("location", ""))) or "").strip()
        if path:
            lines.append(f"{kind}: {path}")
    if len(lines) == 1:
        raise ConversionFailed("no MPD entries to write")
    return "\n".join(lines) + "\n"


class MpdConverter(Converter):
    name = "mpd-convert"
    sources = frozenset({"mpd", "m3u", "json", "csv", "tsv"})
    targets = frozenset({"mpd", "m3u", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Music Player Daemon playlists to/from M3U, JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("mpd", target) for target in ("m3u", "json", "csv", "tsv", "md", "txt")}
        | {(source, "mpd") for source in ("m3u", "json", "csv", "tsv")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "mpd":
            entries = _parse_mpd(_read_text(source))
        elif src == "m3u":
            entries = [{"kind": "file", **entry} for entry in _parse_m3u(_read_text(source))]
        elif src == "json":
            entries = [{"kind": "file", **entry} for entry in _entries_from_value(_report.read_json(source, "MPD JSON"))]
        else:
            entries = [{"kind": "file", **entry} for entry in _entries_from_value(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))]
        if dst == "mpd":
            _report.write_text(target, _write_mpd(entries))
        elif dst == "m3u":
            _report.write_text(target, _write_m3u(entries))
        else:
            _report.write_report(target, entries, dst, title="MPD Playlist")


for _converter in (
    M3uConverter(), PlsConverter(), XspfConverter(), CueConverter(),
    AsxConverter(), WplConverter(), SmilConverter(), B4sConverter(),
    MpdConverter(),
):
    register(_converter)


_JSPF_TARGETS = frozenset({"jspf", "m3u", "json", "csv", "tsv", "md", "txt"})
_JSPF_SOURCES = frozenset({"jspf", "m3u", "json", "csv", "tsv"})


def _parse_jspf(value: object) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("playlist"), dict):
        doc = value["playlist"]
    elif isinstance(value, dict):
        doc = value
    else:
        raise ConversionFailed("JSPF root must be a playlist object")
    tracks = doc.get("track")
    if not isinstance(tracks, list):
        raise ConversionFailed("JSPF playlist requires a track array")
    rows: list[dict[str, Any]] = []
    for track in tracks[:_MAX_ENTRIES]:
        if not isinstance(track, dict):
            continue
        rows.append({
            "location": str(track.get("location", "") or ""),
            "title": str(track.get("title", "") or ""),
            "duration": track.get("duration"),
        })
    return {
        "title": str(doc.get("title", "") or ""),
        "creator": str(doc.get("creator", "") or ""),
        "tracks": rows,
    }


def _rows_to_tracks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tracks: list[dict[str, Any]] = []
    for row in rows[:_MAX_ENTRIES]:
        location = str(row.get("location") or row.get("path") or "")
        if not location:
            continue
        duration = row.get("duration")
        track: dict[str, Any] = {"location": location}
        if row.get("title"):
            track["title"] = str(row["title"])
        if duration not in (None, "", "-1"):
            try:
                track["duration"] = int(float(duration))
            except (TypeError, ValueError):
                pass
        tracks.append(track)
    return tracks


class JspfConverter(Converter):
    name = "jspf-convert"
    sources = _JSPF_SOURCES
    targets = _JSPF_TARGETS
    cost = 3
    note = "Convert JSPF JSON playlists to/from M3U, JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        (source, target)
        for source in _JSPF_SOURCES
        for target in _JSPF_TARGETS
        if not (source == "json" and target == "json")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        if src == "jspf":
            document = _parse_jspf(_report.read_json(source, "JSPF"))
        elif src == "m3u":
            entries = _parse_m3u(_report.read_text(source))
            document = {
                "title": "",
                "creator": "",
                "tracks": _rows_to_tracks(entries),
            }
        elif src in {"csv", "tsv"}:
            rows = _report.from_delimited(_report.read_text(source), "\t" if src == "tsv" else ",")
            document = {"title": "", "creator": "", "tracks": _rows_to_tracks(rows)}
        else:
            document = _parse_jspf(_report.read_json(source, "JSON"))
        if dst in {"jspf", "json"}:
            playlist: dict[str, Any] = {}
            if document["title"]:
                playlist["title"] = document["title"]
            if document["creator"]:
                playlist["creator"] = document["creator"]
            playlist["track"] = document["tracks"]
            _report.write_text(target, _report.dump_json({"playlist": playlist}))
        elif dst == "m3u":
            entries = [
                {
                    "path": track["location"],
                    "title": track.get("title", ""),
                    "duration": track.get("duration"),
                }
                for track in document["tracks"]
            ]
            _report.write_text(target, _write_m3u(entries))
        else:
            _report.write_report(target, document["tracks"], dst, title="JSPF Playlist")


register(JspfConverter())
