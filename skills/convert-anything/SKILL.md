---
name: convert-anything
description: "An agent skill for local format conversion: given a natural-language request, probe the input, choose the cheapest converter chain, run the conversion and verify the output across text, image, audio, video, archive, document and subtitle formats. This skill should be used when asked to convert, transcode, extract text, pack or inspect files, or to determine which format conversions are supported."
agent_created: true
license: MIT
---

# Convert Anything

## Purpose

Serve as the agent-facing entry point for local format conversion. An agent
loads this skill and handles a natural-language request end to end: inspect the
input, plan a converter chain, execute it with the bundled local engine and
verify the result. The CLI is an implementation detail, not the product.

The engine recognizes 1000+ input format names (extensions, codec names and
ffmpeg containers) and routes them through 77 canonical output formats using 24
registered converters. It composes them cheapest-first, so `txt → PDF` becomes
`txt → PNG → PDF` automatically. Nothing is uploaded and no model generates
content.

The skill is self-contained: `scripts/convert_anything/` holds the complete
runtime. It works after `npx skills add` without the source repository or a
separate pip install of this project. Pillow and ffmpeg are the core external
dependencies; SVG rasterization (resvg-py or CairoSVG), PDF text (pypdf), 7z
(py7zr) and OCR (Tesseract) are optional and reported by `doctor`.

## Installation

Install from the repository root with the provided cross-platform script:

```bash
python install.py                          # auto-detect agent, project scope
python install.py --agent claude-code --global
python install.py --target ./skills/convert-anything --force
python install.py --json                   # machine-readable result
```

The equivalent `npx skills add` form is:

```bash
npx -y skills@latest add <repository-url> --skill convert-anything --agent <agent> --copy
```

After either method, run `python <installed>/scripts/convert.py doctor` to
verify Pillow and ffmpeg availability.

### Prompt for a user who has not installed the skill yet

> 请把 convert-anything skill 安装到当前 Agent 的 skills 目录：若工作区有 `install.py` 就运行 `python install.py --json`，否则运行 `npx skills add justjavac/convert-anything`，然后执行 `<skill>/scripts/convert.py doctor` 自检，并把安装路径与结果告诉我。

This prompt is for the user, not a step of the conversion workflow: when the
skill is already loaded, skip installation and start with `probe`.

## When to use

- A user asks to convert one file or a whole directory into another format.
- A user asks to transcode, resize, extract a frame or audio track, render text
  as an image, or pack/unpack archives.
- A user asks to extract text from PDF, DOCX/XLSX/PPTX, ODF, EPUB, RTF, Jupyter
  notebooks or FB2, convert SRT ↔ WebVTT / ASS / SSA / SBV / LRC subtitles, or
  use 7z / tar.bz2 / tar.xz / bz2 / xz archives.
- A user asks which conversions are possible, or whether the machine is ready.

Do not use for semantic generation such as speech synthesis, translation or
summarization. Use OCR only when a local Tesseract binary is available.

## Example requests

Treat all of the following as triggers for this skill:

- "把 `logo.svg` 转成 512×512 的 PNG，背景透明。"
- "把 `interview.mp4` 的人声抽成 192k 的 mp3，再给我一张波形图。"
- "把 `data/` 里所有 CSV 转成 JSON，保留子目录。"
- "`report.md` 能变成 PDF 吗？告诉我中间格式。"
- "检查这台机器能不能做 webm → mp4，缺什么就给我安装命令。"
- "把 `project.zip` 解压到 `./out`，再打包成 tar.gz 或 7z。"
- "把 `report.pdf` 和 `slides.pptx` 里的文字抽成纯文本。"
- "把 `clip.srt` 转成 WebVTT 或 ASS，保留时间轴。"
- "把 `photo.png` 转成 TGA / PPM，把 `song.wav` 转成 AC3 或 M4B。"

Do not ask the user to remember command syntax or format aliases. Translate the
request into engine calls internally and report the outcome in plain language.

## Agent workflow

1. **Clarify**: confirm the input path and the requested output. Refuse an
   ambiguous request instead of guessing a format. Ask before overwriting an
   existing output.
2. **Probe**: inspect the input with `probe` when its format is uncertain. An
   explicit `--from` overrides extension and magic-byte sniffing.
3. **Plan**: inspect the chain with `route SOURCE TARGET`. Expect multiple
   steps; explain them when the user asks how the conversion works.
4. **Execute**: run `convert` with `-o KEY=VALUE` options for quality, size,
   bitrate, duration and similar parameters. Use `batch` for directories; it
   attempts every file, reports per-file failures and exits non-zero if any
   failed. Relay both the failures and the outputs already written.
5. **Verify**: probe the output, confirm it is non-empty and matches the target
   format. Spot-check text content or media metadata.
6. **Report**: state the output path, the chain used and any lossy intermediate
   step. Classify failures: `UnsupportedConversion` → show reachable targets;
   `MissingDependency` → run `doctor` and relay its install hint;
   `ConversionFailed` → relay the captured tool error.

## Engine invocation

Commands run from anywhere once the skill is installed. The wrapper loads the
bundled runtime automatically and forwards arguments to the CLI. Set
`CONVERT_ANYTHING_DEV=1` only when working from the source repository:

```bash
python skills/convert-anything/scripts/convert.py probe input.mp4 --json
python skills/convert-anything/scripts/convert.py route mp4 mp3
python skills/convert-anything/scripts/convert.py convert input.mp4 output.mp3 -o bitrate=192k
python skills/convert-anything/scripts/convert.py batch ./in ./out --to webp -r
python skills/convert-anything/scripts/convert.py doctor --json
```

Equivalent module form: `python -m convert_anything <command> ...`.

## Rules

- Never claim success without checking the output file.
- Never write a file with the requested extension but unrelated content.
- Keep text output UTF-8 and preserve Unicode characters.
- Treat archives as untrusted data: the extractor rejects path traversal;
  never execute extracted files.
- Use `--json` when another program consumes the result.
- Prefer explicit `--to` when the output path has no extension.
- Prefer explicit `--from` when the suffix is missing, wrong or ambiguous; the
  routed format drives the converter, not the file name. `.mts` is read as text
  (TypeScript module), so AVCHD footage needs `--from ts`.
- A `PDF has no extractable text layer` note means the PDF is scanned: rasterize
  it for OCR. `No subtitle cues parsed` is an error: pass the correct format.
- Keep engine commands internal unless the user asks for reproducibility.

## Reference material

- [formats.md](references/formats.md) — formats, cross-domain bridges and converter options.
- [workflows.md](references/workflows.md) — detailed recipes, failure handling and verification.

## Bundled script

- [scripts/convert.py](scripts/convert.py) — self-contained wrapper that forwards
  arguments to the bundled `convert_anything.cli`.
- `scripts/convert_anything/` — complete runtime copy, kept in sync with the
  repository package so `npx skills add` installs a working skill.
