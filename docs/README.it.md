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

<p align="center">Riconosce <b>2.089 formati, estensioni e nomi di contenitori</b> per testo, immagini, audio, video e archivi, e li instrada verso 546 formati di output canonici con 397 convertitori. Funziona in locale; nessun file viene caricato.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.it.dark.svg">
    <img src="assets/format-conversion-cover.it.light.svg" alt="Da qualsiasi input a qualsiasi output: 2.089 formati riconosciuti confluiscono in uno Skill locale convert-anything e diventano 546 formati verificati; installa con npx skills add justjavac/convert-anything">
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
- **Ambito di riconoscimento**: 2.089 nomi di formato di input riconoscibili (estensioni reali, nomi di codec, formati contenitore e alias, inclusi i demuxer ffmpeg); il router mantiene 546 formati di output canonici eseguiti da 397 convertitori, con 14.392 coppie di conversione diretta. Delle 297.570 coppie ordinate di formati, 284.601 (95,6%) sono raggiungibili tramite routing multi-step.
- **Ponti tra domini**: testo → immagine / SVG / PDF (testo latino selezionabile); PDF → immagine; immagine → ASCII / OCR opzionale; video → audio / fotogramma / GIF; audio → forma d'onda; directory ↔ archivio.

| Dominio | Capacità rappresentative |
| --- | --- |
| Media & immagini | Formati raster Pillow (inclusi AVIF, HEIC, JPEG 2000 e QOI), rasterizzazione SVG, rendering di pagine PDF, transcoding audio/video ffmpeg, estrazione fotogrammi, forme d'onda, GIF, ASCII e OCR opzionale |
| Documenti & ufficio | Estrazione del testo reale da PDF, DOCX/XLSX/PPTX, ODF, EPUB, RTF, notebook, FB2 e file binari Office legacy; varianti macro e modelli; fogli → CSV/TSV; round-trip dei sottotitoli |
| Dati & scambio | JSON/CSV/YAML/TOML/XML, SQLite/plist/properties, CBOR/MessagePack/BSON/pickle, IDL e payload di rete (proto, Thrift, HOCON, Sieve, JSON-RPC, XML-RPC, SSE, JSON-LD, oltre a EDI X12/EDIFACT, HL7 v2, XBRL e TaskPaper) |
| Aree specialistiche | GIS (KML/GeoJSON/WKT/WKB/GeoHash), bio (FASTA/GenBank/PDB), finanza (QIF/OFX/MT940/Ledger), configurazione e telemetria, chimica, mesh 3D, citazioni, playlist, caratteri, giochi, archivi web, Gemtext, Vowpal Wabbit, VASP POSCAR, GeoPackage, metadati di contenitori binari (PE/COFF, ELF, Mach-O, WebAssembly, classi Java, DICOM, CAB e DMG), TopoJSON, POM Maven, .htaccess Apache e scorciatoie .strings/.webloc/.url, spartiti MIDI, asset Radiance HDR/KTX2/Aseprite, contenitori LZ4/CHM/DjVu, dataset Avro/Parquet/SAS/SPSS, mappe Shapefile/KMZ, nuvole di punti LAS/PCD, allineamenti BAM, telemetria IPFIX/sFlow, regole nftables e header Android DEX, dataset HDF5/MAT/RData/NetCDF/DuckDB/Arrow/ORC/mzML, bytecode Python, contenitori RAR/Snappy/VHD/QCOW2, keystore PKCS#12, modelli STEP/IGES/Blender, immagini OpenEXR, policy OPA Rego e file di build Ninja |
| Affidabilità | Multipiattaforma (Windows/macOS/Linux), rilevamento per magic byte, I/O UTF-8, distinzione chiara tra formati non supportati, dipendenze mancanti ed errori di codifica |

L'elenco completo dei 546 formati di output canonici è riportato sotto; tutti i convertitori e le opzioni sono documentati nel [riferimento dei formati](../skills/convert-anything/references/formats.md).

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

## Supporto delle piattaforme

Lo Skill funziona su Windows, macOS e Linux con Python 3.10+; percorsi, caratteri e chiamate ai sottoprocessi sono gestiti per piattaforma.

| Aspetto | Comportamento |
| --- | --- |
| Individuazione binari | `ffmpeg`, `ffprobe` e `tesseract` sono cercati in `PATH`, poi nei percorsi tipici di winget/Scoop/Chocolatey/Homebrew e delle distribuzioni. Override con `CONVERT_ANYTHING_FFMPEG`, `CONVERT_ANYTHING_FFPROBE` o `CONVERT_ANYTHING_TESSERACT` (percorso assoluto). |
| Caratteri | Vengono scansionate le cartelle di sistema (`%WINDIR%\Fonts`, `/System/Library/Fonts`, `/usr/share/fonts`, cartelle utente). Con testo CJK è preferito automaticamente un font compatibile; `-o font=/path/to/font.ttf` lo impone. |
| Codifica del testo | Output UTF-8; anche stdout/stderr della CLI sono riconfigurati in UTF-8 per conservare i percorsi non ASCII in `cmd.exe` e PowerShell. |
| Suggerimenti di installazione | `doctor` mostra il comando della piattaforma corrente (`winget`, `brew`, `apt`), senza codificare un singolo sistema operativo. |
| Codec opzionali | AVIF, JPEG 2000, QOI, PCX, SGI, DDS, ICNS e HEIC compaiono solo se la build Pillow installata (con pillow-heif) è effettivamente in grado di codificarli; non vengono annunciati percorsi che fallirebbero a runtime. |

## Flusso interno dell'Agent

1. **Rileva**: conferma percorso e formato dell'input; se l'estensione è ambigua usa lo sniffing dei magic byte.
2. **Instrada**: interroga la catena di convertitori più breve da `SOURCE` a `TARGET`, concatenando formati intermedi se necessario.
3. **Converti**: esegue la catena con qualità, dimensioni, bitrate, durata, ecc.
4. **Verifica**: rilegge l'output, conferma che non sia vuoto e sia nel formato corretto, poi riporta percorso, catena ed eventuali passaggi con perdita.

## Formati di output canonici

| Categoria | Formati canonici |
| --- | --- |
| Testo / dati | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Immagine | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| Video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archivio | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2`, directory |
| Contenitori binari | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc` (metadati, solo input) |
| Documento | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` `djvu` |
| Sottotitolo | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Geospaziale | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` `gpkg` `shp` `kmz` |
| Dati strutturati | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| Bio / sequenze | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| Finanza | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Markup / diagrammi | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| Operazioni | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Apprendimento | `arff` `libsvm` `npy` `npz` `vw` |
| Mesh 3D | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` `dxf` `las` `pcd` `step` `iges` `blend` |
| Citazioni | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Serializzazione | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Configurazione | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| Telemetria | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| Chimica | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| Giochi | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Archivi web | `mhtml` `warc` `arc` `http` |
| Crittografia | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| Playlist | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| Carattere | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` `psf` `pfb` `pfa` |

2.089 nomi di input (formati canonici e alias come `jpeg`, `tif`, `mk3d`, `apng`, `flac`, `docx`,
`bashrc`, `h265`, `matroska`) vengono normalizzati a questi formati canonici prima
del routing. In questo modo si accettano molti nomi di formati reali senza far
crescere incontrollatamente il grafo di routing. Un nome canonico ha sempre la
precedenza su un alias: `docm`, `avif` o `mka` mantengono la propria identità.
L'output a livello di codec si esprime con opzioni: `-o codec=alac` (audio),
`-o vcodec=libx265 -o acodec=aac` (video) e `-o lossless=true` (immagine → PDF senza perdita).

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

322 test end-to-end coprono testo/dati, Markdown/HTML, rendering del testo, immagini
e ASCII, formati immagine moderni (AVIF, JPEG 2000, QOI, PCX, SGI, DDS, ICNS, HEIC),
audio/video (se ffmpeg è disponibile), estrazione di testo da documenti e PDF, esportazione
dei fogli in CSV, rendering delle pagine PDF, testo → PDF (latino selezionabile, CJK
rasterizzato), conversione dei sottotitoli, andata e ritorno di archivi e compressione di
singoli file (inclusi 7z, bz2, xz), rasterizzazione SVG, protezioni del routing, convertitori
personalizzati, scoperta dei font e CLI.

- Le conversioni tra domini usano formati intermedi e possono essere con perdita (es. `video → ASCII` conserva solo la struttura di luminanza).
- 2.089 è il numero di nomi di formato di input riconoscibili univoci (formati canonici, estensioni, nomi di codec, contenitori e alias); la decodifica effettiva dipende da Pillow / ffmpeg / dipendenze opzionali.
- La rasterizzazione SVG richiede resvg-py o CairoSVG, l'OCR Tesseract; il rendering delle pagine PDF usa pypdfium2 e il testo PDF pypdf.
- Testo → PDF scrive testo selezionabile con Helvetica integrato; i caratteri fuori da Latin-1 (CJK, emoji) vengono resi come immagini di pagina senza perdita e segnalati nel risultato.
- Il 7z usa py7zr, HEIC/HEIF pillow-heif; Office/ODF/EPUB/RTF/Notebook/FB2 sono letti con la libreria standard, senza conservare il layout.
- LRC non ha orario di fine; verso formati temporizzati si usa l'inizio del cue successivo o 3 secondi.
- Non sono inclusi modelli di sintesi o riconoscimento vocale; l'estrazione degli archivi rifiuta il path traversal e non esegue file.

</details>

## License

[MIT](../LICENSE)
