# Detailed workflows

## 1. Single-file conversion

1. Verify the input exists: `probe <input> --json`.
2. Check the route: `route <src_fmt> <dst_fmt>`.
3. Convert:
   `convert <input> <output> -o KEY=VALUE`.
4. Verify: `probe <output> --json`; for text, read a few lines; for media,
   confirm `media` metadata exists; for archives, list entries.

Select `--to` explicitly when the output path has no extension. The CLI rejects
an output extension that disagrees with `--to`. Pass `--from` when the file
suffix is missing, wrong or ambiguous (`.mts` is read as text, not AVCHD video):
the routed format, not the file name, drives the converter.

## 2. Batch conversion

Use `batch <input_dir> <output_dir> --to <fmt> [-r] [-o KEY=VALUE] [--fail-fast]`.
Relative paths are preserved inside the output directory. Every file is
attempted independently: `--json` returns `{"converted", "failed", "results",
"failures"}`, and the command exits non-zero when any file failed. Report the
failed paths and the completed outputs together; `--fail-fast` restores
stop-at-first-error behaviour.

## 3. Audio and video

- Extract audio: `convert clip.mp4 song.mp3 -o bitrate=192k`.
- Extract one frame: `convert clip.mp4 frame.png -o time=1.5`.
- Render a GIF: `convert clip.mp4 clip.gif -o duration=2 -o fps=12`.
- Waveform image: `convert song.mp3 wave.png -o width=1400 -o height=400`.
- Resize video: `convert input.mkv output.mp4 -o width=1280 -o crf=23`.
- Still image to clip: `convert poster.png intro.mp4 -o duration=5 -o fps=25`.
- Additional audio targets: `ac3`, `eac3`, `m4b`, `caf`, `amr`, `wv`.
- Additional video targets: `m4v`, `ts`, `ogv`, `3gp`, `vob`.

ffmpeg must be on PATH. Missing ffmpeg produces a dependency error, not a
partial file.

## 4. Text, data and documents

- `convert data.json data.csv`, then `convert data.csv data.yaml`.
- `convert page.html page.md` or `convert notes.md notes.html`.
- `convert article.txt article.pdf` renders text to PNG before wrapping PDF.
- Decoding: `convert secret.base64 plain.txt --from base64`.
- XML bridge: `convert data.json data.xml -o root=catalog`.
- Extract text: `convert report.pdf report.txt`, `convert slides.pptx slides.md`,
  `convert sheet.xlsx sheet.json`, `convert book.epub book.txt`,
  `convert notes.rtf notes.txt`, `convert analysis.ipynb analysis.md`,
  `convert novel.fb2 novel.txt`. These read text and tables; they do not
  preserve visual layout.
- Subtitles: `convert captions.srt captions.vtt` and the reverse. ASS/SSA, SBV
  and LRC are also accepted: `convert captions.srt captions.ass`,
  `convert captions.ass captions.sbv`, `convert captions.sbv captions.lrc`.

## 5. Archives

- `convert folder project.zip` packs a directory.
- `convert project.zip extracted` extracts into a directory.
- `convert project.zip project.tar.gz` unpacks then repacks.
- `convert folder project.7z`, `convert folder project.tar.bz2` and
  `convert folder project.tar.xz` use the additional archive targets; 7z needs
  py7zr, the tar variants use the standard library.
- `convert report.txt report.txt.gz` compresses a single file; note the `.gz`
  suffix. `bz2` and `xz` work the same way. The extractor reverses each format.

Extraction validates member paths and refuses entries outside the destination.

## 6. Failure handling

| Symptom | Action |
| --- | --- |
| `Missing dependency 'ffmpeg'` | Run `doctor`, install ffmpeg, ensure it is on PATH |
| `Missing dependency 'pypdf'`, `'py7zr'`, `'resvg_py'`, `'cairosvg'` or `'tesseract'` | Run `doctor` and relay the install hint for that optional backend |
| `No conversion route from X to Y` | Run `route X Y --include-unavailable` and `formats`; suggest a reachable target |
| `ffmpeg failed: ...` | Relay the last lines of captured stderr; check input integrity or codec availability |
| `note: PDF has no extractable text layer` | Scanned PDF: rasterize with `pdf → png`, then OCR or read the image |
| `No subtitle cues parsed` | Confirm the subtitle format; pass the matching `--from` |
| `Output already exists` | Ask before adding `--overwrite` |
| `Output extension does not match target format` | Correct the extension or pass a matching `--to` |
| Empty or corrupt output | Re-run with `--verbose`, inspect each chain step |

## 7. Verification standard

A conversion is complete only when the output exists, is non-empty, and its
format probe matches the requested format. For lossy chains, state the
intermediate formats in the final report.
