"""Game record formats: chess PGN and Go SGF.

PGN (Portable Game Notation) stores chess games as tag pairs plus SAN
movetext; SGF (Smart Game Format) stores Go games as nested property lists.
Both convert to/from JSON so game records can enter the wider routing graph.
Standard library only; malformed input raises ConversionFailed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_GAMES = 10_000


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


# -- PGN -----------------------------------------------------------------

_PGN_TAG = re.compile(r'^\[([A-Za-z0-9_]+)\s+"((?:[^"\\]|\\.)*)"\]\s*$')
_PGN_RESULTS = {"1-0", "0-1", "1/2-1/2", "*"}
_PGN_MOVE_NUMBER = re.compile(r"^\d+\.+(.*)$")


def _pgn_unquote(value: str) -> str:
    return re.sub(
        r"\\(.)",
        lambda match: {"n": "\n", "t": "\t"}.get(match.group(1), match.group(1)),
        value,
    )


def _pgn_games_from_text(text: str) -> list[dict[str, object]]:
    games: list[dict[str, object]] = []
    tags: dict[str, str] = {}
    moves: list[str] = []
    result = ""

    def finish(detected: str = "") -> None:
        nonlocal tags, moves, result
        if not tags and not moves:
            return
        final_result = tags.get("Result") or detected or result or "*"
        if final_result not in _PGN_RESULTS:
            final_result = "*"
        games.append({"tags": dict(tags), "moves": list(moves), "result": final_result})
        if len(games) > _MAX_GAMES:
            raise ConversionFailed("PGN game limit exceeded")
        tags = {}
        moves = []
        result = ""

    position = 0
    length = len(text)
    while position < length:
        char = text[position]
        if char.isspace():
            position += 1
            continue
        if char == "[":
            line_end = text.find("\n", position)
            if line_end < 0:
                line_end = length
            line = text[position:line_end].strip()
            match = _PGN_TAG.match(line)
            if match:
                if moves:
                    finish()
                tags[match.group(1)] = _pgn_unquote(match.group(2))
                position = line_end + 1
                continue
            position += 1
            continue
        if char == "{":
            end = text.find("}", position + 1)
            position = length if end < 0 else end + 1
            continue
        if char == ";":
            end = text.find("\n", position + 1)
            position = length if end < 0 else end + 1
            continue
        if char == "(":
            depth = 0
            while position < length:
                if text[position] == "(":
                    depth += 1
                elif text[position] == ")":
                    depth -= 1
                    if depth == 0:
                        position += 1
                        break
                position += 1
            continue
        if char in ")]":
            position += 1
            continue
        start = position
        while position < length and not text[position].isspace() and text[position] not in "{};()[]":
            position += 1
        token = text[start:position]
        if not token:
            position += 1
            continue
        if token.startswith("$"):
            continue
        numbered = _PGN_MOVE_NUMBER.match(token)
        if numbered:
            token = numbered.group(1)
            if not token:
                continue
        if token in _PGN_RESULTS:
            result = token
            finish(token)
            continue
        moves.append(token)
    finish()
    if not games:
        raise ConversionFailed("no PGN games found")
    return games


def _pgn_games_from_json(value: Any) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("games"), list):
            value = value["games"]
        elif "moves" in value or "tags" in value:
            value = [value]
        else:
            raise ConversionFailed("PGN JSON needs a game object or a list of games")
    if not isinstance(value, list):
        raise ConversionFailed("PGN JSON must be a list of games")
    games: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("PGN game must be an object")
        raw_tags = item.get("tags", {})
        if not isinstance(raw_tags, dict):
            raise ConversionFailed("PGN tags must be an object")
        tags: dict[str, str] = {}
        for key, tag_value in raw_tags.items():
            name = str(key).strip()
            if not re.fullmatch(r"[A-Za-z0-9_]+", name):
                raise ConversionFailed(f"invalid PGN tag name: {name!r}")
            tags[name] = "" if tag_value is None else str(tag_value)
        raw_moves = item.get("moves", [])
        if isinstance(raw_moves, str):
            raw_moves = raw_moves.split()
        if not isinstance(raw_moves, list):
            raise ConversionFailed("PGN moves must be a list of SAN tokens")
        moves = [str(move).strip() for move in raw_moves if str(move).strip()]
        result = str(item.get("result") or tags.get("Result") or "*").strip()
        if result not in _PGN_RESULTS:
            result = "*"
        if not tags and not moves:
            raise ConversionFailed("PGN game has neither tags nor moves")
        games.append({"tags": tags, "moves": moves, "result": result})
    if not games:
        raise ConversionFailed("no PGN games to write")
    return games


def _write_pgn(games: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    preferred = ("Event", "Site", "Date", "Round", "White", "Black", "Result")
    for game in games:
        tags = game.get("tags", {})
        moves = game.get("moves", [])
        result = str(game.get("result", "*"))
        if not isinstance(tags, dict) or not isinstance(moves, list):
            raise ConversionFailed("invalid PGN game structure")
        lines: list[str] = []
        keys = [key for key in preferred if key in tags]
        keys += [key for key in tags if key not in preferred]
        for key in keys:
            escaped = str(tags[key]).replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'[{key} "{escaped}"]')
        if lines:
            lines.append("")
        parts: list[str] = []
        for index, move in enumerate(moves):
            if index % 2 == 0:
                parts.append(f"{index // 2 + 1}. {move}")
            else:
                parts.append(str(move))
        if result:
            parts.append(result)
        wrapped: list[str] = []
        current = ""
        for token in parts:
            if current and len(current) + 1 + len(token) > 80:
                wrapped.append(current)
                current = token
            else:
                current = token if not current else current + " " + token
        if current:
            wrapped.append(current)
        lines.extend(wrapped)
        blocks.append("\n".join(lines).rstrip())
    if not blocks:
        raise ConversionFailed("no PGN games to write")
    return "\n\n".join(blocks) + "\n"


class PgnConverter(Converter):
    name = "pgn-convert"
    sources = frozenset({"pgn", "json"})
    targets = frozenset({"pgn", "json"})
    cost = 3
    note = "Convert chess PGN games to/from JSON"
    pairs = frozenset({("pgn", "json"), ("json", "pgn")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pgn":
            games = _pgn_games_from_text(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            games = _pgn_games_from_json(value)
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(games, ensure_ascii=False, indent=2) + "\n")
        elif dst == "pgn":
            _write_text(target, _write_pgn(games))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- SGF -----------------------------------------------------------------

def _parse_sgf_tokens(text: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    position = 0
    length = len(text)
    while position < length:
        char = text[position]
        if char.isspace():
            position += 1
            continue
        if char in "();":
            tokens.append((char, None))
            position += 1
            continue
        if char.isalpha():
            end = position
            while end < length and (text[end].isalnum() or text[end] == "_"):
                end += 1
            name = text[position:end].upper()
            position = end
            values: list[str] = []
            while True:
                cursor = position
                while cursor < length and text[cursor].isspace():
                    cursor += 1
                if cursor >= length or text[cursor] != "[":
                    break
                cursor += 1
                buffer: list[str] = []
                while cursor < length and text[cursor] != "]":
                    if text[cursor] == "\\" and cursor + 1 < length:
                        nxt = text[cursor + 1]
                        buffer.append("\n" if nxt == "n" else nxt)
                        cursor += 2
                    else:
                        buffer.append(text[cursor])
                        cursor += 1
                if cursor >= length:
                    raise ConversionFailed("unterminated SGF property value")
                values.append("".join(buffer))
                cursor += 1
                position = cursor
            if not values:
                raise ConversionFailed(f"SGF property {name} has no value")
            tokens.append(("prop", (name, values)))
            continue
        raise ConversionFailed(f"unexpected SGF character: {char!r}")
    return tokens


def _sgf_games_from_text(text: str) -> list[dict[str, object]]:
    tokens = _parse_sgf_tokens(text)
    games: list[dict[str, object]] = []
    depth = 0
    current: dict[str, object] | None = None
    skip_variation = False
    for kind, payload in tokens:
        if kind == "(":
            depth += 1
            if depth == 1:
                current = {"properties": {}, "nodes": [], "node_count": 0}
                skip_variation = False
            elif skip_variation:
                pass
            else:
                # Variations inside a game tree are not represented; skip them.
                skip_variation = True
            continue
        if kind == ")":
            if depth == 1 and current is not None:
                if current["properties"] or current["nodes"]:
                    games.append(
                        {"properties": current["properties"], "nodes": current["nodes"]}
                    )
                    if len(games) > _MAX_GAMES:
                        raise ConversionFailed("SGF game limit exceeded")
                current = None
            depth = max(depth - 1, 0)
            if depth <= 1:
                skip_variation = False
            continue
        if depth != 1 or skip_variation or current is None:
            continue
        if kind == ";":
            current["node_count"] = int(current["node_count"]) + 1
            if current["node_count"] > 1:
                nodes = current["nodes"]
                if isinstance(nodes, list):
                    nodes.append({})
            continue
        if kind == "prop":
            name, values = payload
            if current["node_count"] == 0:
                current["node_count"] = 1
            if current["node_count"] == 1:
                target = current["properties"]
            else:
                nodes = current["nodes"]
                if not isinstance(nodes, list) or not nodes:
                    continue
                target = nodes[-1]
            if not isinstance(target, dict):
                continue
            if name in target:
                existing = target[name]
                if isinstance(existing, list):
                    existing.extend(values)
                else:
                    target[name] = [existing, *values]
            else:
                target[name] = list(values)
    if not games:
        raise ConversionFailed("no SGF games found")
    return games


def _sgf_value_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if value is None:
        return []
    return [str(value)]


def _sgf_games_from_json(value: Any) -> list[dict[str, object]]:
    if isinstance(value, dict):
        if isinstance(value.get("games"), list):
            value = value["games"]
        elif "nodes" in value or "properties" in value:
            value = [value]
        else:
            raise ConversionFailed("SGF JSON needs a game object or a list of games")
    if not isinstance(value, list):
        raise ConversionFailed("SGF JSON must be a list of games")
    games: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("SGF game must be an object")
        raw_properties = item.get("properties", {})
        raw_nodes = item.get("nodes", [])
        if not isinstance(raw_properties, dict):
            raise ConversionFailed("SGF properties must be an object")
        if not isinstance(raw_nodes, list):
            raise ConversionFailed("SGF nodes must be a list")
        properties = {
            str(name).upper(): _sgf_value_list(values)
            for name, values in raw_properties.items()
            if _sgf_value_list(values)
        }
        nodes: list[dict[str, list[str]]] = []
        for raw_node in raw_nodes:
            if not isinstance(raw_node, dict):
                raise ConversionFailed("SGF node must be an object")
            node = {
                str(name).upper(): _sgf_value_list(values)
                for name, values in raw_node.items()
                if _sgf_value_list(values)
            }
            if node:
                nodes.append(node)
        if not properties and not nodes:
            raise ConversionFailed("SGF game has no properties or moves")
        games.append({"properties": properties, "nodes": nodes})
    if not games:
        raise ConversionFailed("no SGF games to write")
    return games


def _sgf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("]", "\\]").replace("\n", "\\n")


def _sgf_props(props: dict[str, list[str]]) -> str:
    chunks: list[str] = []
    for name, values in props.items():
        if not re.fullmatch(r"[A-Za-z]+", name):
            raise ConversionFailed(f"invalid SGF property identifier: {name!r}")
        chunks.append(name + "".join(f"[{_sgf_escape(value)}]" for value in values))
    return "".join(chunks)


def _write_sgf(games: list[dict[str, object]]) -> str:
    blocks: list[str] = []
    for game in games:
        properties = game.get("properties", {})
        nodes = game.get("nodes", [])
        if not isinstance(properties, dict) or not isinstance(nodes, list):
            raise ConversionFailed("invalid SGF game structure")
        parts = ["(;"]
        root = _sgf_props(properties)
        parts.append(root)
        for node in nodes:
            if not isinstance(node, dict):
                raise ConversionFailed("invalid SGF node")
            parts.append(";" + _sgf_props(node))
        parts.append(")")
        blocks.append("".join(parts))
    if not blocks:
        raise ConversionFailed("no SGF games to write")
    return "\n".join(blocks) + "\n"


class SgfConverter(Converter):
    name = "sgf-convert"
    sources = frozenset({"sgf", "json"})
    targets = frozenset({"sgf", "json"})
    cost = 3
    note = "Convert Go SGF game records to/from JSON"
    pairs = frozenset({("sgf", "json"), ("json", "sgf")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sgf":
            games = _sgf_games_from_text(_read_text(source))
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            games = _sgf_games_from_json(value)
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(games, ensure_ascii=False, indent=2) + "\n")
        elif dst == "sgf":
            _write_text(target, _write_sgf(games))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- FEN and EPD chess positions -----------------------------------------

_FEN_LINE = re.compile(
    r"^\s*([rnbqkpRNBQKP1-8]{1,8}(?:/[rnbqkpRNBQKP1-8]{1,8}){7})\s+"
    r"([wb])\s+([KQkq]{1,4}|-)\s+([a-h][1-8]|-)(?:\s+(\d+)\s+(\d+))?\s*$"
)
_FEN_PLACEMENT = re.compile(r"^[rnbqkpRNBQKP1-8]{1,8}(?:/[rnbqkpRNBQKP1-8]{1,8}){7}$")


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
        writer.writerow({key: str(row.get(key, "")) for key in fields})
    return buffer.getvalue().replace("\r\n", "\n")


def _from_delimited(text: str, delimiter: str = ",") -> list[dict[str, str]]:
    import csv
    import io

    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def _make_fen_doc(
    placement: object,
    active: object = "w",
    castling: object = "-",
    en_passant: object = "-",
    halfmove: object = 0,
    fullmove: object = 1,
) -> dict[str, object]:
    placement_text = str(placement or "").strip()
    if not _FEN_PLACEMENT.match(placement_text):
        raise ConversionFailed("invalid FEN piece placement")
    ranks = placement_text.split("/")
    for rank in ranks:
        width = 0
        for char in rank:
            width += int(char) if char.isdigit() else 1
        if width != 8:
            raise ConversionFailed("FEN rank does not span 8 files")
    active_text = str(active or "w").strip().lower()
    if active_text not in {"w", "b"}:
        raise ConversionFailed("FEN active color must be w or b")
    castling_text = str(castling or "-").strip()
    if castling_text != "-" and not re.fullmatch(r"K?Q?k?q?", castling_text):
        raise ConversionFailed("invalid FEN castling rights")
    ep_text = str(en_passant or "-").strip().lower()
    if ep_text != "-" and not re.fullmatch(r"[a-h][36]", ep_text):
        raise ConversionFailed("invalid FEN en-passant square")
    try:
        half = int(str(halfmove).strip() or "0")
        full = int(str(fullmove).strip() or "1")
    except (TypeError, ValueError) as exc:
        raise ConversionFailed("FEN move counters must be integers") from exc
    if half < 0 or full < 0:
        raise ConversionFailed("FEN move counters must be non-negative")
    return {
        "fen": f"{placement_text} {active_text} {castling_text} {ep_text} {half} {full}",
        "placement": placement_text,
        "board": ranks,
        "active_color": active_text,
        "castling": castling_text,
        "en_passant": ep_text,
        "halfmove_clock": half,
        "fullmove_number": full,
    }


def _fen_document(line: str) -> dict[str, object]:
    match = _FEN_LINE.match(line)
    if not match:
        raise ConversionFailed(f"invalid FEN position: {line!r}")
    placement, active, castling, en_passant, half, full = match.groups()
    return _make_fen_doc(
        placement, active, castling, en_passant, half or 0, full or 1
    )


def _fen_doc_from_mapping(item: object) -> dict[str, object]:
    if not isinstance(item, dict):
        raise ConversionFailed("FEN JSON entries must be objects")
    if item.get("fen"):
        return _fen_document(str(item["fen"]))
    placement = item.get("placement")
    if not placement and isinstance(item.get("board"), list):
        placement = "/".join(str(rank) for rank in item["board"])
    return _make_fen_doc(
        placement,
        item.get("active_color", "w"),
        item.get("castling", "-"),
        item.get("en_passant", "-"),
        item.get("halfmove_clock", 0),
        item.get("fullmove_number", 1),
    )


def _fen_docs_from_json(value: object) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [_fen_doc_from_mapping(item) for item in value]
    if isinstance(value, dict) and isinstance(value.get("positions"), list):
        return [_fen_doc_from_mapping(item) for item in value["positions"]]
    return [_fen_doc_from_mapping(value)]


def _fen_rows(docs: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        {
            "fen": doc["fen"],
            "active_color": doc["active_color"],
            "castling": doc["castling"],
            "en_passant": doc["en_passant"],
            "halfmove_clock": doc["halfmove_clock"],
            "fullmove_number": doc["fullmove_number"],
        }
        for doc in docs
    ]


def _fen_doc_from_row(row: dict[str, str]) -> dict[str, object]:
    if row.get("fen"):
        return _fen_document(str(row["fen"]))
    raise ConversionFailed("CSV/TSV chess position rows require a fen column")


def _fen_string(doc: dict[str, object]) -> str:
    return (
        f"{doc['placement']} {doc['active_color']} {doc['castling']} "
        f"{doc['en_passant']} {doc['halfmove_clock']} {doc['fullmove_number']}"
    )


def _parse_epd_operations(rest: str) -> list[dict[str, object]]:
    operations: list[dict[str, object]] = []
    pos = 0
    length = len(rest)
    while pos < length:
        while pos < length and rest[pos].isspace():
            pos += 1
        if pos >= length:
            break
        if rest[pos] == ";":
            pos += 1
            continue
        start = pos
        while pos < length and not rest[pos].isspace() and rest[pos] != ";":
            pos += 1
        opcode = rest[start:pos]
        args: list[str] = []
        while pos < length:
            while pos < length and rest[pos].isspace():
                pos += 1
            if pos >= length or rest[pos] == ";":
                if pos < length:
                    pos += 1
                break
            if rest[pos] == '"':
                pos += 1
                buffer: list[str] = []
                while pos < length and rest[pos] != '"':
                    if rest[pos] == "\\" and pos + 1 < length:
                        buffer.append(rest[pos + 1])
                        pos += 2
                    else:
                        buffer.append(rest[pos])
                        pos += 1
                if pos < length:
                    pos += 1
                args.append("".join(buffer))
            else:
                start = pos
                while pos < length and not rest[pos].isspace() and rest[pos] != ";":
                    pos += 1
                args.append(rest[start:pos])
        if opcode:
            operations.append({"opcode": opcode, "args": args})
    return operations


def _parse_epd(text: str) -> list[dict[str, object]]:
    docs: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 4)
        if len(parts) < 4:
            raise ConversionFailed(f"invalid EPD line: {line!r}")
        placement, active, castling, en_passant = parts[:4]
        base = _make_fen_doc(placement, active, castling, en_passant)
        operations = _parse_epd_operations(parts[4] if len(parts) > 4 else "")
        half = base["halfmove_clock"]
        full = base["fullmove_number"]
        identifier = ""
        for operation in operations:
            opcode = str(operation["opcode"]).lower()
            args = operation["args"]
            assert isinstance(args, list)
            if opcode == "hmvc" and args and str(args[0]).lstrip("-").isdigit():
                half = int(args[0])
            elif opcode == "fmvn" and args and str(args[0]).lstrip("-").isdigit():
                full = int(args[0])
            elif opcode == "id" and args:
                identifier = str(args[0])
        doc = _make_fen_doc(placement, active, castling, en_passant, half, full)
        doc["operations"] = operations
        if identifier:
            doc["id"] = identifier
        docs.append(doc)
        if len(docs) > _MAX_GAMES:
            raise ConversionFailed("EPD position limit exceeded")
    if not docs:
        raise ConversionFailed("no EPD positions found")
    return docs


def _epd_line(doc: dict[str, object]) -> str:
    base = (
        f"{doc['placement']} {doc['active_color']} {doc['castling']} {doc['en_passant']}"
    )
    operations = doc.get("operations")
    if not isinstance(operations, list) or not operations:
        operations = [
            {"opcode": "hmvc", "args": [str(doc["halfmove_clock"])]},
            {"opcode": "fmvn", "args": [str(doc["fullmove_number"])]},
        ]
    rendered: list[str] = []
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        opcode = str(operation.get("opcode", "")).strip()
        if not opcode:
            continue
        args = operation.get("args") or []
        values: list[str] = []
        for arg in args:
            text = str(arg)
            if not text or any(char.isspace() for char in text) or any(
                char in text for char in ';"'
            ):
                escaped = text.replace("\\", "\\\\").replace('"', '\\"')
                values.append(f'"{escaped}"')
            else:
                values.append(text)
        rendered.append((opcode + (" " + " ".join(values) if values else "") + ";").strip())
    return base + (" " + " ".join(rendered) if rendered else "")


class FenConverter(Converter):
    name = "fen-convert"
    sources = frozenset({"fen", "json", "csv", "tsv"})
    targets = frozenset({"fen", "json", "csv", "tsv"})
    cost = 3
    note = "Convert chess FEN positions to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("fen", "json", "csv", "tsv")
        for target in ("fen", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "fen":
            lines = [
                line.strip()
                for line in _read_text(source).splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            if not lines:
                raise ConversionFailed("no FEN positions found")
            docs = [_fen_document(line) for line in lines]
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            docs = _fen_docs_from_json(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            docs = [_fen_doc_from_row(row) for row in rows]
        if dst == "fen":
            _write_text(target, "\n".join(_fen_string(doc) for doc in docs) + "\n")
        elif dst == "json":
            payload: object = docs[0] if len(docs) == 1 else docs
            _write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_fen_rows(docs), "\t" if dst == "tsv" else ","))


class EpdConverter(Converter):
    name = "epd-convert"
    sources = frozenset({"epd", "fen", "json", "csv", "tsv"})
    targets = frozenset({"epd", "fen", "json", "csv", "tsv"})
    cost = 3
    note = "Convert chess EPD positions to/from FEN, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("epd", "fen", "json", "csv", "tsv")
        for target in ("epd", "fen", "json", "csv", "tsv")
        if source != target and (source == "epd" or target == "epd")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "epd":
            docs = _parse_epd(_read_text(source))
        elif src == "fen":
            lines = [
                line.strip()
                for line in _read_text(source).splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            if not lines:
                raise ConversionFailed("no FEN positions found")
            docs = [_fen_document(line) for line in lines]
        elif src == "json":
            try:
                value = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
            docs = _fen_docs_from_json(value)
        else:
            rows = _from_delimited(_read_text(source), "\t" if src == "tsv" else ",")
            docs = [_fen_doc_from_row(row) for row in rows]
        if dst == "epd":
            _write_text(target, "\n".join(_epd_line(doc) for doc in docs) + "\n")
        elif dst == "fen":
            _write_text(target, "\n".join(_fen_string(doc) for doc in docs) + "\n")
        elif dst == "json":
            _write_text(target, json.dumps(docs, ensure_ascii=False, indent=2) + "\n")
        else:
            _write_text(target, _delimited(_fen_rows(docs), "\t" if dst == "tsv" else ","))


_UCI_MOVE = re.compile(r"[a-h][1-8][a-h][1-8][qrbn]?")


def _parse_uci(text: str) -> dict[str, object]:
    moves: list[str] = []
    fen = ""
    startpos = True
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("position "):
            tokens = line.split()
            if "fen" in tokens:
                index = tokens.index("fen")
                end = tokens.index("moves") if "moves" in tokens else len(tokens)
                fen = " ".join(tokens[index + 1:end])
                startpos = False
            if "moves" in tokens:
                moves.extend(
                    token for token in tokens[tokens.index("moves") + 1:] if _UCI_MOVE.fullmatch(token)
                )
            continue
        if line in {"go", "stop", "quit", "uci", "isready", "ucinewgame", "readyok"}:
            continue
        for token in line.split():
            token = token.strip(".,;")
            if _UCI_MOVE.fullmatch(token):
                moves.append(token)
    if not moves and not fen:
        raise ConversionFailed("no UCI moves found")
    return {"format": "uci", "startpos": startpos, "fen": fen, "moves": moves}


def _uci_document(value: object) -> dict[str, object]:
    if isinstance(value, list):
        value = {"format": "uci", "startpos": True, "fen": "", "moves": value}
    if not isinstance(value, dict):
        raise ConversionFailed("UCI document must be an object")
    moves = value.get("moves")
    if not isinstance(moves, list):
        raise ConversionFailed("UCI document has no moves array")
    normalized = [str(move) for move in moves if _UCI_MOVE.fullmatch(str(move))]
    if not normalized:
        raise ConversionFailed("UCI document has no valid moves")
    return {
        "format": "uci",
        "startpos": bool(value.get("startpos", True)),
        "fen": str(value.get("fen", "")),
        "moves": normalized,
    }


def _uci_rows(document: dict[str, object]) -> list[dict[str, object]]:
    moves = document.get("moves")
    assert isinstance(moves, list)
    rows: list[dict[str, object]] = []
    for index, move in enumerate(moves, 1):
        rows.append(
            {
                "ply": index,
                "move": move,
                "startpos": document.get("startpos", True),
                "fen": document.get("fen", ""),
            }
        )
    return rows


def _uci_from_rows(rows: list[dict[str, str]]) -> dict[str, object]:
    moves = [row["move"] for row in rows if row.get("move")]
    first = rows[0] if rows else {}
    return _uci_document(
        {
            "format": "uci",
            "startpos": str(first.get("startpos", "true")).lower() != "false",
            "fen": first.get("fen", ""),
            "moves": moves,
        }
    )


def _write_uci(document: dict[str, object]) -> str:
    normalized = _uci_document(document)
    position = (
        "position startpos"
        if normalized["startpos"] or not normalized["fen"]
        else f"position fen {normalized['fen']}"
    )
    moves = " ".join(normalized["moves"])
    return f"{position} moves {moves}\n"


class UciConverter(Converter):
    name = "uci-convert"
    sources = frozenset({"uci", "json", "csv", "tsv"})
    targets = frozenset({"uci", "json", "csv", "tsv", "md"})
    cost = 3
    note = "Convert UCI engine move lists to/from JSON, CSV, TSV and Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("uci", "json", "csv", "tsv")
        for target in ("uci", "json", "csv", "tsv", "md")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "uci":
            document = _parse_uci(_read_text(source))
        elif src == "json":
            try:
                document = _uci_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            document = _uci_from_rows(_from_delimited(_read_text(source), "\t" if src == "tsv" else ","))
        if dst == "uci":
            _write_text(target, _write_uci(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "md":
            moves = document["moves"]
            assert isinstance(moves, list)
            lines = ["# UCI moves", "", "| Ply | Move |", "| --- | --- |"]
            lines.extend(f"| {index} | {move} |" for index, move in enumerate(moves, 1))
            _write_text(target, "\n".join(lines) + "\n")
        else:
            _write_text(target, _delimited(_uci_rows(document), "\t" if dst == "tsv" else ","))


# -- Portable Bridge Notebook ---------------------------------------------

_SEATS = ("N", "E", "S", "W")
_SUITS = ("spades", "hearts", "diamonds", "clubs")
_PBN_TAG = re.compile(r'^\[([A-Za-z0-9_]+)\s+"([^"]*)"\]\s*$')


def _parse_pbn_deal(text: str) -> dict[str, Any]:
    if ":" not in text:
        raise ConversionFailed(f"invalid PBN deal: {text}")
    seat, raw_hands = text.split(":", 1)
    seat = seat.strip().upper()
    if seat not in _SEATS:
        raise ConversionFailed(f"invalid PBN deal seat: {seat}")
    start = _SEATS.index(seat)
    hands: list[dict[str, str]] = []
    for offset, hand in enumerate(raw_hands.strip().split()[:4]):
        suits = hand.split(".")
        if len(suits) != 4:
            raise ConversionFailed(f"invalid PBN hand: {hand}")
        row: dict[str, str] = {"seat": _SEATS[(start + offset) % 4]}
        row.update(dict(zip(_SUITS, suits)))
        hands.append(row)
    return {"seat": seat, "hands": hands}


def _format_pbn_deal(deal: dict[str, Any]) -> str:
    seat = str(deal.get("seat", "N"))
    hands = deal.get("hands", [])
    assert isinstance(hands, list)
    parts = [
        ".".join(str(hand.get(suit, "")) for suit in _SUITS)
        for hand in hands
        if isinstance(hand, dict)
    ]
    return seat + ":" + " ".join(parts)


def _parse_pbn(text: str) -> dict[str, Any]:
    boards: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _PBN_TAG.match(line)
        if match:
            tag, value = match.group(1), match.group(2)
            split = (
                tag == "Event" and current is not None and ("Deal" in current["tags"] or current["actions"])
            ) or (
                tag == "Board" and current is not None and "Board" in current["tags"]
            )
            if split:
                boards.append(current)
                current = None
            if current is None:
                current = {"tags": {}, "deal": None, "actions": []}
            if tag == "Deal":
                current["deal"] = _parse_pbn_deal(value)
                current["tags"]["Deal"] = value
            else:
                current["tags"][tag] = value
            continue
        if current is None:
            continue
        actions = current["actions"]
        assert isinstance(actions, list)
        actions.extend(line.split())
    if current is not None and (current["tags"] or current["actions"]):
        boards.append(current)
    rows: list[dict[str, Any]] = []
    for board in boards:
        tags = board["tags"]
        assert isinstance(tags, dict)
        rows.append(
            {
                "board": tags.get("Board", ""),
                "event": tags.get("Event", ""),
                "deal": tags.get("Deal", ""),
                "contract": tags.get("Contract", ""),
                "declarer": tags.get("Declarer", ""),
                "result": tags.get("Result", ""),
                "actions": " ".join(board["actions"]),
            }
        )
    return {"format": "pbn", "boards": boards, "rows": rows}


def _write_pbn(document: dict[str, Any]) -> str:
    boards = document.get("boards", [])
    assert isinstance(boards, list)
    blocks: list[str] = []
    for board in boards:
        if not isinstance(board, dict):
            continue
        tags = board.get("tags", {})
        if not isinstance(tags, dict):
            tags = {}
        lines = [f'[{key} "{_report.stringify(value)}"]' for key, value in tags.items()]
        deal = board.get("deal")
        if isinstance(deal, dict) and "Deal" not in tags:
            lines.append(f'[Deal "{_format_pbn_deal(deal)}"]')
        actions = board.get("actions", [])
        if isinstance(actions, list) and actions:
            lines.append("")
            lines.append(" ".join(str(action) for action in actions))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


class PbnConverter(Converter):
    name = "pbn-convert"
    sources = frozenset({"pbn", "json"})
    targets = frozenset({"pbn", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert Portable Bridge Notebook deals to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("pbn", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "pbn")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_pbn(_read_text(source)) if src == "pbn" else _report.read_json(source, "PBN JSON")
        if dst == "pbn":
            _write_text(target, _write_pbn(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Portable Bridge Notebook")


# -- Chess perft counts ---------------------------------------------------

_PERFT_LINE = re.compile(r"^\s*depth\s+(\d+)\s*:\s*(\d+)\s*$", re.IGNORECASE)


def _parse_perft(text: str) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _PERFT_LINE.match(line)
        if match:
            rows.append({"depth": int(match.group(1)), "nodes": int(match.group(2))})
    if not rows:
        raise ConversionFailed("no perft depth/count lines found")
    rows.sort(key=lambda row: row["depth"])
    return {
        "format": "perft",
        "rows": rows,
        "total": sum(int(row["nodes"]) for row in rows),
        "max_depth": max(int(row["depth"]) for row in rows),
    }


def _write_perft(document: dict[str, Any]) -> str:
    rows = document.get("rows", [])
    assert isinstance(rows, list)
    lines = [
        f"depth {row.get('depth', index)}: {row.get('nodes', 0)}"
        for index, row in enumerate(rows, 1)
        if isinstance(row, dict)
    ]
    return "\n".join(lines) + ("\n" if lines else "")


class PerftConverter(Converter):
    name = "perft-convert"
    sources = frozenset({"perft", "json"})
    targets = frozenset({"perft", "json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert chess perft depth/node counts to/from JSON, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("perft", target) for target in ("json", "csv", "tsv", "md", "txt")}
        | {("json", "perft")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        document = _parse_perft(_read_text(source)) if src == "perft" else _report.read_json(source, "perft JSON")
        if dst == "perft":
            _write_text(target, _write_perft(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="Chess perft")


for _converter in (PgnConverter(), SgfConverter(), FenConverter(), EpdConverter(), UciConverter(), PbnConverter(), PerftConverter()):
    register(_converter)
