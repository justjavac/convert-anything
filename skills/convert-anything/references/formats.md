# Supported formats and options

The routing graph uses 165 canonical output formats and 83 registered converters.
Recognition accepts 1000+ input names: real extensions, codec names and ffmpeg
container names from `alias_data.py`. Every alias is normalized to a canonical
format before routing, and a canonical name always wins over an alias, so
`docm`, `avif` or `mka` are never rewritten into another format.

## Format groups

| Group | Formats |
| --- | --- |
| text | `txt` `md` `html` `xml` `json` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` |
| image | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` (output only) `xbm` |
| audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` |
| video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` |
| archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` plus directories (`dir`) |
| document | `docx` `docm` `dotx` `xlsx` `xlsm` `xltx` `pptx` `pptm` `potx` `odt` `ods` `odp` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` |
| subtitle | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` |
| geospatial | `gpx` `kml` `geojson` `wkt` `osm` |
| structured | `rss` `atom` `sitemap` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` |
| bio | `fasta` `fastq` `bed` `gff` `genbank` `pdb` `sam` `newick` |
| markup | `rst` `org` `adoc` `mediawiki` `tex` |
| ops | `syslog` `accesslog` `hosts` |
| ml | `arff` `libsvm` |
| mesh | `obj` `stl` `ply` `off` |
| citation | `bib` `ris` |
| serialization | `cbor` `msgpack` `bson` |
| config | `crontab` `fstab` `ldif` `desktop` |
| telemetry | `prometheus` `pcap` |
| chemistry | `sdf` |

Aliases: `jpeg → jpg`, `tif → tiff`, `htm → html`, `yml → yaml`, `tgz → tar.gz`,
`tbz2 → tar.bz2`, `txz → tar.xz`, `aif → aiff`, `latex → tex`,
`asciidoc → adoc`, `bibtex → bib`, `mol → sdf`, `nwk → newick`,
`prom → prometheus`, `cron → crontab`, `mpk → msgpack`. Office/ODF/EPUB names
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
| subtitle-convert | SRT/VTT/ASS/SSA/SBV/LRC/TTML/SubViewer/SAMI ↔ each other, txt, md | Python standard library |
| plist-convert | plist ↔ json/yaml | plistlib |
| properties-convert | properties ↔ json/yaml/ini | Python standard library |
| ics-convert | iCalendar VEVENT ↔ json/csv/md | Python standard library |
| vcf-convert | vCard ↔ json/csv | Python standard library |
| gpx-convert | GPX waypoints/tracks ↔ json/csv | xml.etree |
| sqlite-convert | SQLite tables ↔ json/csv | sqlite3 |
| email-convert | eml ↔ json/txt/md | email |
| mbox-convert | mbox ↔ json/csv/txt | mailbox |
| kml-convert | KML ↔ json/csv/geojson | xml.etree |
| geojson-convert | GeoJSON ↔ json/csv/wkt | json |
| wkt-convert | WKT ↔ json/csv | Python standard library |
| feed-convert | RSS/Atom → json/csv/md | xml.etree |
| sitemap-convert | sitemap → json/csv/txt | xml.etree |
| har-convert | HAR → json/csv/md | json |
| junit-convert | JUnit XML → json/csv/md | xml.etree |
| dot-convert | Graphviz DOT ↔ json/csv | Python standard library |
| dotenv-convert | .env ↔ json/yaml/ini | Python standard library |
| mermaid-convert | Mermaid flowchart ↔ Graphviz DOT | Python standard library |
| fasta-convert | FASTA ↔ json/csv/tsv; FASTQ/GenBank → FASTA | Python standard library |
| fastq-convert | FASTQ ↔ json/csv/tsv (quality preserved) | Python standard library |
| bed-convert | BED ↔ GFF/json/csv/tsv | Python standard library |
| gff-convert | GFF/GTF ↔ BED/json/csv/tsv | Python standard library |
| genbank-convert | GenBank ↔ FASTA/json/csv/tsv | Python standard library |
| qif-convert | QIF ↔ json/csv/tsv; OFX → QIF | Python standard library |
| ofx-convert | OFX ↔ json/csv/tsv; QIF → OFX | xml.etree |
| rst-convert | RST ↔ Markdown/Org/txt | Python standard library |
| org-convert | Org-mode ↔ Markdown/RST/txt | Python standard library |
| syslog-convert | syslog ↔ json/csv/tsv | Python standard library |
| accesslog-convert | Apache/Nginx combined log ↔ json/csv/tsv | Python standard library |
| hosts-convert | hosts file ↔ json/csv/tsv | Python standard library |
| arff-convert | Weka ARFF ↔ json/csv/tsv; LIBSVM → ARFF | Python standard library |
| libsvm-convert | LIBSVM ↔ json/csv/tsv; ARFF → LIBSVM | Python standard library |
| mesh-convert | OBJ/STL/PLY/OFF ↔ json/csv via vertices/faces | Python standard library |
| patch-convert | unified diff ↔ json/csv/tsv | Python standard library |
| bib-convert | BibTeX ↔ RIS/JSON/CSV/TSV | Python standard library |
| ris-convert | RIS ↔ BibTeX/JSON/CSV/TSV | Python standard library |
| cbor-convert | CBOR ↔ JSON | Python standard library |
| msgpack-convert | MessagePack ↔ JSON | Python standard library |
| bson-convert | BSON documents ↔ JSON | Python standard library |
| pdb-convert | PDB atom records ↔ JSON/CSV/TSV | Python standard library |
| sam-convert | SAM alignments ↔ JSON/CSV/TSV | Python standard library |
| newick-convert | Newick trees ↔ JSON | Python standard library |
| crontab-convert | crontab ↔ JSON/CSV/TSV | Python standard library |
| fstab-convert | fstab ↔ JSON/CSV/TSV | Python standard library |
| ldif-convert | LDIF ↔ JSON/CSV/TSV | Python standard library |
| desktop-convert | .desktop entries ↔ JSON/CSV/TSV | Python standard library |
| adoc-convert | AsciiDoc ↔ Markdown/txt | Python standard library |
| mediawiki-convert | MediaWiki wikitext ↔ Markdown/txt | Python standard library |
| tex-convert | LaTeX ↔ Markdown/txt | Python standard library |
| prometheus-convert | Prometheus metrics ↔ JSON/CSV/TSV | Python standard library |
| pcap-convert | classic PCAP → JSON/CSV/TSV packet summaries | Python standard library |
| mt940-convert | MT940 statements ↔ JSON/CSV/TSV; MT940 → QIF | Python standard library |
| sdf-convert | MDL MOL/SDF (V2000) ↔ JSON/CSV/TSV | Python standard library |
| osm-convert | OSM XML ↔ GeoJSON/JSON/CSV/TSV | xml.etree |

## Common routes

- `json → csv → yaml`: structured data reflow.
- `json ↔ jsonl`, `jsonl → csv`, `json ↔ toml`, `json ↔ yaml`: config/data reflow.
- `srt → ttml`, `ttml → vtt`: subtitle exchange including streaming TTML.
- `srt → sub / smi` and back: SubViewer and SAMI subtitles for legacy players.
- `json ↔ plist` (`-o binary=1` for a binary plist), `json ↔ properties`:
  application configuration exchange.
- `ics → json/csv/md`, `vcf → json/csv`, `gpx → json/csv`:
  calendar, contact and GPS data extraction.
- `sqlite → json/csv` (`-o table=NAME` to pick a table): database export.
- `eml → json/md`, `mbox → json/csv/txt`: mailbox extraction.
- `kml → geojson`, `geojson → wkt`, `wkt → csv`: map geometry exchange.
- `rss → md`, `atom → csv`, `sitemap.xml → json`: feed and site-index extraction.
  A generic `.xml` suffix is refined from content when it contains a sitemap,
  JUnit report or other identifiable structured document.
- `har → csv`, `junit → md`: browser network traces and CI test reports.
- `dot → json → dot`, `dotenv ↔ json/yaml/ini`: graph and configuration exchange.
- `fasta ↔ json/csv`, `fastq ↔ json/tsv`, `genbank → fasta`: sequence records;
  `bed ↔ gff` converts between BED 0-based intervals and GFF 1-based features.
- `qif ↔ ofx/json/csv`, `ofx ↔ json/csv`: personal-finance transaction exchange.
- `mermaid ↔ dot` keeps the flowchart direction (`rankdir`/`flowchart LR`).
- `rst ↔ md ↔ org`: structural markup conversion (headings, emphasis, code).
- `syslog → json/csv`, `access.log → json`, `hosts → json/csv`: operations data.
- `arff ↔ json/csv`, `libsvm → json/csv`, `arff → libsvm`: dataset exchange.
- `obj → ply/off/stl`, `stl → obj`, `mesh → json/csv`: 3D mesh round-trip.
- `patch → json/csv`, `json → patch`: unified diff inspection and rebuild.
- `bib ↔ ris/json/csv`, `ris ↔ json/csv`: bibliography exchange.
- `cbor ↔ json`, `msgpack ↔ json`, `bson ↔ json`: binary serialization payloads.
- `pdb → json/csv`, `sam → json/csv`, `newick ↔ json`: protein structures,
  alignments and phylogenetic trees.
- `crontab ↔ json`, `fstab ↔ json`, `ldif ↔ json`, `desktop ↔ json`:
  system configuration inspection and regeneration.
- `adoc ↔ md`, `mediawiki ↔ md`, `tex ↔ md`: lightweight markup and LaTeX.
- `prometheus → json/csv`, `pcap → json/csv`: metrics and packet capture summaries.
- `mt940 → json/csv/qif`, `sdf ↔ json/csv`, `osm ↔ geojson/json`: bank
  statements, chemical structures and OpenStreetMap data.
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
| `binary=true` | json/yaml → plist | Emit a binary property list instead of XML |
| `table=NAME` | sqlite → json/csv | Select one table for export |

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
- Application formats are structural conversions: iCalendar/vCard styling,
  GPX extensions, mail client metadata and SQLite indexes/constraints are not
  preserved. SQLite export reads at most 10,000 rows per table; email and mbox
  extraction keeps headers and the first plain-text (or stripped HTML) body.
- SubViewer and SAMI cues use the next cue start (or a 3-second fallback) when
  the source has no explicit end time; SAMI `&nbsp;` markers close a cue.
- KML/GeoJSON conversion normalizes geometries to their first coordinate;
  KML output always emits a Point for each row. Arc attributes, styles and
  non-Point GeoJSON geometries are not round-tripped losslessly.
- Feed/JUnit/HAR extraction keeps the fields listed in the converter table;
  feed bodies are HTML-stripped and HAR output summarizes requests rather than
  preserving the full archive (use `har → json` for an intact copy).
- Graphviz DOT parsing recognizes simple `a -> b` edges and quoted or bare
  node identifiers with `label=` attributes; layout and styling are dropped.
- FASTA/GenBank sequences are uppercased and wrapped at 60 characters on
  output; FASTA has no quality scores, so `fasta → fastq` synthesizes `I` and
  records a warning. BED→GFF shifts 0-based starts to 1-based and GFF→BED
  reverses it; only the standard BED/GFF columns are round-tripped.
- QIF/OFX conversion keeps date, amount, payee and memo; OFX `TRNTYPE` is stored
  as `transactionType`, not as a QIF account type. QIF output defaults to
  `!Type:Bank`. Splits, categories and account balances are not preserved.
- Mermaid↔DOT covers flowchart/graph edges and `rankdir`; sequence, class and
  state diagrams are detected but reduced to their edge list. RST/Org↔Markdown
  conversion is structural (headings, emphasis, fenced code), not a full
  reStructuredText or Org parser.
- Syslog keeps RFC 3164/5424 priority, facility, severity, host, tag and PID;
  messages without a `<PRI>` marker are preserved as plain text. Access logs
  parse the Apache/Nginx combined format; hosts files keep address + names.
- ARFF keeps relation, attribute declarations and `@DATA` rows (`?` maps to
  null); numeric CSV/TSV data infers REAL attributes. LIBSVM stores sparse
  `index:value` features; features are flattened to `f<index>` columns for
  tabular output.
- Mesh converters handle ASCII OBJ/PLY/STL and OFF only (binary STL/PLY are
  rejected). Meshes normalize to vertices + face index lists; normals, UVs,
  materials and PLY extra properties are not preserved. STL requires triangle
  faces. Use `mesh → csv` for a `kind,a,b,c` row per vertex/face.
- Unified diffs keep file headers, hunk ranges and line marks; extended headers
  (`index`, `new file`, `diff`) are dropped. Round-trip preserves the hunks.
- BibTeX and RIS share a `type`/`key`/`fields` entry model; comments, `@string`
  macros and non-standard fields are normalized or dropped, and RIS records have
  no citation key so a key is generated when writing BibTeX. Binary codecs map
  byte strings through `{"$bytes": "<base64>"}` in JSON; non-string map keys
  become strings, and BSON datetime/decimal128 values are reduced to integers or
  rejected.
- PDB conversion keeps ATOM/HETATM coordinates, residue, chain, occupancy and
  B-factor; headers, models, CONECT records and secondary structure are dropped.
  SAM keeps the 11 mandatory columns plus optional tag strings and ignores
  header lines. Newick keeps node names, branch lengths and topology; comments
  and support values without names are dropped.
- Crontab conversion models user crontabs (5 schedule fields + command) and
  `@macro` jobs plus environment assignments; comments are dropped and system
  crontabs with a user column are not distinguished. fstab requires
  device/mountpoint/fstype/options and pads missing dump/pass fields. LDIF
  keeps `dn` and multi-valued attributes; URL-valued attributes are rejected.
  `.desktop` conversion keeps section/key/value text and requires
  `[Desktop Entry]`.
- AsciiDoc, MediaWiki and LaTeX conversion is structural (headings, emphasis,
  lists, links, code blocks); templates, macros, tables and arbitrary LaTeX
  packages are not interpreted. Prometheus keeps HELP/TYPE metadata, labels,
  values and timestamps; exemplars and histograms are stored as samples. PCAP
  decoding summarizes classic libpcap packets (Ethernet/raw IP, IPv4/IPv6,
  TCP/UDP/ICMP, ARP) and does not preserve payload bytes; pcapng is not parsed.
- MT940 conversion keeps statement reference/account, transaction dates,
  signed amounts, type, reference and `:86:` details; balances are synthesized
  when writing. SDF supports V2000 only (V3000 is rejected) and keeps title,
  atoms, bonds and `> <FIELD>` data fields. OSM conversion handles nodes, ways
  and relations; ways become LineStrings in GeoJSON, and relation geometry is
  preserved only in JSON/OSM output.
- Python 3.10 needs the `tomli` package for TOML reads; Python 3.11+ uses
  the standard-library `tomllib`.
- Cross-domain conversions can be lossy; the CLI reports the chain used.
