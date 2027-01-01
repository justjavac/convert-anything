# convert-anything

<p align="center">
  <a href="../README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.zh-TW.md">繁體中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.it.md">Italiano</a> ·
  <b>Español</b>
</p>

<p align="center"><b>Cualquier formato → cualquier formato. Un Skill de conversión de formatos para Agentes IA.</b></p>

<p align="center">Reconoce <b>1.806 formatos, extensiones y nombres de contenedores</b> para texto, imágenes, audio, vídeo y archivos comprimidos, y los enruta a 446 formatos de salida canónicos con 301 convertidores. Funciona localmente; no se sube ningún archivo.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/format-conversion-cover.es.dark.svg">
    <img src="assets/format-conversion-cover.es.light.svg" alt="De cualquier entrada a cualquier salida: 1.806 formatos reconocidos convergen en un Skill local convert-anything y salen como 446 formatos verificados; instala con npx skills add justjavac/convert-anything">
  </picture>
</p>

## Da primero este prompt a tu IA

> Instala el skill convert-anything en el directorio skills del Agente actual: si `install.py` está en el espacio de trabajo, ejecuta `python install.py --json`; si no, ejecuta `npx skills add justjavac/convert-anything`. Después verifica la instalación con `<skill>/scripts/convert.py doctor` y dime la ruta de instalación y el resultado.

Una vez instalado, habla con normalidad:

> Convierte `./assets/logo.svg` a un PNG de 512×512 con fondo transparente.

> Extrae la voz de `interview.mp4` como mp3 a 192 kbps y genera después una imagen de forma de onda.

> Convierte todos los CSV de `data/` a JSON, conservando la estructura de subdirectorios original.

> ¿Puede `report.md` convertirse en PDF? Si no, dime qué formatos intermedios se usarían.

No hay que memorizar sintaxis de comandos, parámetros ni alias de formatos. El Agente detecta la entrada, planifica la cadena de conversión, la ejecuta y verifica el resultado.

## Qué hace

- **Conversión entre cualquier formato**: texto/datos, imágenes, audio, vídeo y archivos, encadenando formatos intermedios cuando hace falta.
- **Alcance de reconocimiento**: 1.806 nombres de formatos de entrada reconocibles (extensiones reales, nombres de códecs, contenedores y alias, incluidos los demuxers de ffmpeg); el enrutador conserva 446 formatos de salida canónicos ejecutados por 301 convertidores, con 12.156 pares de conversión directa. De 198.470 pares ordenados de formatos, 191.389 (96,4 %) son alcanzables mediante enrutado en varios pasos.
- **Puentes entre dominios**: texto → imagen / SVG / PDF (texto latino seleccionable); PDF → imagen; imagen → ASCII / OCR opcional; vídeo → audio / fotograma / GIF; audio → forma de onda; directorio ↔ archivo comprimido.
- **Documentos y texto**: extracción de texto real de PDF con pypdf, de DOCX/XLSX/PPTX (incluidas variantes con macros y plantillas), ODF (ODT/ODS/ODP), EPUB, RTF, cuadernos Jupyter y FB2; exportación de hojas de cálculo a CSV/TSV; conversión SRT ↔ WebVTT, ASS/SSA, SBV y LRC.
- **Formatos de aplicación**: exportación de tablas SQLite, eventos iCalendar, contactos vCard, rutas GPX y buzones eml/mbox a JSON/CSV; conversión de plist de Apple y archivos properties de Java; subtítulos TTML/SubViewer/SAMI.
- **Datos GIS, feeds y desarrollo**: conversión de geometrías KML/GeoJSON/WKT, extracción de entradas RSS/Atom y sitemaps, resumen de trazas HAR e informes JUnit, reconstrucción de grafos Graphviz DOT y archivos `.env`.
- **Bio, finanzas y escritura**: conversión de lecturas FASTA/FASTQ, anotaciones BED/GFF/GenBank y registros de secuencia; intercambio de transacciones QIF/OFX; conversión de diagramas Mermaid a/desde DOT y de reStructuredText/Org-mode a/desde Markdown.
- **Operaciones, ML, 3D y parches**: analizar registros syslog y de acceso Apache/Nginx, intercambiar archivos hosts, convertir conjuntos Weka ARFF y LIBSVM, round-trip de mallas OBJ/STL/PLY/OFF mediante una estructura vértices/caras e inspeccionar diffs unificados como JSON/CSV.
- **Referencias, datos binarios y configuración del sistema**: convierte referencias BibTeX/RIS, cargas CBOR/MessagePack/BSON, registros bio PDB/SAM/Newick, configuración crontab/fstab/LDIF/.desktop, marcado AsciiDoc/MediaWiki/LaTeX, métricas Prometheus, capturas PCAP, extractos MT940, moléculas MDL SDF y XML de OpenStreetMap.
- **Configuración, observabilidad y formatos especializados**: convierte JSONC/JSON5 y texto de Protocol Buffers (pbtxt), unidades systemd, configuraciones SSH y archivos de zona DNS, logfmt y protocolo de línea InfluxDB, diarios Ledger y extractos CAMT.053, anotaciones GTF, coordenadas XYZ y G-code, partidas de ajedrez PGN y partidas de go SGF, pistas GPS TCX/NMEA, esquemas OPML, archivos web MHTML/WARC, marcado BBCode y páginas man roff.
- **Registro, certificados y registros especializados**: convierte exportaciones del registro de Windows, certificados y claves PEM/DER, métricas StatsD y Graphite, registros ArcSight CEF y LTSV, mensajes FIX, diarios Beancount, moléculas Tripos MOL2, alineaciones Clustal/Stockholm, capturas PCAPNG, marcado Textile/Creole/POD y listas M3U/PLS/XSPF o hojas CUE.
- **Aplicaciones, redes y ciencia**: convierte Dockerfiles, archivos pkg-config, X resources, configuraciones WireGuard y robots.txt; analiza registros de error Apache/Nginx, registros extendidos W3C, exportaciones NetFlow v5 y escaneos XML nmap; convierte matrices NumPy `.npy`, pistas WIG, alineaciones PHYLIP, moléculas CML, genealogías GEDCOM, catálogos gettext PO, documentos SPDX, marcado RDoc, S-expresiones, datos bencode y tokens JWT.
- **Configuraciones de desarrollo, seguridad y ciencia**: convierte configuraciones de HCL/Terraform, nginx, Apache httpd, git, Makefile, Debian control, netrc, resolv.conf y sysctl; analiza claves públicas OpenSSH y entradas known_hosts; convierte alertas QRadar LEEF, registros TSV de Zeek y alertas Snort/Suricata; procesa estructuras NEXUS y mmCIF, moléculas SMILES, EDN, grafos GML y RDF N-Triples.
- **Documentos y hojas de cálculo de oficina**: maneja plantillas con macros y presentaciones (DOTM, XLTM, XLAM, POTM, PPSX, PPSM), XML OpenDocument plano (FODT, FODS, FODP), WordprocessingML 2003 y SpreadsheetML 2003; extrae texto de XPS, OFD, Visio VSDX y Outlook MSG; convierte en ida y vuelta hojas SYLK, DIF, dBASE DBF y Gnumeric; convierte diagramas draw.io a y desde JSON.
- **Libros electrónicos, fuentes y referencias**: extrae texto y metadatos de libros MOBI/AZW3, mensajes Apple Mail EMLX y documentos AbiWord ABW; reempaqueta fuentes TTF/OTF como WOFF y lee sus metadatos; intercambia citas CSL JSON, MEDLINE/NBIB, EndNote y MODS; convierte registros bio PAF/GFA/EMBL, RDF N-Quads/Turtle, listas ASX/WPL y subtítulos MPL2/SCC (CEA-608).
- **Office heredado, archivos, 3D y más**: extrae texto y tablas de archivos binarios Word/Excel/PowerPoint 97-2003 (DOC, XLS, PPT); empaqueta y descomprime archivos ar/cpio y comprime archivos individuales con LZMA o lzip; convierte en ida y vuelta mallas triangulares 3MF y glTF 2.0; convierte JSON5, Hjson y UBJSON; intercambia moléculas MDL MOL y AutoDock PDBQT, posiciones de ajedrez FEN/EPD, listas SMIL y subtítulos USF; extrae colecciones de fuentes TTC y lee fuentes bitmap BDF.
- **Imágenes, audio, vídeo y paquetes**: leer imágenes XPM y PSD; transcodificar audio MP2 y AU y vídeo MPEG program stream (MPG); comprimir archivos individuales con Unix compress (`.Z`) e inspeccionar paquetes Debian `.deb`; manejar gráficos y plantillas ODF (ODG, FODG, OTT, OTS, OTP); convertir subtítulos MicroDVD, resultados TAP, mallas COLLADA (DAE) y AMF, registros de vuelo IGC, documentos KDL, configuraciones logrotate y métricas de fuentes AFM.
- **Imágenes, medios e intercambio**: lee imágenes CUR/FLI, transcodifica audio GSM/Voc y vídeo MPEG-1/2 sin contenedor (M1V/M2V), inspecciona paquetes JAR/APK/Wheel, extrae texto de DocBook y PostScript e intercambia resultados SARIF, funcionalidades Gherkin, estructuras GROMACS/PQR, configuraciones HAProxy/dnsmasq, datos RON, listas de jugadas UCI y archivos NumPy NPZ.
- **Multiplataforma**: Windows, macOS y Linux; ffmpeg y Tesseract se localizan fuera del PATH, se analizan las fuentes del sistema (incluidas CJK) y se fuerza UTF-8 en la entrada y la salida.
- **Errores claros**: distingue formatos no compatibles, dependencias ausentes y fallos de codificación, con sugerencias de siguiente paso.

---

<details>
<summary><b>El resto es para quien quiera detalles de implementación; los usuarios habituales pueden detenerse aquí</b></summary>

## Instalación

El Skill incluye un runtime Python completo (`scripts/convert_anything/`). Tras
`npx skills add` funciona sin instalar este proyecto con pip. Las dependencias
externas principales son Pillow y ffmpeg; la rasterización SVG requiere resvg-py
(o CairoSVG), el texto PDF pypdf, el renderizado de páginas pypdfium2, el 7z py7zr,
HEIC/HEIF pillow-heif y el OCR Tesseract. `doctor` informa de lo que falte con los
comandos de instalación de cada plataforma.

```bash
npx skills add justjavac/convert-anything
```

También hay un script de instalación multiplataforma en la raíz del repositorio:

```bash
python install.py                            # detecta el Agente, ámbito de proyecto
python install.py --agent claude-code --global
python install.py --target ./my-skills/convert-anything --force
python install.py --with-deps                # instala también los extras opcionales de Python
python install.py --json                     # salida estructurada para Agentes
```

Agentes compatibles: `workbuddy`, `claude-code`, `codex`, `cursor`. Para cualquier
otro usa `--target`. Directorios predeterminados: `.workbuddy-ai/skills/`,
`.claude/skills/`, `.codex/skills/`, `.agents/skills/`.

Contenido del Skill:

| Archivo | Función |
| --- | --- |
| `SKILL.md` | Disparadores, flujo en lenguaje natural, reglas y gestión de errores |
| `references/formats.md` | Lista de formatos, puentes entre dominios, opciones de convertidores |
| `references/workflows.md` | Recetas para archivo único, lotes, multimedia y archivos |
| `scripts/convert.py` | Wrapper autónomo que carga el runtime incluido |
| `scripts/convert_anything/` | Copia del runtime para instalación aislada del Skill |

Los Skills usan carga progresiva: el Agente ve primero solo los metadatos de
`SKILL.md`, carga el cuerpo al dispararse y lee `references/` solo cuando hacen
falta formatos o recetas concretos.

## Flujo interno del Agente

1. **Detectar**: confirmar ruta y formato de entrada; si la extensión es ambigua, usar sniffing de bytes mágicos.
2. **Enrutar**: consultar la cadena de convertidores más corta de `SOURCE` a `TARGET`, encadenando formatos intermedios si hace falta.
3. **Convertir**: ejecutar la cadena con opciones de calidad, tamaño, bitrate, duración, etc.
4. **Verificar**: releer la salida, confirmar que no esté vacía y tenga el formato correcto, y comunicar ruta, cadena y cualquier paso con pérdida.

## Formatos de salida canónicos

| Categoría | Formatos canónicos |
| --- | --- |
| Texto / datos | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `hex` `url` `log` `jsonl` `toml` `plist` `properties` `uu` `a85` `qp` `yenc` `xxencode` `base32` `base85` |
| Imagen | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` `xbm` `xpm` `psd` `cur` `fli` `im` `msp` |
| Audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` |
| Vídeo | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| Archivo | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm`, directorios |
| Documento | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `odc` `odm` `sxw` `jats` |
| Subtítulo | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| Geoespacial | `gpx` `kml` `geojson` `wkt` `osm` `tcx` `nmea` `igc` `geojsonl` `wkb` `geohash` |
| Datos estructurados | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` |
| Bio / secuencias | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` |
| Finanzas | `qif` `ofx` `mt940` `ledger` `camt` `beancount` `fix` |
| Markup / diagramas | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` |
| Operaciones | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| Aprendizaje | `arff` `libsvm` `npy` `npz` |
| Malla 3D | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `dae` `amf` `glb` |
| Citas | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| Serialización | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| Configuración | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` |
| Telemetría | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` |
| Química | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` |
| Juegos | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| Archivo web | `mhtml` `warc` `arc` `http` |
| Criptografía | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` |
| Listas | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` |
| Fuente | `ttf` `otf` `woff` `ttc` `bdf` `afm` `sfd` `pcf` `woff2` |

1.806 nombres de entrada (formatos canónicos y alias como `jpeg`, `tif`, `mk3d`, `apng`, `flac`,
`docx`, `bashrc`, `h301`, `matroska`) se normalizan a estos formatos canónicos antes
del enrutado. Así se aceptan muchos nombres de formatos reales sin inflar el grafo
de enrutado sin control. Un nombre canónico siempre prevalece sobre un alias:
`docm`, `avif` o `mka` conservan su identidad. La salida a nivel de códec se
expresa con opciones: `-o codec=alac` (audio), `-o vcodec=libx301 -o acodec=aac`
(vídeo) y `-o lossless=true` (imagen → PDF sin pérdida).

## Capa de ejecución interna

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

| Comando | Función |
| --- | --- |
| `convert INPUT OUTPUT` | Convertir; admite `-f/--from`, `-t/--to`, `-o KEY=VALUE`, `--overwrite`, `--verbose`, `--json` |
| `probe INPUT` | Inspeccionar formato, tamaño y metadatos ffprobe/Pillow |
| `route SOURCE TARGET` | Mostrar la cadena de convertidores |
| `formats` | Listar formatos canónicos y motores |
| `doctor` | Comprobar dependencias; informa de `formats` / `aliases` / `converters` |
| `batch INPUT_DIR OUTPUT_DIR -t FMT` | Conversión por lotes, `-r` para recursiva |

API de Python:

```python
from convert_anything import convert, find_route, probe

result = convert("song.wav", "song.mp3", options={"bitrate": "192k"})
print(result.chain, result.converters, result.target)
print([step.label() for step in find_route("json", "png")])
```

## Extensión

Hereda de `Converter`, declara selectores de origen/destino (un formato como
`"mp3"` o un grupo entero como `"@image"`), coste y dependencias, implementa
`run()` y regístralo. El enrutador lo incorpora automáticamente:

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

Añade alias de entrada en `convert_anything/alias_data.py`; tras cambiar el runtime,
sincroniza la copia incluida. Consulta [AGENTS.md](../AGENTS.md).

## Pruebas y límites

```bash
python -m unittest discover -s tests -v
```

271 pruebas de extremo a extremo cubren texto/datos, Markdown/HTML, renderizado
de texto, imágenes y ASCII, formatos de imagen modernos (AVIF, JPEG 2000, QOI, PCX, SGI,
DDS, ICNS, HEIC), audio/vídeo (si ffmpeg está disponible), extracción de texto de documentos
y PDF, exportación de hojas a CSV, renderizado de páginas PDF, texto → PDF (latino
seleccionable, CJK rasterizado), conversión de subtítulos, ida y vuelta de archivos y
compresión de un solo archivo (incluidos 7z, bz2, xz), rasterización SVG, protecciones del
enrutado, convertidores personalizados, detección de fuentes y la CLI.

- Las conversiones entre dominios usan formatos intermedios y pueden ser con pérdida (p. ej. `video → ASCII` conserva solo la estructura de luminancia).
- 1.806 es el número de nombres de formatos de entrada reconocibles únicos (formatos canónicos, extensiones, nombres de códecs, contenedores y alias); la decodificación real depende de Pillow / ffmpeg / dependencias opcionales.
- La rasterización SVG requiere resvg-py o CairoSVG; el OCR, Tesseract; el renderizado de páginas PDF usa pypdfium2 y el texto PDF pypdf.
- Texto → PDF escribe texto seleccionable con Helvetica integrado; los caracteres fuera de Latin-1 (CJK, emoji) se renderizan como imágenes de página sin pérdida y se avisa en el resultado.
- El 7z usa py7zr y HEIC/HEIF pillow-heif; Office/ODF/EPUB/RTF/Notebook/FB2 se leen con la biblioteca estándar, sin conservar el diseño.
- LRC no tiene hora de fin; al convertir a formatos con duración se usa el inicio del siguiente cue o 3 segundos.
- No se incluyen modelos de síntesis ni reconocimiento de voz; la extracción de archivos rechaza el path traversal y nunca ejecuta archivos del interior.

</details>

## License

[MIT](../LICENSE)
