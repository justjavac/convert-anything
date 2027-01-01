# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.zh-TW.md">繁體中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <b>Italiano</b> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center"><b>Qualsiasi formato → qualsiasi formato. Uno Skill di conversione formati per Agent IA.</b></p>

<p align="center">Riconosce <b>1.806 formati, estensioni e nomi di contenitori</b> per testo, immagini, audio, video e archivi, e li instrada verso 446 formati di output canonici con 301 convertitori. Funziona in locale; nessun file viene caricato.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.it.dark.svg">
    <img src="assets/format-conversion-cover.it.light.svg" alt="Da qualsiasi input a qualsiasi output: 1.806 formati riconosciuti confluiscono in uno Skill locale convert-anything e diventano 446 formati verificati; installa con npx skills add justjavac/convert-anything">
  </picture>
</p>

## Dai prima questo prompt alla tua IA

> Installa lo skill convert-anything nella directory skills dell'Agent corrente: se `install.py` è presente nella workspace, esegui `python install.py --json`; altrimenti esegui `npx skills add justjavac/convert-anything`. Poi verifica l'installazione con `<skill>/scripts/convert.py doctor` e riportami percorso di installazione e risultato.

Dopo l'installazione, parla normalmente:

> Converti `./assets/logo.svg` in un PNG 512×512 con sfondo trasparente.

> Estrai la voce da `interview.mp4` come mp3 a 192 kbps, poi genera un'immagine della forma d'onda.

> Converti tutti i CSV in `data/` in JSON, mantenendo la struttura delle sottocartelle originali.

> `report.md` può diventare un PDF? Se no, dimmi quali formati intermedi verrebbero usati.

Nessuna sintassi di comandi, parametri o alias di formati da ricordare. L'Agent rileva l'input, pianifica la catena di conversione, la esegue e verifica il risultato.

## Cosa fa

- **Conversione da qualsiasi formato a qualsiasi formato**: testo/dati, immagini, audio, video e archivi, con concatenazione automatica di formati intermedi quando serve.
- **Ambito di riconoscimento**: 1.806 nomi di formato di input riconoscibili (estensioni reali, nomi di codec, formati contenitore e alias, inclusi i demuxer ffmpeg); il router mantiene 446 formati di output canonici eseguiti da 301 convertitori, con 12.156 coppie di conversione diretta. Delle 198.470 coppie ordinate di formati, 191.389 (96,4%) sono raggiungibili tramite routing multi-step.
- **Ponti tra domini**: testo → immagine / SVG / PDF (testo latino selezionabile); PDF → immagine; immagine → ASCII / OCR opzionale; video → audio / fotogramma / GIF; audio → forma d'onda; directory ↔ archivio.
- **Documenti e testo**: estrazione del testo reale dai PDF con pypdf, da DOCX/XLSX/PPTX (incluse varianti macro e modelli), ODF (ODT/ODS/ODP), EPUB, RTF, notebook Jupyter e FB2; esportazione dei fogli di calcolo in CSV/TSV; conversione SRT ↔ WebVTT, ASS/SSA, SBV e LRC.
- **Formati applicativi**: esportazione di tabelle SQLite, eventi iCalendar, contatti vCard, tracce GPX e cassette eml/mbox in JSON/CSV; conversione di plist Apple e file properties Java; sottotitoli TTML/SubViewer/SAMI.
- **Dati GIS, feed e sviluppo**: conversione di geometrie KML/GeoJSON/WKT, estrazione di voci RSS/Atom e sitemap, riepilogo di tracce HAR e report JUnit, ricostruzione di grafi Graphviz DOT e file `.env`.
- **Bio, finanza e scrittura**: conversione di letture FASTA/FASTQ, annotazioni BED/GFF/GenBank e record di sequenza; scambio di transazioni QIF/OFX; conversione di diagrammi Mermaid da/a DOT e di reStructuredText/Org-mode da/a Markdown.
- **Operazioni, ML, 3D e patch**: analizzare i log syslog e Apache/Nginx, scambiare file hosts, convertire dataset Weka ARFF e LIBSVM, fare round-trip di mesh OBJ/STL/PLY/OFF tramite una struttura vertici/facce e ispezionare le diff unificate come JSON/CSV.
- **Riferimenti, dati binari e configurazione di sistema**: converti riferimenti BibTeX/RIS, payload CBOR/MessagePack/BSON, record bio PDB/SAM/Newick, configurazioni crontab/fstab/LDIF/.desktop, markup AsciiDoc/MediaWiki/LaTeX, metriche Prometheus, catture PCAP, estratti MT940, molecole MDL SDF e XML OpenStreetMap.
- **Configurazione, osservabilità e formati specialistici**: converti JSONC/JSON5 e testo Protocol Buffers (pbtxt), unit systemd, configurazioni SSH e file di zona DNS, logfmt e protocollo di riga InfluxDB, registri Ledger ed estratti CAMT.053, annotazioni GTF, coordinate XYZ e G-code, partite di scacchi PGN e partite di go SGF, tracce GPS TCX/NMEA, outline OPML, archivi web MHTML/WARC, markup BBCode e pagine man roff.
- **Registro, certificati e log specialistici**: converti esportazioni del registro di Windows, certificati e chiavi PEM/DER, metriche StatsD e Graphite, log ArcSight CEF e LTSV, messaggi FIX, registri Beancount, molecole Tripos MOL2, allineamenti Clustal/Stockholm, catture PCAPNG, markup Textile/Creole/POD e playlist M3U/PLS/XSPF o fogli CUE.
- **App, reti e scienza**: converti Dockerfile, file pkg-config, X resources, configurazioni WireGuard e robots.txt; analizza log di errore Apache/Nginx, log estesi W3C, esportazioni NetFlow v5 e scansioni XML nmap; converti array NumPy `.npy`, tracce WIG, allineamenti PHYLIP, molecole CML, genealogie GEDCOM, cataloghi gettext PO, documenti SPDX, markup RDoc, S-espressioni, dati bencode e token JWT.
- **Configurazioni per sviluppatori, sicurezza e scienza**: converti configurazioni HCL/Terraform, nginx, Apache httpd, git, Makefile, Debian control, netrc, resolv.conf e sysctl; analizza chiavi pubbliche OpenSSH e voci known_hosts; converti avvisi QRadar LEEF, log TSV Zeek e alert Snort/Suricata; gestisci strutture NEXUS e mmCIF, molecole SMILES, EDN, grafi GML e RDF N-Triples.
- **Documenti e fogli di calcolo per ufficio**: gestisci modelli con macro e presentazioni (DOTM, XLTM, XLAM, POTM, PPSX, PPSM), XML OpenDocument flat (FODT, FODS, FODP), WordprocessingML 2003 e SpreadsheetML 2003; estrai testo da XPS, OFD, Visio VSDX e Outlook MSG; converti in round-trip fogli SYLK, DIF, dBASE DBF e Gnumeric; converti diagrammi draw.io da e verso JSON.
- **E-book, caratteri e riferimenti**: estrai testo e metadati da e-book MOBI/AZW3, messaggi Apple Mail EMLX e documenti AbiWord ABW; riconfeziona caratteri TTF/OTF come WOFF e leggi i metadati del carattere; scambia citazioni CSL JSON, MEDLINE/NBIB, EndNote e MODS; converti record bio PAF/GFA/EMBL, RDF N-Quads/Turtle, playlist ASX/WPL e sottotitoli MPL2/SCC (CEA-608).
- **Office legacy, archivi, 3D e altro**: estrai testo e tabelle da file binari Word/Excel/PowerPoint 97-2003 (DOC, XLS, PPT); crea ed estrai archivi ar/cpio e comprimi singoli file con LZMA o lzip; converti in round-trip mesh triangolari 3MF e glTF 2.0; converti JSON5, Hjson e UBJSON; scambia molecole MDL MOL e AutoDock PDBQT, posizioni di scacchi FEN/EPD, playlist SMIL e sottotitoli USF; estrai raccolte di font TTC e leggi font bitmap BDF.
- **Immagini, audio, video e pacchetti software**: leggere immagini XPM e PSD; transcodificare audio MP2 e AU e video MPEG program stream (MPG); comprimere singoli file con Unix compress (`.Z`) e analizzare pacchetti Debian `.deb`; gestire grafica e modelli ODF (ODG, FODG, OTT, OTS, OTP); convertire sottotitoli MicroDVD, risultati TAP, mesh COLLADA (DAE) e AMF, log di volo IGC, documenti KDL, configurazioni logrotate e metriche di font AFM.
- **Immagini, media e scambio**: leggi immagini CUR/FLI, transcodifica audio GSM/Voc e video MPEG-1/2 grezzo (M1V/M2V), ispeziona pacchetti JAR/APK/Wheel, estrai testo DocBook e PostScript e scambia risultati SARIF, funzionalità Gherkin, strutture GROMACS/PQR, configurazioni HAProxy/dnsmasq, dati RON, liste di mosse UCI e archivi NumPy NPZ.
- **Multipiattaforma**: Windows, macOS e Linux; ffmpeg e Tesseract vengono cercati anche fuori dal PATH, i font di sistema (CJK inclusi) sono analizzati e l'I/O è forzato in UTF-8.
- **Errori chiari**: distingue formati non supportati, dipendenze mancanti e errori di codifica, con indicazioni sul da fare.

---

<details>
<summary><b>Il resto è per chi vuole i dettagli di implementazione; gli utenti normali possono fermarsi qui</b></summary>

## Installazione

Lo Skill include un runtime Python completo (`scripts/convert_anything/`). Dopo
`npx skills add` funziona senza installare questo progetto con pip. Le dipendenze
esterne principali sono Pillow e ffmpeg; la rasterizzazione SVG richiede resvg-py
(o CairoSVG), il testo PDF pypdf, il rendering delle pagine pypdfium2, il 7z py7zr,
HEIC/HEIF pillow-heif e l'OCR Tesseract. `doctor` segnala le dipendenze mancanti
con i comandi di installazione della piattaforma.

```bash
npx skills add justjavac/convert-anything
```

È disponibile anche uno script di installazione multiplatforma nella radice del repository:

```bash
python install.py                            # rileva l'Agent, ambito progetto
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # installa anche gli extra Python opzionali
python install.py --json                     # output strutturato per gli Agent
```

Agent supportati: `workbuddy`, `claude-code`, `codex`, `cursor`. Per gli altri usare
`--target`. Directory predefinite: `.workbuddy-ai/skills/`, `.claude/skills/`,
`.codex/skills/`, `.agents/skills/`.

Contenuto dello Skill:

| File | Scopo |
| --- | --- |
| `SKILL.md` | Trigger, flusso in linguaggio naturale, regole, gestione errori |
| `references/formats.md` | Elenco formati, ponti tra domini, opzioni dei convertitori |
| `references/workflows.md` | Ricette per file singoli, lotti, media e archivi |
| `scripts/convert.py` | Wrapper autonomo che carica il runtime incluso |
| `scripts/convert_anything/` | Copia del runtime per installazione isolata dello Skill |

Gli Skill usano il caricamento progressivo: l'Agent vede prima solo i metadati di
`SKILL.md`, carica il corpo al trigger e legge `references/` solo quando servono
formati o ricette specifici.

## Flusso interno dell'Agent

1. **Rileva**: conferma percorso e formato dell'input; se l'estensione è ambigua usa lo sniffing dei magic byte.
2. **Instrada**: interroga la catena di convertitori più breve da `SOURCE` a `TARGET`, concatenando formati intermedi se necessario.
3. **Converti**: esegue la catena con qualità, dimensioni, bitrate, durata, ecc.
4. **Verifica**: rilegge l'output, conferma che non sia vuoto e sia nel formato corretto, poi riporta percorso, catena ed eventuali passaggi con perdita.

## Formati di output canonici

| Categoria | Formati canonici |
| --- | --- |
| Testo / dati | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Immagine | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| Video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archivio | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`, directory |
| Documento | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| Sottotitolo | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Geospaziale | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| Dati strutturati | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| Bio / sequenze | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| Finanza | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Markup / diagrammi | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| Operazioni | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Apprendimento | `arff` `libsvm` `npy` `npz` |
| Mesh 3D | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| Citazioni | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Serializzazione | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Configurazione | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| Telemetria | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| Chimica | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| Giochi | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Archivi web | `mhtml` `warc` `arc` `http` |
| Crittografia | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| Playlist | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| Carattere | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1.806 nomi di input (formati canonici e alias come `jpeg`, `tif`, `mk3d`, `apng`, `flac`, `docx`,
`bashrc`, `h301`, `matroska`) vengono normalizzati a questi formati canonici prima
del routing. In questo modo si accettano molti nomi di formati reali senza far
crescere incontrollatamente il grafo di routing. Un nome canonico ha sempre la
precedenza su un alias: `docm`, `avif` o `mka` mantengono la propria identità.
L'output a livello di codec si esprime con opzioni: `-o codec=alac` (audio),
`-o vcodec=libx301 -o acodec=aac` (video) e `-o lossless=true` (immagine → PDF senza perdita).

## Livello di esecuzione interno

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

| Comando | Scopo |
| --- | --- |
| `convert INPUT OUTPUT` | Converti; `-f/--from`, `-t/--to`, `-o KEY=VALUE`, `--overwrite`, `--verbose`, `--json` |
| `probe INPUT` | Ispeziona formato, dimensioni e metadati ffprobe/Pillow |
| `route SOURCE TARGET` | Mostra la catena di convertitori |
| `formats` | Elenca formati canonici e motori |
| `doctor` | Controlla le dipendenze; conta `formats` / `aliases` / `converters` |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | Conversione in lotto, `-r` per ricorsiva |

API Python:

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## Estensione

Eredita da `Converter`, dichiara selettori sorgente/destinazione (formato singolo
come `"mp3"` o un intero gruppo come `"@image"`), costo e dipendenze, implementa
`run()` e registralo. Il router lo includerà automaticamente:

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

Aggiungi gli alias di input in `convert_anything/alias_data.py`; dopo modifiche al
runtime sincronizza la copia inclusa. Vedi [AGENTS.md](../AGENTS.md).

## Test e limiti

```bash
python -m unittest discover -s tests -v
```

271 test end-to-end coprono testo/dati, Markdown/HTML, rendering del testo, immagini
e ASCII, formati immagine moderni (AVIF, JPEG 2000, QOI, PCX, SGI, DDS, ICNS, HEIC),
audio/video (se ffmpeg è disponibile), estrazione di testo da documenti e PDF, esportazione
dei fogli in CSV, rendering delle pagine PDF, testo → PDF (latino selezionabile, CJK
rasterizzato), conversione dei sottotitoli, andata e ritorno di archivi e compressione di
singoli file (inclusi 7z, bz2, xz), rasterizzazione SVG, protezioni del routing, convertitori
personalizzati, scoperta dei font e CLI.

- Le conversioni tra domini usano formati intermedi e possono essere con perdita (es. `video → ASCII` conserva solo la struttura di luminanza).
- 1.806 è il numero di nomi di formato di input riconoscibili univoci (formati canonici, estensioni, nomi di codec, contenitori e alias); la decodifica effettiva dipende da Pillow / ffmpeg / dipendenze opzionali.
- La rasterizzazione SVG richiede resvg-py o CairoSVG, l'OCR Tesseract; il rendering delle pagine PDF usa pypdfium2 e il testo PDF pypdf.
- Testo → PDF scrive testo selezionabile con Helvetica integrato; i caratteri fuori da Latin-1 (CJK, emoji) vengono resi come immagini di pagina senza perdita e segnalati nel risultato.
- Il 7z usa py7zr, HEIC/HEIF pillow-heif; Office/ODF/EPUB/RTF/Notebook/FB2 sono letti con la libreria standard, senza conservare il layout.
- LRC non ha orario di fine; verso formati temporizzati si usa l'inizio del cue successivo o 3 secondi.
- Non sono inclusi modelli di sintesi o riconoscimento vocale; l'estrazione degli archivi rifiuta il path traversal e non esegue file.

</details>

## License

[MIT](../LICENSE)
