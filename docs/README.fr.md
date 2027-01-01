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

<p align="center">Reconnaît <b>2 089 formats, extensions et noms de conteneurs</b> pour le texte, les images, l'audio, la vidéo et les archives, et les route vers 546 formats de sortie canoniques via 397 convertisseurs. Fonctionne en local ; aucun fichier n'est envoyé en ligne.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.fr.dark.svg">
    <img src="assets/format-conversion-cover.fr.light.svg" alt="De toute entrée vers toute sortie : 2 089 formats reconnus convergent vers un Skill local convert-anything et ressortent en 546 formats vérifiés ; installez avec npx skills add justjavac/convert-anything">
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
- **Portée de reconnaissance** : 2 089 noms de formats d'entrée reconnaissables (extensions réelles, noms de codecs, conteneurs et alias, y compris les demuxers ffmpeg) ; le routeur conserve 546 formats de sortie canoniques exécutés par 397 convertisseurs, avec 14 392 paires de conversion directe. Sur 297 570 paires ordonnées de formats, 284 601 (95,6 %) sont accessibles par un routage multi-étapes.
- **Ponts entre domaines** : texte → image / SVG / PDF (texte latin sélectionnable) ; PDF → image ; image → ASCII / OCR optionnel ; vidéo → audio / image / GIF ; audio → forme d'onde ; répertoire ↔ archive.

| Domaine | Capacités représentatives |
| --- | --- |
| Médias & images | Formats raster Pillow (dont AVIF, HEIC, JPEG 2000 et QOI), rastérisation SVG, rendu de pages PDF, transcodage audio/vidéo ffmpeg, extraction d'image, formes d'onde, GIF, ASCII et OCR optionnel |
| Documents & bureautique | Extraction du texte réel de PDF, DOCX/XLSX/PPTX, ODF, EPUB, RTF, notebooks, FB2 et fichiers binaires Office hérités ; variantes macro et modèles ; feuilles → CSV/TSV ; allers-retours de sous-titres |
| Données & échanges | JSON/CSV/YAML/TOML/XML, SQLite/plist/properties, CBOR/MessagePack/BSON/pickle, IDL et charges utiles réseau (proto, Thrift, HOCON, Sieve, JSON-RPC, XML-RPC, SSE, JSON-LD, ainsi que EDI X12/EDIFACT, HL7 v2, XBRL et TaskPaper) |
| Domaines spécialisés | SIG (KML/GeoJSON/WKT/WKB/GeoHash), bio (FASTA/GenBank/PDB), finance (QIF/OFX/MT940/Ledger), configuration et télémétrie, chimie, maillages 3D, citations, playlists, polices, jeux, archives web, Gemtext, Vowpal Wabbit, VASP POSCAR, GeoPackage, métadonnées de conteneurs binaires (PE/COFF, ELF, Mach-O, WebAssembly, classe Java, DICOM, CAB et DMG), TopoJSON, POM Maven, .htaccess Apache et raccourcis .strings/.webloc/.url, partitions MIDI, actifs Radiance HDR/KTX2/Aseprite, conteneurs LZ4/CHM/DjVu, jeux de données Avro/Parquet/SAS/SPSS, cartes Shapefile/KMZ, nuages de points LAS/PCD, alignements BAM, télémétrie IPFIX/sFlow, règles nftables et en-têtes Android DEX, jeux de données HDF5/MAT/RData/NetCDF/DuckDB/Arrow/ORC/mzML, bytecode Python, conteneurs RAR/Snappy/VHD/QCOW2, magasins de clés PKCS#12, modèles STEP/IGES/Blender, images OpenEXR, politiques OPA Rego et fichiers de build Ninja |
| Fiabilité | Multiplateforme (Windows/macOS/Linux), détection par octets magiques, E/S UTF-8, distinction claire entre formats non pris en charge, dépendances manquantes et échecs d'encodage |

La liste complète des 546 formats de sortie canoniques figure ci-dessous ; tous les convertisseurs et options sont documentés dans la [référence des formats](../skills/convert-anything/references/formats.md).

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

## Prise en charge des plateformes

Le Skill fonctionne sur Windows, macOS et Linux avec Python 3.10+ ; chemins, polices et appels de sous-processus sont adaptés à chaque plateforme.

| Aspect | Comportement |
| --- | --- |
| Découverte des binaires | `ffmpeg`, `ffprobe` et `tesseract` sont recherchés dans `PATH`, puis dans les emplacements winget/Scoop/Chocolatey/Homebrew et ceux des distributions. Surcharge possible avec `CONVERT_ANYTHING_FFMPEG`, `CONVERT_ANYTHING_FFPROBE` ou `CONVERT_ANYTHING_TESSERACT` (chemin absolu). |
| Polices | Les répertoires système sont analysés (`%WINDIR%\Fonts`, `/System/Library/Fonts`, `/usr/share/fonts`, dossiers utilisateur). Une police prenant en charge les CJK est préférée automatiquement ; `-o font=/path/to/font.ttf` en force une. |
| Encodage du texte | Sortie en UTF-8 ; stdout/stderr de la CLI sont également reconfigurés en UTF-8 pour préserver les chemins non ASCII sous `cmd.exe` et PowerShell. |
| Conseils d'installation | `doctor` affiche la commande de la plateforme courante (`winget`, `brew`, `apt`) et jamais une commande figée sur un seul système. |
| Codecs optionnels | AVIF, JPEG 2000, QOI, PCX, SGI, DDS, ICNS et HEIC n'apparaissent que si le build Pillow installé (avec pillow-heif) sait réellement les encoder ; aucune route vouée à échouer n'est annoncée. |

## Flux interne de l'Agent

1. **Détecter** : confirmer le chemin et le format ; utiliser la signature d'octets si l'extension est ambiguë.
2. **Router** : interroger la chaîne de convertisseurs la plus courte de `SOURCE` vers `TARGET`, avec formats intermédiaires si besoin.
3. **Convertir** : exécuter la chaîne avec qualité, taille, bitrate, durée, etc.
4. **Vérifier** : relire la sortie, confirmer qu'elle n'est pas vide et est au bon format, puis signaler le chemin, la chaîne et toute étape avec perte.

## Formats de sortie canoniques

| Catégorie | Formats canoniques |
| --- | --- |
| Texte / données | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Image | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| Vidéo | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2`, répertoires |
| Conteneurs binaires | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc` (métadonnées, entrée seule) |
| Document | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` `djvu` |
| Sous-titre | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Géospatial | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` `gpkg` `shp` `kmz` |
| Données structurées | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| Bio / séquences | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| Finance | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Balisage / schémas | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| Exploitation | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Apprentissage | `arff` `libsvm` `npy` `npz` `vw` |
| Maillage 3D | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` `dxf` `las` `pcd` `step` `iges` `blend` |
| Citations | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Sérialisation | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Configuration | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| Télémétrie | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| Chimie | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| Jeux | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Archives web | `mhtml` `warc` `arc` `http` |
| Chiffrement | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| Playlists | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| Police | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` `psf` `pfb` `pfa` |

2 089 noms d'entrée (formats canoniques et alias comme `jpeg`, `tif`, `mk3d`, `apng`, `flac`,
`docx`, `bashrc`, `h265`, `matroska`) sont normalisés vers ces formats canoniques
avant le routage. Cela accepte de nombreux noms de formats réels sans faire
exploser le graphe de routage. Un nom canonique prime toujours sur un alias :
`docm`, `avif` ou `mka` gardent donc leur identité. La sortie au niveau du codec
passe par des options : `-o codec=alac` (audio), `-o vcodec=libx265 -o acodec=aac`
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

322 tests de bout en bout couvrent la conversion texte/données, Markdown/HTML,
le rendu de texte, l'image et l'ASCII, les formats d'image modernes (AVIF, JPEG 2000, QOI,
PCX, SGI, DDS, ICNS, HEIC), l'audio/vidéo (si ffmpeg est présent), l'extraction de texte de
documents et PDF, l'export de feuilles en CSV, le rendu de pages PDF, texte → PDF (latin
sélectionnable, CJK rastérisé), la conversion de sous-titres, les allers-retours d'archives et
de compression mono-fichier (y compris 7z, bz2, xz), la rasterisation SVG, les garde-fous du
routage, les convertisseurs personnalisés, la découverte de polices et la CLI.

- Les conversions inter-domaines passent par des formats intermédiaires et peuvent être avec perte (ex. `video → ASCII` ne garde que la structure de luminance).
- 2 089 est le nombre de noms de formats d'entrée reconnaissables uniques (formats canoniques, extensions, noms de codecs, conteneurs et alias) ; le décodage dépend de Pillow / ffmpeg / dépendances optionnelles.
- La rasterisation SVG requiert resvg-py ou CairoSVG, l'OCR Tesseract ; le rendu de pages PDF utilise pypdfium2 et le texte PDF pypdf.
- Texte → PDF écrit du texte sélectionnable avec Helvetica intégré ; les caractères hors Latin-1 (CJK, emoji) sont rendus en images de page sans perte et signalés dans le résultat.
- Le 7z utilise py7zr, le HEIC/HEIF pillow-heif ; Office/ODF/EPUB/RTF/Notebook/FB2 sont lus avec la bibliothèque standard, sans mise en page.
- LRC n'a pas d'heure de fin ; vers un format minuté, le début du cue suivant ou 3 secondes servent de valeur par défaut.
- Aucun modèle de synthèse ou de reconnaissance vocale n'est inclus ; l'extraction d'archive refuse les traversées de chemin et n'exécute aucun fichier.

</details>

## License

[MIT](../LICENSE)
