# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <b>简体中文</b> ·
  <a href="README.zh-TW.md">繁體中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.it.md">Italiano</a> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center"><b>任意格式 → 任意格式。一个给 AI Agent 用的格式转换 Skill。</b></p>

<p align="center">可识别 <b>1806 种格式 / 扩展名 / 容器名</b>，可路由到 446 种规范输出格式（301 个转换器），覆盖文本、图片、音频、视频、归档；本地运行，不上传文件。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.zh-CN.dark.svg">
    <img src="assets/format-conversion-cover.zh-CN.light.svg" alt="任意输入到任意输出：1806 种可识别格式汇入本地 convert-anything Skill，再输出为 446 种经过验证的格式；用 npx skills add justjavac/convert-anything 安装">
  </picture>
</p>

## 先把这句话复制给 AI

> 请把 convert-anything skill 安装到当前 Agent 的 skills 目录：若工作区有 `install.py` 就运行 `python install.py --json`，否则运行 `npx skills add justjavac/convert-anything`，然后执行 `<skill>/scripts/convert.py doctor` 自检，并把安装路径与结果告诉我。

装好以后，直接说人话就行：

> 把 `./assets/logo.svg` 转成 512×512 的 PNG，背景保持透明。

> 把 `interview.mp4` 里的人声抽成 192k 的 mp3，再生成一张波形图。

> 把 `data/` 目录下所有 CSV 转成 JSON，保留原来的子目录结构。

> `report.md` 能变成 PDF 吗？如果不能，告诉我中间会经过哪些格式。

不需要记命令、参数或格式别名。Agent 会自己识别输入、规划转换链、执行并验证结果。

## 它能做什么

- **任意格式互转**：文本 / 数据、图片、音频、视频、压缩包之间互相转换，必要时自动走多步中间格式。
- **识别范围**：1806 种可识别输入格式名（真实扩展名、编码器名称、容器格式与别名，含 ffmpeg 的 demuxer 名称）；路由层保留 446 种规范输出格式，由 301 个转换器执行，提供 12156 对直接转换能力；在 198,470 个有序格式对中，有 191,389 对（96.4%）可经多步路由打通。
- **跨类别桥接**：文本 → 图片 / SVG / PDF（拉丁文本可选中）；PDF → 图片；图片 → ASCII / 可选 OCR；视频 → 音频 / 单帧 / GIF；音频 → 波形图；目录 ↔ 压缩包。
- **文档与文本**：用 pypdf 抽取 PDF 真实文本；抽取 DOCX/XLSX/PPTX（含启用宏与模板变体）、ODF（ODT/ODS/ODP）、EPUB、RTF、Jupyter Notebook 与 FB2 文本；工作表可导出 CSV/TSV；SRT ↔ WebVTT、ASS/SSA、SBV、LRC 字幕互转。
- **应用格式**：SQLite 表、iCalendar 日程、vCard 联系人、GPX 轨迹与 eml/mbox 邮件可导出 JSON/CSV；Apple plist 与 Java properties 可互转；支持 TTML、SubViewer、SAMI 字幕。
- **地理与开发数据**：KML / GeoJSON / WKT 几何互转；抽取 RSS/Atom 条目与站点地图；汇总 HAR 请求与 JUnit 测试结果；重建 Graphviz DOT 图与 `.env` 配置。
- **生物、财务与写作**：转换 FASTA/FASTQ 序列、BED/GFF/GenBank 注释与序列记录；交换 QIF/OFX 交易；Mermaid 图表与 DOT 互转，reStructuredText/Org-mode 与 Markdown 互转。
- **运维、机器学习、3D 与补丁**：解析 syslog 和 Apache/Nginx 访问日志、交换 hosts 文件；转换 Weka ARFF 与 LIBSVM 数据集；通过顶点/面结构互转 OBJ/STL/PLY/OFF 网格；将统一差异补丁转为 JSON/CSV。
- **文献、二进制与系统数据**：转换 BibTeX/RIS 文献条目、CBOR/MessagePack/BSON 二进制载荷、PDB/SAM/Newick 生物记录、crontab/fstab/LDIF/.desktop 配置、AsciiDoc/MediaWiki/LaTeX 标记、Prometheus 指标、PCAP 抓包、MT940 对账单、MDL SDF 分子与 OpenStreetMap XML。
- **配置、可观测性与专业记录**：转换 JSONC/JSON5 与 Protocol Buffers 文本（pbtxt）、systemd 单元、SSH 配置与 DNS 区域文件、logfmt 与 InfluxDB 行协议、Ledger 账本与 CAMT.053 对账单、GTF 注释、XYZ 坐标与 G-code、国际象棋 PGN 与围棋 SGF 棋谱、TCX/NMEA GPS 轨迹、OPML 大纲、MHTML/WARC 网页归档、BBCode 标记与 roff man 手册。
- **注册表、证书与专业日志**：转换 Windows 注册表导出（.reg）、PEM/DER 证书与密钥、StatsD 与 Graphite 指标、ArcSight CEF 与 LTSV 日志、FIX 协议消息、Beancount 账本、Tripos MOL2 分子、Clustal/Stockholm 多序列比对、PCAPNG 抓包、Textile/Creole/POD 标记，以及 M3U/PLS/XSPF 播放列表与 CUE 光盘镜像表。
- **应用配置、网络与科学数据**：转换 Dockerfile、pkg-config、X resources、WireGuard 配置与 robots.txt；解析 Apache/Nginx 错误日志、W3C 扩展日志、NetFlow v5 导出与 nmap XML 扫描结果；转换 NumPy `.npy` 数组、WIG 轨迹、PHYLIP 比对、CML 分子、GEDCOM 家谱、gettext PO 目录、SPDX 文档、RDoc 标记、S-表达式、bencode 数据与 JWT 令牌。
- **开发配置、安全与科学数据**：转换 HCL/Terraform、nginx、Apache httpd、git config、Makefile、Debian control、netrc、resolv.conf 与 sysctl 配置；解析 OpenSSH 公钥与 known_hosts 条目；转换 QRadar LEEF、Zeek TSV 与 Snort/Suricata 告警；处理 NEXUS 与 mmCIF 结构、SMILES 分子、EDN、GML 图与 RDF N-Triples。
- **办公文档与电子表格**：处理宏模板与放映格式（DOTM、XLTM、XLAM、POTM、PPSX、PPSM）、扁平 OpenDocument XML（FODT、FODS、FODP）、Word 2003 WordprocessingML 与 Excel 2003 SpreadsheetML；从 XPS、OFD、Visio VSDX 与 Outlook MSG 提取文本；往返转换 SYLK、DIF、dBASE DBF 与 Gnumeric 电子表格；draw.io 图表与 JSON 互转。
- **电子书、字体与文献**：从 MOBI/AZW3 电子书、Apple Mail EMLX 邮件与 AbiWord ABW 文档提取文本和元数据；将 TTF/OTF 字体重新打包为 WOFF 并读取字体元数据；在 CSL JSON、MEDLINE/NBIB、EndNote 与 MODS 文献格式间互转；转换 PAF/GFA/EMBL 生物记录、N-Quads/Turtle RDF、ASX/WPL 播放列表与 MPL2/SCC（CEA-608）字幕。
- **旧版 Office、归档、3D 与更多格式**：从 Word/Excel/PowerPoint 97-2003 二进制文件（DOC、XLS、PPT）抽取文本与表格；打包与解包 ar/cpio 归档，并用 LZMA 或 lzip 压缩单文件；往返转换 3MF 与 glTF 2.0 三角网格；转换 JSON5、Hjson 与 UBJSON 数据；交换 MDL MOL 与 AutoDock PDBQT 分子、国际象棋 FEN/EPD 局面、SMIL 播放列表与 USF 字幕；提取 TTC 字体集合、读取 BDF 点阵字体。
- **图片、音视频与软件包格式**：读取 XPM 与 PSD 图片；转码 MP2、AU 音频与 MPEG 节目流（MPG）视频；用 Unix compress（`.Z`）压缩单文件并解析 Debian `.deb` 软件包；处理 ODF 图形与模板（ODG、FODG、OTT、OTS、OTP）；转换 MicroDVD 字幕、TAP 测试结果、COLLADA（DAE）与 AMF 网格、IGC 滑翔机飞行日志、KDL 文档、logrotate 配置与 AFM 字体度量。
- **图像、媒体与交换格式**：读取 CUR/FLI 图像；转码 GSM/Voc 音频与原生 MPEG-1/2 视频（M1V/M2V）；检查 JAR/APK/Wheel 包；提取 DocBook 与 PostScript 文本；交换 SARIF 结果、Gherkin 特性、GROMACS/PQR 结构、HAProxy/dnsmasq 配置、RON 数据、UCI 棋步列表与 NumPy NPZ 归档。
- **跨平台可用**：Windows / macOS / Linux 行为一致；ffmpeg 与 Tesseract 可在 PATH 之外自动发现，扫描系统字体（含中日韩），并强制 UTF-8 输入输出。
- **失败也说清楚**：明确区分「不支持」「缺依赖」「编码失败」，并给出下一步建议。

---

<details>
<summary><b>下面是要了解实现细节的人看的，普通用户不用继续读</b></summary>

## 安装与启用

Skill 自带完整 Python 运行时（`scripts/convert_anything/`），通过 `npx skills add`
安装后即可使用，不需要先 `pip install` 本项目。核心外部依赖是 Pillow 与 ffmpeg；
SVG 栅格化需要 resvg-py（或 CairoSVG），PDF 文本与页面渲染分别需要 pypdf 与
pypdfium2，7z 需要 py7zr，HEIC/HEIF 需要 pillow-heif，OCR 需要 Tesseract。
缺失时 Agent 会通过 `doctor` 给出当前平台的安装命令。

```bash
npx skills add justjavac/convert-anything
```

也可使用仓库根目录的跨平台安装脚本：

```bash
python install.py                            # 自动识别 Agent，安装到当前项目
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # 顺带安装可选的 Python 依赖
python install.py --json                     # 给 Agent 读取的结构化结果
```

支持 `workbuddy`、`claude-code`、`codex`、`cursor`；其他 Agent 用 `--target`
指定任意目录。默认安装路径分别为 `.workbuddy-ai/skills/`、`.claude/skills/`、
`.codex/skills/`、`.agents/skills/`。

Skill 包内容：

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | 触发条件、自然语言工作流、规则与错误处理 |
| `references/formats.md` | 格式别名、跨领域桥接、可用转换选项 |
| `references/workflows.md` | 单文件、批量、音视频、归档等详细配方 |
| `scripts/convert.py` | 自包含包装脚本，加载内置运行时并转发参数 |
| `scripts/convert_anything/` | 完整运行时副本，保证单独安装 skill 后即可使用 |

Skill 采用渐进加载：Agent 平时只读取 `SKILL.md` 的元数据，触发后才加载正文，
需要具体格式或配方时再读取 `references/`，避免占用上下文。

## Agent 内部工作流

1. **探测**：确认输入路径与格式，扩展名不明确时用魔数嗅探。
2. **路由**：查询 `SOURCE → TARGET` 的最短转换器链，必要时串联中间格式。
3. **转换**：按链调用本地引擎，传入质量、尺寸、码率、时长等选项。
4. **验证**：回读输出，确认非空且格式正确，再报告路径、链路与有损步骤。

## 规范输出格式

| 类别 | 规范格式 |
| --- | --- |
| 文本 / 数据 | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| 图片 | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| 音频 | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| 视频 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| 归档 | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`、目录 |
| 文档 | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| 地理空间 | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| 结构化数据 | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| 生物序列 | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| 财务数据 | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| 标记 / 图表 | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| 运维日志 | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| 机器学习 | `arff` `libsvm` `npy` `npz` |
| 3D 网格 | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| 文献引用 | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| 二进制序列化 | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| 系统配置 | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| 遥测 / 抓包 | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| 化学结构 | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| 游戏棋谱 | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| 网页归档 | `mhtml` `warc` `arc` `http` |
| 证书 / 密钥 | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| 播放列表 | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| 字体 | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1806 种输入名（规范格式名与别名，例如 `jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h301`、`matroska`）会先归一化到上述规范格式，再进入路由图。
这样既能接受海量真实格式名，又不会让路由图膨胀到不可维护。规范格式名优先于别名，
因此 `docm`、`avif`、`mka` 不会被改写成别的格式。编码器级输出用选项表达：
`-o codec=alac`（音频）、`-o vcodec=libx301 -o acodec=aac`（视频）、
`-o lossless=true`（图片转 PDF 无损）。

## 底层执行层（手动使用或调试）

```bash
python -m pip install -e .
python -m convert_anything doctor
```

```bash
python -m convert_anything convert report.md report.html
python -m convert_anything convert input.mp4 output.mp3 -o bitrate=192k
python -m convert_anything convert photo.png photo.jpg -o width=1200 -o quality=85
python -m convert_anything batch ./in ./out --to webp --recursive
python -m convert_anything route txt pdf
python -m convert_anything probe sample.mp4
```

| 命令 | 作用 |
| --- | --- |
| `convert INPUT OUTPUT` | 转换；支持 `-f/--from`、`-t/--to`、`-o KEY=VALUE`、`--overwrite`、`--verbose`、`--json` |
| `probe INPUT` | 嗅探格式、大小与 ffprobe/Pillow 元数据 |
| `route SOURCE TARGET` | 打印转换器链 |
| `formats` | 列出规范格式与引擎 |
| `doctor` | 检查依赖并给出安装提示；报告 `formats` / `aliases` / `converters` 数量 |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | 批量转换，`-r` 递归 |

Python 调用：

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## 扩展能力

继承 `Converter`，声明来源/目标 selector（单格式如 `"mp3"`，整组如 `"@image"`）、
代价与依赖，实现 `run()` 后注册即可；路由器会自动把它纳入多步链：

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

新增输入别名请编辑 `convert_anything/alias_data.py`；修改运行时代码后需同步内置
副本。详细约定见 [AGENTS.md](../AGENTS.md)。

## 测试与限制

```bash
python -m unittest discover -s tests -v
```

271 个端到端用例覆盖文本/数据互转、Markdown/HTML、文本渲染、图像转换与现代图片格式
（AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC）、音频/视频转换（依赖 ffmpeg 时）、
文档与 PDF 文本抽取、工作表导出 CSV、PDF 页面渲染、文本转 PDF（拉丁文本可选中、中日韩栅格化）、
字幕互转、归档与单文件压缩往返（含 7z、bz2、xz）、SVG 栅格化、路由守卫、自定义转换器、
字体发现与 CLI。

- 跨领域转换依赖中间格式，可能有损（例如 `视频 → ASCII` 只保留亮度结构）。
- 1806 是**可识别的输入格式名**总数（去重后的规范格式名、扩展名、编码器名、容器名与别名）；实际解码能力取决于 Pillow / ffmpeg / 可选依赖。
- SVG 栅格化需要 resvg-py 或 CairoSVG；OCR 需要本机 Tesseract；PDF 页面渲染用 pypdfium2，PDF 文本用 pypdf。
- 文本转 PDF 使用内置 Helvetica 写出可选中文本；超出 Latin-1 的字符（中日韩、emoji）会渲染为无损页面图像，并在结果中给出提示。
- 7z 依赖 py7zr；HEIC/HEIF 依赖 pillow-heif；Office/ODF/EPUB/RTF/Notebook/FB2 用标准库抽取文本，不保留版式。
- LRC 没有结束时间；转成带时长的格式时，用下一句起点或 3 秒兜底。
- 不提供语音合成或语音识别模型；归档解压会拒绝路径越界成员，且不执行归档内文件。

</details>

## License

[MIT](../LICENSE)
