# Supported formats and options

The routing graph uses 53 canonical output formats and 22 registered converters.
Recognition accepts 1000+ input names: real extensions, codec names and ffmpeg
container names from `alias_data.py`. Every alias is normalized to a canonical
format before routing.

## Format groups

| Group | Formats |
| --- | --- |
| text | `txt` `md` `html` `xml` `json` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` |
| image | `png` `jpg` `webp` `bmp` `gif` `tiff` `ico` `svg` `pdf` |
| audio | `mp3` `wav` `flac` `aac` `m4a` `ogg` `opus` `wma` `aiff` |
| video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` |
| archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` plus directories (`dir`) |
| document | `docx` `xlsx` `pptx` `odt` `epub` |
| subtitle | `srt` `vtt` |

Aliases: `jpeg → jpg`, `tif → tiff`, `htm → html`, `yml → yaml`, `tgz → tar.gz`,
`tbz2 → tar.bz2`, `txz → tar.xz`, `aif → aiff`. Office/ODF/EPUB
names (`docx`, `xlsx`, `pptx`, `odt`, `ods`, `odp`, `epub`) normalize to document
formats and are read as text/table containers, not rendered documents. Formats
are detected from the extension first and magic bytes second.

## Registered converters

| Name | Direction | Engine |
| --- | --- | --- |
| text-transform | text ↔ text | Python standard library |
| pillow-image | raster image → raster image / PDF | Pillow |
| ffmpeg-audio | audio → audio | ffmpeg |
| ffmpeg-video | video → video | ffmpeg |
| ffmpeg-extract-audio | video → audio | ffmpeg |
| ffmpeg-frame | video → image (frame or GIF) | ffmpeg |
| ffmpeg-image-to-video | image → video | ffmpeg |
| ffmpeg-waveform | audio → image | ffmpeg |
| ffmpeg-pdf-frame | PDF → image | ffmpeg build dependent |
| pack-directory / extract-archive | directory ↔ zip/tar/tar.gz/tar.bz2/tar.xz | zipfile / tarfile |
| pack-7z / extract-7z | directory ↔ 7z | py7zr (optional) |
| gzip-file / gunzip-file | file ↔ gz | gzip |
| document-text | DOCX/XLSX/PPTX/ODF/EPUB → txt/md/json | Python standard library |
| pdf-text | PDF → txt/md | pypdf (optional) |
| text-to-image | text → image / SVG | Pillow |
| image-to-ascii | image → text | Pillow |
| svg-rasterize | SVG → raster | resvg-py or CairoSVG (optional) |
| ocr-image-to-text | image → text | Tesseract (optional) |
| subtitle-convert | SRT ↔ WebVTT / txt / md | Python standard library |

## Common routes

- `json → csv → yaml`: structured data reflow.
- `md → html`, `html → md`, `html → txt`.
- `txt → base64 / hex / url` and the reverse with `--from`.
- `txt → png → pdf`: text rendering, then PDF wrapping.
- `png → jpg → webp → ico`: raster re-encoding.
- `mp3 → wav → flac`: audio transcoding.
- `mp4 → mp3`, `mp4 → png`, `mp4 → gif`, `mp3 → png` (waveform).
- `png → mp4`: still image to a video clip.
- `folder → zip → tar.gz`: repack through a directory.
- `folder → 7z`, `folder → tar.bz2`, `folder → tar.xz`: additional archive targets.
- `file → gz → file`: byte-level compression wrapper.
- `pdf → txt`, `docx → txt`, `xlsx → json`, `epub → md`: text/table extraction.
- `srt → vtt → srt`: subtitle round-trip without timing loss.
- `svg → png`: rasterization via resvg-py or CairoSVG.

## Converter options

| Option | Applies to | Meaning |
| --- | --- | --- |
| `quality=N` | jpg, webp, text-to-image | Encoder quality, default 90 |
| `width=N` `height=N` `scale=N` | images, video, waveform | Resize or scale |
| `rotate=DEG` `grayscale=true` | images | Rotate or desaturate |
| `fps=N` `duration=SEC` | video, GIF | Frame rate / clip length |
| `time=SEC` `start=SEC` | frame extraction, audio extraction | Seek position |
| `bitrate=VALUE` `sample_rate=N` `channels=N` | audio | Encoder settings |
| `crf=N` `no_audio=true` | video | Quality / drop audio track |
| `charset=STRING` | image-to-ascii | Grayscale character ramp |
| `lang=CODE` | OCR | Tesseract language |
| `root=NAME` | JSON → XML | Root element name |
| `dpi=N` | image → PDF | PDF resolution |

Options are passed as repeated `-o KEY=VALUE` flags. Unknown options are ignored
by converters that do not use them.

## Limitations

- SVG rasterization needs resvg-py (or CairoSVG); OCR needs a system Tesseract
  binary; PDF text extraction needs pypdf; 7z needs py7zr.
- PDF rasterization depends on the ffmpeg build having a PDF decoder.
- Office/ODF/EPUB extraction reads text and tables only; visual layout, images
  and formulas are not preserved.
- Byte-level gzip routes are deliberately expensive so the router will not use
  them as a shortcut between media domains.
- Cross-domain conversions can be lossy; the CLI reports the chain used.
