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

<p align="center">可辨識 <b>1806 種格式／副檔名／容器名稱</b>，可路由到 446 種標準輸出格式（301 個轉換器），涵蓋文字、圖片、音訊、影片與壓縮檔；在本機執行，不下傳檔案。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.zh-TW.dark.svg">
    <img src="assets/format-conversion-cover.zh-TW.light.svg" alt="任意輸入到任意輸出：1806 種可辨識格式匯入本機 convert-anything Skill，再輸出為 446 種經驗證的格式；用 npx skills add justjavac/convert-anything 安裝">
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
- **辨識範圍**：1806 種可辨識輸入格式名（真實副檔名、編碼器名稱、容器格式與別名，含 ffmpeg demuxer 名稱）；路由層保留 446 種標準輸出格式，由 301 個轉換器執行，提供 12156 對直接轉換能力；在 198,470 個有序格式對中，有 191,389 對（96.4%）可經多步路由打通。
- **跨類別橋接**：文字 → 圖片／SVG／PDF（拉丁文字可選取）；PDF → 圖片；圖片 → ASCII／選用 OCR；影片 → 音訊／單帧／GIF；音訊 → 波形圖；目錄 ↔ 壓縮檔。
- **文件與文字**：用 pypdf 擷取 PDF 真實文字；擷取 DOCX/XLSX/PPTX（含啟用巨集與範本變體）、ODF（ODT/ODS/ODP）、EPUB、RTF、Jupyter Notebook 與 FB2 文字；工作表可匯出 CSV/TSV；SRT ↔ WebVTT、ASS/SSA、SBV、LRC 字幕互轉。
- **應用程式格式**：SQLite 資料表、iCalendar 行程、vCard 聯絡人、GPX 軌跡與 eml/mbox 郵件可匯出 JSON/CSV；Apple plist 與 Java properties 可互轉；支援 TTML、SubViewer、SAMI 字幕。
- **地理與開發資料**：KML / GeoJSON / WKT 幾何互轉；擷取 RSS/Atom 條目與網站地圖；彙整 HAR 請求與 JUnit 測試結果；重建 Graphviz DOT 圖與 `.env` 設定。
- **生物、財務與寫作**：轉換 FASTA/FASTQ 序列、BED/GFF/GenBank 註釋與序列記錄；交換 QIF/OFX 交易；Mermaid 圖表與 DOT 互轉，reStructuredText/Org-mode 與 Markdown 互轉。
- **維運、機器學習、3D 與修補**：解析 syslog 與 Apache/Nginx 存取日誌、交換 hosts 檔；轉換 Weka ARFF 與 LIBSVM 資料集；透過頂點/面結構互轉 OBJ/STL/PLY/OFF 網格；將統一差異修補轉為 JSON/CSV。
- **文獻、二進位與系統資料**：轉換 BibTeX/RIS 文獻條目、CBOR/MessagePack/BSON 二進位負載、PDB/SAM/Newick 生物記錄、crontab/fstab/LDIF/.desktop 設定、AsciiDoc/MediaWiki/LaTeX 標記、Prometheus 指標、PCAP 封包擷取、MT940 對帳單、MDL SDF 分子與 OpenStreetMap XML。
- **設定、可觀測性與專業記錄**：轉換 JSONC/JSON5 與 Protocol Buffers 文字（pbtxt）、systemd 單元、SSH 設定與 DNS 區域檔、logfmt 與 InfluxDB 行協定、Ledger 帳本與 CAMT.053 對帳單、GTF 註記、XYZ 座標與 G-code、西洋棋 PGN 與圍棋 SGF 棋譜、TCX/NMEA GPS 軌跡、OPML 大綱、MHTML/WARC 網頁封存、BBCode 標記與 roff man 手冊。
- **登錄檔、憑證與專業日誌**：轉換 Windows 登錄檔匯出（.reg）、PEM/DER 憑證與金鑰、StatsD 與 Graphite 指標、ArcSight CEF 與 LTSV 日誌、FIX 協定訊息、Beancount 帳本、Tripos MOL2 分子、Clustal/Stockholm 多序列比對、PCAPNG 擷取、Textile/Creole/POD 標記，以及 M3U/PLS/XSPF 播放清單與 CUE 光碟映像表。
- **應用程式設定、網路與科學資料**：轉換 Dockerfile、pkg-config、X resources、WireGuard 設定與 robots.txt；解析 Apache/Nginx 錯誤日誌、W3C 擴充日誌、NetFlow v5 匯出與 nmap XML 掃描結果；轉換 NumPy `.npy` 陣列、WIG 軌跡、PHYLIP 比對、CML 分子、GEDCOM 家譜、gettext PO 目錄、SPDX 文件、RDoc 標記、S-表達式、bencode 資料與 JWT 權杖。
- **開發設定、安全與科學資料**：轉換 HCL/Terraform、nginx、Apache httpd、git config、Makefile、Debian control、netrc、resolv.conf 與 sysctl 設定；解析 OpenSSH 公鑰與 known_hosts 條目；轉換 QRadar LEEF、Zeek TSV 與 Snort/Suricata 告警；處理 NEXUS 與 mmCIF 結構、SMILES 分子、EDN、GML 圖與 RDF N-Triples。
- **辦公文件與電子試算表**：處理巨集範本與放映格式（DOTM、XLTM、XLAM、POTM、PPSX、PPSM）、扁平 OpenDocument XML（FODT、FODS、FODP）、Word 2003 WordprocessingML 與 Excel 2003 SpreadsheetML；從 XPS、OFD、Visio VSDX 與 Outlook MSG 擷取文字；往返轉換 SYLK、DIF、dBASE DBF 與 Gnumeric 電子試算表；draw.io 圖表與 JSON 互轉。
- **電子書、字型與文獻**：從 MOBI/AZW3 電子書、Apple Mail EMLX 郵件與 AbiWord ABW 文件擷取文字與中繼資料；將 TTF/OTF 字型重新封裝為 WOFF 並讀取字型中繼資料；在 CSL JSON、MEDLINE/NBIB、EndNote 與 MODS 文獻格式間互轉；轉換 PAF/GFA/EMBL 生物記錄、N-Quads/Turtle RDF、ASX/WPL 播放清單與 MPL2/SCC（CEA-608）字幕。
- **舊版 Office、壓縮檔、3D 與更多格式**：從 Word/Excel/PowerPoint 97-2003 二進位檔案（DOC、XLS、PPT）擷取文字與表格；封裝與解開 ar/cpio 壓縮檔，並以 LZMA 或 lzip 壓縮單一檔案；往返轉換 3MF 與 glTF 2.0 三角網格；轉換 JSON5、Hjson 與 UBJSON 資料；交換 MDL MOL 與 AutoDock PDBQT 分子、西洋棋 FEN/EPD 局面、SMIL 播放清單與 USF 字幕；擷取 TTC 字型集合、讀取 BDF 點陣字型。
- **圖片、影音與軟體套件格式**：讀取 XPM 與 PSD 圖片；轉碼 MP2、AU 音訊與 MPEG 節目串流（MPG）影片；以 Unix compress（`.Z`）壓縮單一檔案並解析 Debian `.deb` 套件；處理 ODF 圖形與範本（ODG、FODG、OTT、OTS、OTP）；轉換 MicroDVD 字幕、TAP 測試結果、COLLADA（DAE）與 AMF 網格、IGC 滑翔機飛行日誌、KDL 文件、logrotate 設定與 AFM 字型度量。
- **圖像、媒體與交換格式**：讀取 CUR/FLI 影像；轉碼 GSM/Voc 音訊與原生 MPEG-1/2 影片（M1V/M2V）；檢查 JAR/APK/Wheel 套件；擷取 DocBook 與 PostScript 文字；交換 SARIF 結果、Gherkin 特性、GROMACS/PQR 結構、HAProxy/dnsmasq 設定、RON 資料、UCI 棋步列表與 NumPy NPZ 封存。
- **跨平台可用**：Windows / macOS / Linux 行為一致；ffmpeg 與 Tesseract 可在 PATH 之外自動尋找，掃描系統字型（含中日韓），並強制 UTF-8 輸入輸出。
- **失敗也說清楚**：明確區分「不支援」「缺少依賴」「編碼失敗」，並給出下一步建議。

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

## Agent 內部工作流程

1. **偵測**：確認輸入路徑與格式，副檔名不明時改用魔數嗅探。
2. **路由**：查詢 `SOURCE → TARGET` 的最短轉換器鏈，必要時串接中間格式。
3. **轉換**：依 Chain 執行，傳入品質、尺寸、位元率、時長等選項。
4. **驗證**：回讀輸出，確認非空且格式正確，再回報路徑、轉換鏈與有損步驟。

## 標準輸出格式

| 類別 | 標準格式 |
| --- | --- |
| 文字／資料 | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| 圖片 | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| 音訊 | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| 影片 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| 壓縮檔 | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`、目錄 |
| 文件 | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| 地理空間 | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| 結構化資料 | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| 生物序列 | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| 財務資料 | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| 標記 / 圖表 | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| 維運日誌 | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| 機器學習 | `arff` `libsvm` `npy` `npz` |
| 3D 網格 | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| 文獻引用 | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| 二進位序列化 | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| 系統設定 | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| 遙測 / 封包擷取 | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| 化學結構 | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| 遊戲棋譜 | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| 網頁封存 | `mhtml` `warc` `arc` `http` |
| 憑證 / 金鑰 | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| 播放清單 | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| 字型 | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1806 個輸入名稱（標準格式名與別名，例如 `jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h301`、`matroska`）會先正規化為上述標準格式再進入路由圖。
如此一來可接受大量真實格式名稱，又不致讓路由圖無限制膨脹。標準格式名優先於別名，
因此 `docm`、`avif`、`mka` 不會被改寫成其他格式。編碼器層級輸出以選項表達：
`-o codec=alac`（音訊）、`-o vcodec=libx301 -o acodec=aac`（影片）、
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

271 個端到端測試涵蓋文字／資料互轉、Markdown/HTML、文字渲染、圖片轉換與現代圖片格式
（AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC）、音訊／影片轉換（有 ffmpeg 時）、
文件與 PDF 文字擷取、工作表匯出 CSV、PDF 頁面渲染、文字轉 PDF（拉丁文字可選取、中日韓柵格化）、
字幕互轉、壓縮檔與單檔壓縮往返（含 7z、bz2、xz）、SVG 柵格化、路由守衛、自訂轉換器、
字型探索與 CLI。

- 跨領域轉換依賴中間格式，可能有損（例如 `video → ASCII` 只保留亮度結構）。
- 1806 指的是可辨識的輸入格式名稱總數（去重後的標準格式名、副檔名、編碼器名稱、容器名稱與別名）；實際解碼能力取決於 Pillow／ffmpeg／選用依賴。
- SVG 柵格化需要 resvg-py 或 CairoSVG；OCR 需要本機 Tesseract；PDF 頁面渲染用 pypdfium2，PDF 文字用 pypdf。
- 文字轉 PDF 以內建 Helvetica 輸出可選取文字；超出 Latin-1 的字元（中日韓、emoji）會渲染為無損頁面影像，並在結果中提示。
- 7z 依賴 py7zr；HEIC/HEIF 依賴 pillow-heif；Office/ODF/EPUB/RTF/Notebook/FB2 以標準庫擷取文字，不保留版面。
- LRC 沒有結束時間；轉成含時長的格式時，使用下一句起點或 3 秒預設值。
- 不提供語音合成或語音辨識模型；解壓縮會拒絕路徑遍歷，且不會執行壓縮檔內的檔案。

</details>

## License

[MIT](../LICENSE)
