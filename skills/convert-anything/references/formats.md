# Supported formats and options

The routing graph uses 105 canonical output formats and 29 registered converters.
Recognition accepts 1000+ input names: real extensions, codec names and ffmpeg
container names from `alias_data.py`. Every alias is normalized to a canonical
format before routing, and a canonical name always wins over an alias, so
`docm`, `avif` or `mka` are never rewritten into another format.

## Format groups

| Group | Formats |
| --- | --- |
| text | `txt` `md` `html` `xml` `json` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` |
| image | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` (output only) `xbm` |
| audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` |
| video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` |
| archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` plus directories (`dir`) |
| document | `docx` `docm` `dotx` `xlsx` `xlsm` `xltx` `pptx` `pptm` `potx` `odt` `ods` `odp` `epub` `rtf` `ipynb` `fb2` |
| subtitle | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` |

Aliases: `jpeg → jpg`, `tif → tiff`, `htm → html`, `yml → yaml`, `tgz → tar.gz`,
`tbz2 → tar.bz2`, `txz → tar.xz`, `aif → aiff`. Office/ODF/EPUB names
(`docx`, `xlsx`, `pptx`, `odt`, `ods`, `odp`, `epub`) are read as text/table
containers, not rendered documents; macro-enabled and template variants
(`docm`, `dotx`, `xlsm`, `xltx`, `pptm`, `potx`) use the same readers. RTF,
Jupyter notebooks and FB2 are also document sources. `.mts` is treated as text
(the TypeScript module extension); pass `--from ts` or `--from m2ts` for AVCHD
footage with that suffix. Formats are detected from the extension first and
magic bytes second; an explicit `--from` always wins.

## Registered converters

| Name | Direction | Engine |
| --- | --- | --- |
| text-transform | supported text pairs only (see below) | Python standard library |
| pillow-image | raster image → raster image / PDF | Pillow (format list follows the installed build) |
| ffmpeg-audio | audio → audio | ffmpeg |
| ffmpeg-video | video → video | ffmpeg |
| ffmpeg-extract-audio | video → audio | ffmpeg |
| ffmpeg-frame | video → image (frame or GIF) | ffmpeg |
| ffmpeg-image-to-video | image → video | ffmpeg |
| ffmpeg-waveform | audio → image | ffmpeg |
| ffmpeg-pdf-frame | PDF → image (fallback) | ffmpeg with a PDF demuxer; usually unavailable |
| pack-directory / extract-archive | directory ↔ zip/tar/tar.gz/tar.bz2/tar.xz | zipfile / tarfile |
| pack-7z / extract-7z | directory ↔ 7z | py7zr (optional) |
| gzip-file / gunzip-file | file ↔ gz | gzip |
| compress-file / decompress-file | file ↔ bz2 / xz | bz2 / lzma |
| compress-modern / decompress-modern | file ↔ zst / br | zstandard / brotli (optional) |
| document-text | DOCX/XLSX/PPTX/ODF/EPUB/RTF/ipynb/FB2 → txt/md/json | Python standard library |
| sheet-to-table | xlsx/xlsm/xltx/ods → csv/tsv | Python standard library |
| pdf-text | PDF → txt/md | pypdf (optional) |
| pdf-render | PDF → png/jpg/webp/bmp/tiff | pypdfium2 (optional) |
| text-to-image | text → image / SVG | Pillow |
| text-to-pdf | text → PDF | built-in PDF writer (Helvetica) + Pillow for CJK |
| image-to-ascii | image → text | Pillow |
| svg-rasterize | SVG → raster | resvg-py or CairoSVG (optional) |
| ocr-image-to-text | image → text | Tesseract (optional) |
| subtitle-convert | SRT/VTT/ASS/SSA/SBV/LRC/TTML ↔ each other, txt, md | Python standard library |

## Common routes

- `json → csv → yaml`: structured data reflow.
- `json ↔ jsonl`, `jsonl → csv`, `json ↔ toml`, `json ↔ yaml`: config/data reflow.
- `srt → ttml`, `ttml → vtt`: subtitle exchange including streaming TTML.
- `txt → zst / br` and back: modern single-file compression (optional deps).
- `png → xbm`, `png → eps`: Pillow image encoders (EPS is output-only; reading
  arbitrary PostScript needs Ghostscript, so no `eps → ...` route is advertised).
- `md → html`, `html → md`, `html → txt`.
- `txt → base64 / hex / url` and the reverse with `--from`.

**Text conversion boundaries.** `text-transform` does not treat every text
format as interchangeable; unimplemented pairs are rejected instead of writing
the source bytes under a new suffix. Supported pairs are: `txt`/`log`/`md`
interchange; `json` ↔ `yaml`, `json` ↔ `csv`/`tsv`, `json` ↔ `xml`,
`ini` ↔ `json`, `md` ↔ `html`, `html` → `txt`/`log`, and structured data
(`json`/`yaml`/`xml`/`csv`/`tsv`) → `txt`/`log`/`md`. Encoding targets
(`base64`/`hex`/`url`) are terminal: decode them first with `--from`, then
convert the contents. A plain `txt` → `json` request has no route by design —
wrap or parse the text explicitly instead.
- `md → pdf`, `txt → pdf`, `docx → txt → pdf`, `epub → txt → pdf`: A4 PDF output.
- `pdf → png / jpg / webp`: page rasterization, `-o page=N` for a later page.
- `png → jpg → webp → ico`: raster re-encoding.
- `heic → jpg`, `avif → png`, `jp2 → png`, `qoi → png`: modern image formats.
- `mp3 → wav → flac`: audio transcoding.
- `mp4 → mp3`, `mp4 → png`, `mp4 → gif`, `mp3 → png` (waveform).
- `png → mp4`: still image to a video clip.
- `folder → zip → tar.gz`: repack through a directory.
- `folder → 7z`, `folder → tar.bz2`, `folder → tar.xz`: additional archive targets.
- `file → gz / bz2 / xz → file`: byte-level compression wrappers.
- `pdf → txt`, `docx → txt`, `xlsx → json`, `epub → md`, `rtf → txt`,
  `ipynb → md`, `fb2 → txt`: text/table extraction.
- `xlsx → csv`, `ods → csv`: worksheet export, `-o sheet=NAME` or a 1-based index.
- `srt → vtt → srt`: subtitle round-trip without timing loss.
- `srt ↔ ass ↔ ssa ↔ sbv ↔ lrc`: subtitle format conversion; LRC has no end
  time, so timed outputs use the next cue start or a 3-second fallback.
- `png → tga / ppm / pgm / pbm`: lossless raster formats.
- `wav → ac3 / eac3 / m4b / caf / amr / wv / mka / tta`: additional audio formats.
- `mp4 → m4v / ts / m2ts / ogv / 3gp / vob / asf / f4v`: additional video containers.
- `svg → png`: rasterization via resvg-py or CairoSVG.

## Converter options

| Option | Applies to | Meaning |
| --- | --- | --- |
| `quality=N` | jpg, webp, avif, heic, PDF pages, text-to-image | Encoder quality, default 90 |
| `width=N` `height=N` `scale=N` | images, video, waveform, PDF pages, text wrapping | Resize, scale or wrap |
| `rotate=DEG` `grayscale=true` | images | Rotate or desaturate |
| `fps=N` `duration=SEC` | video, GIF | Frame rate / clip length |
| `time=SEC` `start=SEC` | frame extraction, audio extraction | Seek position |
| `bitrate=VALUE` `sample_rate=N` `channels=N` | audio | Encoder settings |
| `codec=NAME` | audio | Override the codec, e.g. `alac`, `libopus` |
| `vcodec=NAME` `acodec=NAME` | video | Override video/audio codecs |
| `crf=N` `no_audio=true` | video | Quality / drop audio track |
| `charset=STRING` | image-to-ascii | Grayscale character ramp |
| `lang=CODE` | OCR | Tesseract language |
| `root=NAME` | JSON → XML | Root element name |
| `dpi=N` | image → PDF, PDF → image | Resolution; PDF pages default to 150 |
| `lossless=true` | image → PDF | Flate instead of JPEG encoding |
| `page=N` | PDF → image | Page to rasterize, default 1 |
| `sheet=NAME` | xlsx/ods → csv/tsv | Worksheet name or 1-based index |
| `font_size=N` `margin=N` `leading=N` | text → image / PDF | Layout metrics |
| `font=PATH` | text → image | Force a specific TrueType font |
| `color=NAME` | audio → waveform | Waveform color, default white |
| `title=TEXT` | text → PDF | PDF metadata title |

Options are passed as repeated `-o KEY=VALUE` flags. Unknown options are ignored
by converters that do not use them.

## Cross-platform notes

- `ffmpeg`, `ffprobe` and `tesseract` are resolved from `PATH`, then from
  winget/Scoop/Chocolatey/Homebrew/distro locations. Override with
  `CONVERT_ANYTHING_FFMPEG`, `CONVERT_ANYTHING_FFPROBE` or
  `CONVERT_ANYTHING_TESSERACT` (absolute path).
- Fonts are discovered from the platform font directories; a CJK-capable face is
  preferred when the text contains CJK characters. `doctor` reports the selected
  font and whether CJK rendering is available.
- `formats` marks a format with `*` when the dependency needed to read or write
  it is missing; `doctor` prints the install command for the current platform.
- CLI output is forced to UTF-8 so non-ASCII paths work in `cmd.exe` and
  PowerShell.

## Limitations

- SVG rasterization needs resvg-py (or CairoSVG); OCR needs a system Tesseract
  binary; PDF text needs pypdf; PDF page rendering needs pypdfium2; 7z needs
  py7zr; HEIC/HEIF needs pillow-heif.
- Text → PDF writes selectable Latin-1 text with the built-in Helvetica font.
  Characters outside Latin-1 (CJK, emoji) are rendered as lossless page images;
  the conversion result carries a note explaining that the text is not
  selectable.
- `pdf → txt/md` reports a `no extractable text layer` note when the PDF is
  scanned; rasterize it with `pdf → png` and use OCR for those documents.
- Without pypdfium2, `pdf → image` falls back to rendering the extracted text
  (`pdf → txt → png`); the result carries a note because the page layout is not
  preserved.
- Image → video produces a silent clip. Audio cannot come from an image or text
  source, so `png → mp3` and `txt → mp3` are rejected at routing time with a
  "silent video" reason; use an audio or video input.
- A route that compresses and then decompresses the same bytes is rejected:
  gzip/bzip2/xz cannot change a format. Decompress first, then convert.
- Office/ODF/EPUB/RTF/notebook/FB2 extraction reads text and tables only; visual
  layout, images and formulas are not preserved. RTF parsing handles common
  control words and code pages, not embedded objects.
- Byte-level gzip routes are deliberately expensive so the router will not use
  them as a shortcut between media domains.
- Cross-domain conversions can be lossy; the CLI reports the chain used.
