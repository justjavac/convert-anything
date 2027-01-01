# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.zh-TW.md">繁體中文</a> ·
  <b>日本語</b> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.it.md">Italiano</a> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center"><b>あらゆる形式 → あらゆる形式。AI Agent 向けの形式変換 Skill です。</b></p>

<p align="center">テキスト、画像、音声、動画、アーカイブを対象に <b>1806 の形式・拡張子・コンテナ名</b> を認識し、301 のコンバーターで 446 の標準出力形式へルーティング。ローカルで動作し、ファイルはアップロードされません。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.ja.dark.svg">
    <img src="assets/format-conversion-cover.ja.light.svg" alt="あらゆる入力からあらゆる出力へ：1806 の認識形式がローカルの convert-anything Skill に集まり、検証済みの 446 形式として出力されます。インストールは npx skills add justjavac/convert-anything">
  </picture>
</p>

## まずこのプロンプトを AI に渡してください

> convert-anything skill を現在の Agent の skills ディレクトリにインストールしてください。ワークスペースに `install.py` があれば `python install.py --json` を、なければ `npx skills add justjavac/convert-anything` を実行してください。その後 `<skill>/scripts/convert.py doctor` で動作確認を行い、インストール先と結果を報告してください。

インストール後は、自然な日本語で依頼するだけです：

> `./assets/logo.svg` を透過背景の 512×512 PNG に変換して。

> `interview.mp4` から声だけを 192 kbps の mp3 として抽出し、波形画像も作って。

> `data/` 内のすべての CSV を JSON に変換。サブディレクトリ構造は維持して。

> `report.md` は PDF にできますか？できないなら、中継する形式を教えて。

コマンド構文、パラメータ、形式エイリアスを覚える必要はありません。Agent が入力を判定し、変換チェーンを組み、実行して結果を検証します。

## できること

- **任意の形式間の変換**：テキスト／データ、画像、音声、動画、アーカイブを相互変換。必要なら中間形式を自動でチェーンします。
- **認識範囲**：1806 の認識可能な入力形式名（実際の拡張子、コーデック名、コンテナ名、別名。ffmpeg の demuxer 名を含む）。ルーターは 446 の標準出力形式を 301 のコンバーターで実行し、12156 組の直接変換ペアを備えます。198,470 組の順序付き形式ペアのうち 191,389 組（96.4%）が多段ルーティングで到達可能です。
- **領域をまたぐ橋渡し**：テキスト → 画像／SVG／PDF（ラテン文字は選択可能）、PDF → 画像、画像 → ASCII／任意の OCR、動画 → 音声／フレーム／GIF、音声 → 波形、ディレクトリ ↔ アーカイブ。
- **ドキュメントとテキスト**：pypdf で PDF の実際のテキストを抽出し、DOCX/XLSX/PPTX（マクロ有効・テンプレート版を含む）、ODF（ODT/ODS/ODP）、EPUB、RTF、Jupyter Notebook、FB2 からもテキストを抽出。ワークシートは CSV/TSV へ書き出し可能。SRT ↔ WebVTT、ASS/SSA、SBV、LRC の相互変換にも対応。
- **アプリケーション形式**：SQLite テーブル、iCalendar イベント、vCard 連絡先、GPX トラック、eml/mbox メールを JSON/CSV へ書き出し。Apple plist と Java properties の相互変換、TTML/SubViewer/SAMI 字幕にも対応。
- **GIS・フィード・開発データ**：KML/GeoJSON/WKT の幾何変換、RSS/Atom エントリとサイトマップの抽出、HAR トレースと JUnit 結果の集計、Graphviz DOT グラフや `.env` 設定の再構築に対応。
- **生物・財務・執筆**：FASTA/FASTQ 配列、BED/GFF/GenBank 注釈と配列レコードを変換し、QIF/OFX 取引を交換。Mermaid 図と DOT、reStructuredText/Org-mode と Markdown を相互変換。
- **運用・ML・3D・パッチ**：syslog と Apache/Nginx アクセスログを解析し、hosts ファイルを交換。Weka ARFF と LIBSVM データセットを変換し、OBJ/STL/PLY/OFF メッシュを頂点/面構造で相互変換。統一差分パッチを JSON/CSV 化。
- **文献・バイナリ・システムデータ**：BibTeX/RIS 文献、CBOR/MessagePack/BSON ペイロード、PDB/SAM/Newick 生物レコード、crontab/fstab/LDIF/.desktop 設定、AsciiDoc/MediaWiki/LaTeX マークアップ、Prometheus メトリクス、PCAP キャプチャ、MT940 明細、MDL SDF 分子、OpenStreetMap XML を変換。
- **設定・可観測性・専門レコード**：JSONC/JSON5 と Protocol Buffers テキスト（pbtxt）、systemd ユニット、SSH 設定、DNS ゾーンファイル、logfmt と InfluxDB ラインプロトコル、Ledger 仕訳帳と CAMT.053 明細、GTF 注釈、XYZ 座標と G-code、チェス PGN と囲碁 SGF 棋譜、TCX/NMEA GPS トラック、OPML アウトライン、MHTML/WARC ウェブアーカイブ、BBCode と roff man ページを変換。
- **レジストリ・証明書・専門ログ**：Windows レジストリ書き出し（.reg）、PEM/DER 証明書と鍵、StatsD と Graphite メトリクス、ArcSight CEF と LTSV ログ、FIX プロトコルメッセージ、Beancount 仕訳帳、Tripos MOL2 分子、Clustal/Stockholm 多重配列アラインメント、PCAPNG キャプチャ、Textile/Creole/POD マークアップ、M3U/PLS/XSPF プレイリストと CUE シートを変換。
- **アプリ設定・ネットワーク・科学データ**：Dockerfile、pkg-config、X resources、WireGuard 設定、robots.txt を変換。Apache/Nginx エラーログ、W3C 拡張ログ、NetFlow v5 エクスポート、nmap XML スキャンを解析。NumPy `.npy` 配列、WIG トラック、PHYLIP アラインメント、CML 分子、GEDCOM 家系図、gettext PO カタログ、SPDX ドキュメント、RDoc マークアップ、S 式、bencode データ、JWT トークンを変換。
- **開発設定・セキュリティ・科学データ**：HCL/Terraform、nginx、Apache httpd、git config、Makefile、Debian control、netrc、resolv.conf、sysctl 設定を変換。OpenSSH 公開鍵と known_hosts エントリを解析。QRadar LEEF、Zeek TSV、Snort/Suricata アラートを変換。NEXUS と mmCIF 構造、SMILES 分子、EDN、GML グラフ、RDF N-Triples を扱います。
- **オフィス文書とスプレッドシート**：マクロテンプレートとスライドショー（DOTM、XLTM、XLAM、POTM、PPSX、PPSM）、フラット OpenDocument XML（FODT、FODS、FODP）、Word 2003 WordprocessingML、Excel 2003 SpreadsheetML を扱います。XPS、OFD、Visio VSDX、Outlook MSG からテキストを抽出。SYLK、DIF、dBASE DBF、Gnumeric スプレッドシートを相互変換。draw.io 図と JSON を相互変換します。
- **電子書籍・フォント・参考文献**：MOBI/AZW3 電子書籍、Apple Mail EMLX メッセージ、AbiWord ABW 文書からテキストとメタデータを抽出。TTF/OTF フォントを WOFF に再パッケージしフォントメタデータを読み取り。CSL JSON、MEDLINE/NBIB、EndNote、MODS の文献形式を相互変換。PAF/GFA/EMBL の生物配列レコード、N-Quads/Turtle RDF、ASX/WPL プレイリスト、MPL2/SCC（CEA-608）字幕を変換します。
- **旧 Office・アーカイブ・3D など**：Word/Excel/PowerPoint 97-2003 バイナリ（DOC、XLS、PPT）からテキストと表を抽出。ar/cpio アーカイブの作成・展開と LZMA／lzip による単一ファイル圧縮。3MF と glTF 2.0 三角メッシュの往復変換。JSON5、Hjson、UBJSON の変換。MDL MOL と AutoDock PDBQT 分子、チェス FEN/EPD 局面、SMIL プレイリスト、USF 字幕の変換。TTC フォントコレクションの抽出と BDF ビットマップフォントの読み取り。
- **画像・音声・動画・パッケージ形式**：XPM と PSD 画像の読み取り、MP2・AU 音声と MPEG プログラムストリーム（MPG）動画の変換、Unix compress（`.Z`）による単一ファイル圧縮と Debian `.deb` パッケージの解析、ODF グラフィックとテンプレート（ODG・FODG・OTT・OTS・OTP）の処理、MicroDVD 字幕・TAP テスト結果・COLLADA（DAE）／AMF メッシュ・IGC グライダー飛行ログ・KDL 文書・logrotate 設定・AFM フォントメトリクスの変換。
- **画像・メディア・交換形式**：CUR/FLI 画像を読み取り、GSM/Voc 音声と生の MPEG-1/2 動画（M1V/M2V）をトランスコードし、JAR/APK/Wheel パッケージを検査し、DocBook と PostScript のテキストを抽出し、SARIF 結果、Gherkin フィーチャー、GROMACS/PQR 構造、HAProxy/dnsmasq 設定、RON データ、UCI 指手一覧、NumPy NPZ アーカイブを相互変換します。
- **クロスプラットフォーム**：Windows / macOS / Linux で同じ動作。ffmpeg と Tesseract は PATH 外も自動探索し、システムフォント（CJK 含む）を走査し、UTF-8 入出力を強制します。
- **失敗も明確**：「未対応」「依存関係不足」「エンコード失敗」を区別し、次の手順を提示します。

---

<details>
<summary><b>以下は実装の詳細です。一般ユーザーはここで読み終えて構いません</b></summary>

## インストールと有効化

Skill は完全な Python ランタイム（`scripts/convert_anything/`）を同梱しています。
`npx skills add` でインストールすれば、このプロジェクトを pip で入れる必要はありません。
中核の外部依存は Pillow と ffmpeg です。SVG ラスタライズには resvg-py（または
CairoSVG）、PDF テキストとページ描画にはそれぞれ pypdf と pypdfium2、7z には py7zr、
HEIC/HEIF には pillow-heif、OCR には Tesseract が必要です。
不足していれば `doctor` が現在のプラットフォーム向けのインストール手順を通知します。

```bash
npx skills add justjavac/convert-anything
```

リポジトリ直下にはクロスプラットフォームのインストールスクリプトもあります：

```bash
python install.py                            # Agent を自動判定し、プロジェクトスコープにインストール
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # 任意の Python 依存もまとめて導入
python install.py --json                     # Agent 向けの構造化出力
```

対応 Agent：`workbuddy`、`claude-code`、`codex`、`cursor`。その他は `--target` で指定します。
既定のインストール先：`.workbuddy-ai/skills/`、`.claude/skills/`、`.codex/skills/`、`.agents/skills/`。

Skill パッケージの内容：

| ファイル | 役割 |
| --- | --- |
| `SKILL.md` | トリガー、自然言語ワークフロー、ルール、エラー処理 |
| `references/formats.md` | 形式一覧、领域間ブリッジ、コンバーターオプション |
| `references/workflows.md` | 単一ファイル、一括、メディア、アーカイブのレシピ |
| `scripts/convert.py` | 同梱ランタイムを読み込む自己完結型ラッパー |
| `scripts/convert_anything/` | Skill 単体インストールでも動くランタイムのコピー |

Skill は段階的読み込みを採用しています。Agent は最初に `SKILL.md` のメタデータだけを見て、
トリガー時に本文を読み込み、必要なときだけ `references/` を参照します。

## Agent の内部ワークフロー

1. **判定**：入力パスと形式を確認。拡張子が曖昧ならマジックバイトで嗅探します。
2. **ルーティング**：`SOURCE → TARGET` の最短コンバーター鎖を照会し、必要なら中間形式を串联します。
3. **変換**：品質、サイズ、ビットレート、長さなどのオプションを渡して鎖を実行します。
4. **検証**：出力を読み直し、空でなく正しい形式であることを確認し、パス・鎖・損失ステップを報告します。

## 標準出力形式

| カテゴリ | 標準形式 |
| --- | --- |
| テキスト／データ | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| 画像 | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| 音声 | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| 動画 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| アーカイブ | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`、ディレクトリ |
| ドキュメント | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| 地理情報 | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| 構造化データ | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| 生物配列 | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| 財務データ | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| マークアップ / 図 | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| 運用ログ | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| 機械学習 | `arff` `libsvm` `npy` `npz` |
| 3D メッシュ | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| 文献引用 | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| バイナリシリアライズ | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| システム設定 | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| テレメトリ / キャプチャ | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| 化学構造 | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| ゲーム棋譜 | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| ウェブアーカイブ | `mhtml` `warc` `arc` `http` |
| 証明書 / 鍵 | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| プレイリスト | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| フォント | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1806 個の入力名（標準形式名と別名、例：`jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h301`、`matroska`）はルーティング前にこれらの標準形式へ正規化されます。
多数の実際の形式名を受け付けつつ、ルーティンググラフの膨張を抑えます。標準形式名は別名より
優先されるため、`docm`、`avif`、`mka` が別形式へ書き換わることはありません。
コーデック単位の出力はオプションで指定します：`-o codec=alac`（音声）、
`-o vcodec=libx301 -o acodec=aac`（動画）、`-o lossless=true`（画像 → PDF を可逆で）。

## 内部の実行層（手動利用・デバッグ用）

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

| コマンド | 用途 |
| --- | --- |
| `convert INPUT OUTPUT` | 変換。`-f/--from`、`-t/--to`、`-o KEY=VALUE`、`--overwrite`、`--verbose`、`--json` を対応 |
| `probe INPUT` | 形式、サイズ、ffprobe/Pillow メタデータを調査 |
| `route SOURCE TARGET` | コンバーター鎖を表示 |
| `formats` | 標準形式とエンジンを一覧表示 |
| `doctor` | 依存関係を検査し `formats` / `aliases` / `converters` の数を報告 |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | 一括変換。`-r` で再帰 |

Python API：

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## 拡張

`Converter` を継承し、source/target セレクタ（単一形式 `"mp3"` またはグループ `"@image"`）、
コスト、依存関係を宣言し、`run()` を実装して登録するだけです。ルーターが自動的に組み込みます：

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

入力エイリアスは `convert_anything/alias_data.py` に追加します。ランタイムを変更したら
同梱コピーも同期してください。規約は [AGENTS.md](../AGENTS.md) を参照してください。

## テストと制限

```bash
python -m unittest discover -s tests -v
```

271 の End-to-End テストがテキスト／データ相互変換、Markdown/HTML、テキスト描画、
画像変換と ASCII 化、現代的な画像形式（AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC）、
音声／動画変換（ffmpeg がある場合）、ドキュメントと PDF のテキスト抽出、ワークシートの CSV 書き出し、
PDF ページ描画、テキスト → PDF（ラテン文字は選択可能、CJK はラスタライズ）、字幕の相互変換、
アーカイブと単一ファイル圧縮の往復（7z、bz2、xz を含む）、SVG ラスタライズ、ルーティングのガード、
カスタムコンバーター、フォント探索、CLI をカバーします。

- 領域をまたぐ変換は中間形式を使うため損失があり得ます（例：`video → ASCII` は輝度構造のみ保持）。
- 1806 は認識できる入力形式名の総数（重複を除いた標準形式名・拡張子・コーデック名・コンテナ名・別名）です。実際のデコード能力は Pillow／ffmpeg／任意依存に左右されます。
- SVG ラスタライズには resvg-py または CairoSVG、OCR にはローカルの Tesseract、PDF ページ描画には pypdfium2、PDF テキストには pypdf を使います。
- テキスト → PDF は内蔵 Helvetica で選択可能なテキストを書き出します。Latin-1 外の文字（CJK、絵文字）は可逆なページ画像として描画され、結果に注記されます。
- 7z は py7zr、HEIC/HEIF は pillow-heif を使用します。Office/ODF/EPUB/RTF/Notebook/FB2 は標準ライブラリでテキストを抽出し、レイアウトは保持しません。
- LRC には終了時刻がないため、時間付き形式へ変換するときは次のキュー開始時刻または 3 秒の既定値を使います。
- 音声合成・音声認識モデルは含みません。アーカイブ展開はパス走査を拒否し、内部ファイルを実行しません。

</details>

## License

[MIT](../LICENSE)
