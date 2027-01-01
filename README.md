# convert-anything

<p align="center">
  <b>English</b> ·
  <a href="docs/README.zh-CN.md">简体中文</a> ·
  <a href="docs/README.zh-TW.md">繁體中文</a> ·
  <a href="docs/README.ja.md">日本語</a> ·
  <a href="docs/README.fr.md">Français</a> ·
  <a href="docs/README.de.md">Deutsch</a> ·
  <a href="docs/README.it.md">Italiano</a> ·
  <a href="docs/README.es.md">Español</a>
</p>

<p align="center"><b>Any format → any format. A format-conversion Skill for AI Agents.</b></p>

<p align="center">Recognizes <b>2,089 formats, extensions and container names</b> across text, images, audio, video and archives, and routes them into 546 canonical output formats via 397 converters. Runs locally; nothing is uploaded.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/format-conversion-cover-dark.svg">
    <img src="docs/assets/format-conversion-cover-light.svg" alt="Any input to any output: 2,089 recognized formats flow into one local convert-anything Skill and emerge as 546 verified output formats; install with npx skills add justjavac/convert-anything">
  </picture>
</p>

## Give this prompt to your AI first

> Please install the convert-anything skill into the current Agent's skills directory: if `install.py` is present in the workspace, run `python install.py --json`; otherwise run `npx skills add justjavac/convert-anything`. Then run `<skill>/scripts/convert.py doctor` to verify the installation and report the install path and result to me.

Once installed, just speak naturally:

> Convert `./assets/logo.svg` to a 512×512 PNG with a transparent background.

> Extract the voice from `interview.mp4` as a 192 kbps mp3, then generate a waveform image.

> Convert every CSV in `data/` to JSON, preserving the original subdirectory structure.

> Can `report.md` become a PDF? If not, tell me which intermediate formats would be used.

No command syntax, parameters or format aliases to memorize. The Agent detects the input, plans the conversion chain, executes it and verifies the result.

## What it does

- **Any-to-any conversion**: text/data, images, audio, video and archives, automatically chaining intermediate formats when needed.
- **Recognition scope**: 2,089 recognizable input format names (extensions, codec names, container formats and aliases, including ffmpeg demuxer names); the router keeps 546 canonical output formats executed by 397 converters, with 14,392 direct conversion pairs and 284,601 of 297,570 ordered format pairs (95.6%) routable through multi-step chains.
- **Cross-domain bridges**: text → image / SVG / PDF (selectable Latin text); PDF → image; image → ASCII / optional OCR; video → audio / frame / GIF; audio → waveform; directory ↔ archive.

| Domain | Representative capabilities |
| --- | --- |
| Media & images | Pillow raster formats (including AVIF, HEIC, JPEG 2000 and QOI), SVG rasterization, PDF page rendering, ffmpeg audio/video transcoding, frame extraction, waveforms, GIF, ASCII and optional OCR |
| Documents & office | Real text extraction from PDF, DOCX/XLSX/PPTX, ODF, EPUB, RTF, notebooks, FB2 and legacy Office binaries; macro and template variants; worksheets → CSV/TSV; subtitle round-trips |
| Data & interchange | JSON/CSV/YAML/TOML/XML, SQLite/plist/properties, CBOR/MessagePack/BSON/pickle, IDL and wire payloads (proto, Thrift, HOCON, Sieve, JSON-RPC, XML-RPC, SSE, JSON-LD; plus EDI X12/EDIFACT, HL7 v2, XBRL and TaskPaper) |
| Domain-specific | GIS (KML/GeoJSON/WKT/WKB/GeoHash), bio (FASTA/GenBank/PDB), finance (QIF/OFX/MT940/Ledger), config and telemetry, chemistry, 3D meshes, citations, playlists, fonts, games, web archives, Gemtext, Vowpal Wabbit, VASP POSCAR, GeoPackage, binary container metadata (PE/COFF, ELF, Mach-O, WebAssembly, Java class, DICOM, CAB and DMG), TopoJSON, Maven POM, Apache .htaccess and .strings/.webloc/.url shortcuts, MIDI scores, Radiance HDR, KTX2 and Aseprite assets, LZ4/CHM/DjVu containers, Avro/Parquet/SAS/SPSS datasets, Shapefile/KMZ maps, LAS/PCD point clouds, BAM alignments, IPFIX/sFlow telemetry, nftables rules and Android DEX headers, HDF5/MAT/RData/NetCDF/DuckDB/Arrow/ORC/mzML datasets, Python bytecode, RAR/Snappy/VHD/QCOW2 containers, PKCS#12 key stores, STEP/IGES/Blender CAD, OpenEXR images, OPA Rego policies and Ninja build files |
| Reliability | Cross-platform (Windows/macOS/Linux), magic-byte sniffing, UTF-8 I/O, clear distinction between unsupported formats, missing dependencies and encoding failures |

The complete list of 546 canonical output formats appears below; every converter and option is documented in [references/formats.md](skills/convert-anything/references/formats.md).

---

<details>
<summary><b>The rest is for readers who want implementation details; regular users can stop here</b></summary>

## Installation

The Skill ships a complete Python runtime (`scripts/convert_anything/`). After
`npx skills add`, it works without installing this project with pip. The core
external dependencies are Pillow and ffmpeg; SVG rasterization needs resvg-py
(or CairoSVG), PDF text needs pypdf, PDF page rendering needs pypdfium2, 7z
needs py7zr, HEIC/HEIF needs pillow-heif and OCR needs Tesseract. Missing
dependencies are reported by `doctor` with platform-specific install commands.

```bash
npx skills add justjavac/convert-anything
```

A cross-platform installer is also provided at the repository root:

```bash
python install.py                            # auto-detect the Agent, project scope
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # also pip install the optional extras
python install.py --json                     # structured output for Agents
```

Supported Agents: `workbuddy`, `claude-code`, `codex`, `cursor`. Use `--target`
for any other Agent. Default directories: `.workbuddy-ai/skills/`,
`.claude/skills/`, `.codex/skills/`, `.agents/skills/`.

Skill package:

| File | Purpose |
| --- | --- |
| `SKILL.md` | Triggers, natural-language workflow, rules and error handling |
| `references/formats.md` | Format list, cross-domain bridges and converter options |
| `references/workflows.md` | Recipes for single files, batches, media and archives |
| `scripts/convert.py` | Self-contained wrapper that loads the bundled runtime |
| `scripts/convert_anything/` | Runtime copy so a standalone skill install works |

Skills use progressive loading: the Agent sees only `SKILL.md` metadata first,
loads the body on trigger, and reads `references/` only when specific formats or
recipes are needed.

## Platform support

The skill runs on Windows, macOS and Linux with Python 3.10+; every path, font
and subprocess call is platform-aware.

| Concern | Behaviour |
| --- | --- |
| Binary discovery | `ffmpeg`, `ffprobe` and `tesseract` are looked up in `PATH`, then in winget/Scoop/Chocolatey/Homebrew/distro locations. Override with `CONVERT_ANYTHING_FFMPEG`, `CONVERT_ANYTHING_FFPROBE` or `CONVERT_ANYTHING_TESSERACT` (absolute path). |
| Fonts | System font directories are scanned (`%WINDIR%\Fonts`, `/System/Library/Fonts`, `/usr/share/fonts`, user font folders). A CJK-capable face is preferred automatically when the text contains CJK characters; `-o font=/path/to/font.ttf` forces one. |
| Text encoding | Output is UTF-8; CLI stdout/stderr are reconfigured to UTF-8 so non-ASCII paths survive `cmd.exe` and PowerShell. |
| Install hints | `doctor` prints the command for the current platform (`winget`, `brew`, `apt`), never a single hard-coded OS. |
| Optional codecs | AVIF, JPEG 2000, QOI, PCX, SGI, DDS, ICNS and HEIC appear only when the installed Pillow build (plus pillow-heif) can actually encode them, so no route is advertised that would fail at runtime. |

## Agent workflow

1. **Detect**: confirm the input path and format, using magic-byte sniffing when the extension is ambiguous.
2. **Route**: query the shortest converter chain from `SOURCE` to `TARGET`, chaining intermediate formats when needed.
3. **Convert**: run the chain with quality, size, bitrate, duration and other options.
4. **Verify**: re-read the output, confirm it is non-empty and correctly formatted, then report the path, chain and any lossy step.

## Canonical output formats

| Category | Canonical formats |
| --- | --- |
| Text / data | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Image | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| Video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2`, directories |
| Binary containers | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc` (metadata, input only) |
| Document | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` `djvu` |
| Subtitle | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Geospatial | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` `gpkg` `shp` `kmz` |
| Structured | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| Bio / sequence | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| Finance | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Markup / diagram | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| Operations | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Machine learning | `arff` `libsvm` `npy` `npz` `vw` |
| 3D mesh | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` `dxf` `las` `pcd` `step` `iges` `blend` |
| Citation | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Serialization | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Config | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| Telemetry | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| Chemistry | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| Games | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Web archive | `mhtml` `warc` `arc` `http` |
| Crypto | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| Playlist | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| Font | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` `psf` `pfb` `pfa` |

2,089 input names (canonical formats plus aliases such as `jpeg`, `tif`, `mk3d`,
`apng`, `flac`, `docx`, `bashrc`, `h265`, `matroska`) normalize to these canonical
formats before routing. This accepts a wide range of real format names without
expanding the routing graph uncontrollably. A canonical name always wins over an
alias, so `docm`, `avif` or `mka` keep their own identity.

Codec-level output is available as options rather than formats: `-o codec=alac`
for audio, `-o vcodec=libx265 -o acodec=aac` for video, and
`-o lossless=true` for a Flate-compressed image → PDF.

## Under the hood

```bash
python -m pip install -e .
python -m convert_anything doctor
```

```bash
python -m convert_anything convert report.md report.html
python -m convert_anything convert notes.md notes.pdf -o font_size=12
python -m convert_anything convert slides.pdf page.png -o page=2 -o dpi=200
python -m convert_anything convert book.xlsx sheet.csv -o sheet=Data
python -m convert_anything convert input.mp4 output.mp3 -o bitrate=192k
python -m convert_anything convert photo.png photo.jpg -o width=1200 -o quality=85
python -m convert_anything batch ./in ./out --to webp --recursive
python -m convert_anything route txt pdf
python -m convert_anything probe sample.mp4
```

| Command | Purpose |
| --- | --- |
| `convert INPUT OUTPUT` | Convert; supports `-f/--from`, `-t/--to`, `-o KEY=VALUE`, `--overwrite`, `--verbose`, `--json` |
| `probe INPUT` | Inspect format, size and ffprobe/Pillow metadata |
| `route SOURCE TARGET` | Print the converter chain |
| `formats` | List canonical formats and engines |
| `doctor` | Check dependencies; report `formats` / `aliases` / `converters` counts |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | Batch conversion, `-r` for recursive |

Python API:

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## Extending

Subclass `Converter`, declare source/target selectors (a single format like
`"mp3"` or a whole group like `"@image"`), cost and dependencies, implement
`run()` and register it. The router picks it up automatically:

```python
from pathlib import Path
from convert_anything.converters.base import Converter, ConvertContext, register

class MyConverter(Converter):
    name = "my-converter"
    sources = frozenset({"txt"})
    targets = frozenset({"myfmt"})
    cost = 5

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

register(MyConverter())
```

Add input aliases in `convert_anything/alias_data.py`; after changing runtime
code, sync the bundled copy. See [AGENTS.md](AGENTS.md) for conventions.

## Tests and limitations

```bash
python -m unittest discover -s tests -v
```

322 end-to-end tests cover text/data conversion, Markdown/HTML, text
rendering, image conversion and ASCII output, modern image formats (AVIF, JPEG
2000, QOI, PCX, SGI, DDS, ICNS, HEIC), audio/video conversion (when ffmpeg is
available), document/PDF text extraction, worksheet → CSV export, PDF page
rendering, text → PDF (selectable Latin text and rasterized CJK), subtitle
round-trips, archive and single-file compression round-trips (including 7z, bz2
and xz), SVG rasterization, routing guards, custom converters, font discovery
and the CLI.

- Cross-domain conversions use intermediate formats and may be lossy (for example `video → ASCII` keeps only luminance structure).
- 2,089 is the number of unique recognizable input format names (canonical formats, extensions, codec names, container names and aliases); actual decoding depends on Pillow / ffmpeg / optional dependencies. `formats` marks formats whose dependency is missing with `*`.
- SVG rasterization uses resvg-py (or CairoSVG); OCR requires Tesseract; PDF page rendering uses pypdfium2 and PDF text uses pypdf.
- Text → PDF writes selectable Latin-1 text with the built-in Helvetica font; text outside that encoding (CJK, emoji) is rendered as lossless page images and reported in the conversion notes.
- 7z support uses py7zr; HEIC/HEIF uses pillow-heif; Office/ODF/EPUB/RTF/notebook/FB2 text extraction uses the standard library and does not preserve visual layout.
- LRC has no end timestamps; converting LRC to timed formats uses the next cue start or a 3-second fallback.
- No speech synthesis or recognition models are included; archive extraction rejects path traversal and never executes archived files.

</details>

## License

[MIT](LICENSE)
