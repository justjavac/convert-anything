# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.zh-TW.md">繁體中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <b>Français</b> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.it.md">Italiano</a> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center"><b>N'importe quel format → n'importe quel format. Un Skill de conversion de formats pour les Agents IA.</b></p>

<p align="center">Reconnaît <b>plus de 1 000 formats, extensions et noms de conteneurs</b> pour le texte, les images, l'audio, la vidéo et les archives. Fonctionne en local ; aucun fichier n'est envoyé en ligne.</p>

## Donnez d'abord ce prompt à votre IA

> Veuillez installer le skill convert-anything dans le répertoire skills de l'Agent courant : si `install.py` est présent dans l'espace de travail, exécutez `python install.py --json` ; sinon, exécutez `npx skills add justjavac/convert-anything`. Lancez ensuite `<skill>/scripts/convert.py doctor` pour vérifier l'installation et indiquez-moi le chemin d'installation et le résultat.

Une fois installé, parlez naturellement :

> Convertissez `./assets/logo.svg` en PNG 512×512 avec un fond transparent.

> Extrayez la voix de `interview.mp4` en mp3 à 192 kbps, puis générez une image de forme d'onde.

> Convertissez tous les CSV de `data/` en JSON en conservant la structure des sous-répertoires.

> `report.md` peut-il devenir un PDF ? Sinon, quels formats intermédiaires seraient utilisés ?

Aucune syntaxe de commande, aucun paramètre ni alias de format à mémoriser. L'Agent détecte l'entrée, planifie la chaîne de conversion, l'exécute et vérifie le résultat.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/conversion-pipeline-dark.svg">
    <img src="assets/conversion-pipeline-light.svg" alt="Pipeline de conversion piloté par l'Agent : entrée → détection du format → routage par coût → moteurs de conversion → sortie vérifiée">
  </picture>
</p>

## Ce qu'il fait

- **Conversion tout-format** : texte/données, images, audio, vidéo et archives, avec enchaînement automatique des formats intermédiaires si nécessaire.
- **Portée de reconnaissance** : plus de 1 000 extensions réelles, noms de codecs et conteneurs (y compris les demuxers ffmpeg) ; le routeur conserve 77 formats de sortie canoniques exécutés par 24 convertisseurs.
- **Ponts entre domaines** : texte → image / SVG / PDF ; image → ASCII / OCR optionnel ; vidéo → audio / image / GIF ; audio → forme d'onde ; répertoire ↔ archive.
- **Documents et texte** : extraction du texte réel des PDF avec pypdf, des DOCX/XLSX/PPTX, ODF, EPUB, RTF, notebooks Jupyter et FB2 ; conversion SRT ↔ WebVTT, ASS/SSA, SBV et LRC.
- **Erreurs explicites** : distingue les formats non pris en charge, les dépendances manquantes et les échecs d'encodage, avec des conseils d'action.

---

<details>
<summary><b>La suite s'adresse à ceux qui veulent les détails d'implémentation ; les utilisateurs peuvent s'arrêter ici</b></summary>

## Installation

Le Skill embarque un runtime Python complet (`scripts/convert_anything/`). Après
`npx skills add`, il fonctionne sans installer ce projet avec pip. Les dépendances
externes principales sont Pillow et ffmpeg ; la rasterisation SVG nécessite
resvg-py (ou CairoSVG), l'extraction de texte PDF pypdf, le 7z py7zr et l'OCR
Tesseract. `doctor` signale les dépendances manquantes.

```bash
npx skills add justjavac/convert-anything
```

Un script d'installation multiplateforme est également fourni à la racine :

```bash
python install.py                            # détecte l'Agent, portée projet
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --json                     # sortie structurée pour les Agents
```

Agents pris en charge : `workbuddy`, `claude-code`, `codex`, `cursor`. Utilisez
`--target` pour tout autre Agent. Répertoires par défaut : `.workbuddy-ai/skills/`,
`.claude/skills/`, `.codex/skills/`, `.agents/skills/`.

Contenu du Skill :

| Fichier | Rôle |
| --- | --- |
| `SKILL.md` | Déclencheurs, flux en langage naturel, règles et gestion d'erreurs |
| `references/formats.md` | Liste des formats, ponts inter-domaines, options des convertisseurs |
| `references/workflows.md` | Recettes : fichier unique, lots, médias, archives |
| `scripts/convert.py` | Wrapper autonome qui charge le runtime embarqué |
| `scripts/convert_anything/` | Copie du runtime pour une installation isolée du Skill |

Le Skill utilise un chargement progressif : l'Agent ne voit d'abord que les
métadonnées de `SKILL.md`, charge le corps lors du déclenchement, et ne lit
`references/` que si des formats ou recettes précis sont nécessaires.

## Flux interne de l'Agent

1. **Détecter** : confirmer le chemin et le format ; utiliser la signature d'octets si l'extension est ambiguë.
2. **Router** : interroger la chaîne de convertisseurs la plus courte de `SOURCE` vers `TARGET`, avec formats intermédiaires si besoin.
3. **Convertir** : exécuter la chaîne avec qualité, taille, bitrate, durée, etc.
4. **Vérifier** : relire la sortie, confirmer qu'elle n'est pas vide et est au bon format, puis signaler le chemin, la chaîne et toute étape avec perte.

## Formats de sortie canoniques

| Catégorie | Formats canoniques |
| --- | --- |
| Texte / données | `txt` `md` `html` `xml` `json` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` |
| Image | `png` `jpg` `webp` `bmp` `gif` `tiff` `ico` `ppm` `pgm` `pbm` `tga` `svg` `pdf` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `m4b` `caf` `amr` `wv` |
| Vidéo | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `ogv` `3gp` `vob` |
| Archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz`, répertoires |
| Document | `docx` `xlsx` `pptx` `odt` `epub` `rtf` `ipynb` `fb2` |
| Sous-titre | `srt` `vtt` `ass` `ssa` `sbv` `lrc` |

Plus de 1 000 alias d'entrée (par exemple `jpeg`, `tif`, `mk3d`, `apng`, `flac`,
`docx`, `bashrc`, `h265`, `matroska`) sont normalisés vers ces formats canoniques
avant le routage. Cela accepte de nombreux noms de formats réels sans faire
exploser le graphe de routage.

## Couche d'exécution interne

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

| Commande | Rôle |
| --- | --- |
| `convert INPUT OUTPUT` | Convertir ; `-f/--from`, `-t/--to`, `-o KEY=VALUE`, `--overwrite`, `--verbose`, `--json` |
| `probe INPUT` | Inspecter format, taille et métadonnées ffprobe/Pillow |
| `route SOURCE TARGET` | Afficher la chaîne de convertisseurs |
| `formats` | Lister les formats canoniques et les moteurs |
| `doctor` | Vérifier les dépendances ; compteurs `formats` / `aliases` / `converters` |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | Conversion en lot, `-r` pour récursif |

API Python :

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## Extension

Héritez de `Converter`, déclarez les sélecteurs source/cible (format unique comme
`"mp3"` ou groupe entier comme `"@image"`), le coût et les dépendances, implémentez
`run()` puis enregistrez-le. Le routeur l'intègre automatiquement :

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

Ajoutez les alias d'entrée dans `convert_anything/alias_data.py` ; après une
modification du runtime, synchronisez la copie embarquée. Voir [AGENTS.md](../AGENTS.md).

## Tests et limites

```bash
python -m unittest discover -s tests -v
```

Vingt-huit tests de bout en bout couvrent la conversion texte/données, Markdown/HTML,
le rendu de texte, l'image et l'ASCII, l'audio/vidéo (si ffmpeg est présent),
l'extraction de texte de documents et PDF, la conversion de sous-titres, les
allers-retours d'archives et de compression mono-fichier (y compris 7z, bz2, xz),
la rasterisation SVG, le routage, les convertisseurs personnalisés et la CLI.

- Les conversions inter-domaines passent par des formats intermédiaires et peuvent être avec perte (ex. `video → ASCII` ne garde que la structure de luminance).
- 1 000+ désigne les noms de formats d'entrée reconnaissables ; le décodage dépend de Pillow / ffmpeg / dépendances optionnelles.
- La rasterisation SVG requiert resvg-py ou CairoSVG, l'OCR Tesseract, et la rasterisation PDF dépend de la compilation de ffmpeg.
- L'extraction de texte PDF utilise pypdf, le 7z py7zr ; Office/ODF/EPUB/RTF/Notebook/FB2 sont lus avec la bibliothèque standard, sans mise en page.
- LRC n'a pas d'heure de fin ; vers un format minuté, le début du cue suivant ou 3 secondes servent de valeur par défaut.
- Aucun modèle de synthèse ou de reconnaissance vocale n'est inclus ; l'extraction d'archive refuse les traversées de chemin et n'exécute aucun fichier.

</details>

## License

[MIT](../LICENSE)
