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

<p align="center">テキスト、画像、音声、動画、アーカイブを対象に <b>1000+ の形式・拡張子・コンテナ名</b> を認識。ローカルで動作し、ファイルはアップロードされません。</p>

## まずこのプロンプトを AI に渡してください

> convert-anything skill を現在の Agent の skills ディレクトリにインストールしてください。ワークスペースに `install.py` があれば `python install.py --json` を、なければ `npx skills add justjavac/convert-anything` を実行してください。その後 `<skill>/scripts/convert.py doctor` で動作確認を行い、インストール先と結果を報告してください。

インストール後は、自然な日本語で依頼するだけです：

> `./assets/logo.svg` を透過背景の 512×512 PNG に変換して。

> `interview.mp4` から声だけを 192 kbps の mp3 として抽出し、波形画像も作って。

> `data/` 内のすべての CSV を JSON に変換。サブディレクトリ構造は維持して。

> `report.md` は PDF にできますか？できないなら、中継する形式を教えて。

コマンド構文、パラメータ、形式エイリアスを覚える必要はありません。Agent が入力を判定し、変換チェーンを組み、実行して結果を検証します。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/conversion-pipeline-dark.svg">
    <img src="assets/conversion-pipeline-light.svg" alt="Agent 駆動の変換パイプライン：入力 → 形式判定 → コストBased ルーティング → 変換エンジン → 検証済み出力">
  </picture>
</p>

## できること

- **任意の形式間の変換**：テキスト／データ、画像、音声、動画、アーカイブを相互変換。必要なら中間形式を自動でチェーンします。
- **認識範囲**：1000+ の実際の拡張子、コーデック名、コンテナ名（ffmpeg の demuxer 名を含む）。ルーターは 77 の標準出力形式を 24 のコンバーターで実行します。
- **領域をまたぐ橋渡し**：テキスト → 画像／SVG／PDF、画像 → ASCII／任意の OCR、動画 → 音声／フレーム／GIF、音声 → 波形、ディレクトリ ↔ アーカイブ。
- **ドキュメントとテキスト**：pypdf で PDF の実際のテキストを抽出し、DOCX/XLSX/PPTX、ODF、EPUB、RTF、Jupyter Notebook、FB2 からもテキストを抽出。SRT ↔ WebVTT、ASS/SSA、SBV、LRC の相互変換にも対応。
- **失敗も明確**：「未対応」「依存関係不足」「エンコード失敗」を区別し、次の手順を提示します。

---

<details>
<summary><b>以下は実装の詳細です。一般ユーザーはここで読み終えて構いません</b></summary>

## インストールと有効化

Skill は完全な Python ランタイム（`scripts/convert_anything/`）を同梱しています。
`npx skills add` でインストールすれば、このプロジェクトを pip で入れる必要はありません。
中核の外部依存は Pillow と ffmpeg です。SVG ラスタライズには resvg-py（または
CairoSVG）、PDF テキスト抽出には pypdf、7z には py7zr、OCR には Tesseract が必要です。
不足していれば `doctor` が通知します。

```bash
npx skills add justjavac/convert-anything
```

リポジトリ直根には跨平台のインストールスクリプトもあります：

```bash
python install.py                            # Agent を自動判定し、プロジェクトScope にインストール
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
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
| テキスト／データ | `txt` `md` `html` `xml` `json` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` |
| 画像 | `png` `jpg` `webp` `bmp` `gif` `tiff` `ico` `ppm` `pgm` `pbm` `tga` `svg` `pdf` |
| 音声 | `mp3` `wav` `flac` `aac` `m4a` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `m4b` `caf` `amr` `wv` |
| 動画 | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `ogv` `3gp` `vob` |
| アーカイブ | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz`、ディレクトリ |
| ドキュメント | `docx` `xlsx` `pptx` `odt` `epub` `rtf` `ipynb` `fb2` |
| 字幕 | `srt` `vtt` `ass` `ssa` `sbv` `lrc` |

1000+ の入力エイリアス（例：`jpeg`、`tif`、`mk3d`、`apng`、`flac`、`docx`、
`bashrc`、`h265`、`matroska`）はルーティング前にこれらの標準形式へ正規化されます。
多数の実際の形式名を受け付けつつ、ルーティンググラフの膨張を抑えます。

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

28 の End-to-End テストがテキスト／データ相互変換、Markdown/HTML、テキスト描画、
画像変換と ASCII 化、音声／動画変換（ffmpeg がある場合）、ドキュメントと PDF のテキスト抽出、
字幕の相互変換、アーカイブと単一ファイル圧縮の往復（7z、bz2、xz を含む）、
SVG ラスタライズ、ルーティング、カスタムコンバーター、CLI をカバーします。

- 領域をまたぐ変換は中間形式を使うため損失があり得ます（例：`video → ASCII` は輝度構造のみ保持）。
- 1000+ は認識できる入力形式名の数です。実際のデコード能力は Pillow／ffmpeg／任意依存に左右されます。
- SVG ラスタライズには resvg-py または CairoSVG、OCR にはローカルの Tesseract、PDF ラスタライズは ffmpeg のビルド依存です。
- PDF テキスト抽出は pypdf、7z は py7zr を使用します。Office/ODF/EPUB/RTF/Notebook/FB2 は標準ライブラリでテキストを抽出し、レイアウトは保持しません。
- LRC には終了時刻がないため、時間付き形式へ変換するときは次のキュー開始時刻または 3 秒の既定値を使います。
- 音声合成・音声認識モデルは含みません。アーカイブ展開はパス走査を拒否し、内部ファイルを実行しません。

</details>

## License

[MIT](../LICENSE)
