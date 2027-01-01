# Supported formats and options

The routing graph uses 546 canonical output formats and 397 registered converters,
exposing 14,392 direct conversion pairs and 284,601 routable format pairs.
Recognition accepts 2,089 input names: real extensions, codec names, container
names and aliases from `alias_data.py`. Every alias is normalized to a canonical
format before routing, and a canonical name always wins over an alias, so
`docm`, `avif` or `mka` are never rewritten into another format.

## Format groups

| Group | Formats |
| --- | --- |
| text | `txt` `md` `html` `xml` `json` `jsonc` `csv` `tsv` `yaml` `ini` `base64` `base32` `base85` `hex` `url` `uu` `a85` `qp` `yenc` `xxencode` `log` `jsonl` `toml` `plist` `properties` |
| image | `png` `jpg` `webp` `avif` `heic` `bmp` `gif` `tiff` `ico` `icns` `jp2` `qoi` `pcx` `sgi` `dds` `ppm` `pgm` `pbm` `tga` `svg` `pdf` `eps` (output only) `xbm` `xpm` `psd` `cur` `fli` (input only) `im` `msp` `fits` `dcx` `blp` `gbr` `hdr` `ktx2` `ase` `exr` |
| audio | `mp3` `wav` `flac` `aac` `m4a` `m4b` `ogg` `opus` `wma` `aiff` `ac3` `eac3` `caf` `amr` `wv` `mka` `tta` `mp2` `au` `gsm` `voc` `alac` `g722` `spx` `mid` |
| video | `mp4` `mkv` `webm` `avi` `mov` `flv` `wmv` `m4v` `ts` `m2ts` `ogv` `3gp` `vob` `asf` `f4v` `mpg` `m1v` `m2v` `h261` `h263` `h264` `hevc` |
| archive | `zip` `tar` `tar.gz` `tar.bz2` `tar.xz` `7z` `gz` `bz2` `xz` `zst` `br` `ar` `cpio` `lzma` `lzip` `z` `deb` `jar` `apk` `whl` `iso` `egg` `rpm` `cab` `dmg` `lz4` `chm` `rar` `sz` `vhd` `qcow2` plus directories (`dir`) |
| binary | `exe` `elf` `macho` `wasm` `class` `lnk` `dcm` `swf` `jxl` `xcf` `dta` `dex` `pyc` (metadata, input only) |
| document | `docx` `docm` `dotx` `dotm` `xlsx` `xlsm` `xltx` `xltm` `xlam` `pptx` `pptm` `potx` `potm` `ppsx` `ppsm` `odt` `ods` `odp` `fodt` `fods` `fodp` `odg` `fodg` `ott` `ots` `otp` `odc` `odm` `docbook` `ps` `wordml` `spreadsheetml` `xps` `ofd` `sylk` `dif` `dbf` `gnumeric` `vsdx` `drawio` `msg` `epub` `rtf` `ipynb` `fb2` `sqlite` `eml` `mbox` `ics` `vcf` `mobi` `azw3` `emlx` `abw` `doc` `xls` `ppt` `sxw` `jats` `djvu` |
| subtitle | `srt` `vtt` `ass` `ssa` `sbv` `lrc` `ttml` `sub` `smi` `scc` `mpl2` `usf` `microdvd` |
| geospatial | `gpx` `kml` `geojson` `geojsonl` `wkt` `wkb` `geohash` `osm` `tcx` `nmea` `igc` `gpkg` `shp` `kmz` |
| structured | `rss` `atom` `sitemap` `opml` `har` `junit` `dot` `dotenv` `mermaid` `qif` `ofx` `patch` `mt940` `ledger` `camt` `beancount` `fix` `po` `spdx` `gedcom` `debcontrol` `tap` `sarif` `cucumber` `openapi` `graphql` `jsonschema` `wsdl` `proto` `thrift` `jsonrpc` `xmlrpc` `sse` `jsonld` `testng` `nunit` `cobertura` `trx` `xunit` `checkstyle` `pmd` `lcov` `clover` `bai2` `nacha` `cyclonedx` `x12` `edifact` `hl7` `xbrl` `taskpaper` `pom` `topojson` `urlfile` `strings` `webloc` `avro` `parquet` `sas7bdat` `sav` `hdf5` `mat` `rdata` `netcdf` `duckdb` `arrow` `orc` `mzml` |
| bio | `fasta` `fastq` `bed` `gff` `gtf` `genbank` `pdb` `sam` `newick` `clustal` `stockholm` `phylip` `wig` `nexus` `mmcif` `paf` `gfa` `embl` `bedgraph` `maf` `gff3` `bedpe` `obo` `phyloxml` `ped` `bim` `agp` `psl` `ab1` `axt` `chain` `bam` |
| markup | `rst` `org` `adoc` `mediawiki` `tex` `bbcode` `man` `textile` `creole` `pod` `rdoc` `plantuml` `djot` `gemtext` |
| ops | `syslog` `accesslog` `hosts` `errorlog` `w3clog` `netflow` `nmap` `zeek` `snort` |
| ml | `arff` `libsvm` `npy` `npz` `vw` |
| mesh | `obj` `stl` `ply` `off` `gcode` `3mf` `gltf` `glb` `dae` `amf` `dxf` `las` `pcd` `step` `iges` `blend` |
| citation | `bib` `ris` `csljson` `nbib` `endnote` `mods` `cff` |
| serialization | `cbor` `msgpack` `bson` `pbtxt` `sexp` `bencode` `edn` `gml` `ntriples` `nquads` `turtle` `json5` `hjson` `ubjson` `kdl` `ron` `phpserialize` `netstring` `sqldump` `pickle` |
| config | `crontab` `fstab` `ldif` `desktop` `systemd` `sshconfig` `dns` `reg` `xresources` `dockerfile` `pkgconfig` `wireguard` `robots` `hcl` `nginx` `apacheconf` `gitconfig` `makefile` `netrc` `resolv` `sysctl` `logrotate` `haproxy` `dnsmasq` `sudoers` `squid` `gitignore` `npmrc` `cmake` `k8s` `editorconfig` `gitattributes` `gitmodules` `interfaces` `mailmap` `codeowners` `dockerignore` `netplan` `caddy` `hocon` `sieve` `passwd` `osrelease` `procfile` `htpasswd` `group` `sourceslist` `requirements` `exports` `iptables` `htaccess` `nftables` `rego` `ninja` |
| telemetry | `prometheus` `pcap` `logfmt` `influx` `statsd` `graphite` `cef` `ltsv` `pcapng` `leef` `journal` `otel` `gelf` `audit` `loki` `ecs` `sysmon` `winlog` `dmesg` `strace` `ipfix` `sflow` |
| chemistry | `sdf` `xyz` `mol2` `cml` `smiles` `mol` `pdbqt` `gro` `pqr` `gjf` `inchi` `inchikey` `poscar` |
| games | `pgn` `sgf` `fen` `epd` `uci` `pbn` `perft` |
| webarchive | `mhtml` `warc` `arc` `http` |
| crypto | `pem` `der` `jwt` `sshpubkey` `knownhosts` `jwk` `jwe` `csr` `pgp` `pkcs7` `crl` `p12` |
| playlist | `m3u` `pls` `xspf` `cue` `asx` `wpl` `smil` `b4s` `mpd` `jspf` |
| font | `ttf` `otf` `woff` `woff2` `ttc` `bdf` `pcf` `afm` `sfd` `psf` `pfb` `pfa` |

Aliases: `jpeg → jpg`, `tif → tiff`, `htm → html`, `yml → yaml`, `tgz → tar.gz`,
`tbz2 → tar.bz2`, `txz → tar.xz`, `aif → aiff`, `latex → tex`,
`asciidoc → adoc`, `bibtex → bib`, `mdlmol → mol`, `nwk → newick`,
`prom → prometheus`, `cron → crontab`, `mpk → msgpack`, `json5file → json5`,
`textproto → pbtxt`, `service → systemd`, `ssh_config → sshconfig`,
`zone → dns`, `influxdb → influx`, `hledger → ledger`, `camt053 → camt`,
`roff → man`, `mht → mhtml`, `g-code → gcode`, `nmea0183 → nmea`,
`winreg → reg`, `pemfile → pem`, `aln → clustal`, `sto → stockholm`,
`m3u8 → m3u`, `cuesheet → cue`, `xrdb → xresources`, `pc → pkgconfig`,
`pot → po`, `ged → gedcom`, `phy → phylip`, `torrent → bencode`, `jws → jwt`,
`numpy → npy`, `tf → hcl`, `mk → makefile`, `bro → zeek`, `suricata → snort`,
`authorized_keys → sshpubkey`, `known_hosts → knownhosts`, `clj → edn`,
`nt → ntriples`, `nxs → nexus`, `cif → mmcif`, `qradar → leef`,
`flatodt → fodt`, `flatods → fods`, `flatodp → fodp`,
`word2003xml → wordml`, `excel2003xml → spreadsheetml`,
`oxps → xps`, `slk → sylk`, `dbase → dbf`, `gnm → gnumeric`,
`dio → drawio`, `outlook → msg`, `mobipocket → mobi`, `kf8 → azw3`,
`applemail → emlx`, `abiword → abw`, `csl → csljson`, `medline → nbib`,
`enw → endnote`, `modsxml → mods`, `truetype → ttf`, `opentype → otf`,
`webfont → woff`, `pairwise → paf`, `gfa1 → gfa`, `emblflatfile → embl`,
`nq → nquads`, `ttl → turtle`, `asxplaylist → asx`, `wplplaylist → wpl`,
`scenarist → scc`, `mpl2subtitle → mpl2`, `word97 → doc`, `excel97 → xls`,
`powerpoint97 → ppt`, `unixar → ar`, `newc → cpio`, `lzmaalone → lzma`,
`lz → lzip`, `truetypecollection → ttc`, `bitmapfont → bdf`,
`autodock → pdbqt`, `forsythedwards → fen`, `extendedposition → epd`,
`humanjson → hjson`, `universalbinaryjson → ubjson`, `threemf → 3mf`,
`smilplaylist → smil`, `usfsubtitle → usf`, `mvd → microdvd`, `collada → dae`,
`amfxml → amf`, `snd → au`, `mpegps → mpg`, `photoshop → psd`, `xpixmap → xpm`,
`debian → deb`, `unixcompress → z`, `opendocumentgraphics → odg`,
`flatodg → fodg`, `odttemplate → ott`, `odstemplate → ots`, `odptemplate → otp`,
`testanything → tap`, `kdlfile → kdl`, `flightlog → igc`,
`logrotateconf → logrotate`, `adobefontmetrics → afm`, `cursor → cur`,
`flic → fli`, `gsm610 → gsm`, `creativevoice → voc`, `rawmpeg1 → m1v`,
`mpeg2video → m2v`, `javaarchive → jar`, `androidpackage → apk`,
`pythonwheel → whl`, `dbk → docbook`, `postscript → ps`,
`sarifjson → sarif`, `gherkin → cucumber`, `gromacs → gro`,
`haproxyconf → haproxy`, `dnsmasqconf → dnsmasq`,
`rustyobjectnotation → ron`, `ucimoves → uci`, `numpyarchive → npz`,
`imimage → im`, `mspaint → msp`, `applelossless → alac`, `g722audio → g722`,
`h261video → h261`, `h263video → h263`, `iso9660 → iso`, `pythonegg → egg`,
`opendocumentchart → odc`, `opendocumentmaster → odm`, `testngresults → testng`,
`nunitresults → nunit`, `bedgraphtrack → bedgraph`, `multiplealignment → maf`,
`gaussianinput → gjf`, `sudoersfile → sudoers`, `squidconf → squid`,
`systemdjournal → journal`, `internetarchivearc → arc`, `jsonwebkey → jwk`,
`speex → spx`, `avc → h264`, `h265 → hevc`, `rpmpackage → rpm`,
`coberturaxml → cobertura`, `mstestresults → trx`, `xunitresults → xunit`,
`checkstylexml → checkstyle`, `pmdreport → pmd`, `lcovinfo → lcov`,
`clovercoverage → clover`, `gffversion3 → gff3`, `pairedendbed → bedpe`,
`npmconfig → npmrc`, `cmakelists → cmake`, `kubernetes → k8s`,
`opentelemetry → otel`, `graylog → gelf`, `puml → plantuml`,
`uuencode → uu`, `ascii85 → a85`, `base85 → a85`, `quotedprintable → qp`,
`editorconfigini → editorconfig`, `gitattrs → gitattributes`,
`gitsubmodules → gitmodules`, `networkinterfaces → interfaces`,
`httpmessage → http`, `swagger → openapi`, `gql → graphql`,
`citationfile → cff`, `obofile → obo`, `phyloxmlfile → phyloxml`,
`inchi1s → inchi`, `portablebridgenotebook → pbn`, `auditd → audit`,
`grafanaloki → loki`, `phpser → phpserialize`, `netstrings → netstring`,
`winampb4s → b4s`, `yencode → yenc`, `yencencoded → yenc`, `xxenc → xxencode`,
`xx → xxencode`, `gitmailmap → mailmap`, `githubcodeowners → codeowners`,
`dockerignorefile → dockerignore`, `netplanconf → netplan`,
`netplanyaml → netplan`, `jsonschemafile → jsonschema`, `schemadoc → jsonschema`,
`webservicesdescription → wsdl`, `plinkped → ped`, `pedigree → ped`,
`plinkbim → bim`, `bimarker → bim`, `inchikeyhash → inchikey`,
`iupacinchikey → inchikey`, `perftresults → perft`, `movecount → perft`,
`elasticcommonschema → ecs`, `ecsevent → ecs`, `sysmonxml → sysmon`,
`windowssysmon → sysmon`, `sqlinsert → sqldump`, `sqlscript → sqldump`,
`fontforge → sfd`, `splinefontdb → sfd`, `jsonwebencryption → jwe`,
`jwecompact → jwe`, `starwriter → sxw`, `openofficesxw → sxw`,
`ndgeojson → geojsonl`, `geojsonlines → geojsonl`, `caddyfile → caddy`,
`caddyconf → caddy`, `b32 → base32`, `base32encode → base32`,
`b85 → base85`, `base85encode → base85`, `rfc1924 → base85`,
`protobuf → proto`, `protodef → proto`, `protoschema → proto`,
`thriftidl → thrift`, `apachethrift → thrift`, `hoconconf → hocon`,
`typesafeconfig → hocon`, `sievefilter → sieve`, `sievescript → sieve`,
`jsonrpc2 → jsonrpc`, `jsonrpcrequest → jsonrpc`,
`xmlrpcrequest → xmlrpc`, `xmlrpcmsg → xmlrpc`,
`serversentevents → sse`, `eventsource → sse`,
`jsonlinkeddata → jsonld`, `ldjson → jsonld`,
`wellknownbinary → wkb`, `ewkb → wkb`,
`geohashcode → geohash`, `geocodehash → geohash`,
`binarygltf → glb`, `gltf2binary → glb`,
`pypickle → pickle`, `pickletools → pickle`,
`pkcs10 → csr`, `certsigningrequest → csr`, `csrpem → csr`,
`openpgp → pgp`, `pgparmored → pgp`, `pgpmsg → pgp`,
`mpdplaylist → mpd`, `musicplayerdaemon → mpd`,
`x11pcf → pcf`, `pcfbitmap → pcf`,
`webopenfontformat2 → woff2`, `woff2font → woff2`,
`jatsxml → jats`, `nlmxml → jats`, `pmcxml → jats`,
`ncbiagp → agp`, `assemblygap → agp`, `blatpsl → psl`, `ucscpsl → psl`,
`abif → ab1`, `abichromatogram → ab1`, `bai → bai2`, `bankadministration → bai2`,
`achfile → nacha`, `achnacha → nacha`, `pkcs7pem → pkcs7`, `cms → pkcs7`,
`certrevocationlist → crl`, `pemcrl → crl`, `jsonplaylist → jspf`,
`jsonplaylistformat → jspf`, `psf1 → psf`, `psf2 → psf`,
`pcscreenfont → psf`, `type1font → pfb`, `postscripttype1 → pfb`,
`fitsimage → fits`, `flexibleimagetransport → fits`,
`inteldcx → dcx`, `dcxpcx → dcx`, `blizzardblp → blp`, `blp1 → blp`,
`blp2 → blp`, `gimpbrush → gbr`, `gimpbrushfile → gbr`,
`etcpasswd → passwd`, `unixpasswd → passwd`, `etcosrelease → osrelease`,
`lsbrelease → osrelease`, `herokuprocfile → procfile`,
`procfiletext → procfile`, `sbomcyclonedx → cyclonedx`,
`cyclonedxsbom → cyclonedx`, `djotmarkup → djot`, `djotmd → djot`,
`winevent → winlog`, `wineventlog → winlog`,
`ansix12 → x12`, `edix12 → x12`, `unedifact → edifact`, `edi → edifact`,
`hl7v2 → hl7`, `hl7message → hl7`, `ixbrl → xbrl`, `xbrlreport → xbrl`,
`tasklist → taskpaper`, `taskpaperfile → taskpaper`, `gmi → gemtext`,
`gemini → gemtext`, `apachehtpasswd → htpasswd`, `htpasswdfile → htpasswd`,
`etcgroup → group`, `unixgroup → group`, `aptsources → sourceslist`,
`sources → sourceslist`, `piprequirements → requirements`,
`requirementstxt → requirements`, `nfsexports → exports`,
`etcexports → exports`, `iptablessave → iptables`, `netfilter → iptables`,
`kernellog → dmesg`, `dmesglog → dmesg`, `stracelog → strace`,
`syscalltrace → strace`, `vowpalwabbit → vw`, `vowpal → vw`,
`ucscaxt → axt`, `pairwisealign → axt`, `ucscchain → chain`,
`chainfile → chain`, `type1ascii → pfa`, `postscriptfontascii → pfa`,
`vaspposcar → poscar`, `vaspstructure → poscar`, `geopackage → gpkg`,
`ogcgeopackage → gpkg`,
`dll → exe`, `ocx → exe`, `so → elf`, `axf → elf`, `mach-o → macho`,
`dylib → macho`, `webassembly → wasm`, `wsm → wasm`, `javaclass → class`,
`classfile → class`, `shelllink → lnk`, `windowslink → lnk`,
`dicom → dcm`, `dicomfile → dcm`, `shockwave → swf`, `flash → swf`,
`jpegxl → jxl`, `jpeg-xl → jxl`, `gimpxcf → xcf`, `gimp → xcf`,
`stata → dta`, `statadta → dta`, `udif → dmg`, `appledmg → dmg`,
`mscab → cab`, `cabinet → cab`, `autocaddxf → dxf`, `dxfdrawing → dxf`,
`mavenpom → pom`, `pomxml → pom`, `topology → topojson`, `topo → topojson`,
`internetshortcut → urlfile`, `msurl → urlfile`, `appstrings → strings`,
`osxstrings → strings`, `macoswebloc → webloc`, `urlplist → webloc`,
`apachehtaccess → htaccess`, `dothtaccess → htaccess`,
`midi → mid`, `smf → mid`, `rgbe → hdr`, `radiance → hdr`,
`ktx20 → ktx2`, `khronostexture → ktx2`, `aseprite → ase`,
`asepritefile → ase`, `lz4frame → lz4`, `lz4f → lz4`,
`htmlhelp → chm`, `compiledhtml → chm`, `avroocf → avro`,
`avrocontainer → avro`, `parq → parquet`, `pq → parquet`,
`sasdata → sas7bdat`, `sasdataset → sas7bdat`, `spss → sav`,
`spssdata → sav`, `shapefile → shp`, `esrishapefile → shp`,
`googleearth → kmz`, `kmlzip → kmz`, `lidar → las`,
`laspointcloud → las`, `pointcloud → pcd`, `pclpointcloud → pcd`,
`binarysam → bam`, `bamalignment → bam`, `netflowv10 → ipfix`,
`flowipfix → ipfix`, `sflowv5 → sflow`, `sampledflow → sflow`,
`nft → nftables`, `nftablesconf → nftables`, `dalvik → dex`,
`androiddex → dex`, `djv → djvu`, `djvumultipage → djvu`,
`h5 → hdf5`, `hdf → hdf5`, `matlab → mat`, `matlabdata → mat`,
`rds → rdata`, `rworkspace → rdata`, `nc → netcdf`, `cdf → netcdf`,
`ddb → duckdb`, `duckdbfile → duckdb`, `arrowipc → arrow`,
`feather → arrow`, `orcfile → orc`, `apacheorc → orc`, `pyo → pyc`,
`pythonbytecode → pyc`, `rar4 → rar`, `rar5 → rar`, `snappy → sz`,
`snappyframe → sz`, `vhdx → vhd`, `virtualharddisk → vhd`,
`qcow → qcow2`, `qemu → qcow2`, `pfx → p12`, `pkcs12 → p12`,
`stp → step`, `iso10303 → step`, `igs → iges`, `igesfile → iges`,
`blender → blend`, `blenderfile → blend`, `openexr → exr`,
`exrimage → exr`, `mzmlfile → mzml`, `massspec → mzml`,
`opa → rego`, `policyrego → rego`, `ninjabuild → ninja`,
`buildninja → ninja`.
Office/ODF/EPUB names
(`docx`, `xlsx`, `pptx`, `odt`, `ods`, `odp`, `epub`) are read as text/table
containers, not rendered documents; macro-enabled, template and slideshow
variants (`docm`, `dotx`, `dotm`, `xlsm`, `xltx`, `xltm`, `xlam`, `pptm`,
`potx`, `potm`, `ppsx`, `ppsm`) use the same readers; ODF templates and graphics
(`ott`, `ots`, `otp`, `odg`) and flat ODF graphics (`fodg`) use the same ODF
readers; ODF charts (`odc`) and master documents (`odm`) are supported too. Word/Excel/PowerPoint
97-2003 binary files (`doc`, `xls`, `ppt`) are parsed from their OLE compound
documents. Flat ODF (FODT/FODS/FODP), Word 2003 WordprocessingML, Excel 2003
SpreadsheetML, XPS, OFD, SYLK, DIF, dBASE DBF, Gnumeric, Visio VSDX, draw.io
and Outlook MSG are also document sources. RTF, Jupyter notebooks and FB2 are read as well. MOBI/AZW3 e-books,
Apple Mail EMLX messages and AbiWord ABW documents are extracted as text/JSON. `.mts` is treated as text
(the TypeScript module extension); pass `--from ts` or `--from m2ts` for AVCHD
footage with that suffix. Formats are detected from the extension first and
magic bytes second; an explicit `--from` always wins.

## Registered converters

| Name | Direction | Engine |
| --- | --- | --- |
| text-transform | supported text pairs only (see below) | Python standard library |
| pillow-image | raster image → raster image / PDF (XPM, PSD, CUR, FLI, FITS, DCX, GBR, IM and MSP are input-only; BLP is output in P mode) | Pillow (format list follows the installed build) |
| ffmpeg-audio | audio → audio (including MP2, AU, GSM, Voc, ALAC, G722 and Speex) | ffmpeg |
| ffmpeg-video | video → video (including MPG, raw M1V/M2V/H.261/H.263/H.264/HEVC) | ffmpeg |
| ffmpeg-extract-audio | video → audio | ffmpeg |
| ffmpeg-frame | video → image (frame or GIF) | ffmpeg |
| ffmpeg-image-to-video | image → video | ffmpeg |
| ffmpeg-waveform | audio → image | ffmpeg |
| ffmpeg-pdf-frame | PDF → image (fallback) | ffmpeg with a PDF demuxer; usually unavailable |
| pack-directory / extract-archive | directory ↔ zip/tar/tar.gz/tar.bz2/tar.xz/ar/cpio | zipfile / tarfile / standard library (ar, cpio) |
| pack-7z / extract-7z | directory ↔ 7z | py7zr (optional) |
| gzip-file / gunzip-file | file ↔ gz | gzip |
| compress-file / decompress-file | file ↔ bz2 / xz / lzma | bz2 / lzma |
| lzip-file / unlzip-file | file ↔ lzip | lzma (raw LZMA1 stream) |
| compress-modern / decompress-modern | file ↔ zst / br | zstandard / brotli (optional) |
| compress-z / uncompress-z | file ↔ Unix compress (.Z) | LZW codec (standard library) |
| deb-info | Debian .deb package → JSON/txt/md (control fields and member listing) | ar + tarfile |
| package-info | JAR/APK/Wheel packages → JSON/txt/md (manifest, metadata and member listing) | zipfile |
| iso-info | ISO 9660 images → JSON/txt/md (primary volume descriptor metadata) | standard library |
| rpm-info | RPM packages → JSON/txt/md (header tags and metadata) | standard library |
| egg-info | Python Eggs → JSON/txt/md (PKG-INFO, requirements and member listing) | zipfile |
| document-text | DOCX/XLSX/PPTX/ODF (including templates, graphics and master documents)/EPUB/RTF/ipynb/FB2 → txt/md/json | Python standard library |
| odf-chart | ODF chart documents → JSON/txt/md/csv/tsv chart data tables | Python standard library |
| markup-document | DocBook/PostScript → txt/md/json; JSON → DocBook/PostScript | Python standard library |
| sheet-to-table | xlsx/xlsm/xltx/ods/ots/odc → csv/tsv | Python standard library |
| doc-text | Word 97-2003 binary documents → txt/md/json | Python standard library |
| xls-table | Excel 97-2003 binary workbooks → csv/tsv/json/txt/md | Python standard library |
| ppt-text | PowerPoint 97-2003 binary presentations → txt/md/json | Python standard library |
| pdf-text | PDF → txt/md | pypdf (optional) |
| pdf-render | PDF → png/jpg/webp/bmp/tiff | pypdfium2 (optional) |
| text-to-image | text → image / SVG | Pillow |
| text-to-pdf | text → PDF | built-in PDF writer (Helvetica) + Pillow for CJK |
| image-to-ascii | image → text | Pillow |
| svg-rasterize | SVG → raster | resvg-py or CairoSVG (optional) |
| ocr-image-to-text | image → text | Tesseract (optional) |
| subtitle-convert | SRT/VTT/ASS/SSA/SBV/LRC/TTML/SubViewer/SAMI/USF/MPL2/MicroDVD/SCC ↔ each other, txt, md (`-o fps=N` for MicroDVD) | Python standard library |
| plist-convert | plist ↔ json/yaml | plistlib |
| properties-convert | properties ↔ json/yaml/ini | Python standard library |
| ics-convert | iCalendar VEVENT ↔ json/csv/md | Python standard library |
| vcf-convert | vCard ↔ json/csv | Python standard library |
| gpx-convert | GPX waypoints/tracks ↔ json/csv | xml.etree |
| sqlite-convert | SQLite tables ↔ json/csv | sqlite3 |
| email-convert | eml ↔ json/txt/md | email |
| mbox-convert | mbox ↔ json/csv/txt | mailbox |
| kml-convert | KML ↔ json/csv/geojson | xml.etree |
| geojson-convert | GeoJSON ↔ json/csv/wkt | json |
| wkt-convert | WKT ↔ json/csv | Python standard library |
| feed-convert | RSS/Atom → json/csv/md | xml.etree |
| sitemap-convert | sitemap → json/csv/txt | xml.etree |
| har-convert | HAR → json/csv/md | json |
| junit-convert | JUnit XML → json/csv/md | xml.etree |
| dot-convert | Graphviz DOT ↔ json/csv | Python standard library |
| dotenv-convert | .env ↔ json/yaml/ini | Python standard library |
| mermaid-convert | Mermaid flowchart ↔ Graphviz DOT | Python standard library |
| fasta-convert | FASTA ↔ json/csv/tsv; FASTQ/GenBank → FASTA | Python standard library |
| fastq-convert | FASTQ ↔ json/csv/tsv (quality preserved) | Python standard library |
| bed-convert | BED ↔ GFF/json/csv/tsv | Python standard library |
| gff-convert | GFF ↔ BED/json/csv/tsv | Python standard library |
| bedgraph-convert | bedGraph signal tracks ↔ JSON/CSV/TSV | Python standard library |
| gff3-convert | GFF3 annotations ↔ JSON/CSV/TSV | Python standard library |
| bedpe-convert | paired-end BED records ↔ JSON/CSV/TSV | Python standard library |
| maf-convert | MAF multiple alignments ↔ JSON/txt/md | Python standard library |
| gtf-convert | GTF ↔ GFF/json/csv/tsv | Python standard library |
| genbank-convert | GenBank ↔ FASTA/json/csv/tsv | Python standard library |
| qif-convert | QIF ↔ json/csv/tsv; OFX → QIF | Python standard library |
| ofx-convert | OFX ↔ json/csv/tsv; QIF → OFX | xml.etree |
| rst-convert | RST ↔ Markdown/Org/txt | Python standard library |
| org-convert | Org-mode ↔ Markdown/RST/txt | Python standard library |
| syslog-convert | syslog ↔ json/csv/tsv | Python standard library |
| accesslog-convert | Apache/Nginx combined log ↔ json/csv/tsv | Python standard library |
| hosts-convert | hosts file ↔ json/csv/tsv | Python standard library |
| arff-convert | Weka ARFF ↔ json/csv/tsv; LIBSVM → ARFF | Python standard library |
| libsvm-convert | LIBSVM ↔ json/csv/tsv; ARFF → LIBSVM | Python standard library |
| mesh-convert | OBJ/STL/PLY/OFF ↔ json/csv via vertices/faces | Python standard library |
| 3mf-convert | 3MF ↔ OBJ/STL/PLY/OFF/JSON/CSV meshes | Python standard library |
| dae-convert | COLLADA (DAE) ↔ OBJ/STL/PLY/OFF/JSON/CSV meshes | xml.etree |
| amf-convert | AMF XML ↔ OBJ/STL/PLY/OFF/JSON/CSV meshes | xml.etree |
| gltf-convert | glTF 2.0 triangle meshes ↔ OBJ/JSON/CSV | Python standard library |
| patch-convert | unified diff ↔ json/csv/tsv | Python standard library |
| bib-convert | BibTeX ↔ RIS/JSON/CSV/TSV | Python standard library |
| ris-convert | RIS ↔ BibTeX/JSON/CSV/TSV | Python standard library |
| cbor-convert | CBOR ↔ JSON | Python standard library |
| msgpack-convert | MessagePack ↔ JSON | Python standard library |
| bson-convert | BSON documents ↔ JSON | Python standard library |
| pdb-convert | PDB atom records ↔ JSON/CSV/TSV | Python standard library |
| sam-convert | SAM alignments ↔ JSON/CSV/TSV | Python standard library |
| newick-convert | Newick trees ↔ JSON | Python standard library |
| crontab-convert | crontab ↔ JSON/CSV/TSV | Python standard library |
| fstab-convert | fstab ↔ JSON/CSV/TSV | Python standard library |
| ldif-convert | LDIF ↔ JSON/CSV/TSV | Python standard library |
| desktop-convert | .desktop entries ↔ JSON/CSV/TSV | Python standard library |
| adoc-convert | AsciiDoc ↔ Markdown/txt | Python standard library |
| mediawiki-convert | MediaWiki wikitext ↔ Markdown/txt | Python standard library |
| tex-convert | LaTeX ↔ Markdown/txt | Python standard library |
| prometheus-convert | Prometheus metrics ↔ JSON/CSV/TSV | Python standard library |
| pcap-convert | classic PCAP → JSON/CSV/TSV packet summaries | Python standard library |
| mt940-convert | MT940 statements ↔ JSON/CSV/TSV; MT940 → QIF | Python standard library |
| sdf-convert | MDL MOL/SDF (V2000) ↔ JSON/CSV/TSV | Python standard library |
| pdbqt-convert | AutoDock PDBQT ligands ↔ JSON/CSV/TSV | Python standard library |
| gjf-convert | Gaussian GJF inputs ↔ JSON/XYZ/txt | Python standard library |
| gro-convert | GROMACS structures ↔ JSON/CSV/TSV | Python standard library |
| pqr-convert | PQR charge/radius records ↔ JSON/CSV/TSV | Python standard library |
| osm-convert | OSM XML ↔ GeoJSON/JSON/CSV/TSV | xml.etree |
| jsonc-convert | JSONC/JSON5 ↔ JSON | Python standard library |
| json5-convert | JSON5 ↔ JSON/JSONC | Python standard library |
| hjson-convert | Hjson ↔ JSON | Python standard library |
| ubjson-convert | Universal Binary JSON (UBJSON) ↔ JSON | Python standard library |
| pbtxt-convert | Protocol Buffers text format ↔ JSON | Python standard library |
| systemd-convert | systemd units ↔ JSON/CSV/TSV | Python standard library |
| sshconfig-convert | OpenSSH client config ↔ JSON | Python standard library |
| dns-convert | DNS zone files ↔ JSON/CSV/TSV | Python standard library |
| logfmt-convert | logfmt logs ↔ JSON/CSV/TSV | Python standard library |
| influx-convert | InfluxDB line protocol ↔ JSON/CSV/TSV | Python standard library |
| ledger-convert | Ledger/hledger journals ↔ JSON/CSV/TSV | Python standard library |
| camt-convert | CAMT.053 statements ↔ JSON/CSV/TSV (→ MT940/QIF via JSON) | xml.etree |
| xyz-convert | XYZ molecular coordinates ↔ JSON/CSV/TSV | Python standard library |
| pgn-convert | chess PGN games ↔ JSON | Python standard library |
| sgf-convert | Go SGF games ↔ JSON | Python standard library |
| fen-convert | chess FEN positions ↔ JSON/CSV/TSV | Python standard library |
| epd-convert | chess EPD positions ↔ FEN/JSON/CSV/TSV | Python standard library |
| uci-convert | UCI engine move lists ↔ JSON/CSV/TSV and Markdown | Python standard library |
| tcx-convert | Garmin TCX trackpoints ↔ JSON/CSV/TSV | xml.etree |
| nmea-convert | NMEA 0183 GPS sentences ↔ JSON/CSV/TSV | Python standard library |
| igc-convert | IGC glider flight logs ↔ JSON/CSV/TSV, GPX and KML tracks | Python standard library |
| opml-convert | OPML outlines ↔ JSON/CSV/TSV | xml.etree |
| gcode-convert | G-code toolpaths ↔ JSON/CSV/TSV | Python standard library |
| mhtml-convert | MHTML → HTML/Markdown/text/JSON parts | email |
| warc-convert | WARC records ↔ JSON (headers + base64 body) | Python standard library |
| arc-convert | Internet Archive ARC records ↔ JSON (headers + base64 body) | Python standard library |
| bbcode-convert | BBCode ↔ Markdown/text | Python standard library |
| man-convert | roff man pages → Markdown/text | Python standard library |
| reg-convert | Windows Registry exports ↔ JSON/CSV/TSV | Python standard library |
| pem-convert | PEM certificate/key blocks ↔ JSON | Python standard library |
| der-convert | single-block PEM ↔ raw DER (`-o label=...` for DER → PEM) | Python standard library |
| statsd-convert | StatsD metrics ↔ JSON/CSV/TSV | Python standard library |
| graphite-convert | Graphite plaintext metrics ↔ JSON/CSV/TSV | Python standard library |
| cef-convert | ArcSight CEF events ↔ JSON/CSV/TSV | Python standard library |
| ltsv-convert | LTSV logs ↔ JSON/CSV/TSV | Python standard library |
| fix-convert | FIX protocol messages ↔ JSON | Python standard library |
| beancount-convert | Beancount journals ↔ JSON/CSV/TSV | Python standard library |
| mol2-convert | Tripos MOL2 molecules ↔ JSON/CSV/TSV (→ SDF via JSON/CSV) | Python standard library |
| clustal-convert | Clustal alignments ↔ JSON/CSV/TSV | Python standard library |
| stockholm-convert | Stockholm alignments ↔ JSON/CSV/TSV | Python standard library |
| pcapng-convert | PCAPNG → JSON/CSV/TSV packet summaries | Python standard library |
| journal-convert | systemd journal export entries ↔ JSON/CSV/TSV | Python standard library |
| gelf-convert | GELF log messages ↔ JSON/CSV/TSV | Python standard library |
| otel-convert | OpenTelemetry OTLP/JSON → JSON/CSV/TSV | Python standard library |
| textile-convert | Textile ↔ Markdown/text | Python standard library |
| creole-convert | Creole wiki markup ↔ Markdown/text | Python standard library |
| pod-convert | Perl POD → Markdown/text | Python standard library |
| m3u-convert | M3U/M3U8 playlists ↔ JSON/CSV/TSV | Python standard library |
| pls-convert | PLS playlists ↔ JSON/CSV/TSV | Python standard library |
| xspf-convert | XSPF playlists ↔ JSON/CSV/TSV | xml.etree |
| cue-convert | CUE sheets ↔ JSON/CSV/TSV | Python standard library |
| errorlog-convert | Apache/Nginx error logs ↔ JSON/CSV/TSV | Python standard library |
| w3clog-convert | W3C extended logs ↔ JSON/CSV/TSV | Python standard library |
| netflow-convert | NetFlow v5 exports → JSON/CSV/TSV | Python standard library |
| nmap-convert | nmap XML scans ↔ JSON | xml.etree |
| dockerfile-convert | Dockerfiles ↔ JSON/CSV/TSV | Python standard library |
| pkgconfig-convert | pkg-config files ↔ JSON/CSV/TSV | Python standard library |
| po-convert | gettext PO catalogs ↔ JSON/CSV/TSV | Python standard library |
| spdx-convert | SPDX tag-value documents ↔ JSON | Python standard library |
| tap-convert | TAP test results ↔ JSON/CSV/TSV, txt and Markdown | Python standard library |
| sarif-convert | SARIF static-analysis results ↔ JSON/CSV/TSV, txt and Markdown | Python standard library |
| cucumber-convert | Gherkin feature files ↔ JSON/CSV/TSV and Markdown | Python standard library |
| xml-test-report | TestNG/NUnit XML test reports → JSON/CSV/TSV/txt/md | Python standard library |
| quality-report | Cobertura/TRX/xUnit/Checkstyle/PMD/LCOV/Clover reports → JSON/CSV/TSV/txt/md | Python standard library |
| xresources-convert | X resources ↔ JSON/CSV/TSV | Python standard library |
| wireguard-convert | WireGuard configs ↔ JSON/CSV/TSV | Python standard library |
| robots-convert | robots.txt ↔ JSON | Python standard library |
| npy-convert | NumPy `.npy` arrays ↔ JSON/CSV/TSV | Python standard library |
| npz-convert | NumPy `.npz` archives ↔ JSON/CSV/TSV | zipfile + standard library |
| phylip-convert | PHYLIP alignments ↔ JSON/CSV/TSV | Python standard library |
| wig-convert | WIG tracks ↔ JSON/CSV/TSV | Python standard library |
| cml-convert | CML molecules ↔ JSON/CSV/TSV/XYZ | xml.etree |
| rdoc-convert | RDoc → Markdown/text | Python standard library |
| plantuml-convert | PlantUML diagrams ↔ JSON/Markdown/txt | Python standard library |
| jwt-convert | JWT tokens ↔ JSON | Python standard library |
| jwk-convert | JSON Web Keys (single or set) → JSON/txt/md | Python standard library |
| sexp-convert | S-expressions ↔ JSON | Python standard library |
| bencode-convert | bencode ↔ JSON | Python standard library |
| gedcom-convert | GEDCOM genealogies ↔ JSON/CSV/TSV | Python standard library |
| hcl-convert | HCL/Terraform configs ↔ JSON | Python standard library |
| nginx-convert | nginx configs ↔ JSON | Python standard library |
| apacheconf-convert | Apache httpd configs ↔ JSON | Python standard library |
| gitconfig-convert | git config ↔ JSON/CSV/TSV | Python standard library |
| makefile-convert | Makefiles ↔ JSON | Python standard library |
| debcontrol-convert | Debian control files ↔ JSON/CSV/TSV | Python standard library |
| netrc-convert | .netrc ↔ JSON | Python standard library |
| resolv-convert | resolv.conf ↔ JSON | Python standard library |
| sysctl-convert | sysctl.conf ↔ JSON/CSV/TSV | Python standard library |
| logrotate-convert | logrotate configs ↔ JSON/CSV/TSV | Python standard library |
| haproxy-convert | HAProxy configs ↔ JSON/CSV/TSV | Python standard library |
| dnsmasq-convert | dnsmasq configs ↔ JSON/CSV/TSV | Python standard library |
| gitignore-convert | .gitignore rules ↔ JSON/CSV/TSV | Python standard library |
| npmrc-convert | .npmrc settings ↔ JSON/CSV/TSV | Python standard library |
| cmake-convert | CMakeLists commands ↔ JSON/CSV/TSV | Python standard library |
| k8s-convert | Kubernetes manifests ↔ JSON/YAML | Python standard library |
| sudoers-convert | sudoers rules ↔ JSON/CSV/TSV | Python standard library |
| squid-convert | squid proxy directives ↔ JSON/CSV/TSV | Python standard library |
| sshpubkey-convert | OpenSSH public keys ↔ JSON | Python standard library |
| knownhosts-convert | known_hosts ↔ JSON | Python standard library |
| leef-convert | IBM QRadar LEEF ↔ JSON/CSV/TSV | Python standard library |
| zeek-convert | Zeek TSV logs ↔ JSON/CSV/TSV | Python standard library |
| snort-convert | Snort/Suricata alerts ↔ JSON/CSV/TSV | Python standard library |
| nexus-convert | NEXUS alignments ↔ JSON/CSV/TSV | Python standard library |
| mmcif-convert | mmCIF/PDBx structures ↔ JSON/CSV/TSV | Python standard library |
| smiles-convert | SMILES molecules ↔ JSON/CSV/TSV | Python standard library |
| edn-convert | EDN ↔ JSON | Python standard library |
| kdl-convert | KDL documents ↔ JSON | Python standard library |
| ron-convert | RON (Rusty Object Notation) ↔ JSON | Python standard library |
| gml-convert | GML graphs ↔ JSON | Python standard library |
| ntriples-convert | RDF N-Triples ↔ JSON/CSV/TSV | Python standard library |
| flat-odf | Flat OpenDocument XML (FODT/FODS/FODP/FODG) → text/JSON/CSV/TSV | Python standard library |
| wordml-export | Word 2003 WordprocessingML → text/Markdown/JSON | Python standard library |
| spreadsheetml-export | Excel 2003 SpreadsheetML → CSV/TSV/JSON/text | Python standard library |
| xps-text | XPS fixed-layout packages → text/Markdown/JSON | Python standard library |
| ofd-text | OFD fixed-layout documents → text/Markdown/JSON | Python standard library |
| sylk-convert | SYLK spreadsheets ↔ CSV/TSV/JSON | Python standard library |
| dif-convert | DIF spreadsheets ↔ CSV/TSV/JSON | Python standard library |
| dbf-convert | dBASE DBF tables ↔ CSV/TSV/JSON | Python standard library |
| gnumeric-convert | Gnumeric XML workbooks ↔ CSV/TSV/JSON | Python standard library |
| vsdx-export | Visio VSDX drawings → JSON/text/Markdown | Python standard library |
| drawio-convert | draw.io diagrams ↔ JSON/text/Markdown | Python standard library |
| msg-text | Outlook MSG messages → JSON/text/Markdown | Python standard library |
| mobi-text | MOBI/AZW3 e-books → txt/md/json | Python standard library |
| emlx-text | Apple Mail EMLX messages → txt/md/json | Python standard library |
| abw-text | AbiWord ABW documents → txt/md/json | Python standard library |
| font-convert | TTF/OTF ↔ WOFF; TTF/OTF/WOFF → txt/md/json metadata | Python standard library |
| ttc-convert | TrueType collections (TTC) → TTF/OTF/WOFF/txt/md/json (`-o index=N`) | Python standard library |
| bdf-convert | BDF bitmap fonts → JSON/txt/md | Python standard library |
| afm-convert | Adobe Font Metrics (AFM) → JSON/txt/md | Python standard library |
| citation-convert | CSL JSON/MEDLINE NBIB/EndNote/MODS ↔ BibTeX/RIS/JSON/CSV/TSV | Python standard library |
| paf-convert | PAF alignments ↔ JSON/CSV/TSV | Python standard library |
| gfa-convert | GFA graphs ↔ JSON/CSV/TSV; GFA → FASTA | Python standard library |
| embl-convert | EMBL records ↔ FASTA/JSON/CSV/TSV | Python standard library |
| nquads-convert | N-Quads ↔ N-Triples/JSON/CSV/TSV | Python standard library |
| turtle-convert | Turtle ↔ N-Triples/JSON/CSV/TSV | Python standard library |
| asx-convert | ASX playlists ↔ JSON/CSV/TSV | xml.etree |
| wpl-convert | WPL playlists ↔ JSON/CSV/TSV | xml.etree |
| smil-convert | SMIL playlists ↔ JSON/CSV/TSV | xml.etree |
| http-message | Raw HTTP/1.x requests/responses ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| openapi-convert | OpenAPI/Swagger specs → JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| graphql-convert | GraphQL SDL schemas ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| cff-convert | CITATION.cff ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| obo-convert | OBO ontology stanzas ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| phyloxml-convert | phyloXML phylogenies ↔ JSON/CSV/TSV/Markdown/txt | xml.etree |
| inchi-convert | InChI identifiers → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| pbn-convert | Portable Bridge Notebook deals ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| audit-convert | Linux auditd logs ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| loki-convert | Grafana Loki streams ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| phpserialize-convert | PHP serialized values ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| netstring-convert | DJB netstrings ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| editorconfig-convert | .editorconfig ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| gitattributes-convert | .gitattributes ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| gitmodules-convert | .gitmodules ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| interfaces-convert | Debian /etc/network/interfaces ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| b4s-convert | Winamp B4S playlists ↔ JSON/CSV/TSV/Markdown/txt/M3U | xml.etree |
| mailmap-convert | Git mailmap mappings ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| codeowners-convert | GitHub CODEOWNERS rules ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| dockerignore-convert | .dockerignore rules ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| netplan-convert | Netplan network definitions ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| caddy-convert | Caddyfile site blocks ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| jsonschema-convert | JSON Schema properties/definitions ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| wsdl-convert | WSDL operations and services → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| ped-convert | PLINK PED pedigree records ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| bim-convert | PLINK BIM marker records ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| inchikey-convert | InChIKey hashes → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| perft-convert | Chess perft depth/node counts ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| ecs-convert | Elastic Common Schema events ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| sysmon-convert | Windows Sysmon XML events → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sqldump-convert | SQL INSERT dumps ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| sfd-convert | FontForge SFD metadata and glyph metrics → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| jwe-convert | Compact JWE headers and segment sizes → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sxw-convert | OpenOffice 1.x StarWriter SXW text and metadata → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| geojsonl-convert | Newline-delimited GeoJSON features ↔ GeoJSON/JSON/CSV/TSV/WKT | Python standard library |
| proto-convert | Protocol Buffers .proto message fields, enums and RPC services → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| thrift-convert | Apache Thrift IDL structs, enums and services → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| hocon-convert | HOCON configurations ↔ JSON/YAML/CSV/TSV/Markdown/txt | Python standard library |
| sieve-convert | RFC 5228 Sieve email filter scripts → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| jsonrpc-convert | JSON-RPC 2.0 requests, responses and batches ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| xmlrpc-convert | XML-RPC method calls, responses and faults → JSON/CSV/TSV/Markdown/txt (input only) | xml.etree |
| sse-convert | Server-Sent Events streams → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| jsonld-convert | JSON-LD graphs and nodes ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| wkb-convert | Well-Known Binary geometries ↔ GeoJSON/WKT/JSON/CSV/TSV/Markdown/txt | struct |
| geohash-convert | GeoHash codes ↔ GeoJSON/WKT/JSON/CSV/TSV/Markdown/txt | Python standard library |
| glb-convert | Binary glTF 2.0 headers, chunks, nodes and meshes → JSON/CSV/TSV/Markdown/txt (input only) | struct + json |
| pickle-convert | Python pickle opcode disassembly (never unpickles) → JSON/CSV/TSV/Markdown/txt (input only) | pickletools |
| pcf-convert | X11 PCF bitmap font properties and table directory → JSON/CSV/TSV/Markdown/txt (input only) | struct |
| woff2-convert | WOFF2 font header fields → JSON/CSV/TSV/Markdown/txt (input only) | struct |
| csr-convert | PKCS#10 PEM certificate signing requests → JSON/CSV/TSV/Markdown/txt (input only) | base64 + ASN.1 DER reader |
| pgp-convert | OpenPGP ASCII-armor headers and packet tags → JSON/CSV/TSV/Markdown/txt (input only) | base64 |
| jats-convert | JATS/NLM article metadata, sections and references → JSON/CSV/TSV/Markdown/txt (input only) | xml.etree |
| mpd-convert | Music Player Daemon playlists ↔ M3U/JSON/CSV/TSV/Markdown/txt | Python standard library |
| agp-convert | NCBI AGP assembly gap records → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| psl-convert | UCSC BLAT PSL alignments → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| ab1-convert | ABI/ABIF chromatograms → FASTA/FASTQ/JSON/CSV/TSV/Markdown/txt (input only) | struct |
| bai2-convert | BAI2 bank administration statements → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| nacha-convert | NACHA ACH files → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| pkcs7-convert | PKCS#7/CMS PEM headers and DER OIDs → JSON/CSV/TSV/Markdown/txt (input only; no signature verification) | base64 + ASN.1 DER reader |
| crl-convert | X.509 PEM certificate revocation lists → JSON/CSV/TSV/Markdown/txt (input only; no signature verification) | base64 + ASN.1 DER reader |
| jspf-convert | JSPF playlists ↔ M3U/JSON/CSV/TSV/Markdown/txt | Python standard library |
| psf-convert | PSF1/PSF2 console bitmap fonts → JSON/CSV/TSV/Markdown/txt/PNG (input only) | struct + Pillow |
| pfb-convert | Adobe Type 1 PFB font segments and FontInfo → JSON/CSV/TSV/Markdown/txt (input only) | struct |
| passwd-convert | Unix passwd entries → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| osrelease-convert | os-release key/value files ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| procfile-convert | Heroku Procfile process definitions ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| cyclonedx-convert | CycloneDX JSON/XML SBOMs ↔ JSON/CSV/TSV/Markdown/txt | json / xml.etree |
| djot-convert | Djot markup ↔ Markdown/HTML/txt | Python standard library |
| winlog-convert | Windows Event Log XML/EVTX exports → JSON/CSV/TSV/Markdown/txt (input only) | xml.etree |
| x12-convert | ANSI X12 interchanges (ISA/GS/ST envelopes and segments) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| edifact-convert | UN/EDIFACT interchanges (UNB/UNH envelopes and segments) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| hl7-convert | HL7 v2 pipe-delimited messages → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| xbrl-convert | XBRL/iXBRL facts and contexts → JSON/CSV/TSV/Markdown/txt (input only) | xml.etree |
| taskpaper-convert | TaskPaper project and task lists with tags → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| gemtext-convert | Gemini Gemtext capsules ↔ Markdown/HTML/txt | Python standard library |
| htpasswd-convert | Apache htpasswd entries and hash algorithms → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| group-convert | Unix group entries → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sourceslist-convert | Debian apt sources.list entries ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| requirements-convert | pip requirements.txt entries ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| exports-convert | NFS /etc/exports entries ↔ JSON/CSV/TSV/Markdown/txt | Python standard library |
| iptables-convert | iptables-save firewall dumps → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| dmesg-convert | Kernel dmesg ring-buffer entries → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| strace-convert | strace syscall traces → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| vw-convert | Vowpal Wabbit examples and namespace features → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| axt-convert | UCSC AXT pairwise alignment blocks → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| chain-convert | UCSC chain (liftOver) blocks and gap statistics → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| pfa-convert | Adobe Type 1 PFA (ASCII) font headers and FontInfo → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| poscar-convert | VASP POSCAR/CONTCAR crystal structures → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| gpkg-convert | OGC GeoPackage contents, geometry columns and SRS → JSON/CSV/TSV/Markdown/txt (input only) | sqlite3 |
| exe-meta | PE/COFF executables (DOS header, machine, subsystem, sections) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| elf-meta | ELF objects (ident, entry, program and section headers) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| macho-meta | Mach-O binaries and fat slices (load commands, dylibs, UUID) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| wasm-meta | WebAssembly modules (version and section layout) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| class-meta | Java class files (version, constant pool, members) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| lnk-meta | Windows ShellLink shortcuts (flags, times, target strings) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| dcm-meta | DICOM file meta group (transfer syntax, SOP class) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| swf-meta | SWF animations (version, stage rect, tags) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| jxl-meta | JPEG XL containers and codestreams (ISOBMFF boxes) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| xcf-meta | GIMP XCF images (version, dimensions, properties) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| dta-meta | Stata datasets releases 113-118 (byte order, K/N) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| dmg-meta | Apple UDIF/DMG koly trailers (forks, checksums) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| cab-meta | Microsoft CAB cabinets (folders, compression, file table) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| dxf-meta | AutoCAD DXF drawings (header vars, layers, entities) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| topojson-convert | TopoJSON topologies → GeoJSON (arc decoding) or JSON/CSV/TSV/Markdown/txt summaries | Python standard library |
| webloc-convert | macOS .webloc bookmarks → URL / Windows .url / JSON reports | plistlib |
| urlfile-convert | Windows .url InternetShortcuts → URL / macOS .webloc / JSON reports | Python standard library |
| strings-convert | Apple .strings localization tables → JSON/CSV/TSV/Markdown/txt | Python standard library |
| htaccess-convert | Apache .htaccess directives and scopes → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| pom-convert | Maven POM coordinates and dependencies → JSON/CSV/TSV/Markdown/txt | xml.etree |
| mid-meta | Standard MIDI Files (tracks, note events, tempo) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| hdr-meta | Radiance RGBE headers (format, exposure, resolution) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| ktx2-meta | Khronos Texture 2 headers (Vulkan format, levels, key/value data) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| ase-meta | Aseprite sprite headers, frames and chunk counts → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| lz4-meta | LZ4 frame headers, checksums and block layout → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| chm-meta | Microsoft CHM ITSF headers and chunk tags → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| avro-meta | Avro object container files (schema, codec, data blocks) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| parquet-meta | Parquet Thrift Compact footers (schema, rows, row groups) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sas7bdat-meta | SAS7BDAT headers (page geometry, strings) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sav-meta | SPSS .sav headers (creation stamp, variable names) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| shp-convert | ESRI Shapefile records (Point/MultiPoint/PolyLine/Polygon) → GeoJSON or JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| kmz-convert | Google Earth KMZ archives → KML, GeoJSON, JSON, CSV, Markdown or text | zipfile / xml.etree |
| las-meta | ASPRS LAS point-cloud headers (version, scale, bounds) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| pcd-meta | PCL .pcd point clouds (fields, encoding, ASCII bounds) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| bam-meta | BGZF-compressed BAM alignment headers (SAM header, references) → JSON/CSV/TSV/Markdown/txt (input only) | gzip |
| ipfix-meta | IPFIX flow export messages (sets, templates) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sflow-meta | sFlow v5 datagrams (agent, sequence, samples) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| nftables-convert | nftables rulesets (tables, chains, hooks, rules) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| dex-meta | Android DEX headers (version, checksum, counts) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| djvu-meta | DjVu FORM documents (page count, chunks) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| hdf5-meta | HDF5 superblock version, address widths and header strings → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| mat-meta | MATLAB v5 MAT-file headers, variables and top-level data elements → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| rdata-meta | R .RData/.rds serialization version and workspace header lines → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| netcdf-meta | NetCDF classic dimensions, record count and variable names → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| duckdb-meta | DuckDB storage header magic and version → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| arrow-meta | Apache Arrow IPC file metadata and footer lengths → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| orc-meta | Apache ORC PostScript/Footer protobuf fields and row count → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| mzml-meta | mzML mass-spectrometry XML spectrum/chromatogram counts → JSON/CSV/TSV/Markdown/txt (input only) | xml.etree |
| pyc-meta | CPython .pyc headers (magic, version, hash/timestamp, source size) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| rar-meta | RAR4/RAR5 archive header types and counts → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| sz-meta | Snappy framed stream chunks and compression summary → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| vhd-meta | VHD conectix footers and VHDX vhdxfile headers → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| qcow2-meta | QEMU QCOW2 headers (version, virtual size, snapshots, backing file) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| p12-meta | PKCS#12 DER OIDs and encryption algorithms → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| step-meta | ISO 10303-21 STEP headers, schema and entity type counts → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| iges-meta | IGES section records, product name and entity counts → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| blend-meta | Blender .blend headers and file-block layout → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| exr-meta | OpenEXR version flags, compression, display window and attributes → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| rego-convert | OPA Rego policies (package, imports, rules) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |
| ninja-convert | Ninja build files (rules, build edges, variables) → JSON/CSV/TSV/Markdown/txt (input only) | Python standard library |

- `cur/fli → png`, `wav → gsm/voc`, `mp4 → m1v/m2v`: cursor and animation images,
  legacy audio codecs and raw MPEG elementary streams.
- `jar/apk/whl → json/md`: package manifests, metadata and member listings.
- `docbook/ps → txt/md/json`, `sarif/cucumber → json/csv/md`: documents and
  developer interchange records.
- `gro/pqr → json/csv`, `haproxy/dnsmasq → json/csv`: molecular structures and
  service configurations.
- `ron ↔ json`, `uci → json/md`, `json → npz → json/csv`: compact data, engine
  move lists and NumPy archives.
- `uu/a85/qp ↔ txt`, `editorconfig/gitattributes/gitmodules/interfaces → json`,
  `http/openapi/graphql/cff → json`, `obo/phyloxml/inchi/pbn → json`,
  `audit/loki → csv`, `phpserialize/netstring ↔ json`, `m3u ↔ b4s`:
  text encodings, developer configs, API specs, citations, bioinformatics,
  bridge records, telemetry, serialized payloads and playlists.
- `yenc/xxencode ↔ txt`, `mailmap/codeowners/dockerignore → json`,
  `netplan/caddy ↔ json`, `jsonschema ↔ json/yaml`, `wsdl/sysmon/sfd/jwe/sxw → json`,
  `ped/bim ↔ json`, `inchikey → json`, `perft ↔ json`, `ecs ↔ json`,
  `sqldump ↔ json/yaml`, `geojsonl ↔ geojson/wkt`:
  additional text encodings, Git/Docker/Caddy/Netplan configs, schemas and
  service descriptions, PLINK genetics, InChIKey hashes, chess perft counts,
  ECS/Sysmon events, SQL dumps, FontForge sources, JWE headers, StarWriter
  documents and newline-delimited GeoJSON.
- `base32/base85 ↔ txt`, `proto/thrift/sieve → json`, `hocon ↔ json/yaml`,
  `jsonrpc/jsonld ↔ json`, `xmlrpc/sse → csv`, `wkb/geohash ↔ geojson/wkt`,
  `glb/pickle/pcf/woff2/csr/pgp/jats → json`, `mpd ↔ m3u`:
  additional text encodings, IDL and wire protocols, HOCON/Sieve configs,
  binary geometries and GeoHash, binary glTF, pickle opcodes, font headers,
  PKCS#10 requests, OpenPGP armor, JATS articles and MPD playlists.
- `agp/psl → json/csv`, `ab1 → fasta/fastq`, `bai2/nacha → json/csv`,
  `pkcs7/crl → json`, `jspf ↔ m3u`, `psf → png`, `pfb/passwd/winlog → json`,
  `osrelease/procfile ↔ json`, `cyclonedx ↔ json/csv`, `djot ↔ md/html`:
  assembly and alignment records, Sanger chromatograms, bank statements and
  ACH batches, PKCS#7/CMS and CRL metadata, JSPF playlists, console and
  Type 1 font metadata, system/process configs, SBOM inventories and Djot markup.
- `x12/edifact/hl7/xbrl → json/csv`, `taskpaper → json/md`, `gemtext ↔ md/html`,
  `sourceslist/requirements/exports ↔ json`, `htpasswd/group → json`,
  `iptables/dmesg/strace/vw → json/csv`, `axt/chain → json/csv`, `pfa → json`,
  `poscar → json/csv`, `gpkg → json`:
  EDI and healthcare interchanges, XBRL facts, task lists, Gemini capsules,
  system and developer configs, firewall and syscall logs, ML datasets,
  alignment records, Type 1 font headers, crystal structures and GeoPackages.
- `exe/elf/macho/wasm/class → json`, `lnk/dcm/swf/jxl/xcf/dta → json`,
  `dmg/cab → json`, `dxf → json/csv`, `pom/htaccess/strings → json/csv`,
  `topojson → geojson`, `webloc ↔ urlfile`, `urlfile/url → url/webloc/json`:
  binary container inspection (headers, sections, load commands, file
  tables), CAD drawings, Maven projects, Apache overrides, localization
  tables, OS shortcuts and TopoJSON topology decoding.
- `shp → geojson`, `kmz → kml/geojson`, `avro/parquet/sas7bdat/sav → json`,
  `bam → json/csv`, `ipfix/sflow → json/csv`, `nftables → json/csv`,
  `mid/hdr/ktx2/ase/lz4/chm/las/pcd/dex/djvu → json`:
  GIS layers, compressed Earth archives, columnar and statistical datasets,
  sequence alignments, flow telemetry, firewall rules, MIDI scores, GPU
  textures, sprites, point clouds and binary container headers.
- `hdf5/mat/rdata/netcdf/duckdb/arrow/orc/mzml → json/csv`,
  `pyc/rar/sz/vhd/qcow2/p12/exr → json`, `step/iges/blend → json/csv`,
  `rego/ninja → json/csv`:
  scientific and columnar datasets, Python bytecode, archive and virtual
  disk headers, key stores, CAD/3D models, HDR textures, policy and build files.

## Common routes

- `json → csv → yaml`: structured data reflow.
- `json ↔ jsonl`, `jsonl → csv`, `json ↔ toml`, `json ↔ yaml`: config/data reflow.
- `srt → ttml`, `ttml → vtt`: subtitle exchange including streaming TTML.
- `srt → sub / smi` and back: SubViewer and SAMI subtitles for legacy players;
  `usf ↔ srt/vtt` converts Universal Subtitle Format events.
- `json ↔ plist` (`-o binary=1` for a binary plist), `json ↔ properties`:
  application configuration exchange.
- `ics → json/csv/md`, `vcf → json/csv`, `gpx → json/csv`:
  calendar, contact and GPS data extraction.
- `sqlite → json/csv` (`-o table=NAME` to pick a table): database export.
- `eml → json/md`, `mbox → json/csv/txt`: mailbox extraction.
- `mobi/azw3 → txt/md/json`, `emlx → txt/md/json`, `abw → txt/md/json`:
  e-book, Apple Mail and AbiWord extraction with metadata.
- `kml → geojson`, `geojson → wkt`, `wkt → csv`: map geometry exchange.
- `rss → md`, `atom → csv`, `sitemap.xml → json`: feed and site-index extraction.
  A generic `.xml` suffix is refined from content when it contains a sitemap,
  JUnit report or other identifiable structured document.
- `har → csv`, `junit → md`: browser network traces and CI test reports.
- `dot → json → dot`, `dotenv ↔ json/yaml/ini`: graph and configuration exchange.
- `fasta ↔ json/csv`, `fastq ↔ json/tsv`, `genbank → fasta`: sequence records;
  `bed ↔ gff` converts between BED 0-based intervals and GFF 1-based features.
- `paf ↔ json/csv/tsv`, `gfa → fasta/json`, `embl ↔ fasta/json`: alignment
  records, assembly graphs and EMBL flat files.
- `qif ↔ ofx/json/csv`, `ofx ↔ json/csv`: personal-finance transaction exchange.
- `mermaid ↔ dot` keeps the flowchart direction (`rankdir`/`flowchart LR`).
- `rst ↔ md ↔ org`: structural markup conversion (headings, emphasis, code).
- `syslog → json/csv`, `access.log → json`, `hosts → json/csv`: operations data.
- `arff ↔ json/csv`, `libsvm → json/csv`, `arff → libsvm`: dataset exchange.
- `obj → ply/off/stl`, `stl → obj`, `mesh → json/csv`: 3D mesh round-trip;
  `3mf ↔ obj/stl/ply/off/json/csv`, `gltf ↔ obj/json/csv`: 3MF and glTF 2.0
  triangle meshes.
- `patch → json/csv`, `json → patch`: unified diff inspection and rebuild.
- `bib ↔ ris/json/csv`, `ris ↔ json/csv`: bibliography exchange.
- `csljson ↔ bib/ris`, `nbib ↔ bib/csljson`, `endnote ↔ bib/ris`,
  `mods ↔ bib/csljson`: CSL JSON, MEDLINE, EndNote and MODS references.
- `cbor ↔ json`, `msgpack ↔ json`, `bson ↔ json`: binary serialization payloads;
  `json5 ↔ json/jsonc`, `hjson ↔ json`, `ubjson ↔ json`: JSON5, Hjson and
  Universal Binary JSON.
- `pdb → json/csv`, `sam → json/csv`, `newick ↔ json`: protein structures,
  alignments and phylogenetic trees.
- `crontab ↔ json`, `fstab ↔ json`, `ldif ↔ json`, `desktop ↔ json`:
  system configuration inspection and regeneration.
- `adoc ↔ md`, `mediawiki ↔ md`, `tex ↔ md`: lightweight markup and LaTeX.
- `prometheus → json/csv`, `pcap → json/csv`: metrics and packet capture summaries.
- `mt940 → json/csv/qif`, `sdf ↔ json/csv`, `osm ↔ geojson/json`: bank
  statements, chemical structures and OpenStreetMap data.
- `jsonc ↔ json`, `pbtxt ↔ json`: JSONC/JSON5 config files and Protocol Buffers
  text-format messages.
- `systemd ↔ json/csv`, `sshconfig ↔ json`, `dns ↔ json/csv`: unit files, SSH
  client configs and DNS zone files.
- `logfmt ↔ json/csv`, `influx ↔ json/csv`: structured log lines and InfluxDB
  line-protocol points.
- `ledger ↔ json/csv`, `camt ↔ json/csv`, `camt → mt940/qif`: journals and bank
  statements.
- `gtf ↔ gff/json/csv`, `xyz ↔ json/csv`: gene annotations and molecular
  coordinates.
- `pgn ↔ json`, `sgf ↔ json`: chess and Go game records; `fen ↔ json/csv/tsv`
  and `epd ↔ fen/json/csv/tsv`: chess positions in FEN and EPD notation.
- `tcx → json → gpx`, `nmea ↔ json/csv`, `opml ↔ json/csv`: GPS tracks, NMEA
  sentences and subscription outlines.
- `gcode ↔ json/csv`: G-code toolpaths with parameters and comments.
- `mhtml → html/md/txt/json`, `warc ↔ json`, `arc ↔ json`: web archives.
- `iso → json/txt/md`, `egg → json/txt/md`, `odc → csv/json`: ISO images,
  Python Eggs and ODF chart data tables.
- `testng → json/csv`, `nunit → json/csv`, `journal ↔ json/csv`: XML test
  reports and systemd journal exports.
- `bedgraph ↔ json/csv`, `maf ↔ json`, `gjf ↔ json/xyz`: genomics tracks,
  alignments and Gaussian inputs.
- `sudoers ↔ json/csv`, `squid ↔ json/csv`, `jwk → json/md`: system configs
  and JSON Web Keys.
- `spx` audio and `h264`/`hevc` elementary streams; `rpm → json/txt/md`:
  package metadata inspection.
- `cobertura`/`trx`/`xunit`/`checkstyle`/`pmd`/`lcov`/`clover → json/csv`:
  code-quality and coverage reports.
- `gff3 ↔ json/csv`, `bedpe ↔ json/csv`: genome annotations and paired-end intervals.
- `gitignore`/`npmrc`/`cmake ↔ json/csv`, `k8s ↔ json/yaml`: developer configuration.
- `otel`/`gelf → json/csv`, `plantuml ↔ json/md`: telemetry and diagram exchange.
- `bbcode ↔ md/txt`, `man → md/txt`: forum markup and roff man pages.
- `reg ↔ json/csv`: Windows Registry exports.
- `pem ↔ json`, `pem ↔ der`: certificate and key containers (`-o label=PRIVATE KEY`
  when wrapping DER as PEM).
- `statsd ↔ json/csv`, `graphite ↔ json/csv`: StatsD and Graphite metrics;
  `graphite → json → statsd` turns gauges into StatsD gauge lines.
- `cef ↔ json/csv`, `ltsv ↔ json/csv`: ArcSight events and labeled tab logs.
- `fix ↔ json`: FIX tag=value messages with checksum/length verification.
- `beancount ↔ json/csv`: Beancount journal transactions.
- `mol2 ↔ json/csv`, `mol2 → sdf`: Tripos MOL2 molecules; `mol ↔ sdf/json/csv/tsv`:
  MDL MOL files; `pdbqt ↔ json/csv/tsv`: AutoDock PDBQT ligand atoms.
- `clustal ↔ json/csv`, `stockholm ↔ json/csv`: multiple sequence alignments.
- `pcapng → json/csv`: PCAPNG packet summaries.
- `textile ↔ md`, `creole ↔ md`, `pod → md/txt`: additional lightweight markup.
- `m3u ↔ json/csv`, `pls ↔ json/csv`, `m3u → json → pls`: playlists;
  `xspf ↔ json/csv`, `cue ↔ json/csv`: XSPF playlists and CUE sheets.
- `asx ↔ json/csv`, `wpl ↔ json/csv`, `smil ↔ json/csv`, `asx/wpl/smil → json → m3u`:
  Windows Media, SMIL and playlist conversion.
- `errorlog ↔ json/csv`, `w3clog ↔ json/csv`, `netflow → json/csv`,
  `nmap ↔ json`: Apache/Nginx error logs, W3C extended logs, NetFlow v5
  exports and nmap scans.
- `dockerfile ↔ json/csv`, `pkgconfig ↔ json/csv`, `xresources ↔ json/csv`,
  `wireguard ↔ json/csv`, `robots ↔ json`: application and network
  configuration.
- `npy ↔ json/csv`, `json → npy`: NumPy arrays with dtype and shape preserved.
- `wig ↔ json/csv`, `phylip ↔ json/csv`, `gedcom ↔ json/csv`: genomic tracks,
  sequence alignments and genealogies.
- `cml ↔ json/csv`, `cml ↔ xyz`: Chemical Markup Language molecules.
- `po ↔ json/csv`, `spdx ↔ json`, `rdoc → md/txt`: gettext catalogs, SPDX
  tag-value documents and RDoc markup.
- `sexp ↔ json`, `bencode ↔ json`, `jwt ↔ json`: S-expressions, bencode data
  and JSON Web Tokens (header/payload/signature).
- `hcl ↔ json`, `nginx ↔ json`, `apacheconf ↔ json`, `makefile ↔ json`,
  `netrc ↔ json`, `resolv ↔ json`: HCL/Terraform, nginx, Apache httpd,
  Makefile, .netrc and resolv.conf configuration exchange.
- `gitconfig ↔ json/csv`, `debcontrol ↔ json/csv`, `sysctl ↔ json/csv`:
  git config, Debian control files and sysctl settings.
- `sshpubkey ↔ json`, `knownhosts ↔ json`: OpenSSH public keys and
  known_hosts entries with key type and bit size.
- `leef ↔ json/csv`, `zeek ↔ json/csv`, `snort ↔ json/csv`: QRadar LEEF
  events, Zeek TSV logs and Snort/Suricata fast alerts.
- `nexus ↔ json/csv`, `mmcif ↔ json/csv`, `smiles ↔ json/csv`: NEXUS
  alignments, mmCIF/PDBx structures and SMILES molecules.
- `edn ↔ json`, `gml ↔ json`, `ntriples ↔ json/csv`: EDN data, GML graphs
  and RDF N-Triples.
- `nquads ↔ ntriples/json/csv`, `turtle ↔ ntriples/json/csv`,
  `ntriples → nquads/turtle`: RDF datasets and Turtle documents.
- `xpm → png/jpg`, `psd → png/jpg`: XPM and PSD raster images are read through
  Pillow (both are input-only because Pillow has no encoders for them).
- `wav ↔ mp2/au`, `mp4 ↔ mpg`: MPEG-1 Layer II audio, Sun/NeXT AU audio and
  MPEG program-stream video through ffmpeg.
- `file → z → file`: Unix compress (`.Z`) LZW compression round-trips.
- `deb → json/txt/md`: Debian package control fields and member listing.
- `odg/fodg/ott/otp → txt/md/json`, `ots → csv/tsv`: ODF graphics, templates
  and spreadsheet templates reuse the ODF text/table readers.
- `microdvd ↔ srt/vtt/ass`, `srt → microdvd`: frame-based MicroDVD subtitles
  (`-o fps=N`, default 25 fps).
- `tap ↔ json/csv/tsv`, `tap → txt/md`: TAP test results with plans, directives
  and YAMLish diagnostics.
- `dae ↔ obj/stl/ply/off/json/csv`, `amf ↔ obj/stl/ply/off/json/csv`:
  COLLADA and AMF XML triangle meshes.
- `igc ↔ json/csv/tsv`, `igc → gpx/kml`: IGC glider flight logs with header
  fields and B-record fixes.
- `kdl ↔ json`: KDL documents with arguments, properties and child blocks.
- `logrotate ↔ json/csv/tsv`: logrotate global directives, path blocks and scripts.
- `afm → json/txt/md`: Adobe Font Metrics character widths and kerning pairs.
- `ttf/otf ↔ woff`, `ttf/otf/woff → txt/md/json`: web-font repackaging and
  font metadata; `ttc → ttf/otf/woff/json` (`-o index=N`) extracts a face from
  a TrueType collection; `bdf → json/txt/md` reads bitmap font glyphs.
- `doc/xls/ppt → txt/md/json/csv/tsv`: Word, Excel and PowerPoint 97-2003
  binary extraction (`-o sheet=NAME` selects an Excel worksheet).
- `fodt/fods/fodp → txt/md/json/csv/tsv`, `wordml → md/json`,
  `spreadsheetml → csv/tsv/json`: flat ODF and Office 2003 XML extraction.
- `xps → txt/md/json`, `ofd → txt/md/json`, `vsdx → json/txt/md`:
  fixed-layout documents and Visio diagrams.
- `sylk ↔ csv/tsv/json`, `dif ↔ csv/tsv/json`, `dbf ↔ csv/tsv/json`,
  `gnumeric ↔ csv/tsv/json`: spreadsheet interchange round-trips.
- `drawio ↔ json`, `drawio → txt/md`: diagrams.net diagrams;
  `msg → json/txt/md`: Outlook messages with headers, body and attachments.
- `txt → zst / br` and back: modern single-file compression (optional deps).
- `png → xbm`, `png → eps`: Pillow image encoders (EPS is output-only; reading
  arbitrary PostScript needs Ghostscript, so no `eps → ...` route is advertised).
- `md → html`, `html → md`, `html → txt`.
- `txt → base64 / hex / url / uu / a85 / qp / yenc / xxencode / base32 / base85` and the reverse with `--from`.

**Text conversion boundaries.** `text-transform` does not treat every text
format as interchangeable; unimplemented pairs are rejected instead of writing
the source bytes under a new suffix. Supported pairs are: `txt`/`log`/`md`
interchange; `json` ↔ `yaml`, `json` ↔ `csv`/`tsv`, `json` ↔ `xml`,
`ini` ↔ `json`, `md` ↔ `html`, `html` → `txt`/`log`, and structured data
(`json`/`yaml`/`xml`/`csv`/`tsv`) → `txt`/`log`/`md`. Encoding targets
(`base64`/`hex`/`url`/`uu`/`a85`/`qp`/`yenc`/`xxencode`/`base32`/`base85`) are terminal: decode them first with `--from`, then
convert the contents. A plain `txt` → `json` request has no route by design —
wrap or parse the text explicitly instead.
- `md → pdf`, `txt → pdf`, `docx → txt → pdf`, `epub → txt → pdf`: A4 PDF output.
- `pdf → png / jpg / webp`: page rasterization, `-o page=N` for a later page.
- `png → jpg → webp → ico`: raster re-encoding.
- `heic → jpg`, `avif → png`, `jp2 → png`, `qoi → png`: modern image formats.
- `mp3 → wav → flac`: audio transcoding.
- `mp4 → mp3`, `mp4 → png`, `mp4 → gif`, `mp3 → png` (waveform).
- `png → mp4`: still image to a video clip.
- `folder → zip → tar.gz`: repack through a directory.
- `folder → 7z`, `folder → tar.bz2`, `folder → tar.xz`, `folder → ar/cpio`:
  additional archive targets; `ar/cpio → folder` unpacks Unix archives.
- `file → gz / bz2 / xz / lzma / lzip → file`: byte-level compression wrappers.
- `pdf → txt`, `docx → txt`, `xlsx → json`, `epub → md`, `rtf → txt`,
  `ipynb → md`, `fb2 → txt`: text/table extraction.
- `xlsx → csv`, `ods → csv`: worksheet export, `-o sheet=NAME` or a 1-based index.
- `srt → vtt → srt`: subtitle round-trip without timing loss.
- `vtt → srt`: WebVTT allows zero hours to be omitted independently on either
  side of `-->` (e.g. `59:59.500 --> 01:00:01.000`); cues crossing the
  one-hour mark are preserved and normalized to `hh:mm:ss,mmm` in SRT.
- `srt ↔ ass ↔ ssa ↔ sbv ↔ lrc`: subtitle format conversion; LRC has no end
  time, so timed outputs use the next cue start or a 3-second fallback.
- `mpl2 ↔ srt/vtt`, `scc ↔ srt/vtt`: MPL2 and CEA-608 (Scenarist SCC)
  captions.
- `png → tga / ppm / pgm / pbm`: lossless raster formats.
- `wav → ac3 / eac3 / m4b / caf / amr / wv / mka / tta`: additional audio formats.
- `mp4 → m4v / ts / m2ts / ogv / 3gp / vob / asf / f4v`: additional video containers.
- `svg → png`: rasterization via resvg-py or CairoSVG.

## Converter options

| Option | Applies to | Meaning |
| --- | --- | --- |
| `quality=N` | jpg, webp, avif, heic, PDF pages, text-to-image | Encoder quality, default 90 |
| `width=N` `height=N` `scale=N` | images, video, waveform, PDF pages, text wrapping | Resize, scale or wrap |
| `rotate=DEG` `grayscale=true` | images | Rotate or desaturate |
| `fps=N` `duration=SEC` | video, GIF, MicroDVD subtitles | Frame rate / clip length |
| `time=SEC` `start=SEC` | frame extraction, audio extraction | Seek position |
| `bitrate=VALUE` `sample_rate=N` `channels=N` | audio | Encoder settings |
| `codec=NAME` | audio | Override the codec, e.g. `alac`, `libopus` |
| `vcodec=NAME` `acodec=NAME` | video | Override video/audio codecs |
| `crf=N` `no_audio=true` | video | Quality / drop audio track |
| `charset=STRING` | image-to-ascii | Grayscale character ramp |
| `lang=CODE` | OCR | Tesseract language |
| `root=NAME` | JSON → XML | Root element name |
| `dpi=N` | image → PDF, PDF → image | Resolution; PDF pages default to 150 |
| `lossless=true` | image → PDF | Flate instead of JPEG encoding |
| `page=N` | PDF → image | Page to rasterize, default 1 |
| `sheet=NAME` | xlsx/xls/ods → csv/tsv | Worksheet name or 1-based index |
| `index=N` | ttc → ttf/otf/woff/json | 0-based face index inside a TrueType collection |
| `font_size=N` `margin=N` `leading=N` | text → image / PDF | Layout metrics |
| `font=PATH` | text → image | Force a specific TrueType font |
| `color=NAME` | audio → waveform | Waveform color, default white |
| `title=TEXT` | text → PDF | PDF metadata title |
| `binary=true` | json/yaml → plist | Emit a binary property list instead of XML |
| `table=NAME` | sqlite → json/csv | Select one table for export |

Options are passed as repeated `-o KEY=VALUE` flags. Unknown options are ignored
by converters that do not use them.

## Cross-platform notes

- `ffmpeg`, `ffprobe` and `tesseract` are resolved from `PATH`, then from
  winget/Scoop/Chocolatey/Homebrew/distro locations. Override with
  `CONVERT_ANYTHING_FFMPEG`, `CONVERT_ANYTHING_FFPROBE` or
  `CONVERT_ANYTHING_TESSERACT` (absolute path).
- Fonts are discovered from the platform font directories; a CJK-capable face is
  preferred when the text contains CJK characters. `doctor` reports the selected
  font and whether CJK rendering is available.
- `formats` marks a format with `*` when the dependency needed to read or write
  it is missing; `doctor` prints the install command for the current platform.
- CLI output is forced to UTF-8 so non-ASCII paths work in `cmd.exe` and
  PowerShell.

## Limitations

- SVG rasterization needs resvg-py (or CairoSVG); OCR needs a system Tesseract
  binary; PDF text needs pypdf; PDF page rendering needs pypdfium2; 7z needs
  py7zr; HEIC/HEIF needs pillow-heif.
- Text → PDF writes selectable Latin-1 text with the built-in Helvetica font.
  Characters outside Latin-1 (CJK, emoji) are rendered as lossless page images;
  the conversion result carries a note explaining that the text is not
  selectable.
- `pdf → txt/md` reports a `no extractable text layer` note when the PDF is
  scanned; rasterize it with `pdf → png` and use OCR for those documents.
- Without pypdfium2, `pdf → image` falls back to rendering the extracted text
  (`pdf → txt → png`); the result carries a note because the page layout is not
  preserved.
- Image → video produces a silent clip. Audio cannot come from an image or text
  source, so `png → mp3` and `txt → mp3` are rejected at routing time with a
  "silent video" reason; use an audio or video input.
- A route that compresses and then decompresses the same bytes is rejected:
  gzip/bzip2/xz cannot change a format. Decompress first, then convert.
- Office/ODF/EPUB/RTF/notebook/FB2 extraction reads text and tables only; visual
  layout, images and formulas are not preserved. RTF parsing handles common
  control words and code pages, not embedded objects. Word/Excel/PowerPoint
  97-2003 binary parsing covers text runs, worksheets and slide text, not
  formatting, embedded objects or macros.
- XPM and PSD images are input-only under Pillow; MP2/AU/MPG conversions need
  ffmpeg; `.Z` compression uses the classic Unix compress LZW format; `deb-info`
  reads the control stanza and lists data members without extracting payloads.
- COLLADA parsing supports triangle, polylist, polygon and tristrip primitives
  and ignores materials, animations and skins; AMF covers XML AMF (not binary
  AMF). IGC conversion parses headers and B-record fixes and passes through
  other records; KDL conversion keeps node structure but not comments or
  slashdash-commented nodes; logrotate CSV/TSV exports path blocks only and
  normalizes directive values; MicroDVD timing uses 25 fps unless `-o fps=N`.
- glTF conversion handles triangle primitives (mode 4) with embedded or external
  buffers and ignores materials, textures and animations; 3MF conversion reads
  and writes the core 3D model part with a single mesh resource. lzip uses a raw
  LZMA1 stream in an lzip frame; JSON5/Hjson/UBJSON parsing covers the common
  data model without comments or type metadata round-tripping. TTC extraction
  selects one face by index and BDF reads glyph bitmaps and metrics.
- CUR and FLI images are input-only under Pillow. GSM audio is restricted to
  8 kHz mono by the encoder; raw M1V/M2V elementary streams drop audio and use
  25 fps unless `-o fps=N`. JAR/APK/Wheel inspection reads manifests, metadata
  and member listings without executing or extracting package payloads.
  DocBook/PostScript extraction keeps text only, and SARIF/Gherkin CSV/TSV
  exports flatten nested results and steps. GROMACS/PQR parsing covers fixed
  atom records, HAProxy/dnsmasq round-trips preserve directive order but not
  comments, RON supports maps, structs, sequences and common scalar types, UCI
  move lists use long algebraic notation, and NPZ archives contain NumPy `.npy`
  members up to 256 MiB total.
- IM/MSP images are input-only under Pillow. G722 audio is restricted to 16 kHz
  mono by the encoder; raw H.261/H.263 elementary streams drop audio, use
  25 fps and scale to 176x144 (QCIF) unless `width`/`height` are set. ISO 9660
  and Python Egg inspection reads metadata only (volume descriptors, PKG-INFO,
  requirements and member listings) without mounting or extracting payloads;
  ODF charts export data tables only, and TestNG/NUnit reports flatten test
  cases into rows. bedGraph, MAF, GJF, sudoers/squid, journal, ARC and JWK are
  structural conversions that do not preserve comments or renderer-specific
  styling.
- Speex audio is restricted to 8 kHz mono; raw H.264/HEVC streams drop audio.
  RPM inspection reads header tags only (name, version, release, license) without
  extracting payloads. Code-quality reports flatten nested violations/spans into
  rows. GFF3/BEDPE and developer configs do not preserve comments on round-trip,
  Kubernetes manifests are read/written structurally, and PlantUML keeps only
  participant/relation statements (not layout or styling).
- `spx` requires an ffmpeg build with the `libspeex` encoder; capability pairs
  are probed at runtime and `spx` disappears when the encoder is missing (notably
  some macOS Homebrew builds). InChI is input only: no InChI is generated from
  structures. OpenAPI, GraphQL SDL, CITATION.cff, OBO, phyloXML and PBN exports
  are structural and do not preserve comments or formatting; PHP serialize
  objects are represented as `{"__php_class__": ..., "properties": {...}}`, and
  netstring payloads are decoded as UTF-8 with replacement.
- InChIKey, WSDL, Sysmon XML, FontForge SFD, compact JWE and OpenOffice 1.x
  StarWriter SXW are input only and extracted as structural records: InChIKey
  splits the 27-character hash into connectivity and stereochemistry blocks;
  WSDL collects services, ports and operations; Sysmon keeps EventID, channel,
  computer, time and event-data fields; SFD reports font metadata and glyph
  metrics; JWE exposes the protected header and segment byte sizes without
  decrypting; SXW reads `content.xml`/`meta.xml` paragraphs and title/creator
  metadata from the zip container. SQL dump parsing handles `INSERT INTO`
  statements with explicit column lists and ignores DDL, `CREATE TABLE` and
  comments; GeoJSONL requires one JSON feature object per non-empty line;
  yEnc and XXencode are text encoding wrappers whose decoded payload is UTF-8
  with replacement, and mailmap/CODEOWNERS/dockerignore/Netplan/Caddyfile
  round-trips are structural and drop comments or formatting.
- Protocol Buffers, Thrift IDL, Sieve, XML-RPC, SSE, GLB, pickle, PCF, WOFF2,
  PKCS#10 CSR, OpenPGP armor and JATS are input only and extracted structurally:
  pickle is disassembled with `pickletools` and never unpickled or executed;
  WOFF2 reads the 48-byte header only (compressed table data is not decoded);
  CSR validates DER subject/algorithms/key size but does not verify signatures;
  OpenPGP armor lists packet tags and byte sizes without decrypting or verifying;
  WKB supports ISO/EWKB 2D/Z/M/SRID Point, LineString, Polygon, Multi* and
  GeometryCollection; GeoHash round-trips preserve precision via GeoJSON
  `properties.geohash` or `--options precision=N`; Base32/Base85 encode UTF-8
  text and decode with replacement, and HOCON/JSON-RPC/JSON-LD/MPD round-trips
  are structural and drop comments or formatting.
- FITS, DCX, GBR and ABIF are input-only under Pillow/struct; BLP output is
  limited to P mode. AGP, PSL, AB1, BAI2, NACHA, PKCS#7/CMS, CRL, PSF, PFB,
  passwd and Windows Event Log are input-only and extracted structurally:
  PKCS#7/CMS and CRL expose headers, OIDs and revoked serials without verifying
  signatures or decrypting content; AB1 reads called bases and quality from
  ABIF directory entries; PSF renders glyph bitmaps to PNG from PSF1/PSF2
  tables; PFB reads ASCII segment metadata without interpreting Type 1
  charstrings; Windows Event Log parses XML/EVTX exports (not binary `.evtx`).
  Djot, os-release, Procfile, JSPF and CycloneDX round-trips are structural and
  do not preserve comments or formatting.
- X12, EDIFACT, HL7, XBRL, TaskPaper, htpasswd, group, iptables, dmesg, strace,
  vw, AXT, chain, PFA and POSCAR are input-only and extracted structurally:
  X12 relies on the fixed-width ISA envelope to locate the segment terminator;
  EDIFACT release characters are honored but escape sequences are kept literal;
  XBRL collects facts and contexts without validating taxonomies; POSCAR parses
  fixed-order VASP headers (old-format files without the species line keep
  unnamed species); GeoPackage inspection reads metadata tables without
  decoding geometry blobs. Gemtext, os-release, sources.list, requirements and
  exports round-trips are structural and drop comments or formatting.
- Binary container formats (exe, elf, macho, wasm, class, lnk, dcm, swf, jxl,
  xcf, dta, dmg, cab, dxf) are input-only metadata readers: they never
  repackage or execute the input. DICOM parsing covers the file meta group
  (0002,xxxx); Stata DTA covers releases 113-118 (older releases are
  rejected with guidance); LZMA-compressed SWF bodies are reported but not
  decoded; Mach-O parsing handles fat binaries plus 32/64-bit headers.
- Round-19 readers are structural and input-only: Avro, Parquet, SAS7BDAT,
  SPSS .sav, BAM, IPFIX, sFlow, MIDI, Radiance HDR, KTX2, Aseprite, LZ4,
  CHM, LAS, PCD, DEX and DjVu inspect headers/directories without decoding
  compressed blocks, observations, scanlines or image payloads; Parquet uses
  a minimal Thrift Compact footer reader for schema/row-group metadata;
  Shapefile handles 2D Point/MultiPoint/PolyLine/Polygon records (Z/M values
  are ignored) and reads geometry alone without .dbf attributes.
- Round-20 readers are structural and input-only: HDF5 superblock, MAT v5
  elements, R serialized streams, NetCDF classic headers, DuckDB/Arrow/ORC
  headers, Python .pyc headers, RAR/Snappy chunks, VHD/VHDX/QCOW2 headers,
  PKCS#12 OIDs, STEP/IGES entity counts, Blender file blocks and OpenEXR
  attributes report metadata without decoding payloads or geometry; PKCS#12
  inspection requires no passphrase and never decrypts keys or certificates.
- Byte-level gzip routes are deliberately expensive so the router will not use
  them as a shortcut between media domains.
- Application formats are structural conversions: iCalendar/vCard styling,
  GPX extensions, mail client metadata and SQLite indexes/constraints are not
  preserved. SQLite export reads at most 10,000 rows per table; email and mbox
  extraction keeps headers and the first plain-text (or stripped HTML) body.
- SubViewer and SAMI cues use the next cue start (or a 3-second fallback) when
  the source has no explicit end time; SAMI `&nbsp;` markers close a cue.
  MPL2 uses 0.1-second ticks and `|` as a line break; SCC/CEA-608 decoding
  handles RCL/ENM/EDM/EOC/CR/BS control pairs and the basic character set,
  ignoring positioning/PAC codes; SCC output is uppercase and uses
  RCL/ENM/EOC/EDM pairs.
- KML/GeoJSON conversion normalizes geometries to their first coordinate;
  KML output always emits a Point for each row. Arc attributes, styles and
  non-Point GeoJSON geometries are not round-tripped losslessly.
- Feed/JUnit/HAR extraction keeps the fields listed in the converter table;
  feed bodies are HTML-stripped and HAR output summarizes requests rather than
  preserving the full archive (use `har → json` for an intact copy).
- Graphviz DOT parsing recognizes simple `a -> b` edges and quoted or bare
  node identifiers with `label=` attributes; layout and styling are dropped.
- FASTA/GenBank sequences are uppercased and wrapped at 60 characters on
  output; FASTA has no quality scores, so `fasta → fastq` synthesizes `I` and
  records a warning. BED→GFF shifts 0-based starts to 1-based and GFF→BED
  reverses it; only the standard BED/GFF columns are round-tripped.
- QIF/OFX conversion keeps date, amount, payee and memo; OFX `TRNTYPE` is stored
  as `transactionType`, not as a QIF account type. QIF output defaults to
  `!Type:Bank`. Splits, categories and account balances are not preserved.
- Mermaid↔DOT covers flowchart/graph edges and `rankdir`; sequence, class and
  state diagrams are detected but reduced to their edge list. RST/Org↔Markdown
  conversion is structural (headings, emphasis, fenced code), not a full
  reStructuredText or Org parser.
- Syslog keeps RFC 3164/5424 priority, facility, severity, host, tag and PID;
  messages without a `<PRI>` marker are preserved as plain text. Access logs
  parse the Apache/Nginx combined format; hosts files keep address + names.
- ARFF keeps relation, attribute declarations and `@DATA` rows (`?` maps to
  null); numeric CSV/TSV data infers REAL attributes. LIBSVM stores sparse
  `index:value` features; features are flattened to `f<index>` columns for
  tabular output.
- Mesh converters handle ASCII OBJ/PLY/STL and OFF only (binary STL/PLY are
  rejected). Meshes normalize to vertices + face index lists; normals, UVs,
  materials and PLY extra properties are not preserved. STL requires triangle
  faces. Use `mesh → csv` for a `kind,a,b,c` row per vertex/face.
- Unified diffs keep file headers, hunk ranges and line marks; extended headers
  (`index`, `new file`, `diff`) are dropped. Round-trip preserves the hunks.
- BibTeX and RIS share a `type`/`key`/`fields` entry model; comments, `@string`
  macros and non-standard fields are normalized or dropped, and RIS records have
  no citation key so a key is generated when writing BibTeX. CSL JSON,
  MEDLINE/NBIB, EndNote and MODS use the same entry model: MODS keeps title,
  names, genre, dates, identifiers, host container, abstract and subjects;
  NBIB keeps PMID, title, authors, journal, date, volume/issue/pages, DOI,
  abstract, language and MeSH terms; EndNote keeps `%0`–`%X` fields.
  Binary codecs map
  byte strings through `{"$bytes": "<base64>"}` in JSON; non-string map keys
  become strings, and BSON datetime/decimal128 values are reduced to integers or
  rejected.
- PDB conversion keeps ATOM/HETATM coordinates, residue, chain, occupancy and
  B-factor; headers, models, CONECT records and secondary structure are dropped.
  SAM keeps the 11 mandatory columns plus optional tag strings and ignores
  header lines. Newick keeps node names, branch lengths and topology; comments
  and support values without names are dropped.
- Crontab conversion models user crontabs (5 schedule fields + command) and
  `@macro` jobs plus environment assignments; comments are dropped and system
  crontabs with a user column are not distinguished. fstab requires
  device/mountpoint/fstype/options and pads missing dump/pass fields. LDIF
  keeps `dn` and multi-valued attributes; URL-valued attributes are rejected.
  `.desktop` conversion keeps section/key/value text and requires
  `[Desktop Entry]`.
- AsciiDoc, MediaWiki and LaTeX conversion is structural (headings, emphasis,
  lists, links, code blocks); templates, macros, tables and arbitrary LaTeX
  packages are not interpreted. Prometheus keeps HELP/TYPE metadata, labels,
  values and timestamps; exemplars and histograms are stored as samples. PCAP
  decoding summarizes classic libpcap packets (Ethernet/raw IP, IPv4/IPv6,
  TCP/UDP/ICMP, ARP) and does not preserve payload bytes; pcapng is not parsed.
- MT940 conversion keeps statement reference/account, transaction dates,
  signed amounts, type, reference and `:86:` details; balances are synthesized
  when writing. SDF supports V2000 only (V3000 is rejected) and keeps title,
  atoms, bonds and `> <FIELD>` data fields. OSM conversion handles nodes, ways
  and relations; ways become LineStrings in GeoJSON, and relation geometry is
  preserved only in JSON/OSM output.
- JSONC/JSON5 parsing accepts comments, trailing commas, single-quoted strings
  and unquoted keys, then emits standard JSON; `Infinity`/`NaN` values are
  rejected. pbtxt conversion is schema-less: repeated fields become JSON arrays
  when a field name occurs more than once, and `null` cannot be represented.
- systemd units keep section/key/value text and repeated keys as arrays; empty
  assignments are stored as empty strings. SSH config keeps `Host`/`Match`
  blocks and repeated options as arrays; comments are dropped. DNS zones parse
  common record types (A/AAAA/CNAME/MX/NS/PTR/TXT/SOA/SRV/CAA), expand `$ORIGIN`
  and `$TTL`, and drop comments; `$INCLUDE` is rejected.
- logfmt values stay strings (quotes are removed) and CSV output drops empty
  cells. InfluxDB line protocol preserves measurement, tags, typed fields and
  integer timestamps; CSV flattening uses `tag:`/`field:` columns and cannot
  distinguish a numeric string from a number.
- Ledger journals keep transaction date/status/payee and posting
  account/amount/commodity; comments, metadata and price annotations are
  dropped, and CSV rows carry a transaction index for grouping. CAMT parsing
  keeps one row per `Ntry` with amount, currency, direction, booking date,
  reference, remittance text and creditor/debtor name; nested transaction
  details are flattened.
- GTF keeps the nine columns with quoted `key "value"` attributes; GFF
  attributes use `key=value` when converting between them. XYZ keeps multiple
  frames as separate molecules with a title line and atom coordinates.
- PGN keeps tag pairs, SAN move tokens and the result; comments, variations and
  NAGs are dropped. SGF keeps root properties and the main move sequence;
  nested variations are skipped.
- TCX extracts trackpoints (time, position, altitude, distance, heart rate,
  cadence) and flattens activities into rows; lap summaries and non-trackpoint
  data are dropped. NMEA validates checksums, preserves raw fields and decodes
  GGA/RMC coordinates. OPML preserves nested outlines and attributes; CSV
  flattening stores depth and drops the document title.
- G-code keeps commands, letter parameters and comments; comments become
  standalone rows and non-`G`/`M`/`T` lines are rejected.
- MHTML extracts the primary HTML (or plain-text) part to HTML/Markdown/text and
  lists all MIME parts in JSON; it does not rewrite resources. WARC keeps record
  headers and base64 bodies for round-trip; only classic `WARC/1.x` records with
  `Content-Length` are parsed.
- BBCode conversion covers common formatting, links, images, lists, quotes and
  code blocks; nested or malformed tags are not validated. roff conversion
  handles `.TH`/`.SH`/`.SS`, paragraph and font macros, `.nf`/`.fi` code blocks
  and common escapes; arbitrary roff requests and macro packages are ignored.
- Windows Registry `.reg` conversion keeps key sections, default (`@`) and named
  values with types `sz`, `expand_sz`, `multi_sz`, `dword`, `qword` and `hex`;
  comments are dropped and unknown `hex(N)` subtypes become plain `hex`.
- PEM/DER conversion keeps PEM labels, optional legacy headers and base64 DER in
  JSON; `pem → der` requires exactly one block, while `der → pem` defaults to
  `CERTIFICATE` unless `-o label=...` is supplied.
- StatsD keeps metric name, value, type (`c`/`g`/`ms`/`h`/`s`), sample rate,
  tags and gauge relative (`+`/`-`) markers; CSV drops empty cells. Graphite
  keeps metric path, float value and optional timestamp. CEF keeps the seven
  header fields and key=value extension (quotes and escapes normalized); LTSV
  keeps label:value pairs per line. PCAPNG parses section/interface/enhanced/
  simple/obsolete packet blocks with `if_tsresol` timestamps and reuses the
  PCAP packet decoder; pcapng output is not written.
- FIX parsing accepts SOH or pipe delimiters, keeps tag→value fields (repeated
  tags become arrays) and reports `checksum_ok`/`length_ok`; writing recomputes
  tag 9 and tag 10. Beancount conversion keeps transactions (flag, payee,
  narration, postings) and drops options, open/close/price/balance directives,
  comments and tags/links.
- MOL2 keeps named atoms (element, type, substructure, charge) and bond orders
  (numeric or `ar`/`am`); substructure sections are dropped. Clustal and
  Stockholm keep aligned sequences and pad shorter rows with `-`; Stockholm JSON
  also keeps `#=GF`/`#=GS`/`#=GC` annotations, while CSV output keeps only
  sequences.
- Textile, Creole and POD conversion is structural (headings, emphasis, links,
  lists, code blocks); complex tables, macros and formatting beyond common
  inline codes are dropped. POD stops at `=cut` and skips `=begin` blocks.
- M3U/PLS keep duration, title and path and share a JSON/CSV entry model;
  XSPF keeps playlist title and track location/title/duration/creator (CSV drops
  the playlist title); CUE keeps album metadata, file name/type and track
  number/title/performer/INDEX 00/01, while REM lines other than GENRE are
  dropped. ASX and WPL keep playlist title, entry title, path and duration;
  ASX durations use `hh:mm:ss.mmm`, and WPL reads `<media>` entries with
  Windows paths preserved verbatim.
- X resources, Dockerfiles, pkg-config files, WireGuard configs, error logs,
  W3C extended logs, NetFlow v5 exports, nmap XML, NumPy `.npy`, WIG, PHYLIP,
  CML, S-expressions, bencode, JWT, RDoc, SPDX, gettext PO and GEDCOM are
  parsed structurally: Dockerfiles merge line continuations; pkg-config and
  WireGuard reject duplicate keys; error logs recognize Apache/Nginx formats;
  NetFlow accepts v5 only; `.npy` supports numeric and boolean dtypes (no
  structured or object arrays); PHYLIP handles sequential and interleaved
  blocks; CML keeps atoms and bonds (no spectra or properties); S-expressions
  map `nil`/`#t`/`#f` and numbers; bencode requires sorted keys and maps
  non-UTF-8 bytes through `{"$bytes": ...}`; JWT conversion is structural
  (signatures are preserved but not verified); RDoc conversion covers common
  headings, lists, inline codes and links; SPDX keeps tag-value stanzas with
  `<text>` blocks; gettext PO keeps entries, plural forms and comments while
  skipping obsolete `#~` entries; GEDCOM keeps the node tree and rejects
  level jumps.
- HCL, nginx, Apache httpd, git config, Makefile, Debian control, netrc,
  resolv.conf and sysctl are parsed structurally: HCL keeps attributes and
  blocks (expressions such as `var.ami` stay as strings); nginx and Apache
  preserve directive arguments and nested blocks; Makefiles keep variable
  operators and tab-indented recipes; Debian control joins continuation
  lines and rejects duplicate fields; resolv.conf accepts nameserver,
  search, domain, options and sortlist directives; sysctl quotes values
  containing whitespace. OpenSSH public keys and known_hosts entries report
  the key type, decoded bit size and markers (`@cert-authority`, `@revoked`)
  without verifying key material. LEEF supports v1.x and v2.x with custom
  delimiters and escapes; Zeek keeps the `#fields`/`#types` schema and record
  values as strings; Snort/Suricata alerts require the fast-alert format with
  optional classification and IPv6 endpoints. NEXUS handles DNA/protein
  matrices (sequential or interleaved, no tree blocks); mmCIF keeps data
  blocks, tag-value items and `loop_` tables (no full PDBx dictionary
  validation); SMILES validates the character set and bracket balance but
  does not parse chemistry; EDN maps sets to `{"$set": [...]}` and tagged
  values to `{"$tag": ..., "value": ...}`; GML requires a `graph` block and
  maps repeated keys to lists; N-Triples handles IRIs, blank nodes and
  literals with language tags or datatypes; N-Quads adds an optional graph
  term; Turtle parsing supports `@prefix`/`@base`, `a`, `;`/`,` lists,
  blank-node `[...]` and typed/language literals, while Turtle output uses the
  N-Triples subset (no prefixes).
- MOBI/AZW3 reading supports uncompressed and PalmDOC text records only
  (encrypted books are rejected); HTML markup is stripped and DRM-protected
  files are not supported. EMLX keeps headers, plain-text/HTML body and
  attachment names/sizes, not attachment payloads. ABW extraction collects
  `<p>`/`<h>` paragraphs, optionally from gzip-compressed files; tables,
  images and styles are dropped.
- WOFF conversion supports WOFF 1.0 only; TTF/OTF tables are repackaged
  without editing glyph outlines, and metadata comes from the `name`, `head`,
  `maxp` and `OS/2` tables. WOFF files with CFF outlines must be converted to
  OTF and TrueType-outline files to TTF.
- PAF keeps the 12 mandatory columns plus optional tags; GFA reads H/S/L/P/C
  lines and writes H/S/L/P lines (C lines are dropped on output); EMBL keeps
  ID, description, organism and sequence, dropping feature tables and
  references.
- Office variants reuse the OOXML readers: DOTM/XLTM/XLAM/POTM/PPSX/PPSM are
  distinguished by `[Content_Types].xml` (falling back to package markers).
  Flat ODF, WordprocessingML and SpreadsheetML extraction reads text and
  worksheets only; XPS `Glyphs` and OFD `TextCode` runs are joined per page
  without preserving layout. SYLK and DIF preserve cell strings and numbers
  (single sheet; formulas are dropped); DBF reads/writes dBASE III fields with
  UTF-8 text and infers `C`/`N` columns on write (deleted records are skipped);
  Gnumeric keeps sheets, cell values and cached formula results, not styles.
  VSDX extraction reports shapes, text, cells and connectors without geometry
  rendering; draw.io supports compressed `diagram` payloads and cell
  values/geometry (styles are preserved as strings, not interpreted); Outlook
  MSG reads top-level properties and attachment names/sizes, not attachment
  bodies, recipient objects or RTF-compressed bodies.
- Python 3.10 needs the `tomli` package for TOML reads; Python 3.11+ uses
  the standard-library `tomllib`.
- Cross-domain conversions can be lossy; the CLI reports the chain used.
