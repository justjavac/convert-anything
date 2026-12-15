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


for _converter in (
    MermaidConverter(), RstConverter(), OrgConverter(),
    AdocConverter(), MediawikiConverter(), TexConverter(),
):
    register(_converter)
