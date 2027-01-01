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

The engine recognizes 2,089 input format names (extensions, codec names,
container names and aliases) and routes them through 546 canonical output
formats using 397 registered converters, exposing 14,392 direct conversion pairs
and 284,601 routable format pairs. It composes them cheapest-first, so `docx → PDF`
becomes `docx → txt → PDF` automatically. Nothing is uploaded and no model
generates content.

The skill is self-contained: `scripts/convert_anything/` holds the complete
runtime. It works after `npx skills add` without the source repository or a
separate pip install of this project. Pillow and ffmpeg are the core external
dependencies; SVG rasterization (resvg-py or CairoSVG), PDF text (pypdf), PDF
page rendering (pypdfium2), 7z (py7zr), HEIC/HEIF (pillow-heif) and OCR
(Tesseract) are optional and reported by `doctor`.

The runtime is cross-platform: Windows, macOS and Linux. Binaries are resolved
from `PATH` and from the usual winget/Scoop/Chocolatey/Homebrew locations,
system fonts are discovered automatically (with CJK preference), and all CLI
output is UTF-8.

## Installation

Install from the repository root with the provided cross-platform script:

```bash
python install.py                          # auto-detect agent, project scope
python install.py --agent claude-code --global
python install.py --target ./skills/convert-anything --force
python install.py --with-deps              # also pip install the optional extras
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
  as an image or PDF, or pack/unpack archives.
- A user asks to render PDF pages as images, export a worksheet to CSV/TSV, or
  convert HEIC/AVIF/JPEG 2000 photos.
- A user asks to extract text from PDF, DOCX/XLSX/PPTX (including macro-enabled
  and template variants), ODF (ODT/ODS/ODP), EPUB, RTF, Jupyter notebooks or
  FB2,   convert SRT ↔ WebVTT / ASS / SSA / SBV / LRC / TTML / SubViewer / SAMI
  subtitles (WebVTT timestamps allow zero hours to be omitted independently
  on either side of the arrow), export SQLite tables, iCalendar events,
  vCard contacts, GPX tracks, emails and mbox mailboxes to JSON/CSV, convert
  plist and Java properties, normalize KML/GeoJSON/WKT map geometry, extract
  RSS/Atom feeds,
  sitemaps, HAR traces or JUnit reports, and convert Graphviz DOT or `.env`
  configuration, Mermaid diagrams, reStructuredText/Org-mode, FASTA/FASTQ
  sequences, BED/GFF/GenBank annotations and QIF/OFX transactions, parse
  syslog/access logs and hosts files, convert ARFF/LIBSVM datasets and
  OBJ/STL/PLY/OFF meshes, inspect unified diffs, exchange BibTeX/RIS references,
  encode/decode CBOR/MessagePack/BSON payloads, inspect PDB/SAM/Newick bio
  records, parse crontab/fstab/LDIF/.desktop files, convert AsciiDoc/MediaWiki/
  LaTeX markup, Prometheus metrics, PCAP captures, MT940 statements, MDL SDF
  molecules and OpenStreetMap XML, convert JSONC/JSON5 or Protocol Buffers text
  (pbtxt), parse systemd units, SSH configs, DNS zones, logfmt logs, InfluxDB
  line protocol, Ledger journals, CAMT.053 statements, GTF annotations, XYZ
  coordinates, G-code, chess PGN and Go SGF records, TCX/NMEA GPS tracks, OPML
  outlines, MHTML/WARC web archives, BBCode and roff man pages, convert Windows
  Registry exports, PEM/DER certificates, StatsD/Graphite metrics, CEF/LTSV
  logs, FIX messages, Beancount journals, MOL2 molecules, Clustal/Stockholm
  alignments, PCAPNG captures, Textile/Creole/POD markup, or M3U/PLS/XSPF
  playlists and CUE sheets, convert Dockerfiles, pkg-config, X resources,
  WireGuard configs, robots.txt, Apache/Nginx error logs, W3C extended logs,
  NetFlow v5 exports, nmap XML scans, NumPy arrays, WIG tracks, PHYLIP
  alignments, CML molecules, GEDCOM genealogies, gettext PO catalogs, SPDX
  documents, RDoc markup, S-expressions, bencode data and JWT tokens,
  convert HCL/Terraform, nginx, Apache httpd, git config, Makefile, Debian
  control, netrc, resolv.conf and sysctl configs, OpenSSH public keys and
  known_hosts entries, QRadar LEEF, Zeek TSV and Snort/Suricata alerts, NEXUS
  and mmCIF structures, SMILES molecules, EDN, GML graphs and RDF N-Triples,
  convert office documents and spreadsheets (OOXML macro/template/show
  variants, Word/Excel/PowerPoint 97-2003 binaries, flat ODF, WordprocessingML,
  SpreadsheetML, XPS, OFD, SYLK, DIF, DBF, Gnumeric, Visio VSDX, draw.io and
  Outlook MSG), extract text from MOBI/AZW3 e-books, Apple Mail EMLX messages
  and AbiWord ABW documents, repackage TTF/OTF fonts as WOFF, extract TTC
  collections, read BDF bitmap fonts or AFM font metrics and read font metadata, exchange CSL JSON,
  MEDLINE/NBIB, EndNote and MODS citations, convert PAF/GFA/EMBL bio records,
  N-Quads/Turtle RDF, JSON5/Hjson/UBJSON payloads, MDL MOL and AutoDock PDBQT
  molecules, chess FEN/EPD positions, SMIL playlists, ASX/WPL playlists,
  USF/MPL2/MicroDVD/SCC captions, 3MF, glTF 2.0, COLLADA and AMF meshes,
  XPM/PSD images, MP2/AU audio, MPG video, Unix compress (.Z) and Debian .deb
  packages, ODF graphics and templates (ODG/FODG/OTT/OTS/OTP), TAP test results,
  IGC flight logs, KDL documents, logrotate configs and AFM font metrics,
  CUR/FLI images, GSM/Voc audio, M1V/M2V video, JAR/APK/Wheel packages,
  DocBook/PostScript text, SARIF/Gherkin records, GROMACS/PQR structures,
  HAProxy/dnsmasq configs, RON data, UCI move lists and NPZ archives,
  uu/ASCII85/quoted-printable encodings, EditorConfig, gitattributes/gitmodules,
  Debian interfaces, raw HTTP/1.x messages, OpenAPI/Swagger and GraphQL SDL,
  CITATION.cff, OBO ontologies, phyloXML trees, InChI identifiers, bridge PBN,
  Linux audit and Loki logs, PHP serialize and netstring payloads, Winamp B4S
  playlists, yEnc/XXencode encodings, Git mailmap, CODEOWNERS, dockerignore,
  Netplan, Caddyfile, JSON Schema, WSDL, PLINK PED/BIM, InChIKey, chess perft,
  ECS events, Windows Sysmon XML, SQL INSERT dumps, FontForge SFD, JWE tokens,
  StarWriter SXW documents, newline-delimited GeoJSON, Base32/Base85 encodings,
  protobuf/Thrift IDL, HOCON and Sieve configs, JSON-RPC/XML-RPC/SSE/JSON-LD
  wire payloads, WKB geometries, GeoHash codes, binary glTF 2.0, pickle opcode
  streams, PKCS#10 CSRs, OpenPGP armor, MPD playlists, X11 PCF/WOFF2 fonts and
  JATS article XML, parse NCBI AGP assemblies, BLAT PSL alignments, ABIF
  chromatograms, BAI2 bank statements, NACHA ACH files, PKCS#7/CMS and X.509 CRL
  containers, PSF/PFB/PFA fonts, Unix passwd, os-release and Procfile configs,
  Windows Event Log XML exports, CycloneDX SBOMs and Djot markup, exchange JSPF
  playlists and read FITS/DCX/BLP/GBR images, parse EDI X12, UN/EDIFACT, HL7 v2
  and XBRL/iXBRL interchanges, TaskPaper task lists, Gemtext capsules, Vowpal
  Wabbit examples, UCSC AXT/chain alignments, VASP POSCAR structures, htpasswd,
  apt sources, pip requirements, NFS exports, iptables-save, dmesg and strace
  logs, Unix group files and OGC GeoPackages, inspect PE/COFF, ELF, Mach-O,
  WebAssembly and Java class binaries, Windows .lnk shortcuts, DICOM file
  meta information, SWF animations, JPEG XL containers, GIMP XCF images,
  Stata datasets, DMG trailers and CAB cabinets, convert TopoJSON to GeoJSON,
  read Maven POM coordinates, Apache .htaccess rules, Apple .strings tables
  and .webloc/.url shortcuts, inspect MIDI files, Radiance HDR/KTX2/Aseprite
  assets, LZ4/CHM/DjVu containers, Avro/Parquet/SAS/SPSS datasets, ESRI
  Shapefiles and KMZ archives, LAS/PCD point clouds, BAM alignments, IPFIX/sFlow
  exports, nftables rulesets and Android DEX headers, inspect HDF5/MAT/RData/
  NetCDF/DuckDB/Arrow/ORC/mzML datasets, Python bytecode, RAR/Snappy/VHD/QCOW2
  containers, PKCS#12 key stores, STEP/IGES/Blender CAD, OpenEXR images, OPA
  Rego policies and Ninja build files, or use 7z / tar.bz2 /
  tar.xz / ar / cpio / bz2 / xz / lzma / lzip / zst / br archives.
- A user asks which conversions are possible, or whether the machine is ready.

Do not use for semantic generation such as speech synthesis, translation or
summarization. Use OCR only when a local Tesseract binary is available.

## Example requests

Treat all of the following as triggers for this skill:

- "把 `logo.svg` 转成 512×512 的 PNG，背景透明。"
- "把 `interview.mp4` 的人声抽成 192k 的 mp3，再给我一张波形图。"
- "把 `data/` 里所有 CSV 转成 JSON，保留子目录。"
- "`report.md` 能变成 PDF 吗？要能选中文字。"
- "把 `report.pdf` 第 2 页导出成 200dpi 的 PNG。"
- "把 `book.xlsx` 的第二个工作表导成 CSV。"
- "检查这台机器能不能做 webm → mp4，缺什么就给我安装命令。"
- "把 `project.zip` 解压到 `./out`，再打包成 tar.gz 或 7z。"
- "把 `report.pdf` 和 `slides.pptx` 里的文字抽成纯文本。"
- "把 `clip.srt` 转成 WebVTT 或 ASS，保留时间轴。"
- "把 `events.ics` 和 `contacts.vcf` 导成 CSV，把 `track.gpx` 导成 JSON。"
- "把 `app.db` 的 people 表导成 CSV，把 `inbox.mbox` 导成 JSON。"
- "把 `Settings.plist` 转成 JSON，把 `app.properties` 转成 YAML。"
- "把 `places.kml` 转成 GeoJSON，把 `trace.har` 的请求导成 CSV。"
- "把 `sitemap.xml` 里的网址导成 TXT，把 `results.xml` 的失败用例列出来。"
- "把 `graph.gv` 转成 JSON，把 `.env` 转成 YAML。"
- "把 `flow.mmd` 转成 DOT，把 `README.rst` 转成 Markdown。"
- "把 `reads.fastq` 转成 JSON，把 `regions.gff` 转成 BED 或 CSV。"
- "把 `ledger.qif` 转成 OFX，把 `statement.ofx` 的交易导成表格。"
- "把 `auth.log` 的 syslog 条目导成 CSV，把 `hosts` 文件转成 JSON。"
- "把 `train.arff` 转成 CSV，把 `model.libsvm` 的特征导成表格。"
- "把 `part.obj` 转成 PLY 或 STL，把 `fix.patch` 的改动导成 JSON。"
- "把 `refs.bib` 转成 RIS 或 JSON，把 `payload.cbor` 解成 JSON。"
- "把 `atom.pdb` 或 `reads.sam` 导成表格，把 `tree.nwk` 转成 JSON。"
- "把 `crontab`、`fstab` 或 `users.ldif` 转成 JSON，把 `app.desktop` 转成 JSON。"
- "把 `doc.adoc`、`notes.tex` 或 `wiki.mediawiki` 转成 Markdown。"
- "把 `metrics.prometheus` 导成 CSV，把 `traffic.pcap` 的抓包摘要导成 JSON。"
- "把 `statement.mt940` 转成 QIF，把 `molecule.sdf` 转成 JSON，把 `map.osm` 转成 GeoJSON。"
- "把 `tsconfig.jsonc` 或 `model.pbtxt` 转成标准 JSON，把 `app.service` 和 `config.ssh` 转成 JSON。"
- "把 `example.zone` 的 DNS 记录导成 CSV，把 `journal.ledger` 转成 JSON，把 `statement.xml` 的 CAMT 记录转成 MT940。"
- "把 `run.tcx` 转成 GPX，把 `track.nmea` 导成 JSON，把 `game.pgn` 或 `game.sgf` 转成 JSON。"
- "把 `page.mhtml` 抽成 Markdown，把 `capture.warc` 的记录导成 JSON，把 `post.bbcode` 转成 Markdown。"
- "把 `demo.reg` 转成 JSON，把 `cert.pem` 转成 DER 或 JSON，把 `events.cef` 和 `access.ltsv` 导成 CSV。"
- "把 `metrics.statsd` 或 `metrics.graphite` 导成 JSON，把 `order.fix` 的 FIX 字段导成 JSON。"
- "把 `journal.beancount` 转成 JSON，把 `methane.mol2` 转成 SDF，把 `alignment.aln` 或 `.sto` 转成 JSON。"
- "把 `capture.pcapng` 的抓包摘要导成 JSON，把 `page.textile`、`page.creole` 或 `Module.pod` 转成 Markdown。"
- "把 `list.m3u` 转成 PLS 或 JSON，把 `album.cue` 转成 JSON 表格。"
- "把 `app.Dockerfile`、`theme.Xresources`、`libfoo.pc` 或 `wg0.wireguard` 转成 JSON，把 `robots.txt` 导成结构化规则。"
- "把 `error.errorlog`、`iis.w3clog`、`flows.netflow` 或 `scan.nmap` 导成 JSON/CSV。"
- "把 `capture.psd` 或 `icon.xpm` 转成 PNG，把 `voice.wav` 转成 MP2 或 AU，把 `clip.mp4` 转成 MPG。"
- "把 `pkg.deb` 的信息导成 JSON，把 `log.txt` 压成 `.Z`，把 `diagram.odg`、`template.ots` 或 `flat.fodg` 转成文本/CSV。"
- "把 `movie.microdvd` 转成 SRT，把 `results.tap` 转成 JSON/Markdown，把 `flight.igc` 转成 GPX/KML，把 `config.kdl` 或 `logrotate.conf` 转成 JSON，把 `font.afm` 转成 JSON。"
- "把 `model.dae` 或 `part.amf` 转成 OBJ/STL。"
- "把 `cursor.cur` 或 `clip.fli` 转成 PNG，把 `voice.wav` 转成 GSM 或 Voc，把 `clip.mp4` 转成 M1V/M2V。"
- "把 `app.jar`、`app.apk` 或 `pkg.whl` 的清单和文件列表导成 JSON，把 `guide.docbook` 或 `sheet.ps` 的文字抽出来。"
- "把 `report.sarif` 或 `login.feature` 导成表格，把 `sys.gro`/`mol.pqr` 结构、`haproxy.cfg`/`dnsmasq.conf` 配置、`config.ron`、`game.uci` 和 `arrays.npz` 转成 JSON/CSV。"
- "把 `weights.npy` 转成 JSON/CSV，把 `track.wig`、`tree.phylip` 或 `family.gedcom` 导成 JSON。"
- "把 `molecule.cml` 转成 XYZ，把 `messages.po`、`package.spdx`、`ast.sexp`、`torrent.bencode` 或 `token.jwt` 转成 JSON，把 `README.rdoc` 转成 Markdown。"
- "把 `main.tf`、`nginx.conf`、`httpd.conf`、`.gitconfig` 或 `Makefile` 转成 JSON，把 `control` 或 `sysctl.conf` 转成 JSON/CSV。"
- "把 `id_ed25519.pub` 和 `known_hosts` 导成 JSON，把 `events.leef`、Zeek `conn.log` 或 `alert.snort` 导成 JSON/CSV。"
- "把 `tree.nexus`、`1abc.cif`、`mols.smiles`、`config.edn`、`graph.gml` 或 `data.nt` 转成 JSON/CSV。"
- "把 `template.dotm`、`show.ppsx` 或 `budget.xltm` 里的文字和表格导出来，把 `report.fodt` 或 `sales.spreadsheetml` 转成 JSON。"
- "把 `contract.ofd`、`report.xps` 或 `process.vsdx` 的文字抽出来，把 `mail.msg` 的正文和附件信息导成 JSON。"
- "把 `table.csv` 转成 SYLK、DIF、DBF 或 Gnumeric，把 `flow.drawio` 转成 JSON 再还原。"
- "把 `book.mobi` 或 `book.azw3` 的正文和书名导成 Markdown，把 `mail.emlx` 的邮件头导成 JSON。"
- "把 `demo.ttf` 转成 WOFF，或读取 `demo.otf` 的字体家族、字重和字形数量。"
- "把 `refs.nbib`、`refs.enw` 或 `refs.mods` 转成 BibTeX / CSL JSON，把 `aln.paf`、`graph.gfa` 或 `seq.embl` 导成 JSON/FASTA。"
- "把 `data.nq` 或 `data.ttl` 转成 N-Triples，把 `list.asx`、`list.wpl` 转成 M3U，把 `sub.scc` 转成 SRT/VTT。"
- "把 `photo.png` 转成 AVIF / TGA / PPM，把 `song.wav` 转成 AC3 或 M4B。"
- "把 `legacy.doc`、`book.xls` 或 `slides.ppt` 的文字和表格导出来，把 `archive.ar` 或 `archive.cpio` 解包。"
- "把 `data.json5`、`config.hjson` 或 `payload.ubjson` 转成标准 JSON，把 `model.3mf` 或 `scene.gltf` 转成 OBJ/STL。"
- "把 `ligand.mol` 转成 SDF/JSON，把 `dock.pdbqt` 转成 JSON，把 `position.fen` 转成 EPD，把 `clip.smil` 转成 M3U，把 `subs.usf` 转成 SRT。"
- "从 `collection.ttc` 里提取一个 TTF/OTF，或读取 `font.bdf` 的字形数据；用 lzip 压缩或解压单个文件。"
- "把 `icon.im` 或 `picture.msp` 转成 PNG，把 `song.wav` 转成 ALAC 或 G722，把 `clip.mp4` 转成 H.261/H.263。"
- "把 `disk.iso` 的卷信息或 `pkg.egg` 的清单和依赖导成 JSON，把 `chart.odc` 的图表数据导成 CSV，把 `master.odm` 的文字抽出来。"
- "把 `results.testng` 或 `results.nunit` 的测试用例导成表格，把 `track.bedgraph` 或 `align.maf` 转成 JSON，把 `mol.gjf` 转成 XYZ/JSON。"
- "把 `sudoers` 规则、`squid.conf` 指令或 `journal` 导出条目转成 JSON/CSV，把 `data.arc` 的记录或 `key.jwk` 的密钥信息导成 JSON/表格。"
- "把 `song.wav` 转成 Speex，把 `clip.mp4` 转成 H.264/HEVC 裸流，把 `pkg.rpm` 的包信息导成 JSON。"
- "把 `coverage.xml`、`results.trx`、`results.xunit`、`checkstyle.xml`、`pmd.xml`、`coverage.lcov` 或 `clover.xml` 的测试/覆盖率结果导成表格。"
- "把 `genes.gff3` 或 `pairs.bedpe` 转成 JSON/CSV，把 `.gitignore`、`.npmrc`、`CMakeLists.txt` 或 `deploy.yaml` 的配置转成 JSON。"
- "把 `trace.json` 的 OpenTelemetry 跨度或 `app.log` 的 GELF 日志导成表格，把 `flow.puml` 的 PlantUML 图导成 JSON/Markdown。"
- "把 `notes.txt` 编成 uuencode / ASCII85 / quoted-printable 再还原，把 `.editorconfig`、`.gitattributes`、`.gitmodules` 或 `interfaces` 转成 JSON。"
- "把 `request.http` 的 HTTP 请求导成 JSON，把 `openapi.yaml` 的接口列表或 `schema.graphql` 的类型导成 CSV/Markdown。"
- "把 `CITATION.cff` 的引用信息、`go.obo` 的本体词条或 `tree.phyloxml` 的进化树导成 JSON/CSV。"
- "把 `benzene.inchi` 的分子式与层信息导成表格，把 `board.pbn` 的桥牌牌局导成 JSON。"
- "把 `list.m3u` 转成 `list.b4s` 播放列表，或读取 `list.b4s` 的条目。"
- "把 `audit.log` 的 auditd 事件或 `streams.loki` 的日志流导成表格，把 `data.phpser` 与 `msg.netstring` 解成 JSON。"
- "把 `note.txt` 编成 yEnc / XXencode 再还原，把 `.mailmap`、`CODEOWNERS`、`.dockerignore`、`Caddyfile` 或 Netplan 配置转成 JSON。"
- "把 `schema.jsonschema` 的属性或 `service.wsdl` 的操作导成表格，把 `family.ped`、`markers.bim` 或 `benzene.inchikey` 转成 JSON/CSV。"
- "把 `perft.txt` 的节点数、`event.ecs` 或 `sysmon.xml` 的事件导成表格，把 `dump.sql` 的 INSERT 数据转成 JSON/CSV。"
- "把 `font.sfd` 的字体元数据、`token.jwe` 的头部、`doc.sxw` 的正文或 `points.geojsonl` 的要素导成 JSON/Markdown。"
- "把 `notes.txt` 编成 Base32 / Base85 再还原，把 `api.proto`、`demo.thrift` 的定义或 `app.hocon`、`filter.sieve` 导成 JSON/CSV。"
- "把 `rpc.jsonrpc`、`call.xmlrpc`、`stream.sse` 或 `graph.jsonld` 导成表格，把 `point.wkb` 与 `place.geohash` 互转。"
- "把 `scene.glb` 的节点、`obj.pickle` 的操作码、`request.csr` 的主题或 `message.pgp` 的数据包导成 JSON，把 `list.mpd` 转成 M3U，读取 `font.pcf`/`font.woff2` 字体头或 `article.jats` 论文正文。"
- "把 `assembly.agp`、`aln.psl` 或 `events.winlog` 导成表格，把 `trace.ab1` 转成 FASTA/FASTQ，把 `statement.bai2` 和 `batch.nacha` 导成 JSON/CSV，把 `cms.pkcs7` 或 `revoked.crl` 的元数据导成 JSON。"
- "把 `po850.x12`、`invoice.edi` 或 `adt.hl7` 导成 JSON/CSV，把 `facts.xbrl` 的 XBRL 数值导成表格，把 `todo.taskpaper` 导成 JSON/Markdown，把 `capsule.gmi` 转成 Markdown/HTML 或反向转换。"
- "把 `requirements.txt`、`sources.list` 或 `exports` 转成 JSON 再还原，把 `iptables.rules`、`trace.strace` 或 `dmesg.log` 导成表格，把 `train.vw`、`aln.axt`、`lift.chain`、`font.pfa`、`POSCAR` 或 `sample.gpkg` 的内容导成 JSON/CSV，读取 `htpasswd` 或 Unix `group` 条目。"
- "把 `playlist.jspf` 转成 M3U 或 CSV，把 `font.psf` 转成 PNG/JSON、读取 `font.pfb` 的字体信息，把 `passwd`、`os-release` 或 `Procfile` 转成 JSON，把 `sbom.xml` 的 CycloneDX 组件导成 CSV，把 `note.djot` 转成 Markdown/HTML，并读取 `sky.fits`、`faces.dcx`、`icon.blp` 或 `brush.gbr` 图像。"
- "把 `app.exe`、`lib.so`、`firmware.dylib`、`module.wasm` 或 `Main.class` 的二进制头导成 JSON，读取 `shortcut.lnk`、`scan.dcm`、`anim.swf`、`pack.cab`、`disk.dmg`、`paint.xcf` 或 `data.dta` 的元数据，把 `map.topojson` 转成 GeoJSON。"
- "把 `song.mid`、`tex.ktx2`、`sprite.ase` 或 `classes.dex` 的头信息导成 JSON，读取 `events.avro`、`table.parquet`、`survey.sav`、`study.sas7bdat`、`reads.bam`、`flow.ipfix`、`sample.sflow` 与 `cloud.las` 的元数据，把 `roads.shp` 转成 GeoJSON、`places.kmz` 提取成 KML，把 `rules.nft` 导成表格。"
- "把 `data.hdf5`、`values.mat`、`climate.nc`、`db.duckdb`、`batch.arrow`、`dataset.orc`、`spec.mzml` 或 `module.pyc` 的元数据导成 JSON/CSV，读取 `pack.rar`、`frame.sz`、`disk.vhd`、`image.qcow2`、`store.p12`、`sample.exr`、`scene.blend`、`model.step` 与 `drawing.iges`，把 `auth.rego` 或 `build.ninja` 导成表格。"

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
   format. Spot-check text content or media metadata. For `text → PDF`, confirm
   the page count; when the result notes rasterized pages, tell the user the
   text is not selectable.
6. **Report**: state the output path, the chain used and any lossy intermediate
   step. Classify failures: `UnsupportedConversion` → show reachable targets;
   `MissingDependency` → run `doctor` and relay its platform install hint;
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
- A canonical format name always wins over the alias table: `docm`, `avif` and
  `mka` keep their identity, so `--from docm` is not rewritten to `docx`.
- `formats` marks unavailable formats with `*`; if the user asks for one of
  them, run `doctor` and relay the install command instead of attempting a
  conversion that cannot work.
- A `PDF has no extractable text layer` note means the PDF is scanned: rasterize
  it with `pdf → png`, then OCR the image. `No subtitle cues parsed` is an error:
  pass the correct format.
- A route that compresses and then decompresses the same bytes is rejected by
  the router; decompress the file first and convert its contents.
- Keep engine commands internal unless the user asks for reproducibility.

## Reference material

- [formats.md](references/formats.md) — formats, cross-domain bridges and converter options.
- [workflows.md](references/workflows.md) — detailed recipes, failure handling and verification.

## Bundled script

- [scripts/convert.py](scripts/convert.py) — self-contained wrapper that forwards
  arguments to the bundled `convert_anything.cli`.
- `scripts/convert_anything/` — complete runtime copy, kept in sync with the
  repository package so `npx skills add` installs a working skill.
