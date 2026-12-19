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


for _converter in (PgnConverter(), SgfConverter()):
    register(_converter)
