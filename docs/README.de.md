# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.zh-TW.md">繁體中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.fr.md">Français</a> ·
  <b>Deutsch</b> ·
  <a href="README.it.md">Italiano</a> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center"><b>Jedes Format → jedes Format. Ein Format-Konvertierungs-Skill für KI-Agenten.</b></p>

<p align="center">Erkennt <b>1.806 Formate, Dateiendungen und Container-Namen</b> für Text, Bilder, Audio, Video und Archive und routet sie mit 301 Konvertern in 446 kanonische Ausgabeformate. Läuft lokal; keine Dateien werden hochgeladen.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.de.dark.svg">
    <img src="assets/format-conversion-cover.de.light.svg" alt="Von beliebigen Eingaben zu beliebigen Ausgaben: 1.806 erkannte Formate laufen in einem lokalen convert-anything Skill zusammen und werden als 446 verifizierte Formate ausgegeben; installieren mit npx skills add justjavac/convert-anything">
  </picture>
</p>

## Gib zuerst diesen Prompt an deine KI

> Bitte installiere den convert-anything Skill in das skills-Verzeichnis des aktuellen Agents: Wenn `install.py` im Arbeitsverzeichnis vorhanden ist, führe `python install.py --json` aus; andernfalls führe `npx skills add justjavac/convert-anything` aus. Prüfe die Installation anschließend mit `<skill>/scripts/convert.py doctor` und melde mir Installationspfad und Ergebnis.

Nach der Installation genügt natürliche Sprache:

> Konvertiere `./assets/logo.svg` in ein 512×512-PNG mit transparentem Hintergrund.

> Extrahiere die Stimme aus `interview.mp4` als 192-kbps-mp3 und erstelle daraus ein Wellenformbild.

> Konvertiere alle CSV-Dateien in `data/` nach JSON und behalte die ursprüngliche Unterordnerstruktur bei.

> Kann `report.md` zu einer PDF werden? Wenn nicht, welche Zwischenformate würden verwendet?

Keine Befehlssyntax, Parameter oder Format-Aliase nötig. Der Agent erkennt die Eingabe, plant die Konvertierungskette, führt sie aus und prüft das Ergebnis.

## Was es leistet

- **Konvertierung zwischen beliebigen Formaten**: Text/Daten, Bilder, Audio, Video und Archive, bei Bedarf mit automatisch verketteten Zwischenformaten.
- **Erkennungsumfang**: 1.806 erkennbare Eingabeformatnamen (echte Dateiendungen, Codec-Namen, Container-Formate und Aliase, einschließlich ffmpeg-Demuxer-Namen); der Router behält 446 kanonische Ausgabeformate, ausgeführt von 301 Konvertern, mit 12.156 direkten Konvertierungspaaren. Von 198.470 geordneten Formatpaaren sind 191.389 (96,4 %) über mehrstufiges Routing erreichbar.
- **Brücken zwischen Bereichen**: Text → Bild / SVG / PDF (lateinischer Text selektierbar); PDF → Bild; Bild → ASCII / optionales OCR; Video → Audio / Frame / GIF; Audio → Wellenform; Verzeichnis ↔ Archiv.
- **Dokumente und Text**: echter PDF-Text über pypdf, Text aus DOCX/XLSX/PPTX (auch Makro- und Vorlagenvarianten), ODF (ODT/ODS/ODP), EPUB, RTF, Jupyter-Notebooks und FB2, Export von Arbeitsblättern nach CSV/TSV, SRT ↔ WebVTT, ASS/SSA, SBV und LRC.
- **Anwendungsformate**: Export von SQLite-Tabellen, iCalendar-Terminen, vCard-Kontakten, GPX-Tracks und eml/mbox-Postfächern nach JSON/CSV; Konvertierung von Apple-plist und Java-properties; TTML-/SubViewer-/SAMI-Untertitel.
- **GIS-, Feed- und Entwicklungsdaten**: Konvertierung von KML-/GeoJSON-/WKT-Geometrien, Extraktion von RSS/Atom-Einträgen und Sitemaps, Zusammenfassung von HAR-Traces und JUnit-Berichten, Rekonstruktion von Graphviz-DOT-Graphen und `.env`-Dateien.
- **Bio, Finanzen und Schreiben**: FASTA/FASTQ-Reads, BED/GFF/GenBank-Annotationen und Sequenzdatensätze konvertieren, QIF/OFX-Transaktionen austauschen, Mermaid-Diagramme mit DOT und reStructuredText/Org-mode mit Markdown umwandeln.
- **Betrieb, ML, 3D und Patches**: syslog- und Apache/Nginx-Zugriffsprotokolle parsen, hosts-Dateien austauschen, Weka-ARFF- und LIBSVM-Datensätze konvertieren, OBJ/STL/PLY/OFF-Meshes über eine Vertex/Face-Struktur umwandeln und Unified Diffs als JSON/CSV inspizieren.
- **Literatur, Binärdaten und Systemkonfiguration**: BibTeX/RIS-Referenzen, CBOR/MessagePack/BSON-Nutzlasten, PDB/SAM/Newick-Biodatensätze, crontab/fstab/LDIF/.desktop-Konfiguration, AsciiDoc/MediaWiki/LaTeX-Auszeichnung, Prometheus-Metriken, PCAP-Mitschnitte, MT940-Auszüge, MDL-SDF-Moleküle und OpenStreetMap-XML konvertieren.
- **Konfiguration, Observability und Spezialformate**: JSONC/JSON5 und Protocol-Buffers-Text (pbtxt), systemd-Units, SSH-Konfigurationen und DNS-Zonendateien, logfmt und InfluxDB-Line-Protokoll, Ledger-Journale und CAMT.053-Auszüge, GTF-Annotationen, XYZ-Koordinaten und G-Code, Schach-PGN- und Go-SGF-Partien, TCX/NMEA-GPS-Tracks, OPML-Gliederungen, MHTML/WARC-Webarchive, BBCode-Markup und roff-Manpages konvertieren.
- **Registry, Zertifikate und Spezialprotokolle**: Windows-Registry-Exporte, PEM/DER-Zertifikate und -Schlüssel, StatsD- und Graphite-Metriken, ArcSight-CEF- und LTSV-Logs, FIX-Nachrichten, Beancount-Journale, Tripos-MOL2-Moleküle, Clustal/Stockholm-Alignments, PCAPNG-Mitschnitte, Textile/Creole/POD-Markup sowie M3U/PLS/XSPF-Playlists und CUE-Sheets konvertieren.
- **Apps, Netzwerke und Wissenschaft**: Dockerfiles, pkg-config-Dateien, X resources, WireGuard-Konfigurationen und robots.txt konvertieren; Apache/Nginx-Fehlerprotokolle, W3C-Extended-Logs, NetFlow-v5-Exporte und nmap-XML-Scans parsen; NumPy-`.npy`-Arrays, WIG-Tracks, PHYLIP-Alignments, CML-Moleküle, GEDCOM-Stammbäume, gettext-PO-Kataloge, SPDX-Dokumente, RDoc-Markup, S-Ausdrücke, bencode-Daten und JWT-Tokens konvertieren.
- **Entwickler-Konfigurationen, Sicherheit und Wissenschaft**: HCL/Terraform-, nginx-, Apache-httpd-, Git-, Makefile-, Debian-control-, netrc-, resolv.conf- und sysctl-Konfigurationen konvertieren; OpenSSH-Public-Keys und known_hosts-Einträge parsen; QRadar-LEEF-, Zeek-TSV- und Snort/Suricata-Alerts konvertieren; NEXUS- und mmCIF-Strukturen, SMILES-Moleküle, EDN, GML-Graphen und RDF-N-Triples verarbeiten.
- **Office-Dokumente und Tabellen**: Makrovorlagen und Bildschirmpräsentationen (DOTM, XLTM, XLAM, POTM, PPSX, PPSM), flaches OpenDocument-XML (FODT, FODS, FODP), WordprocessingML 2003 und SpreadsheetML 2003 verarbeiten; Text aus XPS, OFD, Visio VSDX und Outlook MSG extrahieren; SYLK-, DIF-, dBASE-DBF- und Gnumeric-Tabellen im Roundtrip konvertieren; draw.io-Diagramme nach und aus JSON umwandeln.
- **E-Books, Schriften und Literaturverzeichnisse**: Text und Metadaten aus MOBI/AZW3-E-Books, Apple-Mail-EMLX-Nachrichten und AbiWord-ABW-Dokumenten extrahieren; TTF/OTF-Schriften als WOFF neu verpacken und Schriftmetadaten lesen; CSL-JSON-, MEDLINE/NBIB-, EndNote- und MODS-Literatur austauschen; PAF/GFA/EMBL-Biodaten, N-Quads/Turtle-RDF, ASX/WPL-Playlists und MPL2/SCC-Untertitel (CEA-608) konvertieren.
- **Alte Office-Formate, Archive, 3D und mehr**: Text und Tabellen aus Word-/Excel-/PowerPoint-97-2003-Binärdateien (DOC, XLS, PPT) extrahieren; ar-/cpio-Archive packen und entpacken sowie einzelne Dateien mit LZMA oder lzip komprimieren; 3MF- und glTF-2.0-Dreiecksnetze im Roundtrip konvertieren; JSON5-, Hjson- und UBJSON-Daten umwandeln; MDL-MOL- und AutoDock-PDBQT-Moleküle, Schach-FEN/EPD-Stellungen, SMIL-Playlists und USF-Untertitel austauschen; TTC-Schriftsammlungen extrahieren und BDF-Bitmap-Schriften lesen.
- **Bild-, Audio-, Video- und Paketformate**: XPM- und PSD-Bilder lesen; MP2- und AU-Audio sowie MPEG-Programmstrom-Video (MPG) transkodieren; Einzeldateien mit Unix compress (`.Z`) komprimieren und Debian-`.deb`-Pakete untersuchen; ODF-Grafiken und -Vorlagen (ODG, FODG, OTT, OTS, OTP) verarbeiten; MicroDVD-Untertitel, TAP-Testergebnisse, COLLADA- (DAE) und AMF-Meshes, IGC-Segelflugprotokolle, KDL-Dokumente, logrotate-Konfigurationen und AFM-Schriftmetriken konvertieren.
- **Bilder, Medien und Austauschformate**: CUR/FLI-Bilder lesen, GSM/Voc-Audio und rohes MPEG-1/2-Video (M1V/M2V) transkodieren, JAR/APK/Wheel-Pakete untersuchen, DocBook- und PostScript-Text extrahieren und SARIF-Ergebnisse, Gherkin-Funktionen, GROMACS/PQR-Strukturen, HAProxy/dnsmasq-Konfigurationen, RON-Daten, UCI-Zuglisten und NumPy-NPZ-Archive austauschen.
- **Plattformübergreifend**: Windows, macOS und Linux; ffmpeg und Tesseract werden auch außerhalb des PATH gefunden, Systemschriften (inkl. CJK) durchsucht und Ein-/Ausgaben auf UTF-8 festgelegt.
- **Klare Fehler**: unterscheidet nicht unterstützte Formate, fehlende Abhängigkeiten und Kodierungsfehler – jeweils mit nächstem Schritt.

---

<details>
<summary><b>Der Rest richtet sich an Leser, die Implementierungsdetails möchten; normale Nutzer können hier aufhören</b></summary>

## Installation

Das Skill enthält eine vollständige Python-Laufzeit (`scripts/convert_anything/`).
Nach `npx skills add` funktioniert es, ohne dieses Projekt per pip zu installieren.
Die zentralen externen Abhängigkeiten sind Pillow und ffmpeg; SVG-Rasterisierung
benötigt resvg-py (oder CairoSVG), PDF-Text pypdf, PDF-Seitenrendering pypdfium2,
7z py7zr, HEIC/HEIF pillow-heif und OCR Tesseract. `doctor` meldet fehlende
Abhängigkeiten mit den Installationsbefehlen der jeweiligen Plattform.

```bash
npx skills add justjavac/convert-anything
```

Im Repository-Stamm liegt außerdem ein plattformübergreifendes Installationsskript:

```bash
python install.py                            # Agent erkennen, Projekt-Scope
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # installiert auch die optionalen Python-Extras
python install.py --json                     # strukturierte Ausgabe für Agents
```

Unterstützte Agents: `workbuddy`, `claude-code`, `codex`, `cursor`. Für andere
`--target` verwenden. Standardverzeichnisse: `.workbuddy-ai/skills/`,
`.claude/skills/`, `.codex/skills/`, `.agents/skills/`.

Skill-Paket:

| Datei | Zweck |
| --- | --- |
| `SKILL.md` | Trigger, natürlicher Workflow, Regeln, Fehlerbehandlung |
| `references/formats.md` | Formatliste, bereichsübergreifende Brücken, Converter-Optionen |
| `references/workflows.md` | Rezepte für Einzeldateien, Stapel, Medien und Archive |
| `scripts/convert.py` | Eigenständiger Wrapper, lädt die mitgelieferte Laufzeit |
| `scripts/convert_anything/` | Laufzeitkopie für isolierte Skill-Installation |

Skills nutzen progressives Laden: Der Agent sieht zuerst nur die Metadaten von
`SKILL.md`, lädt den Text beim Trigger und liest `references/` nur bei Bedarf.

## Interner Agenten-Workflow

1. **Erkennen**: Eingabepfad und Format klären, bei unklarer Endung Magic-Bytes prüfen.
2. **Routen**: kürzeste Converter-Kette von `SOURCE` nach `TARGET` suchen, nötigenfalls Zwischenformate verketten.
3. **Konvertieren**: Kette mit Qualität, Größe, Bitrate, Dauer usw. ausführen.
4. **Verifizieren**: Ausgabe erneut lesen, Nicht-Leere und korrektes Format prüfen, dann Pfad, Kette und verlustbehaftete Schritte melden.

## Kanonische Ausgabeformate

| Kategorie | Kanonische Formate |
| --- | --- |
| Text / Daten | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Bild | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| Video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archiv | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`, Verzeichnisse |
| Dokument | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| Untertitel | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Geospatial | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| Strukturierte Daten | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| Bio / Sequenzen | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| Finanzen | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Markup / Diagramme | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| Betrieb | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Maschinelles Lernen | `arff` `libsvm` `npy` `npz` |
| 3D-Mesh | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| Literatur | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Serialisierung | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Systemkonfiguration | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| Telemetrie | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| Chemie | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| Spiele | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Webarchive | `mhtml` `warc` `arc` `http` |
| Krypto | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| Playlists | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| Schrift | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1.806 Eingabenamen (kanonische Formate und Aliase wie z. B. `jpeg`, `tif`, `mk3d`, `apng`, `flac`, `docx`,
`bashrc`, `h301`, `matroska`) werden vor dem Routing auf diese kanonischen
Formate normalisiert. So werden viele echte Formatnamen akzeptiert, ohne den
Routing-Graph unkontrolliert wachsen zu lassen. Ein kanonischer Name hat immer
Vorrang vor einem Alias: `docm`, `avif` oder `mka` behalten ihre Identität.
Codec-Ausgabe erfolgt über Optionen: `-o codec=alac` (Audio),
`-o vcodec=libx301 -o acodec=aac` (Video) und `-o lossless=true` (Bild → PDF verlustfrei).

## Ausführungsebene im Detail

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

| Befehl | Zweck |
| --- | --- |
| `convert INPUT OUTPUT` | Konvertieren; `-f/--from`, `-t/--to`, `-o KEY=VALUE`, `--overwrite`, `--verbose`, `--json` |
| `probe INPUT` | Format, Größe und ffprobe/Pillow-Metadaten untersuchen |
| `route SOURCE TARGET` | Converter-Kette anzeigen |
| `formats` | Kanonische Formate und Engines listen |
| `doctor` | Abhängigkeiten prüfen; Zähler `formats` / `aliases` / `converters` |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | Stapelkonvertierung, `-r` für rekursiv |

Python-API:

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## Erweitern

Von `Converter` erben, Quell-/Ziel-Selektoren (Einzelformat wie `"mp3"` oder
ganze Gruppe wie `"@image"`), Kosten und Abhängigkeiten deklarieren, `run()`
implementieren und registrieren. Der Router übernimmt den Converter automatisch:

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

Neue Eingabe-Aliase gehören in `convert_anything/alias_data.py`; nach Änderungen
an der Laufzeit die eingebettete Kopie synchronisieren. Siehe [AGENTS.md](../AGENTS.md).

## Tests und Grenzen

```bash
python -m unittest discover -s tests -v
```

271 End-to-End-Tests decken Text/Daten, Markdown/HTML, Textrendering, Bilder und
ASCII, moderne Bildformate (AVIF, JPEG 2000, QOI, PCX, SGI, DDS, ICNS, HEIC), Audio/Video
(mit ffmpeg), Dokument- und PDF-Textextraktion, Arbeitsblatt-Export nach CSV, PDF-Seiten-
rendering, Text → PDF (lateinischer Text selektierbar, CJK rasterisiert), Untertitel-
Konvertierung, Archiv- und Einzeldatei-Komprimierung (inkl. 7z, bz2, xz), SVG-Rasterisierung,
Routing-Schutz, eigene Converter, Schrifterkennung und die CLI ab.

- Bereichsübergreifende Konvertierungen nutzen Zwischenformate und können verlustbehaftet sein (z. B. `video → ASCII` behält nur Helligkeitsstruktur).
- 1.806 ist die Zahl der eindeutigen erkennbaren Eingabeformatnamen (kanonische Formate, Dateiendungen, Codec- und Container-Namen sowie Aliase); tatsächliches Decoding hängt von Pillow / ffmpeg / optionalen Abhängigkeiten ab.
- SVG-Rasterisierung braucht resvg-py oder CairoSVG, OCR Tesseract; PDF-Seitenrendering nutzt pypdfium2, PDF-Text pypdf.
- Text → PDF schreibt selektierbaren Text mit integriertem Helvetica; Zeichen außerhalb von Latin-1 (CJK, Emoji) werden als verlustfreie Seitenbilder gerendert und im Ergebnis vermerkt.
- 7z nutzt py7zr, HEIC/HEIF pillow-heif; Office/ODF/EPUB/RTF/Notebook/FB2-Text wird mit der Standardbibliothek extrahiert, ohne Layout zu erhalten.
- LRC hat keine Endzeit; bei der Umwandlung in zeitgesteuerte Formate wird der nächste Cue-Start oder 3 Sekunden verwendet.
- Keine Modelle für Sprachsynthese oder -erkennung; Archiv-Extraktion verweigert Pfad-Traversal und führt keine Dateien aus.

</details>

## License

[MIT](../LICENSE)
