"""Version-control patch format: unified diffs.

A unified diff is parsed into file headers, hunk headers and line records,
then emitted to/from JSON and CSV. The converter round-trips the patch text
losslessly for the constructs it understands. Standard library only; explicit
``pairs`` declare every supported direction.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_LINES = 500_000
_HUNK = re.compile(r"^@@ -(?P<old>[\d,]+) \+(?P<new>[\d,]+) @@(?P<context>.*)$")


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


def _parse_patch(text: str) -> list[dict[str, object]]:
    files: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    hunks: list[dict[str, object]] = []
    total = 0
    for raw in text.splitlines():
        total += 1
        if total > _MAX_LINES:
            raise ConversionFailed("patch line limit exceeded")
        if raw.startswith("--- "):
            if current is not None:
                current["hunks"] = hunks
                files.append(current)
            current = {"old_file": raw[4:].strip(), "new_file": "", "hunks": []}
            hunks = []
        elif raw.startswith("+++ ") and current is not None:
            current["new_file"] = raw[4:].strip()
        elif raw.startswith("diff ") or raw.startswith("index ") or raw.startswith("new file") or raw.startswith("deleted file"):
            continue
        elif raw.startswith("@@") and current is not None:
            match = _HUNK.match(raw)
            if not match:
                raise ConversionFailed(f"invalid hunk header: {raw!r}")
            hunks.append({
                "old": match.group("old"),
                "new": match.group("new"),
                "context": match.group("context").strip(),
                "lines": [],
            })
        elif hunks and raw[:1] in {" ", "+", "-", "\\"}:
            hunks[-1]["lines"].append({"mark": raw[0], "text": raw[1:]})
    if current is not None:
        current["hunks"] = hunks
        files.append(current)
    if not files or not any(item["hunks"] for item in files):
        raise ConversionFailed("no unified diff hunks found")
    return files


def _write_patch(files: list[dict[str, object]]) -> str:
    if not files:
        raise ConversionFailed("no patch files to write")
    lines: list[str] = []
    for item in files:
        lines.append("--- " + _stringify(item.get("old_file", "a/file")))
        lines.append("+++ " + _stringify(item.get("new_file", "b/file")))
        hunks = item.get("hunks", [])
        if not isinstance(hunks, list):
            raise ConversionFailed("patch hunks must be a list")
        for hunk in hunks:
            if not isinstance(hunk, dict):
                raise ConversionFailed("hunk must be an object")
            context = _stringify(hunk.get("context", ""))
            suffix = (" " + context) if context else ""
            lines.append(f"@@ -{_stringify(hunk.get('old', '1,1'))} +{_stringify(hunk.get('new', '1,1'))} @@{suffix}")
            for record in hunk.get("lines", []):
                if not isinstance(record, dict):
                    raise ConversionFailed("hunk line must be an object")
                lines.append(_stringify(record.get("mark", " ")) + _stringify(record.get("text", "")))
    return "\n".join(lines) + "\n"


def _patch_rows(files: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for file_index, item in enumerate(files):
        for hunk_index, hunk in enumerate(item.get("hunks", [])):
            for line_index, record in enumerate(hunk.get("lines", [])):
                rows.append({
                    "file": file_index,
                    "old_file": item.get("old_file", ""),
                    "new_file": item.get("new_file", ""),
                    "hunk": hunk_index,
                    "old_range": hunk.get("old", ""),
                    "new_range": hunk.get("new", ""),
                    "line": line_index,
                    "mark": record.get("mark", " "),
                    "text": record.get("text", ""),
                })
    return rows


def _files_from_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    files: dict[int, dict[str, object]] = {}
    for row in rows:
        index = int(row.get("file", 0))
        item = files.setdefault(index, {
            "old_file": row.get("old_file", "a/file"),
            "new_file": row.get("new_file", "b/file"),
            "hunks": [],
        })
        hunks: list[dict[str, object]] = item["hunks"]
        hunk_index = int(row.get("hunk", 0))
        while len(hunks) <= hunk_index:
            hunks.append({"old": row.get("old_range", "1,1"), "new": row.get("new_range", "1,1"), "context": "", "lines": []})
        hunks[hunk_index]["lines"].append({"mark": row.get("mark", " "), "text": row.get("text", "")})
    return [files[key] for key in sorted(files)]


def _delimited(rows: list[dict[str, object]], delimiter: str) -> str:
    import csv
    import io

    fields = list(rows[0].keys()) if rows else ["value"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _stringify(row.get(key, "")) for key in fields})
    return buffer.getvalue().replace("\r\n", "\n")


class PatchConverter(Converter):
    name = "patch-convert"
    sources = frozenset({"patch", "json", "csv", "tsv"})
    targets = frozenset({"patch", "json", "csv", "tsv"})
    cost = 3
    note = "Convert unified diffs to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("patch", "json", "csv", "tsv")
        for target in ("patch", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "patch":
            files = _parse_patch(_read_text(source))
        elif src == "json":
            value = json.loads(_read_text(source))
            files = value if isinstance(value, list) else [value]
        elif src in {"csv", "tsv"}:
            import csv
            import io

            rows = list(csv.DictReader(io.StringIO(_read_text(source)), delimiter="\t" if src == "tsv" else ","))
            files = _files_from_rows(rows)
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "patch":
            _write_text(target, _write_patch(files))
        elif dst == "json":
            _write_text(target, json.dumps(files, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_patch_rows(files), "\t" if dst == "tsv" else ","))


register(PatchConverter())
