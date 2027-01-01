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

<p align="center">テキスト、画像、音声、動画、アーカイブを対象に <b>2089 の形式・拡張子・コンテナ名</b> を認識し、397 のコンバーターで 546 の標準出力形式へルーティング。ローカルで動作し、ファイルはアップロードされません。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.ja.dark.svg">
    <img src="assets/format-conversion-cover.ja.light.svg" alt="あらゆる入力からあらゆる出力へ：2089 の認識形式がローカルの convert-anything Skill に集まり、検証済みの 546 形式として出力されます。インストールは npx skills add justjavac/convert-anything">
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
- **認識範囲**：2089 の認識可能な入力形式名（実際の拡張子、コーデック名、コンテナ名、別名。ffmpeg の demuxer 名を含む）。ルーターは 546 の標準出力形式を 397 のコンバーターで実行し、14392 組の直接変換ペアを備えます。297,570 組の順序付き形式ペアのうち 284,601 組（95.6%）が多段ルーティングで到達可能です。
- **領域をまたぐ橋渡し**：テキスト → 画像／SVG／PDF（ラテン文字は選択可能）、PDF → 画像、画像 → ASCII／任意の OCR、動画 → 音声／フレーム／GIF、音声 → 波形、ディレクトリ ↔ アーカイブ。

| 領域 | 主な能力 |
| --- | --- |
| メディアと画像 | Pillow ラスター形式（AVIF、HEIC、JPEG 2000、QOI を含む）、SVG ラスター化、PDF ページ描画、ffmpeg による音声・動画トランスコード、フレーム抽出、波形、GIF、ASCII、任意の OCR |
| 文書とオフィス | PDF、DOCX/XLSX/PPTX、ODF、EPUB、RTF、Notebook、FB2、旧 Office バイナリからのテキスト抽出；マクロ・テンプレート版に対応；ワークシートの CSV/TSV 書き出し；字幕の相互変換 |
| データと交換形式 | JSON/CSV/YAML/TOML/XML、SQLite/plist/properties、CBOR/MessagePack/BSON/pickle、IDL と通信ペイロード（proto、Thrift、HOCON、Sieve、JSON-RPC、XML-RPC、SSE、JSON-LD、EDI X12/EDIFACT、HL7 v2、XBRL、TaskPaper） |
| 専門領域 | 地理空間（KML/GeoJSON/WKT/WKB/GeoHash）、生物（FASTA/GenBank/PDB）、財務（QIF/OFX/MT940/Ledger）、設定・テレメトリ、化学、3D メッシュ、文献、プレイリスト、フォント、棋譜、ウェブアーカイブ、Gemtext、Vowpal Wabbit、VASP POSCAR、GeoPackage、バイナリコンテナメタデータ（PE/COFF、ELF、Mach-O、WebAssembly、Java class、DICOM、CAB、DMG）、TopoJSON、Maven POM、.htaccess、.strings/.webloc/.url ショートカット、MIDI、Radiance HDR/KTX2/Aseprite、LZ4/CHM/DjVu コンテナ、Avro/Parquet/SAS/SPSS データセット、Shapefile/KMZ 地図、LAS/PCD 点群、BAM アライメント、IPFIX/sFlow フロー、nftables ルール、Android DEX ヘッダ、HDF5/MAT/RData/NetCDF/DuckDB/Arrow/ORC/mzML データセット、Python バイトコード、RAR/Snappy/VHD/QCOW2 コンテナ、PKCS#12 キーストア、STEP/IGES/Blender モデル、OpenEXR 画像、OPA Rego ポリシー、Ninja ビルドファイル |
| 信頼性 | クロスプラットフォーム（Windows / macOS / Linux）、マジックバイトによる嗅探、UTF-8 入出力、「未対応」「依存関係不足」「エンコード失敗」の明確な区別 |

546 の標準出力形式の一覧は下表に、すべてのコンバーターとオプションは[形式リファレンス](../skills/convert-anything/references/formats.md)に記載されています。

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

## プラットフォームサポート

Windows、macOS、Linux で動作します（Python 3.10+）。パス、フォント、サブプロセス呼び出しはすべてプラットフォームに応じて処理されます。

| 項目 | 動作 |
| --- | --- |
| バイナリ探索 | `ffmpeg`、`ffprobe`、`tesseract` をまず `PATH` から探し、次に winget/Scoop/Chocolatey/Homebrew やディストリビューションの一般的なインストール先を走査します。`CONVERT_ANYTHING_FFMPEG`、`CONVERT_ANYTHING_FFPROBE`、`CONVERT_ANYTHING_TESSERACT` で絶対パスを指定して上書きできます。 |
| フォント | システムのフォントディレクトリ（`%WINDIR%\Fonts`、`/System/Library/Fonts`、`/usr/share/fonts`、ユーザーフォント）を走査します。CJK 文字を含む場合は CJK 対応フォントを自動で優先し、`-o font=/path/to/font.ttf` で固定もできます。 |
| 文字エンコード | 出力は UTF-8 固定。CLI の stdout/stderr も UTF-8 に再設定し、`cmd.exe` や PowerShell で非 ASCII パスが扱えるようにしています。 |
| インストール案内 | `doctor` は現在のプラットフォーム向けのコマンド（`winget`、`brew`、`apt`）を表示し、特定 OS にハードコードしません。 |
| 任意のコーデック | AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC は、インストール済みの Pillow（および pillow-heif）が実際にエンコードできる場合のみ表示され、実行時に失敗する経路を宣伝しません。 |

## Agent の内部ワークフロー

1. **判定**：入力パスと形式を確認。拡張子が曖昧ならマジックバイトで嗅探します。
2. **ルーティング**：`SOURCE → TARGET` の最短コンバーター鎖を照会し、必要なら中間形式を串联します。
3. **変換**：品質、サイズ、ビットレート、長さなどのオプションを渡して鎖を実行します。
4. **検証**：出力を読み直し、空でなく正しい形式であることを確認し、パス・鎖・損失ステップを報告します。

## 標準出力形式

| カテゴリ | 標準形式 |
| --- | --- |
| テキスト／データ | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| 画像 | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| 音声 | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| 動画 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| アーカイブ | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2`、ディレクトリ |
| バイナリコンテナ | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc`（メタデータ、入力のみ） |
| ドキュメント | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` `djvu` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| 地理情報 | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` `gpkg` `shp` `kmz` |
| 構造化データ | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| 生物配列 | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| 財務データ | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| マークアップ / 図 | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| 運用ログ | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| 機械学習 | `arff` `libsvm` `npy` `npz` `vw` |
| 3D メッシュ | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` `dxf` `las` `pcd` `step` `iges` `blend` |
| 文献引用 | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| バイナリシリアライズ | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| システム設定 | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| テレメトリ / キャプチャ | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| 化学構造 | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| ゲーム棋譜 | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| ウェブアーカイブ | `mhtml` `warc` `arc` `http` |
| 証明書 / 鍵 | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| プレイリスト | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| フォント | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` `psf` `pfb` `pfa` |

2089 個の入力名（標準形式名と別名、例：`jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h265`、`matroska`）はルーティング前にこれらの標準形式へ正規化されます。
多数の実際の形式名を受け付けつつ、ルーティンググラフの膨張を抑えます。標準形式名は別名より
優先されるため、`docm`、`avif`、`mka` が別形式へ書き換わることはありません。
コーデック単位の出力はオプションで指定します：`-o codec=alac`（音声）、
`-o vcodec=libx265 -o acodec=aac`（動画）、`-o lossless=true`（画像 → PDF を可逆で）。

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

322 の End-to-End テストがテキスト／データ相互変換、Markdown/HTML、テキスト描画、
画像変換と ASCII 化、現代的な画像形式（AVIF、JPEG 2000、QOI、PCX、SGI、DDS、ICNS、HEIC）、
音声／動画変換（ffmpeg がある場合）、ドキュメントと PDF のテキスト抽出、ワークシートの CSV 書き出し、
PDF ページ描画、テキスト → PDF（ラテン文字は選択可能、CJK はラスタライズ）、字幕の相互変換、
アーカイブと単一ファイル圧縮の往復（7z、bz2、xz を含む）、SVG ラスタライズ、ルーティングのガード、
カスタムコンバーター、フォント探索、CLI をカバーします。

- 領域をまたぐ変換は中間形式を使うため損失があり得ます（例：`video → ASCII` は輝度構造のみ保持）。
- 2089 は認識できる入力形式名の総数（重複を除いた標準形式名・拡張子・コーデック名・コンテナ名・別名）です。実際のデコード能力は Pillow／ffmpeg／任意依存に左右されます。
- SVG ラスタライズには resvg-py または CairoSVG、OCR にはローカルの Tesseract、PDF ページ描画には pypdfium2、PDF テキストには pypdf を使います。
- テキスト → PDF は内蔵 Helvetica で選択可能なテキストを書き出します。Latin-1 外の文字（CJK、絵文字）は可逆なページ画像として描画され、結果に注記されます。
- 7z は py7zr、HEIC/HEIF は pillow-heif を使用します。Office/ODF/EPUB/RTF/Notebook/FB2 は標準ライブラリでテキストを抽出し、レイアウトは保持しません。
- LRC には終了時刻がないため、時間付き形式へ変換するときは次のキュー開始時刻または 3 秒の既定値を使います。
- 音声合成・音声認識モデルは含みません。アーカイブ展開はパス走査を拒否し、内部ファイルを実行しません。

</details>

## License

[MIT](../LICENSE)
