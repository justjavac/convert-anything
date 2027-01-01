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

<p align="center">Reconnaît <b>1 806 formats, extensions et noms de conteneurs</b> pour le texte, les images, l'audio, la vidéo et les archives, et les route vers 446 formats de sortie canoniques via 301 convertisseurs. Fonctionne en local ; aucun fichier n'est envoyé en ligne.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.fr.dark.svg">
    <img src="assets/format-conversion-cover.fr.light.svg" alt="De toute entrée vers toute sortie : 1 806 formats reconnus convergent vers un Skill local convert-anything et ressortent en 446 formats vérifiés ; installez avec npx skills add justjavac/convert-anything">
  </picture>
</p>

## Donnez d'abord ce prompt à votre IA

> Veuillez installer le skill convert-anything dans le répertoire skills de l'Agent courant : si `install.py` est présent dans l'espace de travail, exécutez `python install.py --json` ; sinon, exécutez `npx skills add justjavac/convert-anything`. Lancez ensuite `<skill>/scripts/convert.py doctor` pour vérifier l'installation et indiquez-moi le chemin d'installation et le résultat.

Une fois installé, parlez naturellement :

> Convertissez `./assets/logo.svg` en PNG 512×512 avec un fond transparent.

> Extrayez la voix de `interview.mp4` en mp3 à 192 kbps, puis générez une image de forme d'onde.

> Convertissez tous les CSV de `data/` en JSON en conservant la structure des sous-répertoires.

> `report.md` peut-il devenir un PDF ? Sinon, quels formats intermédiaires seraient utilisés ?

Aucune syntaxe de commande, aucun paramètre ni alias de format à mémoriser. L'Agent détecte l'entrée, planifie la chaîne de conversion, l'exécute et vérifie le résultat.

## Ce qu'il fait

- **Conversion tout-format** : texte/données, images, audio, vidéo et archives, avec enchaînement automatique des formats intermédiaires si nécessaire.
- **Portée de reconnaissance** : 1 806 noms de formats d'entrée reconnaissables (extensions réelles, noms de codecs, conteneurs et alias, y compris les demuxers ffmpeg) ; le routeur conserve 446 formats de sortie canoniques exécutés par 301 convertisseurs, avec 12 156 paires de conversion directe. Sur 198 470 paires ordonnées de formats, 191 389 (96,4 %) sont accessibles par un routage multi-étapes.
- **Ponts entre domaines** : texte → image / SVG / PDF (texte latin sélectionnable) ; PDF → image ; image → ASCII / OCR optionnel ; vidéo → audio / image / GIF ; audio → forme d'onde ; répertoire ↔ archive.
- **Documents et texte** : extraction du texte réel des PDF avec pypdf, des DOCX/XLSX/PPTX (y compris variantes macro et modèles), ODF (ODT/ODS/ODP), EPUB, RTF, notebooks Jupyter et FB2 ; export des feuilles de calcul en CSV/TSV ; conversion SRT ↔ WebVTT, ASS/SSA, SBV et LRC.
- **Formats applicatifs** : export des tables SQLite, événements iCalendar, contacts vCard, traces GPX et boîtes eml/mbox en JSON/CSV ; conversion des plist Apple et fichiers properties Java ; sous-titres TTML/SubViewer/SAMI.
- **Données SIG, flux et développement** : conversion des géométries KML/GeoJSON/WKT, extraction des flux RSS/Atom et des sitemaps, résumé des traces HAR et des rapports JUnit, reconstruction de graphes Graphviz DOT et de fichiers `.env`.
- **Bio, finance et rédaction** : conversion des lectures FASTA/FASTQ, des annotations BED/GFF/GenBank et des séquences ; échange de transactions QIF/OFX ; conversion des diagrammes Mermaid vers/depuis DOT et de reStructuredText/Org-mode vers/depuis Markdown.
- **Exploitation, ML, 3D et patches** : analyser les journaux syslog et Apache/Nginx, échanger les fichiers hosts, convertir les jeux Weka ARFF et LIBSVM, round-tripper les maillages OBJ/STL/PLY/OFF via une structure sommets/faces et inspecter les diffs unifiés en JSON/CSV.
- **Références, données binaires et configuration système** : convertir les références BibTeX/RIS, les charges CBOR/MessagePack/BSON, les enregistrements bio PDB/SAM/Newick, les fichiers de configuration crontab/fstab/LDIF/.desktop, le balisage AsciiDoc/MediaWiki/LaTeX, les métriques Prometheus, les captures PCAP, les relevés MT940, les molécules MDL SDF et le XML OpenStreetMap.
- **Configuration, observabilité et formats spécialisés** : convertir JSONC/JSON5 et le texte Protocol Buffers (pbtxt), les unités systemd, les configurations SSH et les fichiers de zone DNS, logfmt et le protocole ligne InfluxDB, les journaux Ledger et les relevés CAMT.053, les annotations GTF, les coordonnées XYZ et le G-code, les parties d'échecs PGN et les parties de go SGF, les traces GPS TCX/NMEA, les plans OPML, les archives web MHTML/WARC, le balisage BBCode et les pages de manuel roff.
- **Registre, certificats et journaux spécialisés** : convertir les exports du registre Windows, les certificats et clés PEM/DER, les métriques StatsD et Graphite, les journaux ArcSight CEF et LTSV, les messages FIX, les journaux Beancount, les molécules Tripos MOL2, les alignements Clustal/Stockholm, les captures PCAPNG, le balisage Textile/Creole/POD et les playlists M3U/PLS/XSPF ou feuilles CUE.
- **Applications, réseaux et science** : convertir les Dockerfiles, fichiers pkg-config, X resources, configurations WireGuard et robots.txt ; analyser les journaux d'erreur Apache/Nginx, les journaux étendus W3C, les exports NetFlow v5 et les scans XML nmap ; convertir les tableaux NumPy `.npy`, pistes WIG, alignements PHYLIP, molécules CML, généalogies GEDCOM, catalogues gettext PO, documents SPDX, balisage RDoc, S-expressions, données bencode et jetons JWT.
- **Configurations développeur, sécurité et science** : convertir les configurations HCL/Terraform, nginx, Apache httpd, git, Makefile, Debian control, netrc, resolv.conf et sysctl ; analyser les clés publiques OpenSSH et les entrées known_hosts ; convertir les alertes QRadar LEEF, journaux TSV Zeek et alertes Snort/Suricata ; traiter les structures NEXUS et mmCIF, molécules SMILES, EDN, graphes GML et RDF N-Triples.
- **Documents et tableurs bureautiques** : gérer les modèles avec macros et diaporamas (DOTM, XLTM, XLAM, POTM, PPSX, PPSM), le XML OpenDocument plat (FODT, FODS, FODP), WordprocessingML 2003 et SpreadsheetML 2003 ; extraire le texte de XPS, OFD, Visio VSDX et Outlook MSG ; convertir en aller-retour les tableurs SYLK, DIF, dBASE DBF et Gnumeric ; convertir les diagrammes draw.io vers et depuis JSON.
- **Livres numériques, polices et références** : extraire texte et métadonnées des livres MOBI/AZW3, messages Apple Mail EMLX et documents AbiWord ABW ; reconditionner les polices TTF/OTF en WOFF et lire leurs métadonnées ; échanger les références CSL JSON, MEDLINE/NBIB, EndNote et MODS ; convertir les enregistrements bio PAF/GFA/EMBL, le RDF N-Quads/Turtle, les playlists ASX/WPL et les sous-titres MPL2/SCC (CEA-608).
- **Office hérité, archives, 3D et plus** : extraire texte et tableaux des fichiers binaires Word/Excel/PowerPoint 97-2003 (DOC, XLS, PPT) ; créer et extraire les archives ar/cpio et compresser un fichier avec LZMA ou lzip ; convertir en aller-retour les maillages triangulaires 3MF et glTF 2.0 ; convertir JSON5, Hjson et UBJSON ; échanger molécules MDL MOL et AutoDock PDBQT, positions d'échecs FEN/EPD, playlists SMIL et sous-titres USF ; extraire les collections de polices TTC et lire les polices bitmap BDF.
- **Images, audio, vidéo et paquets logiciels** : lecture des images XPM et PSD ; transcodage audio MP2 et AU et vidéo MPEG program stream (MPG) ; compression de fichiers uniques avec Unix compress (`.Z`) et inspection des paquets Debian `.deb` ; prise en charge des graphiques et modèles ODF (ODG, FODG, OTT, OTS, OTP) ; conversion des sous-titres MicroDVD, des résultats TAP, des maillages COLLADA (DAE) et AMF, des journaux de vol IGC, des documents KDL, des configurations logrotate et des métriques de police AFM.
- **Images, médias et échanges** : lecture des images CUR/FLI, transcodage audio GSM/Voc et vidéo MPEG-1/2 brute (M1V/M2V), inspection des paquets JAR/APK/Wheel, extraction de texte DocBook et PostScript, et échange des résultats SARIF, fonctionnalités Gherkin, structures GROMACS/PQR, configurations HAProxy/dnsmasq, données RON, listes de coups UCI et archives NumPy NPZ.
- **Multiplateforme** : Windows, macOS et Linux ; ffmpeg et Tesseract sont détectés hors du PATH, les polices système (y compris CJK) sont analysées et les entrées/sorties sont forcées en UTF-8.
- **Erreurs explicites** : distingue les formats non pris en charge, les dépendances manquantes et les échecs d'encodage, avec des conseils d'action.

---

<details>
<summary><b>La suite s'adresse à ceux qui veulent les détails d'implémentation ; les utilisateurs peuvent s'arrêter ici</b></summary>

## Installation

Le Skill embarque un runtime Python complet (`scripts/convert_anything/`). Après
`npx skills add`, il fonctionne sans installer ce projet avec pip. Les dépendances
externes principales sont Pillow et ffmpeg ; la rasterisation SVG nécessite
resvg-py (ou CairoSVG), le texte PDF pypdf, le rendu de pages pypdfium2, le 7z py7zr,
le HEIC/HEIF pillow-heif et l'OCR Tesseract. `doctor` signale les dépendances manquantes
avec les commandes d'installation de votre plateforme.

```bash
npx skills add justjavac/convert-anything
```

Un script d'installation multiplateforme est également fourni à la racine :

```bash
python install.py                            # détecte l'Agent, portée projet
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # installe aussi les extras Python optionnels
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
| Texte / données | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Image | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| Vidéo | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`, répertoires |
| Document | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| Sous-titre | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Géospatial | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| Données structurées | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| Bio / séquences | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| Finance | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Balisage / schémas | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| Exploitation | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Apprentissage | `arff` `libsvm` `npy` `npz` |
| Maillage 3D | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| Citations | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Sérialisation | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Configuration | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| Télémétrie | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| Chimie | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| Jeux | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Archives web | `mhtml` `warc` `arc` `http` |
| Chiffrement | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| Playlists | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| Police | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1 806 noms d'entrée (formats canoniques et alias comme `jpeg`, `tif`, `mk3d`, `apng`, `flac`,
`docx`, `bashrc`, `h301`, `matroska`) sont normalisés vers ces formats canoniques
avant le routage. Cela accepte de nombreux noms de formats réels sans faire
exploser le graphe de routage. Un nom canonique prime toujours sur un alias :
`docm`, `avif` ou `mka` gardent donc leur identité. La sortie au niveau du codec
passe par des options : `-o codec=alac` (audio), `-o vcodec=libx301 -o acodec=aac`
(vidéo) et `-o lossless=true` (image → PDF sans perte).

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

271 tests de bout en bout couvrent la conversion texte/données, Markdown/HTML,
le rendu de texte, l'image et l'ASCII, les formats d'image modernes (AVIF, JPEG 2000, QOI,
PCX, SGI, DDS, ICNS, HEIC), l'audio/vidéo (si ffmpeg est présent), l'extraction de texte de
documents et PDF, l'export de feuilles en CSV, le rendu de pages PDF, texte → PDF (latin
sélectionnable, CJK rastérisé), la conversion de sous-titres, les allers-retours d'archives et
de compression mono-fichier (y compris 7z, bz2, xz), la rasterisation SVG, les garde-fous du
routage, les convertisseurs personnalisés, la découverte de polices et la CLI.

- Les conversions inter-domaines passent par des formats intermédiaires et peuvent être avec perte (ex. `video → ASCII` ne garde que la structure de luminance).
- 1 806 est le nombre de noms de formats d'entrée reconnaissables uniques (formats canoniques, extensions, noms de codecs, conteneurs et alias) ; le décodage dépend de Pillow / ffmpeg / dépendances optionnelles.
- La rasterisation SVG requiert resvg-py ou CairoSVG, l'OCR Tesseract ; le rendu de pages PDF utilise pypdfium2 et le texte PDF pypdf.
- Texte → PDF écrit du texte sélectionnable avec Helvetica intégré ; les caractères hors Latin-1 (CJK, emoji) sont rendus en images de page sans perte et signalés dans le résultat.
- Le 7z utilise py7zr, le HEIC/HEIF pillow-heif ; Office/ODF/EPUB/RTF/Notebook/FB2 sont lus avec la bibliothèque standard, sans mise en page.
- LRC n'a pas d'heure de fin ; vers un format minuté, le début du cue suivant ou 3 secondes servent de valeur par défaut.
- Aucun modèle de synthèse ou de reconnaissance vocale n'est inclus ; l'extraction d'archive refuse les traversées de chemin et n'exécute aucun fichier.

</details>

## License

[MIT](../LICENSE)
