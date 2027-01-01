# AGENTS.md

本文件面向在本仓库中工作的编码代理与贡献者。人类贡献者请先阅读 README.md。

## 项目定位

`convert-anything` 的核心交付物是 **面向 AI Agent 的 Skill**，不是 CLI：

- 用户以自然语言提出转换请求；Agent 加载 `skills/convert-anything/SKILL.md`
  后完成探测、规划、执行与验证。CLI 与 Python API 只是 skill 调用的执行层。
- 目标：文本 / 数据、图片、音频、视频、归档格式之间尽可能互相转换。
- 口径：**2089 种可识别输入格式名**（去重后的扩展名、编码器名、ffmpeg 容器名与别名），
  归一化为 **546 种规范输出格式**、由 **397 个转换器**执行；直接转换 **14392 对**，
  经多步路由可达 **284,601 / 297,570 对（95.6%）**。不要混为一谈。
- 方法：小转换器 + 代价图路由。没有单一"万能编码器"，而是把每个可实现的
  单向能力注册为 `Converter`，由路由器串联多步链条。
- 边界：不联网、不上传文件、不嵌入模型；能力来自本机 Python、Pillow 与 ffmpeg。
  做不到时明确报错并给出建议，绝不写出一个后缀正确但内容无效的文件。
- 跨平台：Windows / macOS / Linux 必须同等可用。外部可执行文件、字体、编码
  与路径处理不允许写死某一个操作系统。
- 文档重心：README 与 skill 正文必须以「Agent 如何使用」为主线，CLI 命令放在
  「底层执行层」章节，不作为首要入口。
- 语言：根 `README.md` 是英文默认版本；简体中文、繁体中文、英语、日语、法语、
  德语、意大利语、西班牙语版本放在 `docs/README.*.md`（英语副本为
  `docs/README.md`）。新增或改动 README 内容时，必须同步全部八种语言，并核对
  语言切换链接与相对路径。

## 仓库结构

```
convert_anything/
  cli.py               # argparse CLI（UTF-8 stdio）
  core.py              # 路由、转换、probe、doctor、batch
  formats.py           # 格式别名合并、分组、魔数嗅探
  alias_data.py        # 2083 个输入别名 token（共 2089 个可识别输入名）
  deps.py              # 可选依赖发现（跨平台二进制解析）与安装提示
  fonts.py             # 跨平台字体发现与 CJK 判定
  pdfwrite.py          # 最小 PDF 写入器（可选文本页 + Flate 图像页）
  converters/
    base.py            # Converter 协议、注册表、ConvertContext
    text.py            # 标准库文本/结构化数据转换与 uu/ASCII85/quoted-printable/yEnc/XXencode/Base32/Base85 编码
    image.py           # Pillow 光栅图像转换（含 CUR/FLI/FITS/DCX/GBR 输入与 BLP 输出；能力按 Pillow 构建动态探测）
    ffmpeg_media.py    # 音频（含 GSM/Voc）、视频（含 m1v/m2v 原生码流）、抽帧、波形
    archive.py         # zip/tar 系列、ar/cpio、7z、gz、bz2、xz、lzma、lzip、Unix compress (.Z)、Debian .deb、JAR/APK/Wheel、CAB、DMG、LZ4、CHM、RAR、Snappy、VHD/VHDX 与 QCOW2 元数据
    document.py        # PDF/DOCX/XLSX/PPTX（含宏模板与放映变体）/ODF（含模板与图形）/EPUB/RTF/ipynb/FB2/StarWriter SXW/JATS 文章 XML 文本抽取、表格导出、PDF 渲染
    edi.py             # EDI X12、UN/EDIFACT、HL7 v2 与 XBRL/iXBRL 结构化报文
    binmeta.py         # PE/COFF、ELF、Mach-O、Java class、WASM、Windows ShellLink、DICOM、SWF、JPEG XL、GIMP XCF、Stata DTA、DMG 与 CAB 二进制容器元数据
    analytics.py       # Avro、Parquet（Thrift Compact 页脚）、SAS7BDAT、SPSS .sav、BAM、IPFIX 与 sFlow 分析/网络容器元数据
    media_containers.py # MIDI、Radiance HDR、KTX2、Aseprite、LZ4、CHM、DjVu 与 Android DEX 媒体/文档容器元数据
    scidata.py         # HDF5、MATLAB MAT、R RData、NetCDF、DuckDB、Arrow IPC、ORC 与 mzML 科学/列式数据元数据
    binary_containers.py # Python .pyc、RAR、Snappy framed、VHD/VHDX、QCOW2、Blender 与 OpenEXR 容器元数据
    subtitle.py        # SRT/VTT/ASS/SSA/SBV/LRC/USF/MPL2/MicroDVD/SCC(CEA-608) 互转（WebVTT 允许箭头两侧独立省略零小时；BAM 元数据见 analytics.py）
    special.py         # 文本→图片/PDF、图片→ASCII、SVG、OCR
    scenario.py        # plist/properties/sqlite/eml/mbox/ics/vcf、CycloneDX SBOM、TaskPaper、.webloc 与 .url 快捷方式等应用数据
    geoweb.py          # KML/GeoJSON/GeoJSONL/WKT/OSM、RSS/Atom/sitemap/OPML、HAR/JUnit/DOT/dotenv、TCX/NMEA/IGC、OGC GeoPackage、TopoJSON、ESRI Shapefile→GeoJSON 与 KMZ
    bio.py             # FASTA/FASTQ/BED/GFF/GTF/GenBank、PDB、SAM、Newick、Clustal、Stockholm、PAF/GFA/EMBL、OBO、phyloXML、PLINK PED/BIM、NCBI AGP、BLAT PSL、ABIF 色谱、UCSC AXT/chain
    finance.py         # QIF/OFX/MT940/Ledger/CAMT/Beancount 交易与账单、FIX 协议消息、BAI2 银行对账、NACHA ACH 文件
    markup.py          # RST/Org/AsciiDoc/MediaWiki/LaTeX/BBCode/Textile/Creole、Djot、Gemtext、Mermaid↔DOT、roff man、POD
    ops.py             # syslog、访问日志、hosts
    mlformats.py       # ARFF、LIBSVM、Vowpal Wabbit、NPZ 归档
    mesh3d.py          # OBJ/STL/PLY/OFF、3MF、glTF 2.0、COLLADA、AMF 网格、G-code 刀路、AutoCAD DXF、LAS/PCD 点云与 STEP/IGES CAD（二进制 glTF 见 binary.py）
    vcs.py             # unified diff 补丁
    citation.py        # BibTeX、RIS、CSL JSON、MEDLINE/NBIB、EndNote、MODS、CITATION.cff 文献格式
    serialization.py   # CBOR、MessagePack、BSON、JSONC、JSON5、Hjson、UBJSON、KDL、RON、PHP serialize、netstring、SQL dump、pbtxt、N-Quads、Turtle、Apple .strings 编解码（pickle opcode 反汇编见 binary.py）
    sysconf.py         # crontab、fstab、LDIF、.desktop、systemd、SSH 配置、DNS 区域、Windows 注册表、Unix passwd/group、os-release、Procfile、NFS exports、iptables-save、nftables
    devconfig.py       # HCL、nginx、Apache httpd、Caddy、HAProxy、dnsmasq、gitconfig、Makefile、Debian control、netrc、resolv.conf、sysctl、logrotate、EditorConfig、gitattributes、gitmodules、Debian interfaces、git mailmap、CODEOWNERS、dockerignore、Netplan、htpasswd、apt sources.list、pip requirements、.htaccess、Maven POM、OPA Rego 与 Ninja build（HOCON/Sieve 见 idl.py）
    api.py             # OpenAPI/Swagger、GraphQL SDL、JSON Schema 与 WSDL 接口规范
    idl.py             # Protocol Buffers .proto、Apache Thrift IDL、HOCON 与 Sieve 邮件过滤脚本
    wire.py            # JSON-RPC 2.0、XML-RPC、Server-Sent Events 与 JSON-LD
    binary.py          # WKB/GeoHash、二进制 glTF 2.0、pickle opcode 反汇编、X11 PCF 与 WOFF2 头
    report.py          # 转换器共用的 JSON/CSV/TSV/Markdown/txt 报告输出 helper
    office.py          # Word/Excel/PowerPoint 97-2003 二进制、扁平 ODF、WordprocessingML、SpreadsheetML、XPS、OFD、SYLK、DIF、DBF、Gnumeric、Visio、draw.io、Outlook MSG
    telemetry.py       # Prometheus、StatsD、Graphite、logfmt、LTSV、CEF、InfluxDB、PCAP/PCAPNG、Linux audit、Loki、ECS、Sysmon、Windows Event Log、dmesg、strace
    chemistry.py       # MDL MOL/SDF V2000、XYZ、Tripos MOL2、AutoDock PDBQT、GROMACS/PQR、InChI/InChIKey、VASP POSCAR 分子与晶体结构
    games.py           # 国际象棋 PGN/FEN/EPD/UCI/perft、围棋 SGF 棋谱、桥牌 PBN
    webarchive.py      # MHTML、WARC、ARC 网页归档与原始 HTTP/1.x 消息
    crypto.py          # PEM、DER、JWE、JWT、JWK、PKCS#10 CSR、PKCS#7/CMS、PKCS#12 密钥库、X.509 CRL、OpenPGP ASCII armor 证书与密钥容器
    playlist.py        # M3U、PLS、XSPF、ASX、WPL、SMIL、B4S、MPD、JSPF 播放列表与 CUE 光盘镜像表
    ebook.py           # MOBI/AZW3 电子书、Apple Mail EMLX、AbiWord ABW 文本抽取
    font.py            # TTF/OTF 与 WOFF 重新打包、TTC 集合提取、BDF/PCF/PSF 点阵字体、Adobe Type 1 PFB/PFA、AFM 字体度量、WOFF2 头与 FontForge SFD 元数据读取
skills/convert-anything/  # agent skill（见该目录的 SKILL.md）
tests/                    # unittest 端到端测试
docs/assets/              # README 使用的 SVG（由 Archify 生成）
```

## 开发环境

- Python >= 3.10；推荐 3.11+。
- 必需：`Pillow>=10.1`（`ImageFont.load_default(size=)` 需要 10.1+）。
- 可选但强烈建议：`ffmpeg`/`ffprobe` 在 PATH 中（音频、视频、抽帧等）。
- 可选：`resvg-py` / `cairosvg`（SVG 栅格化）、`pypdf`（PDF 文本）、
  `pypdfium2`（PDF 页面渲染）、`py7zr`（7z）、`pillow-heif`（HEIC/HEIF）、
  `tesseract` 可执行文件（OCR）。
- 一次性装齐可 pip 安装的可选依赖：`python -m pip install -e '.[recommended]'`，
  或安装 skill 时使用 `python install.py --with-deps`。

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
python -m convert_anything doctor
```

## 硬性约定

1. **不要猜测格式**：源格式可用扩展名，但必须提供魔数嗅探兜底；显式
   `--from` 优先级最高。目标格式必须与实际输出扩展名一致，否则拒绝执行。
   转换器实现必须通过 `ctx.source_ext()` / `ctx.target_ext()` 读取本步规范
   格式，禁止用 `source.suffix` / `target.suffix` 反推：显式覆盖与中间临时
   文件名都可能与真实格式不一致，按后缀推断会静默写出空文件。
2. **转换器必须声明代价**：`cost` 代表相对代价。字节级包装器（如 gzip）
   的代价必须足够高，避免路由器把它当作跨领域捷径。新增「有损旁路」时同样
   要核对：例如 `pdf-text` 的代价高于 `image-to-ascii`，否则纯色图片会被
   路由成「图片 → PDF → 空文本」。
3. **依赖惰性检查**：`requires` 声明依赖名；`prepare()` 会调用 `require()`。
   缺少依赖时抛出 `MissingDependency`，提示安装命令。
4. **失败要响亮**：第三方进程失败时包装为 `ConversionFailed` 并保留 stderr
   尾部信息；不要吞掉异常、不要生成空文件。
5. **安全**：归档解压必须校验成员路径，拒绝 `..` 越界；不执行输入文件，
   不访问网络；临时文件仅在系统临时目录创建并自动清理。
6. **编码**：文本统一 UTF-8；读文件用 `errors="replace"`，不让解码异常
   阻断转换；结构化数据使用 `ensure_ascii=False`。
7. **测试**：新增或修改转换器时，必须在 `tests/test_convert.py` 增加端到端
   用例；依赖不可用时用 `skipTest` 明确跳过。
8. **规范名优先于别名**：`formats.normalize()` 先判断 token 是否本身是规范
   格式，再看别名表。别名表里有大量宽泛映射（`docm → docx`、`avif → pdf`、
   `mka → aiff`），若让它们覆盖规范名，新增格式会永远不可达。
9. **能力要按运行时探测**：`image.py` 的可读写格式集合由 `Image.SAVE` /
   `Image.OPEN` 推导，`Converter.available()` 必须真实调用 `require()`。
   不允许在代码里写死「本机装了某个可选依赖」。
10. **跨平台**：二进制用 `deps.resolve_binary()`（PATH → 平台常见安装位置 →
   环境变量覆盖），字体用 `fonts.load_font()`，子进程输出统一按 UTF-8 解码。
   不要写死 `C:/Windows/...`、`/usr/bin/...` 之类的路径。
11. **禁止字节级空转链路**：`find_route()` 会拒绝「压缩 + 解压同一份字节」的
   路由。新增字节级包装器时必须保持这一守卫有效，否则任意格式对都会被判定
   为可转换，并写出内容错误的文件。

## 新增转换器

1. 在 `convert_anything/converters/` 中继承 `Converter`。
2. 设置 `name`、`sources`、`targets`、`cost`、`requires`、`note`。
   selector 支持单格式（`"mp3"`）与整组（`"@image"`）。
3. 实现 `run(source: Path, target: Path, ctx: ConvertContext) -> None`；
   选项通过 `ctx.options` / `ctx.flag()` / `ctx.number()` 读取。
4. 模块末尾调用 `register(YourConverter())`；`base.ensure_loaded()` 会导入
   所有转换器模块。
5. 在 `references/formats.md`（skill 文档）与 README 的格式表中同步能力说明。

## Skill

`skills/convert-anything/SKILL.md` 是本项目的核心交付物。它以自然语言请求为
入口，指导 Agent 完成探测 → 路由 → 转换 → 验证闭环；`references/` 按需加载，
`scripts/convert.py` 是 CLI 的薄包装，必须能从仓库根目录运行。

修改 `convert_anything/` 中的运行时代码后，必须同步复制一份到
`skills/convert-anything/scripts/convert_anything/`，保证通过 `npx skills add`
单独安装 skill 的用户拿到同样的能力。可用 `diff -r --exclude=__pycache__
convert_anything skills/convert-anything/scripts/convert_anything` 核对一致性。

修改转换能力时，必须同步检查：SKILL.md 的工作流与示例请求、`references/` 中的
格式与选项表、README 的 Agent 使用章节。Skill 格式必须通过官方
`quick_validate.py` / `package_skill.py` 校验。仓库根目录的 `install.py` 用于
自动安装 skill 并运行 `doctor` 验证，改动安装路径约定时须同步更新该脚本。

## 提交前检查清单

- `python -m unittest discover -s tests` 全部通过。
- `python -m convert_anything doctor` 无异常。
- `python -m convert_anything formats` 中的格式表与 README 一致。
- 若改动 README 图表，保留 `docs/assets/` 的明暗两套 SVG，并使用 Archify
  重新导出（源候选文件在 `.archify/`）。
