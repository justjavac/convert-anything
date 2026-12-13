"""Lightweight markup and diagram text formats: Mermaid, RST and Org-mode.

Mermaid flowcharts convert to/from Graphviz DOT. reStructuredText and Emacs
Org-mode convert to/from Markdown and plain text at the structural level
(headings, emphasis, lists, code blocks). Directions are declared explicitly
via ``pairs``. Standard library only; malformed input raises ConversionFailed.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


# -- Mermaid <-> DOT -----------------------------------------------------

_MERMAID_EDGE = re.compile(r"^\s*(?P<a>[^\s\[\](){}]+)(?:\[[^\]]*\])?\s*--?>\s*(?P<b>[^\s\[\](){}]+)(?:\[[^\]]*\])?")
_DOT_EDGE = re.compile(r'"?(?P<a>[^"\s]+)"?\s*->\s*"?(?P<b>[^"\s]+)"?')


def _parse_mermaid(text: str) -> tuple[str, list[tuple[str, str]]]:
    direction = "TD"
    edges: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        match = re.match(r"^(flowchart|graph)\s+(TD|LR|BT|RL)\s*$", line, re.IGNORECASE)
        if match:
            direction = match.group(2).upper()
            continue
        edge = _MERMAID_EDGE.match(line)
        if edge:
            edges.append((edge.group("a"), edge.group("b")))
    if not edges:
        raise ConversionFailed("no Mermaid edges found")
    return direction, edges


def _write_dot(direction: str, edges: list[tuple[str, str]]) -> str:
    rank = {"TD": "TB", "LR": "LR", "BT": "BT", "RL": "RL"}.get(direction, "TB")
    lines = [f"digraph G {{", f"  rankdir={rank};"]
    for source, target in edges:
        lines.append(f'  "{source}" -> "{target}";')
    lines.append("}")
    return "\n".join(lines) + "\n"


def _parse_dot(text: str) -> tuple[str, list[tuple[str, str]]]:
    direction = "TD"
    edges: list[tuple[str, str]] = []
    rank = re.search(r"\brankdir\s*=\s*(TB|LR|BT|RL)\b", text, re.IGNORECASE)
    if rank:
        direction = {"TB": "TD"}.get(rank.group(1).upper(), rank.group(1).upper())
    for raw in text.splitlines():
        line = raw.strip()
        match = _DOT_EDGE.search(line)
        if match:
            edges.append((match.group("a"), match.group("b")))
    if not edges:
        raise ConversionFailed("no DOT edges found")
    return direction, edges


def _write_mermaid(edges: list[tuple[str, str]], direction: str = "TD") -> str:
    lines = [f"flowchart {direction}"]
    for source, target in edges:
        lines.append(f"  {source} --> {target}")
    return "\n".join(lines) + "\n"


class MermaidConverter(Converter):
    name = "mermaid-convert"
    sources = frozenset({"mermaid", "dot"})
    targets = frozenset({"mermaid", "dot"})
    cost = 2
    note = "Convert Mermaid flowcharts to/from Graphviz DOT"
    pairs = frozenset({("mermaid", "dot"), ("dot", "mermaid")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "dot":
            direction, edges = _parse_dot(_read_text(source))
            _write_text(target, _write_mermaid(edges, direction))
        else:
            direction, edges = _parse_mermaid(_read_text(source))
            _write_text(target, _write_dot(direction, edges))


# -- RST / Org <-> Markdown ---------------------------------------------

_RST_HEADING_CHARS = set("=-~^\"'`:.#*+")


def _rst_to_markdown(text: str) -> str:
    lines = _read_lines(text)
    result: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if (
            index + 1 < len(lines)
            and line.strip()
            and len(set(lines[index + 1].strip())) == 1
            and lines[index + 1].strip()[0] in _RST_HEADING_CHARS
            and len(lines[index + 1].strip()) >= len(line.strip())
        ):
            char = lines[index + 1].strip()[0]
            level = {"=": 1, "-": 2, "~": 3, "^": 4}.get(char, 2)
            result.append("#" * level + " " + line.strip())
            index += 2
            continue
        if "``" in line:
            line = re.sub(r"``([^`]+)``", r"`\1`", line)
        if "**" in line:
            line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line).replace("**", "")
        result.append(line)
        index += 1
    return "\n".join(result) + "\n"


def _markdown_to_rst(text: str) -> str:
    lines = _read_lines(text)
    result: list[str] = []
    for line in lines:
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            char = {1: "=", 2: "-", 3: "~", 4: "^"}.get(level, "-")
            title = heading.group(2)
            result.extend([title, char * len(title)])
            continue
        result.append(re.sub(r"`([^`]+)`", r"``\1``", line))
    return "\n".join(result) + "\n"


def _org_to_markdown(text: str) -> str:
    result: list[str] = []
    for line in _read_lines(text):
        heading = re.match(r"^(\*+)\s+(.*)$", line)
        if heading:
            level = min(len(heading.group(1)), 6)
            result.append("#" * level + " " + heading.group(2))
            continue
        code = re.match(r"^#\+BEGIN_(SRC|EXAMPLE)", line, re.IGNORECASE)
        if code:
            result.append("```")
            continue
        if re.match(r"^#\+END_(SRC|EXAMPLE)", line, re.IGNORECASE):
            result.append("```")
            continue
        if line.startswith("#+"):
            continue
        line = re.sub(r"\*([^*]+)\*", r"\1", line)
        line = re.sub(r"/([^/]+)/", r"\1", line)
        line = re.sub(r"_([^_]+)_", r"\1", line)
        result.append(line)
    return "\n".join(result) + "\n"


def _markdown_to_org(text: str) -> str:
    result: list[str] = []
    in_code = False
    for line in _read_lines(text):
        if line.startswith("```"):
            if in_code:
                result.append("#+END_SRC")
                in_code = False
            else:
                result.append("#+BEGIN_SRC")
                in_code = True
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            result.append("*" * len(heading.group(1)) + " " + heading.group(2))
            continue
        result.append(line)
    if in_code:
        result.append("#+END_SRC")
    return "\n".join(result) + "\n"


def _plain(text: str, trailing: str = "\n") -> str:
    body = "\n".join(_read_lines(text))
    return body + trailing if body else trailing


def _read_lines(text: str) -> list[str]:
    return [line.rstrip("\r") for line in text.splitlines()]


_MARKUP_PAIRS = frozenset(
    (source, target)
    for source in ("rst", "org", "md", "txt")
    for target in ("rst", "org", "md", "txt")
    if source != target
)


class RstConverter(Converter):
    name = "rst-convert"
    sources = frozenset({"rst", "md", "org", "txt"})
    targets = frozenset({"rst", "md", "org", "txt"})
    cost = 3
    note = "Convert reStructuredText to/from Markdown, Org-mode and plain text"
    pairs = _MARKUP_PAIRS

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(target, _convert_markup(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)))


class OrgConverter(Converter):
    name = "org-convert"
    sources = frozenset({"org", "md", "rst", "txt"})
    targets = frozenset({"org", "md", "rst", "txt"})
    cost = 3
    note = "Convert Emacs Org-mode to/from Markdown, RST and plain text"
    pairs = _MARKUP_PAIRS

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(target, _convert_markup(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)))


def _convert_markup(src: str, dst: str, text: str) -> str:
    # Normalise to Markdown first, then project to the target dialect.
    if src == "rst":
        markdown = _rst_to_markdown(text)
    elif src == "org":
        markdown = _org_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "rst":
        return _markdown_to_rst(markdown)
    if dst == "org":
        return _markdown_to_org(markdown)
    if dst == "txt":
        return _plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (MermaidConverter(), RstConverter(), OrgConverter()):
    register(_converter)
