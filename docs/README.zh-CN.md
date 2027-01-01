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

<p align="center">可识别 <b>2089 种格式 / 扩展名 / 容器名</b>，可路由到 546 种规范输出格式（397 个转换器），覆盖文本、图片、音频、视频、归档；本地运行，不上传文件。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.zh-CN.dark.svg">
    <img src="assets/format-conversion-cover.zh-CN.light.svg" alt="任意输入到任意输出：2089 种可识别格式汇入本地 convert-anything Skill，再输出为 546 种经过验证的格式；用 npx skills add justjavac/convert-anything 安装">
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
- **识别范围**：2089 种可识别输入格式名（真实扩展名、编码器名称、容器格式与别名，含 ffmpeg 的 demuxer 名称）；路由层保留 546 种规范输出格式，由 397 个转换器执行，提供 14392 对直接转换能力；在 297,570 个有序格式对中，有 284,601 对（95.6%）可经多步路由打通。
- **跨类别桥接**：文本 → 图片 / SVG / PDF（拉丁文本可选中）；PDF → 图片；图片 → ASCII / 可选 OCR；视频 → 音频 / 单帧 / GIF；音频 → 波形图；目录 ↔ 压缩包。

| 领域 | 代表性能力 |
| --- | --- |
| 媒体与图像 | Pillow 光栅格式（含 AVIF、HEIC、JPEG 2000、QOI）、SVG 栅格化、PDF 页面渲染、ffmpeg 音视频转码、抽帧、波形图、GIF、ASCII 与可选 OCR |
| 文档与办公 | 从 PDF、DOCX/XLSX/PPTX、ODF、EPUB、RTF、Notebook、FB2 及旧版 Office 二进制抽取真实文本；支持宏与模板变体；工作表导出 CSV/TSV；字幕互转 |
| 数据与交换 | JSON/CSV/YAML/TOML/XML、SQLite/plist/properties、CBOR/MessagePack/BSON/pickle，以及 IDL 与网络载荷（proto、Thrift、HOCON、Sieve、JSON-RPC、XML-RPC、SSE、JSON-LD，以及 EDI X12/EDIFACT、HL7 v2、XBRL 与 TaskPaper） |
| 专业领域 | 地理空间（KML/GeoJSON/WKT/WKB/GeoHash）、生物（FASTA/GenBank/PDB）、财务（QIF/OFX/MT940/Ledger）、系统配置与遥测、化学、3D 网格、文献、播放列表、字体、棋谱、网页归档、Gemtext、Vowpal Wabbit、VASP POSCAR、GeoPackage、二进制容器元数据（PE/COFF、ELF、Mach-O、WebAssembly、Java class、DICOM、CAB 与 DMG）、TopoJSON、Maven POM、.htaccess 与 .strings/.webloc/.url 快捷方式、MIDI 乐谱、Radiance HDR/KTX2/Aseprite 素材、LZ4/CHM/DjVu 容器、Avro/Parquet/SAS/SPSS 数据集、Shapefile/KMZ 地图、LAS/PCD 点云、BAM 比对、IPFIX/sFlow 流遥测、nftables 规则与 Android DEX 头、HDF5/MAT/RData/NetCDF/DuckDB/Arrow/ORC/mzML 数据集、Python 字节码、RAR/Snappy/VHD/QCOW2 容器、PKCS#12 密钥库、STEP/IGES/Blender 模型、OpenEXR 图像、OPA Rego 策略与 Ninja 构建文件 |
| 可靠性 | 跨平台（Windows / macOS / Linux）、魔数嗅探、UTF-8 输入输出，明确区分「不支持」「缺依赖」「编码失败」 |

完整的 546 种规范输出格式见下表；全部转换器与选项见[格式参考](../skills/convert-anything/references/formats.md)。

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

## 平台支持

Skill 可在 Windows、macOS 与 Linux 上运行（Python 3.10+）；路径、字体与子进程调用均按平台处理。

| 关注点 | 行为 |
| --- | --- |
| 二进制发现 | 先在 `PATH` 中查找 `ffmpeg`、`ffprobe` 与 `tesseract`，再扫描 winget/Scoop/Chocolatey/Homebrew 与发行版常见安装位置；可通过 `CONVERT_ANYTHING_FFMPEG`、`CONVERT_ANYTHING_FFPROBE`、`CONVERT_ANYTHING_TESSERACT` 绝对路径覆盖。 |
| 字体 | 扫描系统字体目录（`%WINDIR%\Fonts`、`/System/Library/Fonts`、`/usr/share/fonts` 及用户字体目录）；文本含中日韩字符时自动优先选用支持 CJK 的字体，也可用 `-o font=/path/to/font.ttf` 指定。 |
| 文本编码 | 输出统一 UTF-8；CLI 的 stdout/stderr 也重设为 UTF-8，确保 `cmd.exe` 与 PowerShell 下的非 ASCII 路径可用。 |
| 安装提示 | `doctor` 打印当前平台对应的安装命令（`winget`、`brew`、`apt`），不会写死单一操作系统。 |
| 可选编解码器 | AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS 与 HEIC 仅在已安装的 Pillow（及 pillow-heif）确实支持编码时出现，不会宣传运行时会失败的路径。 |

## Agent 内部工作流

1. **探测**：确认输入路径与格式，扩展名不明确时用魔数嗅探。
2. **路由**：查询 `SOURCE → TARGET` 的最短转换器链，必要时串联中间格式。
3. **转换**：按链调用本地引擎，传入质量、尺寸、码率、时长等选项。
4. **验证**：回读输出，确认非空且格式正确，再报告路径、链路与有损步骤。

## 规范输出格式

| 类别 | 规范格式 |
| --- | --- |
| 文本 / 数据 | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| 图片 | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| 音频 | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| 视频 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| 归档 | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2`、目录 |
| 二进制容器 | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc`（元数据，仅输入） |
| 文档 | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` `djvu` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| 地理空间 | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` `gpkg` `shp` `kmz` |
| 结构化数据 | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| 生物序列 | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| 财务数据 | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| 标记 / 图表 | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| 运维日志 | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| 机器学习 | `arff` `libsvm` `npy` `npz` `vw` |
| 3D 网格 | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` `dxf` `las` `pcd` `step` `iges` `blend` |
| 文献引用 | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| 二进制序列化 | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| 系统配置 | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| 遥测 / 抓包 | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| 化学结构 | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| 游戏棋谱 | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| 网页归档 | `mhtml` `warc` `arc` `http` |
| 证书 / 密钥 | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| 播放列表 | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| 字体 | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` `psf` `pfb` `pfa` |

2089 种输入名（规范格式名与别名，例如 `jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h265`、`matroska`）会先归一化到上述规范格式，再进入路由图。
这样既能接受海量真实格式名，又不会让路由图膨胀到不可维护。规范格式名优先于别名，
因此 `docm`、`avif`、`mka` 不会被改写成别的格式。编码器级输出用选项表达：
`-o codec=alac`（音频）、`-o vcodec=libx265 -o acodec=aac`（视频）、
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

322 个端到端用例覆盖文本/数据互转、Markdown/HTML、文本渲染、图像转换与现代图片格式
（AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC）、音频/视频转换（依赖 ffmpeg 时）、
文档与 PDF 文本抽取、工作表导出 CSV、PDF 页面渲染、文本转 PDF（拉丁文本可选中、中日韩栅格化）、
字幕互转、归档与单文件压缩往返（含 7z、bz2、xz）、SVG 栅格化、路由守卫、自定义转换器、
字体发现与 CLI。

- 跨领域转换依赖中间格式，可能有损（例如 `视频 → ASCII` 只保留亮度结构）。
- 2089 是**可识别的输入格式名**总数（去重后的规范格式名、扩展名、编码器名、容器名与别名）；实际解码能力取决于 Pillow / ffmpeg / 可选依赖。
- SVG 栅格化需要 resvg-py 或 CairoSVG；OCR 需要本机 Tesseract；PDF 页面渲染用 pypdfium2，PDF 文本用 pypdf。
- 文本转 PDF 使用内置 Helvetica 写出可选中文本；超出 Latin-1 的字符（中日韩、emoji）会渲染为无损页面图像，并在结果中给出提示。
- 7z 依赖 py7zr；HEIC/HEIF 依赖 pillow-heif；Office/ODF/EPUB/RTF/Notebook/FB2 用标准库抽取文本，不保留版式。
- LRC 没有结束时间；转成带时长的格式时，用下一句起点或 3 秒兜底。
- 不提供语音合成或语音识别模型；归档解压会拒绝路径越界成员，且不执行归档内文件。

</details>

## License

[MIT](../LICENSE)
