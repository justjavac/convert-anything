# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <b>繁體中文</b> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.it.md">Italiano</a> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center"><b>任意格式 → 任意格式。專為 AI Agent 設計的格式轉換 Skill。</b></p>

<p align="center">可辨識 <b>2089 種格式／副檔名／容器名稱</b>，可路由到 546 種標準輸出格式（397 個轉換器），涵蓋文字、圖片、音訊、影片與壓縮檔；在本機執行，不下傳檔案。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.zh-TW.dark.svg">
    <img src="assets/format-conversion-cover.zh-TW.light.svg" alt="任意輸入到任意輸出：2089 種可辨識格式匯入本機 convert-anything Skill，再輸出為 546 種經驗證的格式；用 npx skills add justjavac/convert-anything 安裝">
  </picture>
</p>

## 先把這句話複製給 AI

> 請把 convert-anything skill 安裝到當前 Agent 的 skills 目錄：若工作區有 `install.py` 就執行 `python install.py --json`，否則執行 `npx skills add justjavac/convert-anything`。接著執行 `<skill>/scripts/convert.py doctor` 進行自我檢查，並把安裝路徑與結果告訴我。

安裝完成後，直接用自然語言下指令即可：

> 把 `./assets/logo.svg` 轉成 512×512 的 PNG，背景保持透明。

> 把 `interview.mp4` 的人聲抽成 192 kbps 的 mp3，再產生一張波形圖。

> 把 `data/` 目錄下所有 CSV 轉成 JSON，保留原本的子目錄結構。

> `report.md` 能變成 PDF 嗎？如果不能，告訴我中間會經過哪些格式。

不需要記指令、參數或格式別名。Agent 會自行辨識輸入、規劃轉換鏈、執行並驗證結果。

## 它能做什麼

- **任意格式互轉**：文字／資料、圖片、音訊、影片、壓縮檔之間互相轉換，必要時自動串接中間格式。
- **辨識範圍**：2089 種可辨識輸入格式名（真實副檔名、編碼器名稱、容器格式與別名，含 ffmpeg demuxer 名稱）；路由層保留 546 種標準輸出格式，由 397 個轉換器執行，提供 14392 對直接轉換能力；在 297,570 個有序格式對中，有 284,601 對（95.6%）可經多步路由打通。
- **跨類別橋接**：文字 → 圖片／SVG／PDF（拉丁文字可選取）；PDF → 圖片；圖片 → ASCII／選用 OCR；影片 → 音訊／單幀／GIF；音訊 → 波形圖；目錄 ↔ 壓縮檔。

| 領域 | 代表性能力 |
| --- | --- |
| 媒體與圖像 | Pillow 光柵格式（含 AVIF、HEIC、JPEG 2000、QOI）、SVG 柵格化、PDF 頁面渲染、ffmpeg 音影片轉碼、抽幀、波形圖、GIF、ASCII 與選用 OCR |
| 文件與辦公 | 從 PDF、DOCX/XLSX/PPTX、ODF、EPUB、RTF、Notebook、FB2 及舊版 Office 二進位抽取真實文字；支援巨集與範本變體；工作表匯出 CSV/TSV；字幕互轉 |
| 資料與交換 | JSON/CSV/YAML/TOML/XML、SQLite/plist/properties、CBOR/MessagePack/BSON/pickle，以及 IDL 與網路酬載（proto、Thrift、HOCON、Sieve、JSON-RPC、XML-RPC、SSE、JSON-LD，以及 EDI X12/EDIFACT、HL7 v2、XBRL 與 TaskPaper） |
| 專業領域 | 地理空間（KML/GeoJSON/WKT/WKB/GeoHash）、生物（FASTA/GenBank/PDB）、財務（QIF/OFX/MT940/Ledger）、系統設定與遙測、化學、3D 網格、文獻、播放清單、字型、棋譜、網頁封存、Gemtext、Vowpal Wabbit、VASP POSCAR、GeoPackage、二進位容器中繼資料（PE/COFF、ELF、Mach-O、WebAssembly、Java class、DICOM、CAB 與 DMG）、TopoJSON、Maven POM、.htaccess 與 .strings/.webloc/.url 捷徑、MIDI 樂譜、Radiance HDR/KTX2/Aseprite 素材、LZ4/CHM/DjVu 容器、Avro/Parquet/SAS/SPSS 資料集、Shapefile/KMZ 地圖、LAS/PCD 點雲、BAM 比對、IPFIX/sFlow 流量遙測、nftables 規則與 Android DEX 標頭、HDF5/MAT/RData/NetCDF/DuckDB/Arrow/ORC/mzML 資料集、Python 位元組碼、RAR/Snappy/VHD/QCOW2 容器、PKCS#12 金鑰庫、STEP/IGES/Blender 模型、OpenEXR 影像、OPA Rego 策略與 Ninja 建置檔 |
| 可靠性 | 跨平台（Windows / macOS / Linux）、魔數嗅探、UTF-8 輸入輸出，明確區分「不支援」「缺少依賴」「編碼失敗」 |

完整的 546 種標準輸出格式見下表；全部轉換器與選項見[格式參考](../skills/convert-anything/references/formats.md)。

---

<details>
<summary><b>以下是實作細節，一般使用者不必繼續閱讀</b></summary>

## 安裝與啟用

Skill 內建完整 Python 執行環境（`scripts/convert_anything/`）。透過 `npx skills add`
安裝後即可使用，不需要先 `pip install` 本專案。核心外部依賴是 Pillow 與 ffmpeg；
SVG 柵格化需要 resvg-py（或 CairoSVG），PDF 文字與頁面渲染分別需要 pypdf 與
pypdfium2，7z 需要 py7zr，HEIC/HEIF 需要 pillow-heif，OCR 需要 Tesseract。
缺少依賴時，`doctor` 會給出當前平台的安裝指令。

```bash
npx skills add justjavac/convert-anything
```

也可使用 repository 根目錄的跨平台安裝腳本：

```bash
python install.py                            # 自動偵測 Agent，安裝到當前專案
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # 一併安裝選用的 Python 依賴
python install.py --json                     # 給 Agent 讀取結構化結果
```

支援 `workbuddy`、`claude-code`、`codex`、`cursor`；其他 Agent 可用 `--target`
指定任意目錄。預設路徑分別為 `.workbuddy-ai/skills/`、`.claude/skills/`、
`.codex/skills/`、`.agents/skills/`。

Skill 套件內容：

| 檔案 | 用途 |
| --- | --- |
| `SKILL.md` | 觸發條件、自然語言工作流程、規則與錯誤處理 |
| `references/formats.md` | 格式清單、跨領域橋接、轉換選項 |
| `references/workflows.md` | 單檔、批次、影音與壓縮檔配方 |
| `scripts/convert.py` | 自包含包裝腳本，載入內建執行環境 |
| `scripts/convert_anything/` | 執行環境副本，確保單獨安裝 skill 也能使用 |

Skill 採用漸進式載入：Agent 一開始只讀取 `SKILL.md` 中繼資料，觸發後才載入本文，
需要特定格式或配方時才讀取 `references/`。

## 平台支援

Skill 可在 Windows、macOS 與 Linux 上執行（Python 3.10+）；路徑、字型與子程序呼叫皆依平台處理。

| 關注點 | 行為 |
| --- | --- |
| 二進位搜尋 | 先在 `PATH` 中尋找 `ffmpeg`、`ffprobe` 與 `tesseract`，再掃描 winget/Scoop/Chocolatey/Homebrew 與發行版常見安裝位置；可用 `CONVERT_ANYTHING_FFMPEG`、`CONVERT_ANYTHING_FFPROBE`、`CONVERT_ANYTHING_TESSERACT` 絕對路徑覆寫。 |
| 字型 | 掃描系統字型目錄（`%WINDIR%\Fonts`、`/System/Library/Fonts`、`/usr/share/fonts` 及使用者字型目錄）；文字含中日韓字元時自動優先選用支援 CJK 的字型，也可用 `-o font=/path/to/font.ttf` 指定。 |
| 文字編碼 | 輸出統一 UTF-8；CLI 的 stdout/stderr 也重設為 UTF-8，確保 `cmd.exe` 與 PowerShell 下的非 ASCII 路徑可用。 |
| 安裝提示 | `doctor` 印出目前平台對應的安裝命令（`winget`、`brew`、`apt`），不會寫死單一作業系統。 |
| 選用編解碼器 | AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS 與 HEIC 僅在已安裝的 Pillow（及 pillow-heif）確實支援編碼時出現，不會宣傳執行時會失敗的路徑。 |

## Agent 內部工作流程

1. **偵測**：確認輸入路徑與格式，副檔名不明時改用魔數嗅探。
2. **路由**：查詢 `SOURCE → TARGET` 的最短轉換器鏈，必要時串接中間格式。
3. **轉換**：依 Chain 執行，傳入品質、尺寸、位元率、時長等選項。
4. **驗證**：回讀輸出，確認非空且格式正確，再回報路徑、轉換鏈與有損步驟。

## 標準輸出格式

| 類別 | 標準格式 |
| --- | --- |
| 文字／資料 | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| 圖片 | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| 音訊 | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| 影片 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| 壓縮檔 | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2`、目錄 |
| 二進位容器 | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc`（中繼資料，僅輸入） |
| 文件 | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` `djvu` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| 地理空間 | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` `gpkg` `shp` `kmz` |
| 結構化資料 | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| 生物序列 | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| 財務資料 | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| 標記 / 圖表 | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| 維運日誌 | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| 機器學習 | `arff` `libsvm` `npy` `npz` `vw` |
| 3D 網格 | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` `dxf` `las` `pcd` `step` `iges` `blend` |
| 文獻引用 | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| 二進位序列化 | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| 系統設定 | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| 遙測 / 封包擷取 | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| 化學結構 | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| 遊戲棋譜 | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| 網頁封存 | `mhtml` `warc` `arc` `http` |
| 憑證 / 金鑰 | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| 播放清單 | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| 字型 | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` `psf` `pfb` `pfa` |

2089 個輸入名稱（標準格式名與別名，例如 `jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h265`、`matroska`）會先正規化為上述標準格式再進入路由圖。
如此一來可接受大量真實格式名稱，又不致讓路由圖無限制膨脹。標準格式名優先於別名，
因此 `docm`、`avif`、`mka` 不會被改寫成其他格式。編碼器層級輸出以選項表達：
`-o codec=alac`（音訊）、`-o vcodec=libx265 -o acodec=aac`（影片）、
`-o lossless=true`（圖片轉 PDF 無損）。

## 底層執行層（手動使用或除錯）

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

| 指令 | 用途 |
| --- | --- |
| `convert INPUT OUTPUT` | 轉換；支援 `-f/--from`、`-t/--to`、`-o KEY=VALUE`、`--overwrite`、`--verbose`、`--json` |
| `probe INPUT` | 嗅探格式、大小與 ffprobe/Pillow 中繼資料 |
| `route SOURCE TARGET` | 列印轉換器鏈 |
| `formats` | 列出標準格式與引擎 |
| `doctor` | 檢查依賴；回報 `formats` / `aliases` / `converters` 數量 |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | 批次轉換，`-r` 表示遞迴 |

Python API：

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## 擴充能力

繼承 `Converter`，宣告來源／目標 selector（單一格式如 `"mp3"`，或整個群組如 `"@image"`）、
成本與依賴，實作 `run()` 後註冊即可；路由器會自動把它納入多步驟鏈：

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

新增輸入別名請編輯 `convert_anything/alias_data.py`；修改執行環境程式碼後請同步內建副本。
詳細約定見 [AGENTS.md](../AGENTS.md)。

## 測試與限制

```bash
python -m unittest discover -s tests -v
```

322 個端到端測試涵蓋文字／資料互轉、Markdown/HTML、文字渲染、圖片轉換與現代圖片格式
（AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC）、音訊／影片轉換（有 ffmpeg 時）、
文件與 PDF 文字擷取、工作表匯出 CSV、PDF 頁面渲染、文字轉 PDF（拉丁文字可選取、中日韓柵格化）、
字幕互轉、壓縮檔與單檔壓縮往返（含 7z、bz2、xz）、SVG 柵格化、路由守衛、自訂轉換器、
字型探索與 CLI。

- 跨領域轉換依賴中間格式，可能有損（例如 `video → ASCII` 只保留亮度結構）。
- 2089 指的是可辨識的輸入格式名稱總數（去重後的標準格式名、副檔名、編碼器名稱、容器名稱與別名）；實際解碼能力取決於 Pillow／ffmpeg／選用依賴。
- SVG 柵格化需要 resvg-py 或 CairoSVG；OCR 需要本機 Tesseract；PDF 頁面渲染用 pypdfium2，PDF 文字用 pypdf。
- 文字轉 PDF 以內建 Helvetica 輸出可選取文字；超出 Latin-1 的字元（中日韓、emoji）會渲染為無損頁面影像，並在結果中提示。
- 7z 依賴 py7zr；HEIC/HEIF 依賴 pillow-heif；Office/ODF/EPUB/RTF/Notebook/FB2 以標準庫擷取文字，不保留版面。
- LRC 沒有結束時間；轉成含時長的格式時，使用下一句起點或 3 秒預設值。
- 不提供語音合成或語音辨識模型；解壓縮會拒絕路徑遍歷，且不會執行壓縮檔內的檔案。

</details>

## License

[MIT](../LICENSE)
