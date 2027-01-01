"""Lightweight markup and diagram text formats.

Covers Mermaid diagrams (to/from Graphviz DOT), RST, Org-mode, AsciiDoc,
MediaWiki, LaTeX, BBCode, Textile, Creole, roff/man pages and Perl POD.
Markup dialects convert to/from Markdown and plain text at the structural level
(headings, emphasis, lists, links, code blocks); roff man pages and POD extract
to Markdown/text. Directions are declared explicitly via ``pairs``. Standard
library only; malformed input raises ConversionFailed.
"""

from __future__ import annotations

import json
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


def _markdown_to_plain(text: str) -> str:
    result: list[str] = []
    in_code = False
    for line in _read_lines(text):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            result.append(line)
            continue
        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        if heading:
            line = heading.group(1)
        line = re.sub(r"`([^`]+)`", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", line)
        line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
        line = re.sub(r"\*([^*]+)\*", r"\1", line)
        result.append(line)
    return "\n".join(result) + "\n"


# -- AsciiDoc ------------------------------------------------------------

def _adoc_to_markdown(text: str) -> str:
    result: list[str] = []
    in_code = False
    for line in _read_lines(text):
        stripped = line.strip()
        if stripped == "----":
            result.append("```")
            in_code = not in_code
            continue
        if in_code:
            result.append(line)
            continue
        if re.match(r"^:[A-Za-z0-9_-]+:\s*", stripped):
            continue
        heading = re.match(r"^(=+)\s+(.*)$", line)
        if heading:
            level = min(len(heading.group(1)), 6)
            result.append("#" * level + " " + heading.group(2).strip())
            continue
        list_match = re.match(r"^(\s*)(\*+|-|\.+)\s+(.*)$", line)
        if list_match:
            indent, marker, content = list_match.groups()
            if marker.startswith("."):
                depth = max(len(marker) - 1, 0)
                result.append(" " * (len(indent) + depth * 3) + "1. " + content)
            else:
                depth = max(len(marker) - 1, 0) if set(marker) == {"*"} else 0
                result.append(" " * (len(indent) + depth * 2) + "- " + content)
            continue
        line = re.sub(
            r"(https?://[^\s\[]+)\[([^\]]*)\]",
            lambda match: f"[{match.group(2) or match.group(1)}]({match.group(1)})",
            line,
        )
        line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"**\1**", line)
        line = re.sub(r"(?<!_)_([^_\n]+)_(?!_)", r"*\1*", line)
        result.append(line)
    return "\n".join(result) + "\n"


def _markdown_to_adoc(text: str) -> str:
    result: list[str] = []
    in_code = False
    for line in _read_lines(text):
        if line.strip().startswith("```"):
            result.append("----")
            in_code = not in_code
            continue
        if in_code:
            result.append(line)
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            result.append("=" * len(heading.group(1)) + " " + heading.group(2).strip())
            continue
        bullet = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if bullet:
            indent, content = bullet.groups()
            depth = max(len(indent) // 2, 0)
            result.append(" " * (len(indent) % 2) + "*" * (depth + 1) + " " + content)
            continue
        numbered = re.match(r"^(\s*)\d+\.\s+(.*)$", line)
        if numbered:
            indent, content = numbered.groups()
            depth = max(len(indent) // 2, 0)
            result.append(" " * (len(indent) % 2) + "." * (depth + 1) + " " + content)
            continue
        line = re.sub(
            r"\[([^\]]+)\]\(([^)]+)\)",
            lambda match: match.group(2) if match.group(1) == match.group(2) else f"{match.group(2)}[{match.group(1)}]",
            line,
        )
        line = re.sub(r"\*\*([^*]+)\*\*", r"*\1*", line)
        line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"_\1_", line)
        result.append(line)
    return "\n".join(result) + "\n"


def _convert_adoc(src: str, dst: str, text: str) -> str:
    if src == "adoc":
        markdown = _adoc_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text if text.endswith("\n") else text + "\n"
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "adoc":
        return _markdown_to_adoc(markdown)
    if dst == "txt":
        return _markdown_to_plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


class AdocConverter(Converter):
    name = "adoc-convert"
    sources = frozenset({"adoc", "md", "txt"})
    targets = frozenset({"adoc", "md", "txt"})
    cost = 3
    note = "Convert AsciiDoc to/from Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("adoc", "md", "txt")
        for target in ("adoc", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(
            target,
            _convert_adoc(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)),
        )


# -- MediaWiki -----------------------------------------------------------

def _mediawiki_to_markdown(text: str) -> str:
    text = re.sub(r"<syntaxhighlight[^>]*>", "```", text, flags=re.IGNORECASE)
    text = re.sub(r"</syntaxhighlight>", "```", text, flags=re.IGNORECASE)
    text = re.sub(r"<source[^>]*>", "```", text, flags=re.IGNORECASE)
    text = re.sub(r"</source>", "```", text, flags=re.IGNORECASE)
    text = re.sub(r"<pre>", "```", text, flags=re.IGNORECASE)
    text = re.sub(r"</pre>", "```", text, flags=re.IGNORECASE)
    result: list[str] = []
    in_code = False
    for line in _read_lines(text):
        if line.strip() == "```":
            result.append("```")
            in_code = not in_code
            continue
        if in_code:
            result.append(line)
            continue
        heading = re.match(r"^(={1,6})\s*(.+?)\s*\1\s*$", line)
        if heading:
            level = min(len(heading.group(1)), 6)
            result.append("#" * level + " " + heading.group(2).strip())
            continue
        list_match = re.match(r"^([*#]+)\s*(.*)$", line)
        if list_match and list_match.group(2):
            markers, content = list_match.groups()
            if set(markers) == {"#"}:
                result.append(" " * (len(markers) - 1) * 2 + "1. " + content)
            else:
                result.append(" " * (len(markers) - 1) * 2 + "- " + content)
            continue
        line = re.sub(r"'''(.+?)'''", r"**\1**", line)
        line = re.sub(r"''(.+?)''", r"*\1*", line)
        line = re.sub(
            r"\[\[([^\]|]+)\|([^\]]+)\]\]",
            lambda match: f"[{match.group(2)}]({match.group(1)})",
            line,
        )
        line = re.sub(
            r"\[\[([^\]]+)\]\]",
            lambda match: f"[{match.group(1)}]({match.group(1)})",
            line,
        )
        line = re.sub(
            r"\[(https?://\S+)\s+([^\]]+)\]",
            lambda match: f"[{match.group(2)}]({match.group(1)})",
            line,
        )
        line = re.sub(
            r"\[(https?://\S+)\]",
            lambda match: f"[{match.group(1)}]({match.group(1)})",
            line,
        )
        line = re.sub(r"<code>(.*?)</code>", r"`\1`", line)
        result.append(line)
    return "\n".join(result) + "\n"


def _markdown_to_mediawiki(text: str) -> str:
    result: list[str] = []
    in_code = False
    for line in _read_lines(text):
        if line.strip().startswith("```"):
            if in_code:
                result.append("</pre>")
                in_code = False
            else:
                result.append("<pre>")
                in_code = True
            continue
        if in_code:
            result.append(line)
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            marks = "=" * len(heading.group(1))
            result.append(f"{marks} {heading.group(2).strip()} {marks}")
            continue
        bullet = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if bullet:
            indent, content = bullet.groups()
            depth = max(len(indent) // 2, 0) + 1
            result.append("*" * depth + " " + content)
            continue
        numbered = re.match(r"^(\s*)\d+\.\s+(.*)$", line)
        if numbered:
            indent, content = numbered.groups()
            depth = max(len(indent) // 2, 0) + 1
            result.append("#" * depth + " " + content)
            continue
        def _mediawiki_link(match: re.Match[str]) -> str:
            label, target = match.group(1), match.group(2)
            if target.startswith(("http://", "https://")):
                return f"[{target}]" if label == target else f"[{target} {label}]"
            return f"[[{target}]]" if label == target else f"[[{target}|{label}]]"

        line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _mediawiki_link, line)
        line = re.sub(r"`([^`]+)`", r"<code>\1</code>", line)
        line = re.sub(r"\*\*([^*]+)\*\*", r"'''\1'''", line)
        line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"''\1''", line)
        result.append(line)
    if in_code:
        result.append("</pre>")
    return "\n".join(result) + "\n"


def _convert_mediawiki(src: str, dst: str, text: str) -> str:
    if src == "mediawiki":
        markdown = _mediawiki_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text if text.endswith("\n") else text + "\n"
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "mediawiki":
        return _markdown_to_mediawiki(markdown)
    if dst == "txt":
        return _markdown_to_plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


class MediawikiConverter(Converter):
    name = "mediawiki-convert"
    sources = frozenset({"mediawiki", "md", "txt"})
    targets = frozenset({"mediawiki", "md", "txt"})
    cost = 3
    note = "Convert MediaWiki wikitext to/from Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("mediawiki", "md", "txt")
        for target in ("mediawiki", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(
            target,
            _convert_mediawiki(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)),
        )


# -- LaTeX ---------------------------------------------------------------

def _strip_latex_comments(text: str) -> str:
    lines: list[str] = []
    for raw in text.splitlines():
        index = 0
        cut = len(raw)
        while index < len(raw):
            if raw[index] == "%" and (index == 0 or raw[index - 1] != "\\"):
                cut = index
                break
            index += 1
        lines.append(raw[:cut])
    return "\n".join(lines)


def _extract_latex_brace(text: str, index: int) -> tuple[str, int]:
    if index >= len(text) or text[index] != "{":
        raise ConversionFailed("expected '{' in LaTeX command")
    depth = 0
    cursor = index
    while cursor < len(text):
        char = text[cursor]
        if char == "\\" and cursor + 1 < len(text):
            cursor += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[index + 1:cursor], cursor + 1
        cursor += 1
    raise ConversionFailed("unclosed brace in LaTeX command")


_LATEX_HEADINGS = {
    "section": 1,
    "subsection": 2,
    "subsubsection": 3,
    "paragraph": 4,
    "subparagraph": 5,
    "title": 1,
}


def _latex_inline(text: str) -> str:
    result: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\\":
            if index + 1 < length and text[index + 1] in "&%$#_{}":
                result.append(text[index + 1])
                index += 2
                continue
            if index + 1 < length and text[index + 1] == "\\":
                result.append("\n")
                index += 2
                continue
            match = re.match(r"\\([A-Za-z]+)\*?", text[index:])
            if match:
                command = match.group(1)
                cursor = index + match.end()
                if cursor < length and text[cursor] == "[":
                    close = text.find("]", cursor + 1)
                    if close >= 0:
                        cursor = close + 1
                if cursor < length and text[cursor] == "{":
                    content, next_index = _extract_latex_brace(text, cursor)
                    inner = _latex_inline(content)
                    if command in {"textbf", "bfseries", "bf"}:
                        result.append(f"**{inner}**")
                    elif command in {"textit", "emph", "itshape", "it"}:
                        result.append(f"*{inner}*")
                    elif command in {"texttt", "ttfamily", "tt"}:
                        result.append(f"`{inner}`")
                    elif command == "href":
                        if next_index < length and text[next_index] == "{":
                            label_raw, next_index = _extract_latex_brace(text, next_index)
                            label = _latex_inline(label_raw)
                        else:
                            label = content
                        result.append(f"[{label}]({content})")
                    elif command == "url":
                        result.append(f"[{content}]({content})")
                    elif command in _LATEX_HEADINGS:
                        level = _LATEX_HEADINGS[command]
                        result.append("\n" + "#" * level + " " + inner.strip() + "\n")
                    elif command in {"underline", "mbox", "textnormal", "textrm", "textsf", "textsc", "text"}:
                        result.append(inner)
                    elif command == "footnote":
                        result.append(f" ({inner})")
                    elif command == "cite":
                        result.append(f"[{content}]")
                    else:
                        result.append(inner)
                    index = next_index
                    continue
                symbols = {
                    "ldots": "...", "dots": "...", "LaTeX": "LaTeX", "TeX": "TeX",
                    "newline": "\n", "par": "\n\n", "hline": "", "centering": "",
                    "maketitle": "", "today": "",
                }
                result.append(symbols.get(command, ""))
                index = cursor
                continue
            result.append(text[index + 1] if index + 1 < length else "")
            index += 2
            continue
        if char in "{}":
            index += 1
            continue
        if char == "~":
            result.append(" ")
            index += 1
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _latex_list(content: str, marker: str) -> str:
    parts = re.split(r"\\item\b", content)
    lines: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        lines.append(f"{marker} {_latex_inline(part).strip()}")
    return "\n".join(lines)


def _latex_to_markdown(text: str) -> str:
    text = _strip_latex_comments(text)
    title = ""
    title_match = re.search(r"\\title\s*\{", text)
    if title_match:
        try:
            raw_title, _ = _extract_latex_brace(text, title_match.end() - 1)
            title = _latex_inline(raw_title).strip()
        except ConversionFailed:
            title = ""
    document_match = re.search(r"\\begin\s*\{document\}(.*?)(?:\\end\s*\{document\}|$)", text, re.DOTALL)
    body = document_match.group(1) if document_match else text
    placeholders: list[str] = []

    def stash_block(match: re.Match[str]) -> str:
        content = match.group(1).strip("\n")
        placeholders.append("```\n" + content + "\n```\n")
        return f"\n\x00{len(placeholders) - 1}\x00\n"

    body = re.sub(
        r"\\begin\{(verbatim|lstlisting)\}(.*?)\\end\{\1\}",
        stash_block,
        body,
        flags=re.DOTALL,
    )
    body = re.sub(
        r"\\begin\{minted\}(?:\[[^\]]*\])?\{[^}]*\}(.*?)\\end\{minted\}",
        stash_block,
        body,
        flags=re.DOTALL,
    )
    body = re.sub(
        r"\\begin\{itemize\}(.*?)\\end\{itemize\}",
        lambda match: "\n" + _latex_list(match.group(1), "-") + "\n",
        body,
        flags=re.DOTALL,
    )
    body = re.sub(
        r"\\begin\{enumerate\}(.*?)\\end\{enumerate\}",
        lambda match: "\n" + _latex_list(match.group(1), "1.") + "\n",
        body,
        flags=re.DOTALL,
    )
    for env in ("center", "flushleft", "flushright", "quote", "quotation", "abstract", "document"):
        body = re.sub(r"\\begin\s*\{" + env + r"\}", "\n", body)
        body = re.sub(r"\\end\s*\{" + env + r"\}", "\n", body)
    body = re.sub(r"\\documentclass(?:\[[^\]]*\])?\{[^}]*\}", "", body)
    body = re.sub(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\}", "", body)
    body = re.sub(r"\\maketitle\b", "", body)
    body = _latex_inline(body)
    for index, block in enumerate(placeholders):
        body = body.replace(f"\x00{index}\x00", block)
    lines = [line.rstrip() for line in body.splitlines()]
    cleaned: list[str] = []
    for line in lines:
        if not line.strip():
            if cleaned and cleaned[-1] == "":
                continue
            cleaned.append("")
        else:
            cleaned.append(line)
    while cleaned and cleaned[0] == "":
        cleaned.pop(0)
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    prefix = f"# {title}\n\n" if title else ""
    return (prefix + "\n".join(cleaned)).rstrip() + "\n"


def _latex_escape(text: str) -> str:
    mapping = {
        "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
        "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
        "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    }
    return "".join(mapping.get(char, char) for char in text)


def _md_inline_to_latex(text: str) -> str:
    result: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        if text.startswith("**", index):
            end = text.find("**", index + 2)
            if end > index + 2:
                result.append(r"\textbf{" + _md_inline_to_latex(text[index + 2:end]) + "}")
                index = end + 2
                continue
        if text[index] == "*":
            end = text.find("*", index + 1)
            if end > index + 1:
                result.append(r"\emph{" + _md_inline_to_latex(text[index + 1:end]) + "}")
                index = end + 1
                continue
        if text[index] == "`":
            end = text.find("`", index + 1)
            if end > index + 1:
                result.append(r"\texttt{" + _latex_escape(text[index + 1:end]) + "}")
                index = end + 1
                continue
        if text[index] == "[":
            match = re.match(r"\[([^\]]+)\]\(([^)]+)\)", text[index:])
            if match:
                result.append(
                    r"\href{" + _latex_escape(match.group(2)) + "}{"
                    + _md_inline_to_latex(match.group(1)) + "}"
                )
                index += match.end()
                continue
        result.append(_latex_escape(text[index]))
        index += 1
    return "".join(result)


def _markdown_to_latex(text: str) -> str:
    lines = _read_lines(text)
    output: list[str] = [
        r"\documentclass{article}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage{hyperref}",
        r"\begin{document}",
        "",
    ]
    in_code = False
    code_lines: list[str] = []
    list_mode: str | None = None
    list_items: list[str] = []

    def flush_list() -> None:
        nonlocal list_mode, list_items
        if list_mode is None:
            return
        env = "itemize" if list_mode == "ul" else "enumerate"
        output.append(r"\begin{" + env + "}")
        for item in list_items:
            output.append(r"\item " + _md_inline_to_latex(item))
        output.append(r"\end{" + env + "}")
        list_mode = None
        list_items = []

    for line in lines:
        if line.strip().startswith("```"):
            flush_list()
            if in_code:
                output.append(r"\begin{verbatim}")
                output.extend(code_lines)
                output.append(r"\end{verbatim}")
                in_code = False
                code_lines = []
            else:
                in_code = True
                code_lines = []
            continue
        if in_code:
            code_lines.append(line)
            continue
        if not line.strip():
            flush_list()
            output.append("")
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            flush_list()
            level = len(heading.group(1))
            command = {
                1: "section", 2: "subsection", 3: "subsubsection",
                4: "paragraph", 5: "subparagraph", 6: "subparagraph",
            }[level]
            output.append("\\" + command + "{" + _md_inline_to_latex(heading.group(2)) + "}")
            continue
        bullet = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        numbered = re.match(r"^(\s*)\d+\.\s+(.*)$", line)
        if bullet or numbered:
            mode = "ul" if bullet else "ol"
            content = (bullet or numbered).group(2)  # type: ignore[union-attr]
            if list_mode != mode:
                flush_list()
                list_mode = mode
            list_items.append(content)
            continue
        flush_list()
        output.append(_md_inline_to_latex(line))
    flush_list()
    if in_code:
        output.append(r"\begin{verbatim}")
        output.extend(code_lines)
        output.append(r"\end{verbatim}")
    output.extend(["", r"\end{document}"])
    return "\n".join(output) + "\n"


def _convert_tex(src: str, dst: str, text: str) -> str:
    if src == "tex":
        markdown = _latex_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text if text.endswith("\n") else text + "\n"
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "tex":
        return _markdown_to_latex(markdown)
    if dst == "txt":
        return _markdown_to_plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


class TexConverter(Converter):
    name = "tex-convert"
    sources = frozenset({"tex", "md", "txt"})
    targets = frozenset({"tex", "md", "txt"})
    cost = 3
    note = "Convert LaTeX documents to/from Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("tex", "md", "txt")
        for target in ("tex", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(
            target,
            _convert_tex(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)),
        )


# -- BBCode --------------------------------------------------------------

def _bbcode_to_markdown(text: str) -> str:
    def code_block(match: re.Match[str]) -> str:
        return "```\n" + match.group(1).strip("\n") + "\n```"

    def quote_block(match: re.Match[str]) -> str:
        content = match.group(1).strip("\n")
        quoted = "\n".join("> " + line if line else ">" for line in content.splitlines())
        return "\n" + quoted + "\n"

    def list_block(match: re.Match[str]) -> str:
        items = re.split(r"\[\*\]", match.group(1), flags=re.IGNORECASE)
        cleaned = [item.strip() for item in items if item.strip()]
        return "\n" + "\n".join(f"- {item}" for item in cleaned) + "\n"

    text = re.sub(r"\[code\](.*?)\[/code\]", code_block, text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(
        r"\[quote(?:=[^\]]*)?\](.*?)\[/quote\]",
        quote_block,
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"\[list(?:=[^\]]*)?\](.*?)\[/list\]",
        list_block,
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"\[url=([^\]]+)\](.*?)\[/url\]",
        lambda match: f"[{match.group(2)}]({match.group(1)})",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"\[url\](.*?)\[/url\]",
        lambda match: f"[{match.group(1)}]({match.group(1)})",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"\[img(?:=[^\]]*)?\](.*?)\[/img\]",
        lambda match: f"![image]({match.group(1)})",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(r"\[b\](.*?)\[/b\]", r"**\1**", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\[i\](.*?)\[/i\]", r"*\1*", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\[u\](.*?)\[/u\]", r"\1", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\[s\](.*?)\[/s\]", r"~~\1~~", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(
        r"\[(?:color|size|font|align|center|left|right)(?:=[^\]]*)?\](.*?)\[/[a-z]+\]",
        r"\1",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(r"\[hr\s*\]", "\n---\n", text, flags=re.IGNORECASE)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def _markdown_inline_to_bbcode(line: str) -> str:
    line = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"[img]\2[/img]", line)
    line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"[url=\2]\1[/url]", line)
    line = re.sub(r"\*\*([^*]+)\*\*", r"[b]\1[/b]", line)
    line = re.sub(r"~~([^~]+)~~", r"[s]\1[/s]", line)
    line = re.sub(r"`([^`]+)`", r"[code]\1[/code]", line)
    line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"[i]\1[/i]", line)
    return line


def _markdown_to_bbcode(text: str) -> str:
    output: list[str] = []
    code_lines: list[str] = []
    list_items: list[str] = []
    in_code = False

    def flush_list() -> None:
        if not list_items:
            return
        output.append("[list]")
        output.extend(f"[*]{item}" for item in list_items)
        output.append("[/list]")
        list_items.clear()

    for line in text.splitlines():
        if line.strip().startswith("```"):
            flush_list()
            if in_code:
                output.append("[code]" + "\n".join(code_lines) + "[/code]")
                code_lines.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        if heading:
            flush_list()
            output.append(f"[b]{heading.group(1)}[/b]")
            continue
        bullet = re.match(r"^\s*[-*+]\s+(.*)$", line)
        if bullet:
            list_items.append(bullet.group(1))
            continue
        if line.startswith(">"):
            flush_list()
            output.append(f"[quote]{line[1:].strip()}[/quote]")
            continue
        flush_list()
        output.append(_markdown_inline_to_bbcode(line))
    flush_list()
    if in_code and code_lines:
        output.append("[code]" + "\n".join(code_lines) + "[/code]")
    return "\n".join(output).strip() + "\n"


def _convert_bbcode(src: str, dst: str, text: str) -> str:
    if src == "bbcode":
        markdown = _bbcode_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text if text.endswith("\n") else text + "\n"
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "bbcode":
        return _markdown_to_bbcode(markdown)
    if dst == "txt":
        return _markdown_to_plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


class BbcodeConverter(Converter):
    name = "bbcode-convert"
    sources = frozenset({"bbcode", "md", "txt"})
    targets = frozenset({"bbcode", "md", "txt"})
    cost = 3
    note = "Convert BBCode forum markup to/from Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("bbcode", "md", "txt")
        for target in ("bbcode", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(
            target,
            _convert_bbcode(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)),
        )


# -- roff / man pages ----------------------------------------------------

def _roff_inline(text: str) -> str:
    text = re.sub(r'\\".*$', "", text)
    output: list[str] = []
    bold = False
    italic = False
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\\" and index + 1 < length:
            nxt = text[index + 1]
            if nxt == "f" and index + 2 < length:
                font = text[index + 2]
                if bold:
                    output.append("**")
                    bold = False
                if italic:
                    output.append("*")
                    italic = False
                if font == "B":
                    output.append("**")
                    bold = True
                elif font == "I":
                    output.append("*")
                    italic = True
                elif font == "C":
                    output.append("`")
                index += 3
                continue
            if nxt == "(" and index + 3 < length:
                name = text[index + 2:index + 4]
                output.append({"em": "—", "en": "–", "lq": '"', "rq": '"', "bu": "•"}.get(name, ""))
                index += 4
                continue
            if nxt == "-":
                output.append("-")
            elif nxt == "&":
                pass
            elif nxt == "e":
                output.append("\\")
            elif nxt == " ":
                output.append(" ")
            elif nxt == "\\":
                output.append("\\")
            else:
                output.append(nxt)
            index += 2
            continue
        output.append(char)
        index += 1
    if bold:
        output.append("**")
    if italic:
        output.append("*")
    return "".join(output)


def _roff_quote(text: str) -> str:
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def _roff_alternating(arg: str, first: str, second: str) -> str:
    pieces: list[str] = []
    for index, item in enumerate(arg.split()):
        font = first if index % 2 == 0 else second
        rendered = _roff_inline(item)
        if font == "B":
            pieces.append(f"**{rendered}**")
        elif font == "I":
            pieces.append(f"*{rendered}*")
        else:
            pieces.append(rendered)
    return "".join(pieces)


def _roff_to_markdown(text: str) -> str:
    output: list[str] = []
    code_lines: list[str] = []
    in_code = False

    def flush_code() -> None:
        if code_lines:
            output.append("```")
            output.extend(code_lines)
            output.append("```")
            code_lines.clear()

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if in_code:
            if line.startswith(".fi"):
                in_code = False
                flush_code()
            else:
                code_lines.append(line)
            continue
        if line.startswith("."):
            parts = line.split(None, 1)
            macro = parts[0][1:] if parts else ""
            arg = parts[1].strip() if len(parts) > 1 else ""
            if macro == "TH":
                args = arg.split()
                title = _roff_inline(_roff_quote(args[0])) if args else ""
                section = args[1] if len(args) > 1 else ""
                if title:
                    output.append(f"# {title}" + (f"({section})" if section else ""))
                continue
            if macro == "SH":
                output.extend(["", "## " + _roff_inline(_roff_quote(arg)), ""])
                continue
            if macro == "SS":
                output.extend(["", "### " + _roff_inline(_roff_quote(arg)), ""])
                continue
            if macro in {"PP", "P", "LP", "sp", "br"}:
                output.append("")
                continue
            if macro == "nf":
                in_code = True
                code_lines.clear()
                continue
            if macro == "fi":
                continue
            if macro in {"B", "I"}:
                rendered = _roff_inline(arg)
                output.append(f"**{rendered}**" if macro == "B" else f"*{rendered}*")
                continue
            if macro in {"BR", "RB"}:
                output.append(
                    _roff_alternating(arg, "B" if macro == "BR" else "R", "R" if macro == "BR" else "B")
                )
                continue
            if macro in {"BI", "IB"}:
                output.append(
                    _roff_alternating(arg, "B" if macro == "BI" else "I", "I" if macro == "BI" else "B")
                )
                continue
            continue
        if not line.strip():
            output.append("")
            continue
        output.append(_roff_inline(line))
    if in_code:
        flush_code()
    rendered_text = re.sub(r"\n{3,}", "\n\n", "\n".join(output)).strip()
    return rendered_text + "\n" if rendered_text else ""


class ManConverter(Converter):
    name = "man-convert"
    sources = frozenset({"man"})
    targets = frozenset({"md", "txt"})
    cost = 3
    note = "Convert roff man pages to Markdown or plain text"
    pairs = frozenset({("man", "md"), ("man", "txt")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "man":
            raise ConversionFailed(f"unsupported source format: {src}")
        markdown = _roff_to_markdown(_read_text(source))
        if not markdown:
            raise ConversionFailed("man page contains no text")
        if dst == "md":
            _write_text(target, markdown)
        elif dst == "txt":
            _write_text(target, _markdown_to_plain(markdown))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Textile -------------------------------------------------------------

_TEXTILE_BLOCK = re.compile(r"^(h[1-6]|p|bq|bc|pre|note|table)\.\.?\s?(.*)$")


def _textile_inline(line: str) -> str:
    line = re.sub(
        r'"([^"\n]+)":(\S+)',
        lambda match: f"[{match.group(1)}]({match.group(2)})",
        line,
    )
    line = re.sub(r"@([^@\n]+)@", r"`\1`", line)
    line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"**\1**", line)
    line = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"*\1*", line)
    return line


def _textile_to_markdown(text: str) -> str:
    output: list[str] = []
    code_lines: list[str] = []
    in_extended = False

    def flush_code() -> None:
        if code_lines:
            output.append("```")
            output.extend(code_lines)
            output.append("```")
            code_lines.clear()

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        stripped = line.strip()
        if in_extended:
            if _TEXTILE_BLOCK.match(stripped) or stripped.startswith("bc.."):
                in_extended = False
                flush_code()
            else:
                code_lines.append(line)
                continue
        if stripped == "bc..":
            in_extended = True
            code_lines.clear()
            continue
        block = _TEXTILE_BLOCK.match(stripped)
        if block:
            kind = block.group(1)
            content = block.group(2).strip()
            if kind.startswith("h"):
                output.extend(["", "#" * int(kind[1]) + " " + _textile_inline(content), ""])
            elif kind == "bq":
                output.extend(["", "> " + _textile_inline(content), ""])
            elif kind in {"bc", "pre"}:
                output.extend(["", "```", content, "```", ""])
            else:
                output.extend(["", _textile_inline(content), ""])
            continue
        if stripped.startswith("* "):
            output.append("- " + _textile_inline(stripped[2:]))
            continue
        if stripped.startswith("# "):
            output.append("1. " + _textile_inline(stripped[2:]))
            continue
        if not stripped:
            output.append("")
            continue
        output.append(_textile_inline(line))
    flush_code()
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(output)).strip()
    return result + "\n" if result else ""


def _markdown_inline_to_textile(line: str) -> str:
    line = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"!\2!", line)
    line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'"\1":\2', line)
    line = re.sub(r"`([^`]+)`", r"@\1@", line)
    line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"_\1_", line)
    line = re.sub(r"\*\*([^*]+)\*\*", r"*\1*", line)
    return line


def _markdown_to_textile(text: str) -> str:
    output: list[str] = []
    code_lines: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if in_code:
                output.append("bc. " + "\n".join(code_lines))
                code_lines.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            output.append(f"h{len(heading.group(1))}. {_markdown_inline_to_textile(heading.group(2))}")
            continue
        bullet = re.match(r"^\s*[-*+]\s+(.*)$", line)
        if bullet:
            output.append("* " + _markdown_inline_to_textile(bullet.group(1)))
            continue
        numbered = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if numbered:
            output.append("# " + _markdown_inline_to_textile(numbered.group(1)))
            continue
        if line.startswith(">"):
            output.append("bq. " + _markdown_inline_to_textile(line[1:].strip()))
            continue
        output.append(_markdown_inline_to_textile(line))
    if in_code and code_lines:
        output.append("bc. " + "\n".join(code_lines))
    return "\n".join(output).strip() + "\n"


def _convert_textile(src: str, dst: str, text: str) -> str:
    if src == "textile":
        markdown = _textile_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text if text.endswith("\n") else text + "\n"
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "textile":
        return _markdown_to_textile(markdown)
    if dst == "txt":
        return _markdown_to_plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


class TextileConverter(Converter):
    name = "textile-convert"
    sources = frozenset({"textile", "md", "txt"})
    targets = frozenset({"textile", "md", "txt"})
    cost = 3
    note = "Convert Textile markup to/from Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("textile", "md", "txt")
        for target in ("textile", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(
            target,
            _convert_textile(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)),
        )


# -- Creole --------------------------------------------------------------

def _creole_inline(line: str) -> str:
    line = re.sub(
        r"\[\[([^\]|]+)\|([^\]]+)\]\]",
        lambda match: f"[{match.group(2)}]({match.group(1)})",
        line,
    )
    line = re.sub(
        r"\[\[([^\]]+)\]\]",
        lambda match: f"[{match.group(1)}]({match.group(1)})",
        line,
    )
    line = re.sub(r"//([^/\n]+)//", r"*\1*", line)
    return line


def _creole_to_markdown(text: str) -> str:
    def code_block(match: re.Match[str]) -> str:
        return "```\n" + match.group(1).strip("\n") + "\n```"

    text = re.sub(r"\{\{\{(.*?)\}\}\}", code_block, text, flags=re.DOTALL)
    output: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        heading = re.match(r"^(={1,6})\s+(.*?)\s+\1\s*$", stripped)
        if heading:
            output.append("#" * len(heading.group(1)) + " " + _creole_inline(heading.group(2)))
            continue
        if re.fullmatch(r"-{4,}", stripped):
            output.append("---")
            continue
        if stripped.startswith("* "):
            output.append("- " + _creole_inline(stripped[2:]))
            continue
        if stripped.startswith("# "):
            output.append("1. " + _creole_inline(stripped[2:]))
            continue
        output.append(_creole_inline(line))
    return "\n".join(output).strip() + "\n"


def _markdown_inline_to_creole(line: str) -> str:
    line = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"[[\2|\1]]", line)
    line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"[[\2|\1]]", line)
    line = re.sub(r"`([^`]+)`", r"{{\1}}", line)
    line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"//\1//", line)
    return line


def _markdown_to_creole(text: str) -> str:
    output: list[str] = []
    code_lines: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if in_code:
                output.append("{{{" + "\n".join(code_lines) + "}}}")
                code_lines.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            marks = "=" * len(heading.group(1))
            output.append(f"{marks} {_markdown_inline_to_creole(heading.group(2))} {marks}")
            continue
        if re.fullmatch(r"\s*-{3,}\s*", line):
            output.append("----")
            continue
        bullet = re.match(r"^\s*[-*+]\s+(.*)$", line)
        if bullet:
            output.append("* " + _markdown_inline_to_creole(bullet.group(1)))
            continue
        numbered = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if numbered:
            output.append("# " + _markdown_inline_to_creole(numbered.group(1)))
            continue
        output.append(_markdown_inline_to_creole(line))
    if in_code and code_lines:
        output.append("{{{" + "\n".join(code_lines) + "}}}")
    return "\n".join(output).strip() + "\n"


def _convert_creole(src: str, dst: str, text: str) -> str:
    if src == "creole":
        markdown = _creole_to_markdown(text)
    elif src == "txt":
        markdown = _plain(text)
    else:
        markdown = text if text.endswith("\n") else text + "\n"
    if dst == "md":
        return markdown if markdown.endswith("\n") else markdown + "\n"
    if dst == "creole":
        return _markdown_to_creole(markdown)
    if dst == "txt":
        return _markdown_to_plain(markdown)
    raise ConversionFailed(f"unsupported target format: {dst}")


class CreoleConverter(Converter):
    name = "creole-convert"
    sources = frozenset({"creole", "md", "txt"})
    targets = frozenset({"creole", "md", "txt"})
    cost = 3
    note = "Convert Creole wiki markup to/from Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("creole", "md", "txt")
        for target in ("creole", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _write_text(
            target,
            _convert_creole(ctx.source_ext(source), ctx.target_ext(target), _read_text(source)),
        )


# -- Perl POD ------------------------------------------------------------

_POD_HEADING = re.compile(r"^=head([1-6])\s+(.*)$")


def _pod_inline(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        code = match.group(1)
        content = match.group(2)
        if code == "B":
            return f"**{content}**"
        if code == "I":
            return f"*{content}*"
        if code == "C":
            return f"`{content}`"
        if code == "L":
            if "|" in content:
                label, _, target = content.partition("|")
                return f"[{label}]({target})"
            return f"[{content}]({content})"
        return content

    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"([BICL])<([^<>]+)>", replace, text)
    return text


def _pod_to_markdown(text: str) -> str:
    output: list[str] = []
    code_lines: list[str] = []
    in_code = False
    in_begin = False

    def close_code() -> None:
        nonlocal in_code
        if in_code:
            output.extend(["```", *code_lines, "```"])
            code_lines.clear()
            in_code = False

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        stripped = line.strip()
        if stripped.startswith("=cut"):
            break
        if in_begin:
            if stripped.startswith("=end"):
                in_begin = False
            continue
        if stripped.startswith("=begin"):
            close_code()
            in_begin = True
            continue
        if stripped.startswith(("=pod", "=encoding", "=for")):
            continue
        heading = _POD_HEADING.match(stripped)
        if heading:
            close_code()
            output.extend(["", "#" * int(heading.group(1)) + " " + _pod_inline(heading.group(2).strip()), ""])
            continue
        if stripped.startswith("=over") or stripped.startswith("=back"):
            close_code()
            output.append("")
            continue
        if stripped.startswith("=item"):
            close_code()
            content = stripped[5:].strip()
            if content.startswith("*"):
                content = content[1:].strip()
            output.append("- " + _pod_inline(content) if content else "-")
            continue
        if not stripped:
            close_code()
            output.append("")
            continue
        if line[:1].isspace():
            if not in_code:
                in_code = True
                code_lines.clear()
            code_lines.append(line.strip())
            continue
        close_code()
        output.append(_pod_inline(line))
    close_code()
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(output)).strip()
    return result + "\n" if result else ""


class PodConverter(Converter):
    name = "pod-convert"
    sources = frozenset({"pod"})
    targets = frozenset({"md", "txt"})
    cost = 3
    note = "Convert Perl POD documentation to Markdown or plain text"
    pairs = frozenset({("pod", "md"), ("pod", "txt")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "pod":
            raise ConversionFailed(f"unsupported source format: {src}")
        markdown = _pod_to_markdown(_read_text(source))
        if not markdown:
            raise ConversionFailed("POD document contains no text")
        if dst == "md":
            _write_text(target, markdown)
        elif dst == "txt":
            _write_text(target, _markdown_to_plain(markdown))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- RDoc ----------------------------------------------------------------

_RDOC_HEADING = re.compile(r"^(={1,6})\s+(.*?)\s*=*\s*$")
_RDOC_LINK_BRACED = re.compile(r"\{([^}]+)\}\[([^\]]+)\]")
_RDOC_LINK_BARE = re.compile(r"([A-Za-z0-9_.-]+)\[(https?://[^\]]+)\]")


def _rdoc_inline(text: str) -> str:
    value = re.sub(
        r"<(tt|code)>(.*?)</\1>",
        lambda match: "`" + match.group(2) + "`",
        text,
        flags=re.IGNORECASE,
    )
    value = re.sub(
        r"<(em|i)>(.*?)</\1>",
        lambda match: "*" + match.group(2) + "*",
        value,
        flags=re.IGNORECASE,
    )
    value = re.sub(
        r"<(b|strong)>(.*?)</\1>",
        lambda match: "**" + match.group(2) + "**",
        value,
        flags=re.IGNORECASE,
    )
    value = _RDOC_LINK_BRACED.sub(
        lambda match: f"[{match.group(1)}]({match.group(2)})", value
    )
    value = _RDOC_LINK_BARE.sub(
        lambda match: f"[{match.group(1)}]({match.group(2)})", value
    )
    value = re.sub(
        r"(?<!\w)\+([^+\n]+)\+(?!\w)",
        lambda match: "`" + match.group(1) + "`",
        value,
    )
    value = re.sub(
        r"(?<!\*)\*([^*\n]+)\*(?!\*)",
        lambda match: "**" + match.group(1) + "**",
        value,
    )
    value = re.sub(
        r"(?<!\w)_([^_\n]+)_(?!\w)",
        lambda match: "*" + match.group(1) + "*",
        value,
    )
    value = re.sub(r"\s*:nodoc:(?:\s+all)?", "", value)
    return value.replace(":doc:", "")


def _rdoc_to_markdown(text: str) -> str:
    lines = text.splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if stripped.startswith("=begin"):
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("=end"):
                index += 1
            index += 1
            continue
        if stripped.startswith("=end"):
            index += 1
            continue
        if stripped and raw.startswith(("  ", "\t")):
            code_lines: list[str] = []
            while index < len(lines):
                candidate = lines[index]
                if candidate.strip() and candidate.startswith(("  ", "\t")):
                    code_lines.append(candidate)
                    index += 1
                else:
                    break
            indent = min(len(line) - len(line.lstrip()) for line in code_lines)
            output.append("```")
            output.extend(
                line[indent:] if len(line) >= indent else "" for line in code_lines
            )
            output.append("```")
            continue
        if not stripped:
            output.append("")
            index += 1
            continue
        heading = _RDOC_HEADING.match(stripped)
        if heading:
            level = len(heading.group(1))
            title = _rdoc_inline(heading.group(2).strip().rstrip("=").strip())
            output.append("#" * level + " " + title)
            index += 1
            continue
        bullet = re.match(r"^\*\s+(.*)$", stripped)
        if bullet:
            output.append("- " + _rdoc_inline(bullet.group(1)))
            index += 1
            continue
        numbered = re.match(r"^#\s+(.*)$", stripped)
        if numbered:
            output.append("1. " + _rdoc_inline(numbered.group(1)))
            index += 1
            continue
        output.append(_rdoc_inline(stripped))
        index += 1
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(output)).strip()
    return result + "\n" if result else ""


class RdocConverter(Converter):
    name = "rdoc-convert"
    sources = frozenset({"rdoc"})
    targets = frozenset({"md", "txt"})
    cost = 3
    note = "Convert RDoc markup to Markdown or plain text"
    pairs = frozenset({("rdoc", "md"), ("rdoc", "txt")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src != "rdoc":
            raise ConversionFailed(f"unsupported source format: {src}")
        markdown = _rdoc_to_markdown(_read_text(source))
        if not markdown:
            raise ConversionFailed("RDoc document contains no text")
        if dst == "md":
            _write_text(target, markdown)
        elif dst == "txt":
            _write_text(target, _markdown_to_plain(markdown))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- PlantUML ------------------------------------------------------------

_PLANTUML_EDGE = re.compile(
    r"^\s*(?P<a>[\w.]+)(?:\s+as\s+\w+)?\s*(?P<arrow>--?>|->|\.\.>)\s*"
    r"(?P<b>[\w.]+)(?:\s*:\s*(?P<label>.*))?$"
)


def _parse_plantuml(text: str) -> dict[str, object]:
    lines = text.splitlines()
    diagram = "class"
    for line in lines[:3]:
        match = re.match(r"@start(\w+)", line.strip())
        if match:
            diagram = {"uml": "class"}.get(match.group(1), match.group(1))
            break
    participants: list[str] = []
    edges: list[dict[str, str]] = []
    for raw in lines:
        line = raw.strip()
        if re.match(r"@start\w+", line) or line == "@enduml" or not line:
            continue
        if line.startswith(("' ", "'", "/*", "*")):
            continue
        participant = re.match(r"(?:class|actor|interface|entity|participant)\s+([\w.]+)", line)
        if participant:
            participants.append(participant.group(1))
            continue
        match = _PLANTUML_EDGE.match(line)
        if match:
            edges.append({
                "source": match.group("a"),
                "target": match.group("b"),
                "label": (match.group("label") or "").strip(),
            })
    if not participants and not edges:
        raise ConversionFailed("no PlantUML participants or relations found")
    return {"format": "plantuml", "diagram": diagram, "participants": participants, "edges": edges}


def _write_plantuml(document: dict[str, object]) -> str:
    diagram = str(document.get("diagram", "class"))
    lines = [f"@{ 'start' + diagram}"]
    for item in document.get("participants", []):
        lines.append(f"class {item}")
    for edge in document.get("edges", []):
        assert isinstance(edge, dict)
        label = f" : {edge['label']}" if edge.get("label") else ""
        lines.append(f"{edge.get('source','')} --> {edge.get('target','')}{label}")
    lines.append("@enduml")
    return "\n".join(lines) + "\n"


class PlantumlConverter(Converter):
    name = "plantuml-convert"
    sources = frozenset({"plantuml", "json"})
    targets = frozenset({"plantuml", "json", "md", "txt"})
    cost = 3
    note = "Convert PlantUML diagrams to/from JSON, Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in ("plantuml", "json")
        for target in ("plantuml", "json", "md", "txt")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "plantuml":
            document = _parse_plantuml(_read_text(source))
        else:
            try:
                document = json.loads(_read_text(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        if dst == "plantuml":
            _write_text(target, _write_plantuml(document))
        elif dst == "json":
            _write_text(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        else:
            edges = document.get("edges", [])
            assert isinstance(edges, list)
            lines = [f"{e['source']} --> {e['target']}" + (f" : {e['label']}" if e.get("label") else "") for e in edges if isinstance(e, dict)]
            if dst == "md":
                lines = ["# PlantUML relations", ""] + [f"- {line}" for line in lines]
            _write_text(target, "\n".join(lines) + "\n")


for _converter in (
    MermaidConverter(), RstConverter(), OrgConverter(),
    AdocConverter(), MediawikiConverter(), TexConverter(),
    BbcodeConverter(), ManConverter(), TextileConverter(), CreoleConverter(),
    PodConverter(), RdocConverter(), PlantumlConverter(),
):
    register(_converter)


_DJOT_TARGETS = frozenset({"djot", "html", "md", "txt"})
_DJOT_SOURCES = frozenset({"djot", "md", "txt"})


def _djot_inline(text: str, as_html: bool) -> str:
    import html as html_mod

    escaped = html_mod.escape(text, quote=False) if as_html else text
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>" if as_html else r"`\1`", escaped)
    escaped = re.sub(r"\*([^*\n]+)\*", r"<strong>\1</strong>" if as_html else r"**\1**", escaped)
    escaped = re.sub(r"_([^_\n]+)_", r"<em>\1</em>" if as_html else r"*\1*", escaped)
    escaped = re.sub(r"\[([^\]\n]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>' if as_html else r"[\1](\2)", escaped)
    escaped = re.sub(r"\{[.#][^}\n]+\}", "", escaped)
    return escaped


def _parse_djot(text: str, as_html: bool) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    in_code = False
    in_div = False
    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            out.append("<pre><code>" if (as_html and in_code) else ("</code></pre>" if as_html else "```"))
            continue
        if in_code:
            out.append(str(line) if as_html else line)
            continue
        if stripped.startswith(":::"):
            in_div = not in_div
            if as_html:
                out.append("<div>" if in_div else "</div>")
            continue
        m = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if m:
            level = len(m.group(1))
            body = _djot_inline(m.group(2), as_html)
            out.append(f"<h{level}>{body}</h{level}>" if as_html else f"{m.group(1)} {body}")
            continue
        if stripped.startswith("> "):
            body = _djot_inline(stripped[2:], as_html)
            out.append(f"<blockquote>{body}</blockquote>" if as_html else f"> {body}")
            continue
        if re.match(r"^[-*]\s+", stripped):
            body = _djot_inline(re.sub(r"^[-*]\s+", "", stripped), as_html)
            out.append(f"<li>{body}</li>" if as_html else f"- {body}")
            continue
        if not stripped:
            continue
        body = _djot_inline(stripped, as_html)
        out.append(f"<p>{body}</p>" if as_html else body)
    if as_html and out and all(item.startswith("<li>") or item.startswith("<p>") for item in out):
        return "<ul>\n" + "\n".join(out) + "\n</ul>\n"
    return "\n".join(out) + "\n"


class DjotConverter(Converter):
    name = "djot-convert"
    sources = _DJOT_SOURCES
    targets = _DJOT_TARGETS
    cost = 3
    note = "Convert Djot lightweight markup to/from HTML, Markdown and plain text"
    pairs = frozenset(
        (source, target)
        for source in _DJOT_SOURCES
        for target in _DJOT_TARGETS
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        text = _read_text(source)
        if dst == "djot":
            _write_text(target, _parse_djot(text, as_html=False))
        elif dst == "html":
            _write_text(target, _parse_djot(text, as_html=True))
        else:
            _write_text(target, _parse_djot(text, as_html=False))


register(DjotConverter())


# ---------------------------------------------------------------------------
# Round 17: Gemini Gemtext markup
# ---------------------------------------------------------------------------

def _gemtext_to_markdown(text: str) -> str:
    lines: list[str] = []
    in_pre = False
    pre_buffer: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            if in_pre:
                lines.append("```")
                lines.extend(pre_buffer)
                pre_buffer = []
            else:
                lines.append("```")
            in_pre = not in_pre
            continue
        if in_pre:
            pre_buffer.append(line)
            continue
        if line.startswith("### "):
            lines.append("### " + line[4:])
        elif line.startswith("## "):
            lines.append("## " + line[3:])
        elif line.startswith("# "):
            lines.append("# " + line[2:])
        elif line.startswith("=>"):
            rest = line[2:].strip()
            url, _, label = rest.partition(" ")
            lines.append(f"[{label.strip() or url}]({url})" if label.strip() else f"<{url}>")
        elif line.startswith(">"):
            lines.append(line)
        elif line.startswith("* "):
            lines.append("- " + line[2:])
        else:
            lines.append(line)
    if in_pre:
        lines.extend(pre_buffer)
    return "\n".join(lines) + "\n"


def _gemtext_to_html(text: str) -> str:
    body: list[str] = []
    in_pre = False
    pre_buffer: list[str] = []
    in_list = False

    def _esc(value: str) -> str:
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            if in_pre:
                body.append("<pre><code>" + _esc("\n".join(pre_buffer)) + "</code></pre>")
                pre_buffer = []
            in_pre = not in_pre
            continue
        if in_pre:
            pre_buffer.append(line)
            continue
        if in_list and not line.startswith("* "):
            body.append("</ul>")
            in_list = False
        if line.startswith("### "):
            body.append(f"<h3>{_esc(line[4:].strip())}</h3>")
        elif line.startswith("## "):
            body.append(f"<h2>{_esc(line[3:].strip())}</h2>")
        elif line.startswith("# "):
            body.append(f"<h1>{_esc(line[2:].strip())}</h1>")
        elif line.startswith("=>"):
            rest = line[2:].strip()
            url, _, label = rest.partition(" ")
            label = _esc(label.strip()) or _esc(url)
            body.append(f'<p><a href="{_esc(url)}">{label}</a></p>')
        elif line.startswith(">"):
            body.append(f"<blockquote><p>{_esc(line[1:].strip())}</p></blockquote>")
        elif line.startswith("* "):
            if not in_list:
                body.append("<ul>")
                in_list = True
            body.append(f"<li>{_esc(line[2:].strip())}</li>")
        elif line.strip():
            body.append(f"<p>{_esc(line.strip())}</p>")
    if in_pre:
        body.append("<pre><code>" + _esc("\n".join(pre_buffer)) + "</code></pre>")
    if in_list:
        body.append("</ul>")
    return "\n".join(body) + "\n"


def _gemtext_to_text(text: str) -> str:
    lines: list[str] = []
    in_pre = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            in_pre = not in_pre
            continue
        if in_pre:
            lines.append(line)
            continue
        if line.startswith(("# ", "## ", "### ")):
            lines.append(line.lstrip("#").strip())
        elif line.startswith("=>"):
            rest = line[2:].strip()
            url, _, label = rest.partition(" ")
            lines.append(f"{label.strip()} ({url})" if label.strip() else url)
        elif line.startswith(">"):
            lines.append(line[1:].strip())
        elif line.startswith("* "):
            lines.append("- " + line[2:])
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


_LINK_MD = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")


def _markdown_to_gemtext(text: str) -> str:
    lines: list[str] = []
    in_code = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            lines.append("```")
            in_code = not in_code
            continue
        if in_code:
            lines.append(line)
            continue
        if line.startswith("### ") or line.startswith("## ") or line.startswith("# "):
            lines.append(line)
            continue
        if line.startswith("- ") or line.startswith("* "):
            lines.append("* " + line[2:])
            continue
        if line.startswith("> "):
            lines.append("> " + line[2:])
            continue
        link_match = _LINK_MD.search(line)
        if link_match and link_match.start() == 0:
            label, url = link_match.group(1), link_match.group(2)
            lines.append(f"=> {url} {label}".rstrip())
            continue
        lines.append(line)
    return "\n".join(lines) + "\n"


_GEMTEXT_SOURCES = frozenset({"gemtext", "md", "txt"})
_GEMTEXT_TARGETS = frozenset({"gemtext", "html", "md", "txt"})


class GemtextConverter(Converter):
    name = "gemtext-convert"
    sources = _GEMTEXT_SOURCES
    targets = _GEMTEXT_TARGETS
    cost = 2
    note = "Convert Gemini Gemtext markup to/from Markdown, HTML and plain text"
    pairs = frozenset(
        (source, target)
        for source in _GEMTEXT_SOURCES
        for target in _GEMTEXT_TARGETS
        if target != source
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src = ctx.source_ext(source)
        dst = ctx.target_ext(target)
        text = _read_text(source)
        if src == "gemtext":
            if dst == "md":
                _write_text(target, _gemtext_to_markdown(text))
            elif dst == "html":
                _write_text(target, _gemtext_to_html(text))
            elif dst == "txt":
                _write_text(target, _gemtext_to_text(text))
            else:
                raise ConversionFailed(f"unsupported Gemtext target: {dst}")
        elif dst == "gemtext":
            _write_text(target, _markdown_to_gemtext(text))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


register(GemtextConverter())
