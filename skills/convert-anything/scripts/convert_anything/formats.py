"""Format vocabulary, aliases, grouping and lightweight content sniffing."""

from __future__ import annotations

import base64
import gzip
import json
import re
import zipfile
from pathlib import Path

from .alias_data import EXTENSION_ALIASES

# Canonical names are lowercase, without a leading dot.
# EXTENSION_ALIASES holds 2,083 alias tokens; together with canonical names the
# engine recognizes 2,089 input format names (real-world extensions, codec names,
# MIME-ish tokens and ffmpeg container names). The small core map overrides any
# collision so the canonical routing vocabulary stays authoritative.
_CORE_ALIASES: dict[str, str] = {
    "jpeg": "jpg",
    "tif": "tiff",
    "htm": "html",
    "yml": "yaml",
    "mpeg": "mp4",
    "aif": "aiff",
    "tgz": "tar.gz",
}
ALIASES: dict[str, str] = {**EXTENSION_ALIASES, **_CORE_ALIASES}

GROUPS: dict[str, set[str]] = {
    "text": {
        "txt", "md", "html", "xml", "json", "jsonc", "csv", "tsv", "yaml",
        "base64", "hex", "url", "uu", "a85", "qp", "yenc", "xxencode",
        "base32", "base85",
        "log", "ini", "jsonl", "toml", "plist", "properties",
    },
    "image": {
        "png", "jpg", "webp", "bmp", "gif", "tiff", "ico", "svg", "pdf",
        "ppm", "pgm", "pbm", "tga", "jp2", "qoi", "pcx", "sgi", "dds",
        "icns", "avif", "heic", "eps", "xbm", "xpm", "psd", "cur", "fli", "im", "msp",
        "fits", "dcx", "blp", "gbr", "hdr", "ktx2", "ase", "exr",
    },
    "audio": {
        "mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff",
        "ac3", "eac3", "m4b", "caf", "amr", "wv", "mka", "tta",
        "mp2", "au", "gsm", "voc", "alac", "g722", "spx", "mid",
    },
    "video": {
        "mp4", "mkv", "webm", "avi", "mov", "flv", "wmv",
        "m4v", "ts", "ogv", "3gp", "vob", "m2ts", "asf", "f4v", "mpg", "m1v", "m2v", "h261", "h263", "h264", "hevc",
    },
    "archive": {
        "zip", "tar", "tar.gz", "tar.bz2", "tar.xz", "7z", "gz", "bz2",
        "xz", "zst", "br", "ar", "cpio", "lzma", "lzip", "z", "deb", "jar", "apk", "whl", "iso", "egg", "rpm",
        "cab", "dmg", "lz4", "chm", "rar", "sz", "vhd", "qcow2",
    },
    "binary": {
        "exe", "elf", "macho", "wasm", "class", "lnk", "dcm", "swf", "jxl", "xcf", "dta", "dex", "pyc",
    },
    "document": {
        "docx", "docm", "dotx", "dotm", "xlsx", "xlsm", "xltx", "xltm", "xlam",
        "pptx", "pptm", "potx", "potm", "ppsx", "ppsm", "odt", "ods", "odp",
        "fodt", "fods", "fodp", "wordml", "spreadsheetml", "xps", "ofd",
        "sylk", "dif", "dbf", "gnumeric", "vsdx", "drawio", "msg",
        "mobi", "azw3", "emlx", "abw", "doc", "xls", "ppt",
        "odg", "fodg", "ott", "ots", "otp", "docbook", "ps", "odc", "odm",
        "epub", "rtf", "ipynb", "fb2", "sqlite", "eml", "mbox", "ics", "vcf", "sxw", "jats", "djvu",
    },
    "subtitle": {"srt", "vtt", "ass", "ssa", "sbv", "lrc", "ttml", "sub", "smi", "scc", "mpl2", "usf", "microdvd"},
    "structured": {
        "rss", "atom", "sitemap", "opml", "har", "junit", "dot", "dotenv",
        "mermaid", "qif", "ofx", "patch", "mt940", "ledger", "camt",
        "beancount", "fix", "po", "spdx", "gedcom", "debcontrol", "tap", "sarif", "cucumber", "openapi", "graphql", "jsonschema", "wsdl", "testng", "nunit", "cobertura", "trx", "xunit", "checkstyle", "pmd", "lcov", "clover",
        "proto", "thrift", "jsonrpc", "xmlrpc", "sse", "jsonld", "cyclonedx",
        "bai2", "nacha", "x12", "edifact", "hl7", "xbrl", "taskpaper",
        "pom", "topojson", "urlfile", "strings", "webloc",
        "avro", "parquet", "sas7bdat", "sav",
        "hdf5", "mat", "rdata", "netcdf", "duckdb", "arrow", "orc", "mzml",
    },
    "bio": {"fasta", "fastq", "bed", "gff", "gtf", "genbank", "pdb", "sam", "newick", "clustal", "stockholm", "phylip", "wig", "nexus", "mmcif", "paf", "gfa", "embl", "bedgraph", "maf", "gff3", "bedpe", "obo", "phyloxml", "ped", "bim", "agp", "psl", "ab1", "axt", "chain", "bam"},
    "markup": {"rst", "org", "adoc", "mediawiki", "tex", "bbcode", "man", "textile", "creole", "pod", "rdoc", "plantuml", "djot", "gemtext"},
    "ops": {"syslog", "accesslog", "hosts", "errorlog", "w3clog", "netflow", "nmap", "zeek", "snort"},
    "ml": {"arff", "libsvm", "npy", "npz", "vw"},
    "mesh": {"obj", "stl", "ply", "off", "gcode", "3mf", "gltf", "dae", "amf", "glb", "dxf", "las", "pcd", "step", "iges", "blend"},
    "geospatial": {"gpx", "kml", "geojson", "wkt", "osm", "tcx", "nmea", "igc", "geojsonl", "wkb", "geohash", "gpkg", "shp", "kmz"},
    "citation": {"bib", "ris", "csljson", "nbib", "endnote", "mods", "cff"},
    "serialization": {"cbor", "msgpack", "bson", "pbtxt", "sexp", "bencode", "edn", "gml", "ntriples", "nquads", "turtle", "json5", "hjson", "ubjson", "kdl", "ron", "phpserialize", "netstring", "sqldump", "pickle"},
    "config": {"crontab", "fstab", "ldif", "desktop", "systemd", "sshconfig", "dns", "reg", "xresources", "dockerfile", "pkgconfig", "wireguard", "robots", "hcl", "nginx", "apacheconf", "gitconfig", "makefile", "netrc", "resolv", "sysctl", "logrotate", "haproxy", "dnsmasq", "sudoers", "squid", "gitignore", "npmrc", "cmake", "k8s", "editorconfig", "gitattributes", "gitmodules", "interfaces", "mailmap", "codeowners", "dockerignore", "netplan", "caddy", "hocon", "sieve", "passwd", "osrelease", "procfile", "htpasswd", "group", "sourceslist", "requirements", "exports", "iptables", "htaccess", "nftables", "rego", "ninja"},
    "telemetry": {"prometheus", "pcap", "logfmt", "influx", "statsd", "graphite", "cef", "ltsv", "pcapng", "leef", "journal", "otel", "gelf", "audit", "loki", "ecs", "sysmon", "winlog", "dmesg", "strace", "ipfix", "sflow"},
    "chemistry": {"sdf", "xyz", "mol2", "cml", "smiles", "mol", "pdbqt", "gro", "pqr", "gjf", "inchi", "inchikey", "poscar"},
    "games": {"pgn", "sgf", "fen", "epd", "uci", "pbn", "perft"},
    "webarchive": {"mhtml", "warc", "arc", "http"},
    "crypto": {"pem", "der", "jwt", "sshpubkey", "knownhosts", "jwk", "jwe", "csr", "pgp", "pkcs7", "crl", "p12"},
    "playlist": {"m3u", "pls", "xspf", "cue", "asx", "wpl", "smil", "b4s", "mpd", "jspf"},
    "font": {"ttf", "otf", "woff", "ttc", "bdf", "afm", "sfd", "pcf", "woff2", "psf", "pfb", "pfa"},
}

ALL_FORMATS: frozenset[str] = frozenset(
    fmt for formats in GROUPS.values() for fmt in formats
) | {"dir"}

GROUP_OF: dict[str, str] = {
    fmt: group for group, formats in GROUPS.items() for fmt in formats
}
GROUP_OF["dir"] = "archive"

ENGINE_BY_GROUP: dict[str, str] = {
    "text": "Python standard library (tomllib/tomli for TOML reads; uu, XXencode, yEnc, ASCII85, Base32, Base85 and quoted-printable codecs)",
    "image": "Pillow (CUR/FLI/FITS/DCX/GBR input-only; IM/MSP/BLP raster codecs) / pypdfium2 / ffmpeg; Radiance HDR, KTX2, Aseprite and OpenEXR header readers",
    "audio": "ffmpeg (ALAC, G.722 and Speex codecs) / Standard MIDI File parser",
    "video": "ffmpeg (H.261/H.263/H.264/HEVC elementary streams)",
    "archive": "Python standard library (ar/cpio/LZMA/lzip/LZW compress/deb, JAR/APK/Wheel/Egg packages, ISO 9660 and RPM metadata, CAB, DMG/UDIF, LZ4, CHM, RAR, Snappy framed, VHD/VHDX and QCOW2 metadata) / zstandard / brotli / py7zr",
    "binary": "Python standard library (PE/COFF, ELF, Mach-O, Java class, WebAssembly, Windows ShellLink, DICOM, SWF, JPEG XL, XCF, Stata DTA, Android DEX and Python .pyc header parsers)",
    "document": (
        "Python standard library (OOXML / ODF / flat ODF / ODF templates and graphics / WordprocessingML / "
        "SpreadsheetML / XPS / OFD / SYLK / DIF / DBF / Gnumeric / Visio / "
        "draw.io / Outlook MSG / Word-Excel-PowerPoint 97-2003 / MOBI / AZW3 / "
        "EMLX / AbiWord / EPUB / RTF / notebook / sqlite3 / email / mailbox / DocBook / PostScript / ODF charts, master documents, StarWriter SXW, JATS article XML and DjVu documents)"
    ),
    "subtitle": "Python standard library (subtitle, MicroDVD, MPL2, USF and SCC/CEA-608 codecs)",
    "geospatial": "Python standard library (xml.etree / json / IGC / newline-delimited GeoJSON / WKB / GeoHash / ESRI Shapefile parsers / zipfile for KMZ / sqlite3 for GeoPackage inspection)",
    "structured": "Python standard library (xml.etree / json / TAP / SARIF / Gherkin / OpenAPI / GraphQL / JSON Schema / WSDL / TestNG / NUnit / Cobertura / TRX / xUnit / Checkstyle / PMD / LCOV / Clover / protobuf / Thrift / JSON-RPC / XML-RPC / SSE / JSON-LD / CycloneDX SBOM / BAI2 / NACHA / EDI X12 / EDIFACT / HL7 v2 / XBRL / TaskPaper / TopoJSON / Maven POM / Windows InternetShortcut / Apple .strings / .webloc property list / Avro / Parquet / SAS7BDAT / SPSS .sav / HDF5 / MAT / RData / NetCDF / DuckDB / Arrow / ORC / mzML / config, control-file and localization parsers)",
    "bio": "Python standard library (sequence, feature, alignment, PAF, GFA, EMBL, PHYLIP, WIG, bedGraph, GFF3, BEDPE, MAF, mmCIF, OBO, phyloXML, PLINK PED/BIM, NCBI AGP, BLAT PSL, ABI/ABIF chromatogram, UCSC AXT/chain and BAM header parsers)",
    "markup": "Python standard library (lightweight markup, Djot, Gemtext, roff, RDoc, POD and PlantUML parsers)",
    "ops": "Python standard library (log, host, W3C, NetFlow, Nmap, Zeek and Snort parsers)",
    "ml": "Python standard library (ARFF, LIBSVM, Vowpal Wabbit, NumPy array and NPZ archive parsers)",
    "mesh": "Python standard library (OBJ/STL/PLY/OFF, 3MF, glTF, binary glTF, COLLADA, AMF, G-code, AutoCAD DXF, LAS, PCD, STEP, IGES and Blender parsers)",
    "citation": "Python standard library (BibTeX, RIS, CSL JSON, MEDLINE, EndNote, MODS and CITATION.cff parsers)",
    "serialization": "Python standard library (CBOR, MessagePack, BSON, pbtxt, S-expression, bencode, EDN, GML, N-Triples, N-Quads, Turtle, JSON5, Hjson, UBJSON, KDL, RON, PHP serialize, netstring, SQL dump and pickle opcode disassembler)",
    "config": "Python standard library (configuration, registry, Xresources, Dockerfile, pkg-config, WireGuard, robots, HCL, nginx, Apache, .htaccess, nftables, Caddy, HAProxy, dnsmasq, sudoers, squid, gitignore, npmrc, CMake, Kubernetes manifests, EditorConfig, gitattributes, gitmodules, Debian interfaces, apt sources, pip requirements, htpasswd, git mailmap, CODEOWNERS, dockerignore, Netplan, HOCON, Sieve, gitconfig, Makefile, logrotate, netrc, resolv.conf, sysctl, passwd, group, os-release, Procfile, NFS exports, iptables-save, nftables, Rego and Ninja build parsers)",
    "telemetry": "Python standard library (Prometheus, StatsD, Graphite, logfmt, LTSV, CEF, LEEF, InfluxDB, systemd journal, OpenTelemetry, GELF, Linux audit, Loki, ECS, Sysmon, Windows Event Log, dmesg, strace, IPFIX and sFlow parsers)",
    "chemistry": "Python standard library (MDL V2000 MOL/SDF, XYZ, MOL2, CML, SMILES, InChI, InChIKey, PDBQT, GROMACS, PQR, Gaussian input and VASP POSCAR parsers)",
    "games": "Python standard library (chess PGN, FEN/EPD, UCI move lists, perft counts, Go SGF and bridge PBN parsers)",
    "webarchive": "Python standard library (MIME, ARC, WARC and raw HTTP message parsers)",
    "crypto": "Python standard library (PEM, DER, JWT, JWE, JWK, PKCS#10 CSR, PKCS#7/CMS, PKCS#12, PEM CRL, OpenPGP armor, OpenSSH public key and known_hosts codecs)",
    "playlist": "Python standard library (playlist, ASX, WPL, SMIL, B4S, MPD, JSPF and cue-sheet parsers)",
    "font": "Python standard library (SFNT/TrueType, OpenType, WOFF, WOFF2, TTC, BDF, PCF, PSF, Type 1 PFB/PFA, AFM and FontForge SFD readers/writers)",
}

_MAGIC: list[tuple[bytes, str]] = [
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"ttcf", "ttc"),
    (b"\x00\x01\x00\x00", "ttf"),
    (b"OTTO", "otf"),
    (b"wOFF", "woff"),
    (b"wOF2", "woff2"),
    (b"glTF", "glb"),
    (b"pcf\x01", "pcf"),
    (b"\x01fcp", "pcf"),
    (b"\x80\x02", "pickle"),
    (b"\x80\x03", "pickle"),
    (b"\x80\x04", "pickle"),
    (b"\x80\x05", "pickle"),
    (b"8BPS", "psd"),
    (b"%!PS", "ps"),
    (b"Creative Voice File", "voc"),
    (b".snd", "au"),
    (b"\x1f\x9d", "z"),
    (b"!<arch>\n", "ar"),
    (b"070701", "cpio"),
    (b"070702", "cpio"),
    (b"070707", "cpio"),
    (b"LZIP", "lzip"),
    (b"\x93NUMPY", "npy"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
    (b"%PDF", "pdf"),
    (b"PK\x03\x04", "zip"),
    (b"RIFF", "wav"),  # refined below
    (b"ID3", "mp3"),
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
    (b"\x1a\x45\xdf\xa3", "mkv"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"\x1f\x8b", "gz"),
    (b"BZh", "bz2"),
    (b"\xfd7zXZ\x00", "xz"),
    (b"\x28\xb5\x2f\xfd", "zst"),  # Zstandard frame magic
    (b"SQLite format 3\x00", "sqlite"),
    (b"bplist00", "plist"),  # Apple binary property list
    (b"\x00\x00\x00\x0cjP  \r\n\x87\n", "jp2"),
    (b"qoif", "qoi"),
    (b"DDS ", "dds"),
    (b"icns", "icns"),
    (b"TTA1", "tta"),
    (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "asf"),
    (b"\x0a\x0d\x0d\x0a", "pcapng"),
    (b"\xd4\xc3\xb2\xa1", "pcap"),
    (b"\xa1\xb2\xc3\xd4", "pcap"),
    (b"\x4d\x3c\xb2\xa1", "pcap"),
    (b"\xa1\xb2\x3c\x4d", "pcap"),
    (b"\xed\xab\xee\xdb", "rpm"),  # RPM lead magic
    (b"BLP1", "blp"),
    (b"BLP2", "blp"),
    (b"\xb1\x68\xde\x3a", "dcx"),
    (b"ABIF", "ab1"),
    (b"\x36\x04", "psf"),
    (b"\x72\xb5\x4a\x86", "psf"),
    (b"\x80\x01", "pfb"),  # refined below
    (b"SIMPLE  =", "fits"),
    # Round 18 binary containers (metadata inspection, input only).
    (b"\x7fELF", "elf"),
    (b"MSCF", "cab"),
    (b"\x00asm", "wasm"),  # refined below (version must be nonzero)
    (b"\xca\xfe\xba\xbe", "class"),  # refined below (shared with fat Mach-O)
    (b"\xfe\xed\xfa\xce", "macho"),  # Mach-O 32-bit big-endian
    (b"\xfe\xed\xfa\xcf", "macho"),  # Mach-O 64-bit big-endian
    (b"\xce\xfa\xed\xfe", "macho"),  # Mach-O 32-bit little-endian
    (b"\xcf\xfa\xed\xfe", "macho"),  # Mach-O 64-bit little-endian
    (b"FWS", "swf"),
    (b"CWS", "swf"),
    (b"ZWS", "swf"),
    (b"\x00\x00\x00\x0cJXL \r\n\x87\n", "jxl"),  # JPEG XL ISOBMFF container
    (b"\xff\x0a", "jxl"),  # JPEG XL naked codestream
    (b"gimp xcf ", "xcf"),
    (b"MZ", "exe"),  # DOS / PE executables (also DLL, OCX, CPL, SYS)
    (b"\x4c\x00\x00\x00\x01\x14\x02\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46", "lnk"),
    # Round 19 data, media and document containers.
    (b"MThd", "mid"),
    (b"#?RADIANCE", "hdr"),
    (b"#?RGBE", "hdr"),
    (b"\xabKTX 20\xbb\r\n\x1a\n", "ktx2"),
    (b"ASEF", "ase"),
    (b"\x04\x22\x4d\x18", "lz4"),  # refined below (FLG version bits)
    (b"ITSF", "chm"),
    (b"Obj\x01", "avro"),
    (b"PAR1", "parquet"),
    (b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\xc2\xea\x81\x60\xb3\x14\x11\xcf\xbd\x92\x08\x00\x09\xc7\x31\x8c\x18\x0f", "sas7bdat"),
    (b"$FL2", "sav"),  # refined below (@(#)SPSS marker)
    (b"\x00\x00\x27\x0a", "shp"),  # refined below (version 1000 at offset 28)
    (b"LASF", "las"),
    (b"AT&TFORM", "djvu"),
    (b"dex\n", "dex"),  # refined below (version digits + NUL)
    (b"\x00\x00\x00\x05", "sflow"),  # refined below (agent address + sample count)
    (b"\x00\x0a", "ipfix"),  # refined below (length + set ids)
    # Round 20 scientific, bytecode, archive, CAD and image containers.
    (b"\x89HDF\r\n\x1a\n", "hdf5"),
    (b"MATLAB 5.0 MAT-file", "mat"),
    (b"CDF\x01", "netcdf"),
    (b"CDF\x02", "netcdf"),
    (b"CDF\x05", "netcdf"),
    (b"ARROW1", "arrow"),  # refined below (trailing ARROW1)
    (b"QFI\xfb", "qcow2"),
    (b"Rar!\x1a\x07\x00", "rar"),
    (b"Rar!\x1a\x07\x01\x00", "rar"),
    (b"\xff\x06\x00\x00sNaPpY", "sz"),
    (b"BLENDER", "blend"),  # refined below (version digits)
    (b"\x76\x2f\x31\x01", "exr"),
]

# ISO base media brands (bytes 8..12 of the ftyp box) mapped to a container.
_FTYP_BRANDS: dict[bytes, str] = {
    b"avif": "avif",
    b"avis": "avif",
    b"heic": "heic",
    b"heix": "heic",
    b"hevc": "heic",
    b"hevx": "heic",
    b"mif1": "heic",
    b"msf1": "heic",
    b"M4A ": "m4a",
    b"M4B ": "m4b",
    b"qt  ": "mov",
    b"f4v ": "f4v",
    b"3gp4": "3gp",
    b"3gp5": "3gp",
    b"3g2a": "3gp",
}


def _looks_like_jwt(head: bytes) -> bool:
    """Return True for a JWS compact token whose header decodes to JSON."""
    line = head.split(b"\n", 1)[0].strip()
    if not re.fullmatch(rb"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*", line):
        return False
    header_segment = line.split(b".", 1)[0]
    padded = header_segment + b"=" * (-len(header_segment) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded)
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        return False
    return isinstance(parsed, dict) and "alg" in parsed


def _looks_like_jwe(head: bytes) -> bool:
    """Return True for a compact JWE token whose protected header is valid JSON."""
    line = head.split(b"\n", 1)[0].strip()
    parts = line.split(b".")
    if len(parts) != 5 or not all(re.fullmatch(rb"[A-Za-z0-9_-]*", part) for part in parts):
        return False
    protected = parts[0] + b"=" * (-len(parts[0]) % 4)
    try:
        decoded = json.loads(base64.urlsafe_b64decode(protected).decode("utf-8"))
    except Exception:
        return False
    return isinstance(decoded, dict) and "alg" in decoded and "enc" in decoded


def _looks_like_wkb(head: bytes) -> bool:
    """Return True for an ISO/EWKB geometry stream with a valid type prefix."""
    if len(head) < 5 or head[0] not in {0, 1}:
        return False
    order = "little" if head[0] == 1 else "big"
    geom_type = int.from_bytes(head[1:5], order)
    base = geom_type & 0x0FFFFFFF
    dimension = (geom_type >> 28) & 0xF
    return (
        geom_type & 0x20000000 != 0 or geom_type < 1000
    ) and base in {1, 2, 3, 4, 5, 6, 7} and dimension in {0, 1, 2, 3}


def _looks_like_gbr(head: bytes) -> bool:
    """Return True for a GIMP brush: header size >= 20, version 1 or 2."""
    if len(head) < 16:
        return False
    header_size = int.from_bytes(head[:4], "big")
    version = int.from_bytes(head[4:8], "big")
    return 20 <= header_size <= 4096 and version in (1, 2)


def _looks_like_pfb(head: bytes) -> bool:
    """Return True for an Adobe Type 1 PFB segment header (0x8001, len, type)."""
    if len(head) < 6:
        return False
    length = int.from_bytes(head[2:6], "little")
    return head[:2] == b"\x80\x01" and 0 < length < (1 << 24)


def _looks_like_axt(head: bytes) -> bool:
    """Return True for a UCSC AXT header line followed by a sequence line."""
    first = head.split(b"\n", 1)[0].rstrip(b"\r")
    fields = first.split()
    if len(fields) != 9:
        return False
    if not all(fields[i].isdigit() for i in (1, 2, 4, 5, 7, 8)):
        return False
    if fields[6] not in (b"+", b"-"):
        return False
    for line in head.split(b"\n")[1:]:
        line = line.strip()
        if line:
            return bool(re.fullmatch(rb"[ACGTNacgtn-]+", line))
    return False


def _looks_like_poscar(head: bytes) -> bool:
    """Return True for a VASP POSCAR header: comment, scale, lattice block."""

    def floats(line: bytes) -> list[float] | None:
        try:
            return [float(token) for token in line.split()]
        except ValueError:
            return None

    lines = head.split(b"\n")
    if len(lines) < 6:
        return False
    scale = floats(lines[1])
    if not scale or len(scale) != 1:
        return False
    vectors = [floats(lines[i]) for i in (2, 3, 4)]
    if all(v is not None and len(v) == 3 for v in vectors):
        return True
    if vectors[0] is not None and len(vectors[0]) == 6:
        return True
    return False


def _looks_like_strace(head: bytes) -> bool:
    """Return True for strace syscall lines such as ``open(...) = 3``."""
    checked = 0
    for raw in head.split(b"\n"):
        line = raw.strip()
        if not line or line.startswith((b"---", b"+++", b"strace:")):
            continue
        if re.match(rb"^[A-Za-z_][A-Za-z0-9_]*\(.*\)\s*=\s*-?\d", line):
            checked += 1
            if checked >= 2:
                return True
    return checked >= 1


def _looks_like_vw(head: bytes) -> bool:
    """Return True for Vowpal Wabbit examples with labels and namespaces."""
    lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:4]
    if len(lines) < 2:
        return False
    for line in lines:
        if b"|" not in line or line.count(b"|") > 3:
            return False
        head_part, remainder = line.split(b"|", 1)
        head_part = head_part.strip()
        if head_part:
            try:
                float(head_part.split()[0])
            except ValueError:
                return False
        elif not any(b":" in part for part in remainder.split(b"|")):
            return False
    return True


def _looks_like_xxencode(head: bytes) -> bool:
    """Distinguish xxencode from uuencode: both share begin/end framing."""
    if not re.search(rb"(?m)^begin\s+[0-7]{3}\s+\S+", head) or not re.search(rb"(?m)^end\s*$", head):
        return False
    lines = [line.strip() for line in head.split(b"\n") if line.strip()]
    payload = [line for line in lines[1:] if line not in {b"end", b"`"}]
    if not payload:
        return False
    return all(re.fullmatch(rb"[+0-9A-Za-z-]+", line) for line in payload[:3])


def _sniff_mpeg_audio(head: bytes) -> str | None:
    """Return the MPEG audio layer from a raw frame sync header."""
    if len(head) < 4 or head[0] != 0xFF or (head[1] & 0xE0) != 0xE0:
        return None
    layer = (head[1] >> 1) & 0x03
    bitrate_index = (head[2] >> 4) & 0x0F
    sample_index = (head[2] >> 2) & 0x03
    if bitrate_index in (0, 15) or sample_index == 3:
        return None
    return {3: "mp2", 2: "mp2", 1: "mp3"}.get(layer)


def _looks_like_iso(path: str | Path) -> bool:
    """ISO 9660 primary volume descriptor sits at sector 16 (offset 32768)."""
    try:
        with open(path, "rb") as handle:
            handle.seek(32769)
            return handle.read(5) == b"CD001"
    except OSError:
        return False


def _looks_like_dmg(path: str | Path) -> bool:
    """Apple UDIF disk images end with a 512-byte "koly" resource trailer."""
    try:
        with open(path, "rb") as handle:
            handle.seek(-512, 2)
            trailer = handle.read(512)
    except OSError:
        return False
    if len(trailer) < 20 or trailer[:4] != b"koly":
        return False
    return int.from_bytes(trailer[8:16], "big") == 512  # HeaderSize


def _looks_like_vhd(path: str | Path) -> bool:
    """VHD ends with a 512-byte "conectix" footer; VHDX has "vhdxfile" at 64 KiB."""
    try:
        with open(path, "rb") as handle:
            handle.seek(-512, 2)
            if handle.read(8) == b"conectix":
                return True
            handle.seek(65536)
            return handle.read(8) == b"vhdxfile"
    except OSError:
        return False


def _looks_like_orc(path: str | Path) -> bool:
    """Apache ORC files end with 'ORC' preceded by a 1-byte PostScript length."""
    try:
        with open(path, "rb") as handle:
            handle.seek(-8, 2)
            tail = handle.read(8)
    except OSError:
        return False
    return len(tail) >= 4 and tail[-3:] == b"ORC" and 1 <= tail[-4] <= 255


_PYC_MAGICS = {3379, 3394, 3413, 3425, 3439, 3450, 3485, 3495, 3531, 3571}


def _looks_like_pyc(head: bytes) -> bool:
    """CPython 3.3+ magic numbers are 0x0A0Dxxxx + a 4-byte header flags word."""
    if len(head) < 16:
        return False
    magic = int.from_bytes(head[:4], "little")
    if (magic >> 16) != 0x0A0D or (magic & 0xFFFF) not in _PYC_MAGICS:
        return False
    flags = int.from_bytes(head[4:8], "little")
    if flags not in (0, 1, 2, 3):
        return False
    if flags & 1:  # hash-based pyc
        return True
    return int.from_bytes(head[12:16], "little") < (1 << 30)  # source size


def normalize(fmt: str) -> str:
    """Normalize a format token (extension, alias or group reference).

    A canonical name always wins over the alias table. The generated alias list
    contains broad families (``docm -> docx``, ``avif -> pdf``, ``mka -> aiff``)
    that are useful for routing an obscure extension, but they must never
    rewrite a format the engine models explicitly.
    """
    token = fmt.strip().lower().lstrip(".")
    if token in ALL_FORMATS:
        return token
    return ALIASES.get(token, token)


def suffix_of(path: str | Path) -> str:
    """Return the canonical extension of a path, including compound archives."""
    name = Path(path).name.lower()
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if name.endswith(compound):
            return normalize(compound.lstrip("."))
    suffix = Path(path).suffix.lower().lstrip(".")
    return normalize(suffix)


_OOXML_MARKERS = (
    ("word/document.xml", "docx"),
    ("xl/workbook.xml", "xlsx"),
    ("ppt/presentation.xml", "pptx"),
)
_OOXML_CONTENT_TYPES = (
    ("application/vnd.ms-word.document.macroEnabled.main+xml", "docm"),
    ("application/vnd.ms-word.template.macroEnabledTemplate.main+xml", "dotm"),
    ("application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml", "dotx"),
    ("application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml", "docx"),
    ("application/vnd.ms-excel.sheet.macroEnabled.main+xml", "xlsm"),
    ("application/vnd.ms-excel.template.macroEnabled.main+xml", "xltm"),
    ("application/vnd.ms-excel.addin.macroEnabled.main+xml", "xlam"),
    ("application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml", "xltx"),
    ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml", "xlsx"),
    ("application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml", "ppsm"),
    ("application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml", "pptm"),
    ("application/vnd.ms-powerpoint.template.macroEnabled.main+xml", "potm"),
    ("application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml", "ppsx"),
    ("application/vnd.openxmlformats-officedocument.presentationml.template.main+xml", "potx"),
    ("application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml", "pptx"),
)
_CONTAINER_MIMES = (
    ("application/epub+zip", "epub"),
    ("application/vnd.sun.xml.writer", "sxw"),
    ("opendocument.graphics", "odg"),
    ("opendocument.text-template", "ott"),
    ("opendocument.spreadsheet-template", "ots"),
    ("opendocument.presentation-template", "otp"),
    ("opendocument.chart", "odc"),
    ("opendocument.text-master", "odm"),
    ("opendocument.text", "odt"),
    ("opendocument.spreadsheet", "ods"),
    ("opendocument.presentation", "odp"),
)


def _sniff_zip_container(path: str | Path) -> str:
    """Distinguish OOXML / ODF / EPUB / XPS / OFD / Visio packages from ZIP."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" in names:
                try:
                    content_types = archive.read("[Content_Types].xml")[:65536].decode(
                        "latin-1", errors="replace"
                    )
                except (KeyError, ValueError, RuntimeError):
                    content_types = ""
                for token, fmt in _OOXML_CONTENT_TYPES:
                    if token in content_types:
                        return fmt
            for marker, fmt in _OOXML_MARKERS:
                if marker in names:
                    return fmt
            lowered = {name.lower() for name in names}
            if any(name.endswith(".npy") for name in lowered):
                return "npz"
            if any(name.replace("\\", "/").startswith("EGG-INFO/") for name in names):
                return "egg"
            if "androidmanifest.xml" in lowered or "classes.dex" in lowered:
                return "apk"
            if any(name.endswith(".dist-info/wheel") or "/wheel" == name[-6:] for name in lowered):
                return "whl"
            if "meta-inf/manifest.mf" in lowered:
                return "jar"
            if "doc.kml" in lowered or any(name.endswith(".kml") for name in lowered):
                return "kmz"
            if "3d/3dmodel.model" in lowered:
                return "3mf"
            if "ofd.xml" in lowered:
                return "ofd"
            if any(name.startswith("visio/") for name in lowered):
                return "vsdx"
            if any(name.endswith(".fdseq") for name in lowered):
                return "xps"
            if "mimetype" in names:
                mime = archive.read("mimetype")[:256].decode("ascii", "replace")
                for token, fmt in _CONTAINER_MIMES:
                    if token in mime:
                        return fmt
    except (OSError, ValueError, KeyError, RuntimeError):
        pass
    return "zip"


def _sniff_cfb(path: str | Path) -> str | None:
    """Identify Outlook MSG among OLE compound files by its stream names."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(512)
            if len(raw) < 512:
                return None
            sector_size = 1 << int.from_bytes(raw[30:32], "little")
            dir_start = int.from_bytes(raw[48:52], "little")
            if sector_size not in (512, 4096) or dir_start >= 0xFFFFFFFA:
                return None
            num_fat = int.from_bytes(raw[44:48], "little")
            difat = [int.from_bytes(raw[76 + 4 * i:80 + 4 * i], "little") for i in range(109)]
            fat_sectors = [item for item in difat if item < 0xFFFFFFFA][:max(1, min(num_fat, 16))]
            fat: list[int] = []
            for item in fat_sectors:
                handle.seek((item + 1) * sector_size)
                chunk = handle.read(sector_size)
                fat.extend(
                    int.from_bytes(chunk[4 * i:4 * i + 4], "little")
                    for i in range(len(chunk) // 4)
                )
            sector = dir_start
            seen: set[int] = set()
            directory = b""
            while sector < 0xFFFFFFFA and sector not in seen and len(seen) < 64:
                seen.add(sector)
                handle.seek((sector + 1) * sector_size)
                chunk = handle.read(sector_size)
                if not chunk:
                    break
                directory += chunk
                if len(directory) > 65536:
                    break
                if sector < len(fat):
                    sector = fat[sector]
                else:
                    break
    except OSError:
        return None
    if "__properties_version1.0".encode("utf-16-le") in directory:
        return "msg"
    if "__substg1.0_".encode("utf-16-le") in directory:
        return "msg"
    if "WordDocument".encode("utf-16-le") in directory:
        return "doc"
    if "Workbook".encode("utf-16-le") in directory or "Book".encode("utf-16-le") in directory:
        return "xls"
    if "PowerPoint Document".encode("utf-16-le") in directory:
        return "ppt"
    return None


def _looks_like_pqr(head: bytes) -> bool:
    """PQR atom lines carry exactly charge and radius after the coordinates."""
    for line in head.split(b"\n")[:5]:
        if not line.startswith((b"ATOM", b"HETATM")):
            continue
        parts = line.split()
        if len(parts) not in (10, 11):
            continue
        if not all(
            re.fullmatch(rb"[-+]?\d+\.\d{4}", part)
            for part in parts[-2:]
        ):
            continue
        try:
            values = [float(part) for part in parts[-5:]]
        except ValueError:
            continue
        if all(abs(value) < 1e6 for value in values):
            return True
    return False


def _looks_like_pdbqt(head: bytes) -> bool:
    """PDBQT atom records carry a partial charge and AutoDock atom type tail."""
    if re.search(rb"(?m)^(?:ROOT|ENDROOT|BRANCH|ENDBRANCH|TORSDOF)\b", head):
        return True
    for line in head.split(b"\n"):
        if line.startswith((b"ATOM  ", b"HETATM")) and len(line) >= 70:
            if re.match(
                rb"^[ \t]*[-+]?\d+(?:\.\d+)?[ \t]+[A-Za-z][A-Za-z0-9]*\s*$",
                line[66:],
            ):
                return True
    return False


def sniff(path: str | Path) -> str | None:
    """Guess a format from magic bytes. Returns None when unknown."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(4096)
    except OSError:
        return None
    if len(head) >= 1 and _looks_like_iso(path):
        return "iso"
    if len(head) >= 1 and _looks_like_dmg(path):
        return "dmg"
    # DICOM files carry a 128-byte preamble, then the magic "DICM".
    if len(head) >= 132 and head[128:132] == b"DICM":
        return "dcm"
    if len(head) >= 1 and _looks_like_vhd(path):
        return "vhd"
    if _looks_like_pyc(head):
        return "pyc"
    if len(head) >= 16 and head[4:8] == b"DUCK":
        return "duckdb"
    if re.match(rb"RD[AX][2-4]\n", head):
        return "rdata"
    if head.startswith(b"\x30") and b"\x06\x0a\x2a\x86\x48\x86\xf7\x0d\x01\x0c\x0a\x01" in head[:1024]:
        return "p12"
    for magic, candidate in _MAGIC:
        if not head.startswith(magic):
            continue
        if candidate == "zip":
            return _sniff_zip_container(path)
        if candidate == "ar":
            return "deb" if b"debian-binary" in head[:256] else "ar"
        if candidate == "gz":
            try:
                with gzip.open(path, "rb") as handle:
                    raw_probe = handle.read(512)
            except (OSError, EOFError, ValueError):
                return "gz"
            # BAM alignments are BGZF-compressed (concatenated gzip members).
            if raw_probe.startswith(b"BAM\x01"):
                return "bam"
            probe = raw_probe.lower()
            if b"<gnumeric" in probe or b"gnumeric.org" in probe:
                return "gnumeric"
            if b"<abiword" in probe:
                return "abw"
            return "gz"
        if candidate == "wav":
            form = head[8:12]
            if form == b"WAVE":
                return "wav"
            if form == b"AVI ":
                return "avi"
            if form == b"WEBP":
                return "webp"
            if form == b"CUR ":
                return "cur"
            return None
        if candidate == "pfb":
            return "pfb" if _looks_like_pfb(head) else None
        if candidate == "sqlite":
            # OGC GeoPackage: SQLite container whose application_id is "GPKG".
            return "gpkg" if head[68:72] == b"GPKG" else "sqlite"
        if candidate == "ps":
            return "pfa" if head.startswith(b"%!PS-AdobeFont") else "ps"
        if candidate == "wasm":
            # WebAssembly: magic + u32 LE binary version (1 for MVP; newer
            # proposals use 0x0a/0x0d; a zero version means a corrupt file).
            return "wasm" if int.from_bytes(head[4:8], "little") != 0 else None
        if candidate == "class":
            # The CAFEBABE magic is shared with fat Mach-O binaries: a fat
            # header stores nfat_arch (1..16) as a u32 BE here, while a Java
            # class stores minor(2) + major(2) with major in 45..90.
            arch = int.from_bytes(head[4:8], "big")
            if 1 <= arch <= 16:
                return "macho"
            major = int.from_bytes(head[6:8], "big")
            return "class" if 45 <= major <= 90 else None
        if candidate == "lz4":
            return "lz4" if len(head) >= 7 and (head[4] >> 6) == 1 else None
        if candidate == "sav":
            return "sav" if b"@(#)SPSS" in head[:128] else None
        if candidate == "shp":
            return "shp" if len(head) >= 36 and head[28:32] == b"\xe8\x03\x00\x00" else None
        if candidate == "dex":
            return "dex" if re.match(rb"^dex\n0[0-9]{2}\x00", head) else None
        if candidate == "sflow":
            if len(head) < 28 or int.from_bytes(head[4:8], "big") not in (1, 2):
                return None
            return "sflow" if 1 <= int.from_bytes(head[24:28], "big") <= 255 else None
        if candidate == "ipfix":
            if len(head) < 20:
                return None
            length = int.from_bytes(head[2:4], "big")
            export_time = int.from_bytes(head[4:8], "big")
            set_id = int.from_bytes(head[16:18], "big")
            if not 16 <= length <= 65535 or not 946_684_800 <= export_time <= 4_102_444_800:
                return None
            return "ipfix" if (set_id in (2, 3) or set_id >= 256) else None
        if candidate == "arrow":
            return "arrow" if len(head) >= 16 and head[-6:] == b"ARROW1" else None
        if candidate == "blend":
            return "blend" if (
                len(head) >= 12 and head[7:8] in (b"-", b"_")
                and head[8:9] in (b"v", b"V") and head[9:12].isdigit()
            ) else None
        if candidate == "mat":
            return "mat" if head[126:128] in (b"IM", b"MI") else None
        if candidate == "fits":
            return "fits" if head[:8] == b"SIMPLE  " and head[8:9] == b"=" else None
        return candidate
    if _looks_like_wkb(head):
        return "wkb"
    if _looks_like_gbr(head):
        return "gbr"
    # LZMA "alone" streams: 0x5D properties byte plus a power-of-two dictionary
    # size and either an unknown (all-ones) or plausible uncompressed size.
    if len(head) >= 13 and head[0] == 0x5D:
        dict_size = int.from_bytes(head[1:5], "little")
        if dict_size in {1 << power for power in range(12, 29)} and (
            head[5:13] == b"\xff" * 8
            or int.from_bytes(head[5:13], "little") < (1 << 40)
        ):
            return "lzma"
    if head[:2] in {b"\xc7\x71", b"\x71\xc7"}:
        return "cpio"
    if head[:4] == b"\x00\x00\x02\x00":
        return "cur"
    if head[4:6] == b"\xaf\x12" and 0 < int.from_bytes(head[:4], "little") < (1 << 32):
        return "fli"
    mpeg_audio = _sniff_mpeg_audio(head)
    if mpeg_audio:
        return mpeg_audio
    # Mobipocket/Kindle books: PalmDB type+creator "BOOKMOBI" at offset 60.
    if len(head) >= 68 and head[60:68] == b"BOOKMOBI":
        return "mobi"
    # OLE compound files: identify Outlook MSG by its property streams.
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _sniff_cfb(path)
    # dBASE tables: version byte, header length and the 0x0D descriptor terminator.
    if len(head) >= 32 and head[0] in {
        0x02, 0x03, 0x04, 0x05, 0x30, 0x31, 0x32, 0x43, 0x63,
        0x83, 0x8B, 0x8E, 0xCB, 0xF5, 0xFB,
    }:
        header_len = int.from_bytes(head[8:10], "little")
        record_len = int.from_bytes(head[10:12], "little")
        if header_len >= 33 and record_len >= 1 and (header_len - 33) % 32 == 0:
            try:
                with open(path, "rb") as handle:
                    handle.seek(header_len - 1)
                    terminator = handle.read(1)
            except OSError:
                terminator = b""
            if terminator == b"\x0d":
                return "dbf"
    # NetFlow v5 export packets: version 5 followed by a count of at most 30.
    if len(head) >= 24 and head[:2] == b"\x00\x05" and int.from_bytes(head[2:4], "big") <= 30:
        return "netflow"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return _FTYP_BRANDS.get(head[8:12], "mp4")
    # MPEG program streams and raw MPEG video start with a pack/sequence code.
    if head[:4] == b"\x00\x00\x01\xba":
        return "mpg"
    if head[:4] == b"\x00\x00\x01\xb3":
        return "m2v" if b"\x00\x00\x01\xb5" in head[:256] else "m1v"
    # H.264 / HEVC Annex-B elementary streams: 4-byte start code followed by
    # SPS (nal_unit_type 7 -> 0x67) or VPS (nal_unit_type 32 -> 0x40).
    if head[:5] == b"\x00\x00\x00\x01\x67" or head[:4] == b"\x00\x00\x01\x67":
        return "h264"
    if head[:5] == b"\x00\x00\x00\x01\x40" or head[:4] == b"\x00\x00\x01\x40":
        return "hevc"
    # MPEG transport streams: 188-byte packets starting with 0x47. `.m2ts` and
    # `.ts` share the packet layout, so the extension decides the canonical name.
    if head[:1] == b"\x47" and len(head) > 189 and head[188:189] == b"\x47":
        return "ts"
    if head[:2] == b"\x0a\x05" and len(head) > 3:
        return "pcx"
    if head[:2] in {b"\x01\xda", b"\xda\x01"}:
        return "sgi"
    # Text-based application containers with stable opening tokens.
    text_head = head[:200].lstrip().upper()
    # Round 15 armor headers must precede the generic PEM rule.
    if text_head.startswith(b"-----BEGIN PGP "):
        return "pgp"
    if text_head.startswith(b"-----BEGIN ") and b"CERTIFICATE REQUEST" in text_head:
        return "csr"
    if text_head.startswith(b"-----BEGIN ") and b"X509 CRL" in text_head:
        return "crl"
    if text_head.startswith(b"-----BEGIN ") and (
        b"PKCS7" in text_head or b"CMS" in text_head
    ):
        return "pkcs7"
    # Round 16 line-oriented formats. These must precede generic tab/column,
    # logfmt and key=value heuristics that would otherwise claim their rows.
    if text_head.startswith(b"01,") and re.search(
        rb"^01,(?:COAC|COAM|COBA|CODA|COCA|COSS|COSL|COSM|COMD|COTT)", head, re.IGNORECASE
    ):
        return "bai2"
    if head.startswith(b"101") and b"A094101" in head[:120]:
        return "nacha"
    if re.match(rb"(?i)^psLayout\s+version\s+\d+", head) or (
        b"\t" in head.split(b"\n", 1)[0]
        and len(head.split(b"\n", 1)[0].split(b"\t")) >= 21
    ):
        return "psl"
    if re.match(rb"(?i)^AGP VERSION 2\.0", head) or (
        b"\t" in head.split(b"\n", 1)[0]
        and len(head.split(b"\n", 1)[0].strip().split(b"\t")) == 5
        and re.match(
            rb"^[A-Za-z0-9_.-]+\t\d+\t\d+\t\d+\t[ADFGNUWPCBSTX]$",
            head.split(b"\n", 1)[0].strip(),
        )
    ):
        return "agp"
    passwd_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:3]
    if len(passwd_lines) >= 2 and all(
        len(line.split(b":")) == 7
        and re.fullmatch(rb"[A-Za-z0-9_.-]+", line.split(b":")[0])
        and line.split(b":")[2].isdigit()
        and line.split(b":")[3].isdigit()
        for line in passwd_lines
    ):
        return "passwd"
    procfile_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:8]
    if procfile_lines and all(
        re.match(rb"^[a-z][a-z0-9_-]{1,15}:\s+\S", line) and b"=" not in line
        for line in procfile_lines
    ) and any(
        line.split(b":", 1)[0] in {b"web", b"worker", b"clock", b"release", b"console", b"scheduler"}
        for line in procfile_lines
    ):
        return "procfile"
    osrelease_keys = set(
        re.findall(
            rb"(?m)^(NAME|ID|ID_LIKE|VERSION|VERSION_ID|VERSION_CODENAME|PRETTY_NAME|BUILD_ID|ANSI_COLOR|HOME_URL|DOCUMENTATION_URL|SUPPORT_URL|BUG_REPORT_URL|CPE_NAME)\s*=",
            head,
        )
    )
    if len(osrelease_keys) >= 2 and {b"NAME", b"ID", b"PRETTY_NAME", b"VERSION_ID"} & osrelease_keys:
        return "osrelease"
    if re.search(rb"(?m)^:::\s*\{[.#][^}\n]+\}", head) or re.search(
        rb"\[[^\]\n]+\]\{[.#][^}\n]+\}", head
    ):
        return "djot"
    # Round 17 interchange, markup, config and log formats. These must precede
    # generic tabular, key=value and text heuristics that would claim their rows.
    if text_head.startswith(b"MSH|"):
        return "hl7"
    if text_head.startswith(b"ISA*"):
        return "x12"
    if text_head.startswith(b"UNA:") or text_head.startswith(b"UNB+"):
        return "edifact"
    if re.search(
        rb"(?m)^chain\s+[-+\d.eE]+\s+\S+\s+\d+\s+[+-]\s+\d+\s+\d+\s+\S+\s+\d+\s+[+-]\s+\d+\s+\d+\s+\S",
        head,
    ):
        return "chain"
    if _looks_like_axt(head):
        return "axt"
    if _looks_like_poscar(head):
        return "poscar"
    xml_head = head.lstrip()
    if xml_head.startswith(b"<?xml") or xml_head.startswith(b"<"):
        if b"xbrl" in head[:1200].lower():
            return "xbrl"
    if re.search(rb"(?m)^\*(?:filter|nat|mangle|raw|security)\b", head) and re.search(
        rb"(?m)^-A\s+\S+", head
    ):
        return "iptables"
    if re.search(rb"(?m)^(?:deb|deb-src)\s+\S", head):
        return "sourceslist"
    if len(re.findall(rb"(?m)^\[\s*\d+\.\d+\]", head)) >= 2:
        return "dmesg"
    if _looks_like_strace(head):
        return "strace"
    if _looks_like_vw(head):
        return "vw"
    if len(re.findall(
        rb"(?m)^[A-Za-z0-9][A-Za-z0-9._-]*\s*(?:==|>=|<=|~=|!=|>|<)\s*[^\s;]", head
    )) >= 2:
        return "requirements"
    export_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:1]
    if export_lines:
        tokens = export_lines[0].split()
        if len(tokens) >= 2 and tokens[0].startswith(b"/") and b"(" in tokens[1]:
            return "exports"
    if re.search(rb"(?m)^=>\s*\S", head):
        return "gemtext"
    if re.search(rb"(?m)^\s*-\s+\S+.*@[\w.-]+(?:\([^)]*\))?", head):
        return "taskpaper"
    group_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:3]
    if len(group_lines) >= 2 and all(
        len(line.split(b":")) == 4
        and re.fullmatch(rb"[A-Za-z0-9_.-]+", line.split(b":")[0])
        and line.split(b":")[2].isdigit()
        for line in group_lines
    ):
        return "group"
    if re.search(rb"(?m)^[^\s:#]+:(?:\$(?:apr1|2[aby]|[156])\$|\{SHA\})", head):
        return "htpasswd"
    # Round 18 structured, config and localization formats. These must precede
    # the generic XML, JSON, ini and key=value heuristics further below.
    if text_head.startswith(b"<STATA_DTA>"):
        return "dta"
    if re.search(rb'"type"\s*:\s*"Topology"', head):
        return "topojson"
    if text_head.startswith(b"[INTERNETSHORTCUT]"):
        return "urlfile"
    if len(re.findall(rb'(?m)^\s*"[^"\n]+"\s*=\s*"', head)) >= 2 and b'";' in head:
        return "strings"
    xml_head = head.lstrip()
    if xml_head.startswith((b"<?xml", b"<")):
        if b"maven.apache.org/POM/" in head[:1200] or (
            b"<project" in head[:400] and b"<modelversion" in head[:800].lower()
        ):
            return "pom"
        if b"<plist" in head[:400] and b"<key>URL</key>" in head:
            return "webloc"
    if re.match(rb"\s*(?:999\r?\n[^\r\n]*\r?\n)?0\r?\nSECTION\r?\n\s*2\r?\n", head):
        return "dxf"
    if len(re.findall(
        rb"(?mi)^\s*(?:Rewrite(?:Engine|Rule|Cond|Base)|AuthType|AuthUserFile|AuthName|DirectoryIndex|ErrorDocument|AddType|Order|Satisfy)\b",
        head,
    )) >= 2 and not re.search(rb"(?mi)^\s*<(?:VirtualHost|Directory|IfModule|Location|Files|Proxy)\b", head):
        return "htaccess"
    # Round 19 text formats: nftables rulesets and PCL point clouds.
    if re.search(rb"(?m)^\s*table\s+(?:ip|ip6|inet|bridge|arp|netdev)\s+\S+\s*\{", head) and re.search(
        rb"(?m)^\s*(?:chain\s+\S+\s*\{|flush\s+ruleset|add\s+rule|type\s+filter\s+hook)", head
    ):
        return "nftables"
    if re.search(rb"(?m)^VERSION\s+0\.[0-9]+", head) and re.search(
        rb"(?m)^FIELDS\s+\S+", head
    ) and re.search(rb"(?m)^DATA\s+(?:ascii|binary|binary_compressed)", head):
        return "pcd"
    # Round 20 CAD, mass-spectrometry and build/config text formats.
    if text_head.startswith(b"ISO-10303-21;"):
        return "step"
    if len(head) >= 80 and re.match(rb"S\s+1\s*$", head[72:80]):
        return "iges"
    if head[:3] == b"ORC" and _looks_like_orc(path):
        return "orc"
    if xml_head.startswith((b"<?xml", b"<")) and b"mzML" in head[:1024] and (
        b"<mzML" in head[:1024] or b"psi.hupo.org/ms/mzml" in head[:1024]
    ):
        return "mzml"
    if re.search(rb"(?m)^package\s+[\w.]+", head) and (
        re.search(rb"(?m)^\s*import\s+(?:data|input)\b", head)
        or re.search(rb"(?m)^default\s+[A-Za-z_]\w*\s*=", head)
        or re.search(rb"(?m)^[A-Za-z_]\w*(?:\[[^\]]+\])?\s*(?::=|\{)\s*$", head)
    ):
        return "rego"
    if re.search(rb"(?m)^rule\s+\S+", head) and re.search(rb"(?m)^build\s+", head):
        return "ninja"
    if re.search(rb"""(?m)^\s*syntax\s*=\s*["']proto[23]["']""", head):
        return "proto"
    if re.search(rb"(?m)^\s*namespace\s+[\w.*-]+\s+\w+", head) and re.search(
        rb"(?m)^\s*(?:struct|service|enum|union|exception)\s+\w+", head
    ):
        return "thrift"
    if re.search(rb'(?m)^\s*require\s*\[[^\]]+\]\s*;', head) and re.search(
        rb"(?m)^\s*(?:if|elsif|else|fileinto|redirect|keep|discard|reject|vacation)\b",
        head,
    ):
        return "sieve"
    # HOCON: include directives, ${path} substitutions or key = { ... } objects.
    # Require spaced assignments and an unbraced root to avoid JSON/pkgconfig.
    hocon_start = head.lstrip()
    if not hocon_start.startswith((b"{", b"[")) and (
        (
            re.search(rb'(?m)^\s*include\s+(?:required\s+)?(?:file|url|classpath)?\s*\(?["<]', head)
            and re.search(rb'(?m)^\s*[\w."-]+\s+=\s+', head)
        )
        or (
            b"${" in head
            and re.search(rb'(?m)^\s*[\w."-]+\s+=\s+[\w"{]', head)
        )
        or (
            re.search(rb'(?m)^\s*[\w."-]+\s+=\s+\{\s*$', head)
            and b"}" in head
        )
    ):
        return "hocon"
    if text_head.startswith(b"{") and b'"JSONRPC"' in text_head and b'"2.0"' in text_head:
        return "jsonrpc"
    if text_head.startswith(b"{") and b'"@CONTEXT"' in text_head:
        return "jsonld"
    if re.search(rb"(?m)^event:\s*\S", head) and re.search(rb"(?m)^data:\s*", head):
        return "sse"
    if re.search(rb"(?m)^file:\s+\S", head) and not re.search(rb"(?m)^(?:data|event|id|retry):", head):
        return "mpd"
    if text_head.startswith(b"##MAF VERSION"):
        return "maf"
    if re.match(rb"(?m)^(?:track\s+type=bedGraph|browser\s+position)", head, re.IGNORECASE) or (
        len(head.split(b"\n", 1)[0].split()) == 4
        and all(
            re.fullmatch(rb"[-+]?\d+(?:\.\d+)?", token)
            for token in head.split(b"\n", 1)[0].split()[1:]
        )
        and head.split(b"\n", 1)[0].split()[0].isalnum()
    ):
        return "bedgraph"
    if re.search(rb"(?m)^\s*root\s+ALL=\(", head) or re.search(
        rb"(?m)^\s*%\w+\s+ALL=\(", head
    ):
        return "sudoers"
    if re.search(rb"(?m)^\s*http_port\s+\d+", head) and re.search(
        rb"(?m)^\s*(?:acl|http_access|cache_dir)\b", head
    ):
        return "squid"
    if re.search(rb"(?m)^MESSAGE=", head) and re.search(
        rb"(?m)^(?:__CURSOR=|_BOOT_ID=|__REALTIME_TIMESTAMP=|_SYSTEMD_UNIT=|_PID=|_SOURCE_REALTIME_TIMESTAMP=|PRIORITY=)", head
    ):
        return "journal"
    if re.match(rb"^\s*#p?\s+\S+", head[:200]) and re.search(
        rb"(?mi)(?:b3lyp|hf/|mp2|ccsd|dft|6-31g|def2|opt|freq|td-dft)", head[:200]
    ) and re.search(rb"(?m)^[A-Z][a-z]?\s+[-+]?\d+\.\d+\s+[-+]?\d+\.\d+\s+[-+]?\d+\.\d+", head):
        return "gjf"
    if re.match(rb"^\S+\s+\d+\.\d+\.\d+\.\d+\s+\d{14}\s+\S+\s+\d+", head):
        return "arc"
    if head[:3] == b"IM\n" and len(head) >= 12 and head[3:12].isdigit():
        return "im"
    if head[:2] == b"\x01\x00" and b"msp" in head[:64].lower():
        return "msp"
    if re.match(rb"(?m)^##gff-version\s+3\b", head):
        return "gff3"
    # .dockerignore: Docker build-context exclusion patterns.
    if (
        b"Dockerfile" in head
        and b"FROM " not in head[:100]
        and re.search(rb"(?m)^(?:\*|!|/?[\w.*/-]+)", head)
    ):
        return "dockerignore"
    # .gitignore: negation rules and glob/directory patterns.
    if re.search(rb"(?m)^![^\s!]", head) and re.search(rb"(?m)^(?:\*\.|/?[\w.*-]+/|[^\s#]+\*)[^\s]*$", head):
        return "gitignore"
    # BEDPE: tab-separated paired intervals (6 numeric columns) or explicit track.
    if re.match(rb"(?m)^track\s+name=[^\n]*type=bedpe", head) or (
        b"\t" in head.split(b"\n", 1)[0]
        and len(head.split(b"\n", 1)[0].split(b"\t")) >= 6
        and re.match(rb"^[A-Za-z]", head.split(b"\n", 1)[0].split(b"\t")[3])
        and all(
            re.fullmatch(rb"[-+]?\d+", head.split(b"\n", 1)[0].split(b"\t")[i])
            for i in (1, 2, 4, 5)
        )
    ):
        return "bedpe"
    if re.search(rb"(?m)^SF:", head) and re.search(rb"(?m)^(?:DA|FN|BRDA|end_of_record)\b", head):
        return "lcov"
    if re.match(rb"(?m)@startuml\b", head) or re.match(rb"(?m)^@startmindmap\b", head):
        return "plantuml"
    if re.match(rb"(?m)^cmake_minimum_required\s*\(", head) or re.match(
        rb"(?m)^\s*project\s*\(", head
    ):
        return "cmake"
    if re.search(rb"(?m)^apiVersion:\s*\S+", head) and re.search(
        rb"(?m)^kind:\s*\S+", head
    ):
        return "k8s"
    if text_head.startswith(b"/* XPM */"):
        return "xpm"
    if re.match(rb"(?m)^Feature:\s*\S", head) and re.search(
        rb"(?m)^\s*(?:Scenario|Scenario Outline|Background|Examples):", head
    ):
        return "cucumber"
    if re.match(rb"(?m)^global\s*$", head) and re.search(
        rb"(?m)^\s*(?:defaults|frontend|backend|listen)\b", head
    ):
        return "haproxy"
    if re.search(rb"(?m)^(?:address|server|dhcp-range|interface|domain|nameserver)=", head) and (
        re.search(rb"(?m)^(?:address|server|dhcp-range)=", head)
    ):
        return "dnsmasq"
    if re.match(rb"^position (?:startpos|fen .+) moves\s+\S", head) or (
        len(head.split(b"\n", 1)[0].split()) >= 2
        and all(
            re.fullmatch(rb"[a-h][1-8][a-h][1-8][qrbn]?", token)
            for token in head.split(b"\n", 1)[0].split()[:8]
        )
    ):
        return "uci"
    if text_head.startswith(b"STARTFONTMETRICS"):
        return "afm"
    if text_head.startswith(b"TAP VERSION "):
        return "tap"
    if text_head.startswith(b"BEGIN:VCALENDAR"):
        return "ics"
    if text_head.startswith(b"BEGIN:VCARD"):
        return "vcf"
    if text_head.startswith(b"-----BEGIN "):
        return "pem"
    if re.search(
        rb"(?m)^(?:@(?:cert-authority|revoked)\s+)?"
        rb"(?:\|1\|[A-Za-z0-9+/=]+\|[A-Za-z0-9+/=]+|"
        rb"\[?[A-Za-z0-9_.*:-]+\]?(?::\d+)?(?:,\[?[A-Za-z0-9_.*:-]+\]?(?::\d+)?)*)"
        rb"\s+(?:ssh-(?:rsa|dss|ed25519)|ecdsa-sha2-nistp(?:256|384|521)|"
        rb"sk-(?:ssh-ed25519|ecdsa-sha2-nistp256)@openssh\.com)\s+[A-Za-z0-9+/=]{20,}",
        head,
    ):
        return "knownhosts"
    if re.search(
        rb"(?m)^(?:\S.*?\s+)?(?:ssh-(?:rsa|dss|ed25519)|"
        rb"ecdsa-sha2-nistp(?:256|384|521)|"
        rb"sk-(?:ssh-ed25519|ecdsa-sha2-nistp256)@openssh\.com)\s+[A-Za-z0-9+/=]{20,}",
        head,
    ):
        return "sshpubkey"
    if text_head.startswith(b"#EXTM3U"):
        return "m3u"
    if re.match(rb"^ID;[PN]", head, re.IGNORECASE) and b";" in head.split(b"\n", 1)[0]:
        return "sylk"
    if re.match(rb"^TABLE\r?\n\s*-?\d+\s*,\s*-?\d+\r?\n", head):
        return "dif"
    if text_head.startswith(b"#NEXUS"):
        return "nexus"
    if text_head.startswith(b"LEEF:"):
        return "leef"
    if text_head.startswith(b"[PLAYLIST]"):
        return "pls"
    if _looks_like_jwe(head):
        return "jwe"
    if _looks_like_jwt(head):
        return "jwt"
    if text_head.startswith(b"SPDXVERSION:"):
        return "spdx"
    if re.search(rb"(?m)^#separator\s+", head) and re.search(rb"(?m)^#fields\s+", head):
        return "zeek"
    if re.search(rb"(?im)^#Fields:\s*\S+", head):
        return "w3clog"
    if re.search(rb'(?m)^msgid\s+"', head) and re.search(
        rb'(?m)^msgstr(?:_plural)?(?:\[\d+\])?\s+"', head
    ):
        return "po"
    if text_head.startswith(b"<?XML") and b"<!DOCTYPE PLIST" in head[:400].upper():
        return "plist"
    if text_head.startswith(b"[DESKTOP ENTRY]"):
        return "desktop"
    if text_head.startswith(b"DN:") and b"\n" in head:
        return "ldif"
    if text_head.startswith(b":20:") and (b":25:" in head[:600] or b":60" in head[:600]):
        return "mt940"
    # XML-based application formats. KML/RSS/Atom/Sitemap/JUnit all have a
    # distinctive root element, so they can be separated without a namespace
    # parser or an external dependency.
    xml_head = head[:400].upper()
    upper_xml = head[:800].upper()
    wide_xml = head[:4000].upper()
    if b"<METHODCALL" in upper_xml or b"<METHODRESPONSE" in upper_xml:
        return "xmlrpc"
    if (b"<!DOCTYPE ARTICLE" in upper_xml or b"JATS" in upper_xml or b"NCBI.NLM.NIH.GOV/JATS" in wide_xml) and (
        b"<ARTICLE-META" in wide_xml or b"<FRONT" in wide_xml
    ):
        return "jats"
    if b"DOCBOOK" in upper_xml or b"<BOOK" in upper_xml and b"DOCBOOK" in wide_xml:
        return "docbook"
    if b"<ABIWORD" in upper_xml:
        return "abw"
    if b"<COLLADA" in upper_xml:
        return "dae"
    if b"<AMF" in upper_xml and b"<MESH" in wide_xml:
        return "amf"
    if b"<SMIL" in upper_xml:
        return "smil"
    if b"<USF" in upper_xml:
        return "usf"
    if b"<MODSCOLLECTION" in upper_xml or (b"<MODS" in upper_xml and b"LOC.GOV/MODS" in wide_xml):
        return "mods"
    if b"<ASX" in upper_xml:
        return "asx"
    if b"<WPL" in upper_xml and (b"<SEQ" in wide_xml or b"<MEDIA" in wide_xml):
        return "wpl"
    if b"<W:WORDDOCUMENT" in upper_xml or b"SCHEMAS.MICROSOFT.COM/OFFICE/WORD/2003/WORDML" in wide_xml:
        return "wordml"
    if b"<WORKBOOK" in upper_xml and b"SCHEMAS-MICROSOFT-COM:OFFICE:SPREADSHEET" in wide_xml:
        return "spreadsheetml"
    if b"<OFFICE:DOCUMENT" in wide_xml and b"OPENDOCUMENT" in wide_xml:
        if b"<OFFICE:DRAWING" in wide_xml:
            return "fodg"
        if b"<OFFICE:TEXT" in wide_xml:
            return "fodt"
        if b"<OFFICE:SPREADSHEET" in wide_xml:
            return "fods"
        if b"<OFFICE:PRESENTATION" in wide_xml:
            return "fodp"
    if b"<MXFILE" in wide_xml or b"<MXGRAPHModel" in wide_xml:
        return "drawio"
    if b"<OPML" in upper_xml:
        return "opml"
    if b"<NMAPRUN" in upper_xml:
        return "nmap"
    if b"<MOLECULE" in upper_xml and (b"<ATOMARRAY" in upper_xml or b"XML-CML.ORG" in upper_xml):
        return "cml"
    if b"<PLAYLIST" in upper_xml and (b"XSPF" in upper_xml or b"HTTP://XSPF.ORG" in upper_xml):
        return "xspf"
    if b"<TRAININGCENTERDATABASE" in upper_xml:
        return "tcx"
    if b"<BKTOSTMRSTMT" in upper_xml or b"CAMT.053" in upper_xml:
        return "camt"
    if b"<OSM" in xml_head:
        return "osm"
    if b"<KML" in xml_head:
        return "kml"
    if b"<RSS" in xml_head or b"<RDF:RDF" in xml_head:
        return "rss"
    if b"<FEED" in xml_head and b"ATOM" in xml_head:
        return "atom"
    if b"<URLSET" in xml_head:
        return "sitemap"
    if b"<TESTSUITE" in xml_head:
        return "junit"
    if b"<TESTNG-RESULTS" in upper_xml:
        return "testng"
    if b"<TEST-RUN" in upper_xml or b"<TEST-RESULTS" in upper_xml:
        return "nunit"
    if b"<COVERAGE" in upper_xml and (b"COBERTURA" in upper_xml or b"LINE-RATE" in upper_xml):
        return "cobertura"
    if b"<TESTRUN" in upper_xml and (b"MICROSOFT" in upper_xml or b"RESULT" in upper_xml):
        return "trx"
    if b"<ASSEMBLY" in upper_xml and b"<COLLECTION" in upper_xml:
        return "xunit"
    if b"<CHECKSTYLE" in upper_xml:
        return "checkstyle"
    if b"<PMD" in upper_xml and b"<FILE" in upper_xml:
        return "pmd"
    if b"<COVERAGE" in upper_xml and (b"CLOVER" in upper_xml or b"GENERATED" in upper_xml):
        return "clover"
    # JSON-based application formats.
    json_head = head[:2000].upper()
    if b'"KEYS"' in json_head and b'"KTY"' in json_head:
        return "jwk"
    if (
        b'"VERSION"' in json_head
        and b'"HOST"' in json_head
        and (b'"SHORT_MESSAGE"' in json_head or b'"FULL_MESSAGE"' in json_head)
    ):
        return "gelf"
    if (
        b'"RESOURCESPANS"' in json_head
        or b'"RESOURCEMETRICS"' in json_head
        or b'"RESOURCELOGS"' in json_head
    ):
        return "otel"
    if b'"RESULTS"' in json_head and b'"VERSION"' in json_head and (
        b'SARIF' in json_head or b'"TOOL"' in json_head or b'"$SCHEMA"' in json_head
    ):
        return "sarif"
    if b'"ASSET"' in json_head and b'"VERSION"' in json_head and (
        b'"MESHES"' in json_head or b'"ACCESSORS"' in json_head or b'"SCENES"' in json_head
    ):
        return "gltf"
    if b'"LOG"' in json_head and b'"ENTRIES"' in json_head:
        return "har"
    if b'"BOMFORMAT"' in json_head and b'"CYCLONEDX"' in json_head:
        return "cyclonedx"
    if b'"PLAYLIST"' in json_head and b'"TRACK"' in json_head and b'"LOCATION"' in json_head:
        return "jspf"
    geo_line_values = [line.strip() for line in head.split(b"\n") if line.strip()][:3]
    if len(geo_line_values) >= 2 and all(
        line.startswith(b"{")
        and b'"TYPE"' in line.upper()
        and b'"FEATURE"' in line.upper()
        and b'"GEOMETRY"' in line.upper()
        for line in geo_line_values
    ):
        return "geojsonl"
    geo_tokens = (
        b'"FEATURECOLLECTION"', b'"FEATURE"', b'"POINT"', b'"LINESTRING"',
        b'"POLYGON"', b'"MULTIPOINT"', b'"MULTILINESTRING"', b'"MULTIPOLYGON"',
    )
    if b'"TYPE"' in json_head and any(token in json_head for token in geo_tokens):
        return "geojson"
    if (
        b'"TITLE"' in json_head
        and (b'"AUTHOR"' in json_head or b'"ISSUED"' in json_head)
        and (b'"TYPE"' in json_head or b'"ID"' in json_head)
        and b'"FEATURECOLLECTION"' not in json_head
    ):
        return "csljson"
    # UBJSON optimized containers start with '{' or '[' followed by '$' or '#'.
    if head[:2] in {b"{#", b"{$", b"[#", b"[$"}:
        return "ubjson"
    # Hjson: unquoted keys with quoteless values or '#' comments.
    stripped_json = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    json_like = stripped_json[:1] in (b"{", b"[") or (
        stripped_json[:1] in (b"#", b"/")
        and re.search(rb"(?m)^\s*[{\[]\s*$", head) is not None
    )
    if json_like and (
        re.search(rb"(?m)^\s*#[^\n]*$", head)
        or re.search(
            rb"(?m)^\s*[A-Za-z_][A-Za-z0-9_-]*\s*:\s*"
            rb"(?!(?:true|false|null)\b)(?![-+.\d\"'{\[])\S",
            head,
        )
    ):
        return "hjson"
    # JSON5: unquoted or single-quoted keys, single-quoted strings or comments.
    if json_like and (
        re.search(rb"(?m)^\s*'[^'\n]*'\s*:", head)
        or re.search(rb"(?m)^\s*[A-Za-z_$][A-Za-z0-9_$]*\s*:", head)
        or re.search(rb"(?m)^\s*(?://|/\*)", head)
    ):
        return "json5"
    # OGC Well-Known Text geometry. Both "POINT(1 2)" and "POINT (1 2)" occur
    # in the wild, so compare a whitespace-free prefix.
    compact_head = text_head.replace(b" ", b"")
    for token in (
        b"POINT(", b"LINESTRING(", b"POLYGON(", b"MULTIPOINT(",
        b"MULTILINESTRING(", b"MULTIPOLYGON(", b"GEOMETRYCOLLECTION(", b"SRID=",
    ):
        if compact_head.startswith(token):
            return "wkt"
    if (
        re.match(rb"^\s*\(\s*[A-Za-z_][A-Za-z0-9_]*\s*:\s+\S", head)
        or re.match(rb"^[A-Za-z_][A-Za-z0-9_]*\s*\(\s*[A-Za-z_][A-Za-z0-9_]*\s*:\s+\S", head)
        or re.match(rb"^#![allow]\s*\n", head)
    ):
        return "ron"
    if re.match(rb"(?i)^\s*graph\s*\[", head):
        return "gml"
    # Mermaid must be checked before DOT: "graph TD" also starts with GRAPH.
    if text_head.startswith(
        (
            b"FLOWCHART", b"GRAPH TD", b"GRAPH LR", b"GRAPH BT", b"GRAPH RL",
            b"SEQUENCEDIAGRAM", b"CLASSDIAGRAM", b"STATEDIAGRAM", b"ERDIAGRAM",
            b"JOURNEY", b"GANTT", b"PIE", b"GITGRAPH",
        )
    ):
        return "mermaid"
    if text_head.startswith(b"DIGRAPH") or text_head.startswith(b"GRAPH"):
        return "dot"
    # Bioinformatics text formats. FASTA/FASTQ/bed are distinguished by their
    # leading record markers and the shape of the first line(s).
    first_line = head.split(b"\n", 1)[0].strip()
    if first_line.startswith(b">") and len(first_line) > 1:
        seq_lines = [line for line in head.split(b"\n")[1:3] if line.strip()]
        if seq_lines and all(chr(byte).isalpha() or byte in b"-*" for byte in seq_lines[0].strip()):
            return "fasta"
    if first_line.startswith(b"@") and len(first_line) > 1:
        lines = head.split(b"\n")
        if len(lines) >= 3 and lines[2].strip().startswith(b"+"):
            return "fastq"
    if re.search(rb"(?m)^PMID- \d+", head):
        return "nbib"
    if head.lstrip().startswith(b"%0 "):
        return "endnote"
    if re.match(rb"^@[A-Z][A-Z0-9_-]*\s*[{(]", text_head):
        return "bib"
    if text_head.startswith(b"TY  - "):
        return "ris"
    if text_head.startswith(b"##GFF-VERSION") or text_head.startswith(b"##FASTA"):
        return "gff"
    if re.match(rb"^ID\s+\S+;\s+SV\s+\d+", head):
        return "embl"
    if text_head.startswith(b"LOCUS"):
        return "genbank"
    if _looks_like_pqr(head):
        return "pqr"
    if re.search(rb"^(?:ATOM  |HETATM)", head, re.MULTILINE):
        return "pdbqt" if _looks_like_pdbqt(head) else "pdb"
    if re.search(rb"(?m)^data_\S+", head) and re.search(
        rb"(?m)^_(?:atom_site|entry|struct|cell|entity)\.\S+", head
    ):
        return "mmcif"
    for paf_line in head.split(b"\n")[:3]:
        paf_cols = paf_line.split(b"\t")
        if (
            len(paf_cols) >= 12
            and paf_cols[1].strip().isdigit()
            and paf_cols[2].strip().isdigit()
            and paf_cols[3].strip().isdigit()
            and paf_cols[4].strip() in {b"+", b"-"}
            and paf_cols[6].strip().isdigit()
            and paf_cols[7].strip().isdigit()
            and paf_cols[8].strip().isdigit()
        ):
            return "paf"
    gfa_lines = [line for line in head.split(b"\n")[:5] if line.strip()]
    if gfa_lines and all(
        line.split(b"\t")[0] in {b"H", b"S", b"L", b"P", b"C", b"#"} for line in gfa_lines
    ) and any(
        len(line.split(b"\t")) >= 3 for line in gfa_lines if line.split(b"\t")[0] in {b"S", b"L", b"P"}
    ):
        return "gfa"
    if first_line.startswith((b"@HD", b"@SQ", b"@RG", b"@PG", b"@CO")):
        return "sam"
    for sam_line in head.split(b"\n")[:3]:
        sam_cols = sam_line.split(b"\t")
        if len(sam_cols) >= 11 and sam_cols[1].strip().isdigit() and sam_cols[3].strip().isdigit():
            return "sam"
    for bed_line in head.split(b"\n")[:5]:
        columns = bed_line.split(b"\t")
        if len(columns) >= 3 and columns[1].strip().isdigit() and columns[2].strip().isdigit():
            return "bed"
    # Wiggle genome tracks: track header or variableStep/fixedStep sections.
    if re.match(rb"(?i)^track\s+type=wiggle", first_line) or re.search(
        rb"(?m)^(?:variableStep|fixedStep)\s+chrom=\S+", head
    ):
        return "wig"
    # Finance interchange formats.
    if text_head.startswith(b"!TYPE:"):
        return "qif"
    # GEDCOM genealogy: level-0 HEAD or record lines with @xref@ identifiers.
    if re.match(rb"^0 (?:@[^@\s]+@ )?(?:HEAD|INDI|FAM|SOUR|SUBM|TRLR)\b", head):
        return "gedcom"
    if b"<OFX>" in head[:200].upper():
        return "ofx"
    # gitattributes patterns (must precede Org-mode "* " headings).
    if re.search(
        rb"(?m)^\s*(?:\*\.|/?[\w.*/?-]+)\s+(?:text\b|binary\b|eol=|linguist-[a-z-]+|merge=|diff=|filter=|export-ignore|whitespace=|-(?:text|binary|diff|merge|export-ignore|whitespace)\b)",
        head,
    ):
        return "gitattributes"
    # GitHub CODEOWNERS patterns (must precede Org-mode "* " headings).
    if re.search(
        rb"(?m)^\s*(?:\*\.|/?[\w.*/?-]+)\s+@[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)?",
        head,
    ):
        return "codeowners"
    # Emacs Org-mode headings begin with a leading asterisk and space.
    if text_head.startswith(b"* ") and b"\n" in head:
        return "org"
    # 3D mesh text formats.
    if text_head.startswith(b"PLY") and b"ELEMENT" in head[:400].upper():
        return "ply"
    if text_head.startswith(b"STARTFONT "):
        return "bdf"
    if re.match(rb"(?m)^\s*\d+\s*$", head.split(b"\n", 1)[1] if b"\n" in head else b""):
        lines = head.split(b"\n")
        if len(lines) >= 4 and re.match(
            rb"^\s*\d+\s*\S+\s+\S+\s+\d+\s+[-+]?\d+(?:\.\d+)?\s+"
            rb"[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?",
            lines[2],
        ):
            return "gro"
    if text_head.startswith(b"SOLID") and b"FACET" in head[:400].upper():
        return "stl"
    if text_head.startswith(b"OFF") and b"\n" in head:
        return "off"
    if b"\nV " in b"\n" + head[:400].upper() and b"\nF " in b"\n" + head[:400].upper():
        return "obj"
    # Machine-learning datasets.
    if b"@RELATION" in head[:400].upper() and b"@DATA" in head[:400].upper():
        return "arff"
    # Scenarist closed captions and MPL2 subtitles.
    if text_head.startswith(b"SCENARIST_SCC"):
        return "scc"
    if re.match(rb"^\{\d+\}\{\d+\}", head.lstrip()):
        return "microdvd"
    if re.match(rb"^\[\d+\]\[\d+\]", head.lstrip()):
        return "mpl2"
    # Unified diffs.
    if text_head.startswith((b"--- ", b"DIFF --GIT ")) and b"@@" in head[:400]:
        return "patch"
    # Syslog RFC 3164/5424 starts with a <PRI> facility/severity marker.
    pri_match = re.match(rb"<\d{1,3}>", head)
    if pri_match and b" " in head[pri_match.end():pri_match.end() + 40]:
        return "syslog"
    # hosts file: one or more "address name [aliases...]" lines.
    if re.match(rb"^\d{1,3}(?:\.\d{1,3}){3}\s+\S+", head) and b"\n" in head and b"[" not in head[:200]:
        if all(
            not line.strip() or line.strip().startswith(b"#") or
            re.match(rb"^\d{1,3}(?:\.\d{1,3}){3}\s+\S+", line.strip())
            for line in head.split(b"\n")[:5]
        ):
            return "hosts"
    # Apache/Nginx combined access log: IP - user [date] "METHOD path ..." status.
    if re.match(
        rb"^\d{1,3}(?:\.\d{1,3}){3}\s+\S+\s+\S+\s+\[[^\]]+\]\s+\"[A-Z]+ ",
        head,
    ):
        return "accesslog"
    # Apache/Nginx error logs: "[time] [level] ..." or "YYYY/MM/DD HH:MM:SS [level] ...".
    if re.match(rb"^\[[^\]]+\]\s+\[[A-Za-z][A-Za-z0-9_.:-]*\]", head) or re.match(
        rb"^\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}\s+\[(?:emerg|alert|crit|error|warn|notice|info|debug)\]",
        head,
    ):
        return "errorlog"
    if re.match(
        rb"^\d{2}/\d{2}-\d{2}:\d{2}:\d{2}(?:\.\d+)?\s+\[\*\*\]\s+\[\d+:\d+:\d+\]",
        head,
    ):
        return "snort"
    # Chemistry structures (MDL V2000). Single-record MOL files have no $$$$
    # record terminator; multi-record SDF files do.
    if b"M  END" in head[:2000].upper() or (
        b"V2000" in head[:400].upper() and b"$$$$" in head[:4000]
    ):
        if b"$$$$" in head[:4000]:
            return "sdf"
        try:
            with open(path, "rb") as handle:
                blob = handle.read(1 << 20)
        except OSError:
            blob = head
        return "sdf" if b"$$$$" in blob else "mol"
    # Writing and markup formats.
    if b"\\DOCUMENTCLASS" in head[:400].upper() or b"\\BEGIN{DOCUMENT}" in head[:400].upper():
        return "tex"
    first_text_line = head.split(b"\n", 1)[0].strip()
    if re.match(rb"^=\s+\S.*\s=\s*$", first_text_line):
        return "creole"
    if (
        first_text_line.startswith(b"=")
        and first_text_line.endswith(b"=")
        and first_text_line.strip(b"= ")
    ):
        return "mediawiki"
    if not head.lstrip().startswith((b"{", b"[", b"<")):
        if b"'''" in head[:400] or re.search(rb"\[\[[^\]]+\]\]", head[:400]):
            return "mediawiki"
    if re.search(rb"(?m)^=begin(?:\s|$)", head) or re.search(
        rb":(?:nodoc|doc|title|main|section|category|stopdoc|startdoc):", head
    ):
        return "rdoc"
    if re.match(rb"^=+\s+\S", first_text_line):
        return "adoc"
    # FontForge SFD headers must precede Prometheus metrics (SplineFontDB: 3.2).
    if re.match(rb"^SplineFontDB:\s*\d+\.\d+", head):
        return "sfd"
    # Round 13 text encodings. uuencode must precede Prometheus metrics because
    # its "begin 644 ..." header otherwise matches the bare metric regex.
    stripped_head = head.lstrip()
    if _looks_like_xxencode(head):
        return "xxencode"
    if re.match(rb"(?m)^=y begin\s", head) and re.search(rb"(?m)^=y end\b", head):
        return "yenc"
    if re.match(rb"(?m)^begin\s+[0-7]{3}\s+\S+", head) and re.search(rb"(?m)^end\s*$", head):
        return "uu"
    if stripped_head.startswith(b"<~") and b"~>" in head:
        return "a85"
    if re.match(
        rb"^(?:GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS|TRACE|CONNECT)\s+\S+\s+HTTP/\d\.\d\r?\n",
        head,
    ) or re.match(rb"^HTTP/\d\.\d\s+\d{3}\b", head):
        return "http"
    if not stripped_head.startswith((b"{", b"[")) and (
        len(re.findall(rb"=[0-9A-F]{2}", head)) >= 3
        or re.search(rb"(?m)=(?:\r?\n)", head)
    ):
        return "qp"
    # Prometheus text exposition.
    upper_head = head[:400].upper()
    if b"# HELP " in upper_head or b"# TYPE " in upper_head:
        return "prometheus"
    if re.match(
        rb"^[A-Za-z_:][A-Za-z0-9_:]*(?:\{[^}\n]*\})?\s+[+-]?(?:\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|NaN|Inf)(?:\s|$)",
        head.lstrip(),
    ):
        return "prometheus"
    if re.match(rb"^\s*(?:\{\s*:|\[\s*:|#\{|:[A-Za-z])", head):
        return "edn"
    # Newick phylogenetic trees.
    stripped_head = head.lstrip()
    if (
        stripped_head.startswith(b"(")
        and b");" in head[:400]
        and (b":" in head[:400] or b"," in head[:400])
    ):
        return "newick"
    # S-expressions: balanced Lisp forms that are not SGF or Newick trees.
    sexp_head = stripped_head
    while sexp_head.startswith(b";"):
        newline = sexp_head.find(b"\n")
        sexp_head = sexp_head[newline + 1:].lstrip() if newline >= 0 else b""
    if (
        sexp_head.startswith(b"(")
        and not sexp_head.startswith(b"(;")
        and not re.search(rb"\)\s*;\s*$", sexp_head)
    ):
        return "sexp"
    # crontab: every non-comment, non-env line has 5 schedule fields or an @macro.
    cron_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip()
        and not line.strip().startswith(b"#")
        and not re.match(rb"^[A-Za-z_][A-Za-z0-9_]*\s*=", line.strip())
    ]
    if cron_lines and all(
        line.lower().startswith(
            (b"@reboot", b"@yearly", b"@annually", b"@monthly", b"@weekly",
             b"@daily", b"@midnight", b"@hourly")
        )
        or re.match(rb"^(?:[\d*/,\-?]+\s+){4}[\d*/,\-?]+\s+\S", line)
        for line in cron_lines
    ):
        return "crontab"
    # fstab: device mountpoint fstype options [dump] [pass].
    fstab_lines = [
        line.strip()
        for line in head.split(b"\n")[:5]
        if line.strip() and not line.strip().startswith(b"#")
    ]
    if fstab_lines and all(len(line.split()) >= 4 for line in fstab_lines):
        first_fields = fstab_lines[0].split()
        if (
            first_fields[0].startswith((b"/", b"UUID=", b"LABEL="))
            and first_fields[1].startswith((b"/", b"none", b"swap"))
        ):
            return "fstab"
    if (
        head[:1] == b"\x0a"
        and head[1:2] in {b"\x00", b"\x02", b"\x03", b"\x04", b"\x05"}
        and head[2:3] in {b"\x00", b"\x01"}
    ):
        return "pcx"
    # Chess positions: FEN (single line) and EPD (FEN fields + operations).
    first_line_bytes = head.split(b"\n", 1)[0].strip()
    fen_prefix = rb"^[rnbqkpRNBQKP1-8]{1,8}(?:/[rnbqkpRNBQKP1-8]{1,8}){7} [wb] (?:[KQkq]{1,4}|-) (?:[a-h][1-8]|-)$"
    if re.match(fen_prefix[:-1] + rb"(?: \d+ \d+)?$", first_line_bytes):
        return "fen"
    if re.match(fen_prefix[:-1] + rb"\s+\S.*;", first_line_bytes):
        return "epd"
    # Portable Bridge Notebook must precede PGN (both use [Event "..."] tags).
    if re.search(rb'(?m)^\[Deal\s+"', head) and re.search(rb'(?m)^\[Event\s+"', head):
        return "pbn"
    # Game records: PGN tag pairs and SGF game trees.
    if re.search(rb'\[(?:Event|White|Black|Result)\s+"', head):
        return "pgn"
    sgf_head = head.lstrip()
    if sgf_head.startswith(b"(;") and any(
        token in head[:400] for token in (b"FF[", b"GM[", b"SZ[", b";B[", b";W[")
    ):
        return "sgf"
    # TAP streams: a plan line followed by ok/not ok test lines.
    tap_head = head.lstrip()
    if re.match(rb"^1\.\.\d+\s*\n", tap_head) and re.search(
        rb"(?m)^(?:ok|not ok)\s+\d+\b", tap_head[:800]
    ):
        return "tap"
    # WARC and MHTML web archives.
    if head.startswith(b"WARC/1."):
        return "warc"
    if (
        re.match(rb"^\d{1,9}\r?\n[A-Za-z-]+: ", head)
        and re.search(rb"(?im)^(?:From|Subject|Message-Id):", head)
    ):
        return "emlx"
    upper_head_mime = head[:800].upper()
    if upper_head_mime.startswith(b"MIME-VERSION:") and (
        b"MULTIPART/" in upper_head_mime or b"CONTENT-LOCATION:" in upper_head_mime
    ):
        return "mhtml"
    if b"CONTENT-LOCATION:" in upper_head_mime and b"MULTIPART/RELATED" in upper_head_mime:
        return "mhtml"
    # GPS NMEA 0183 sentences.
    if re.match(rb"^\$(?:GP|GN|GL|GA|GB|BD|GQ)[A-Z]{3},", head):
        return "nmea"
    if re.search(rb"(?m)^A[A-Z0-9]{3}", head) and re.search(
        rb"(?m)^HF(?:PLT|GTY|DTE|CID|FTY|GID|TZN)", head
    ):
        return "igc"
    # G-code toolpaths: command letter + number at the start of a code line.
    gcode_first = b""
    for raw_line in head.split(b"\n"):
        candidate = raw_line.strip()
        if not candidate or candidate.startswith((b";", b"(")) or candidate == b"%":
            continue
        gcode_first = candidate
        break
    if re.match(rb"^(?:N\d+\s*)?[GMT]\d+(?:\.\d+)?\b", gcode_first):
        return "gcode"
    # Developer and system configuration dialects: HCL, nginx, Apache,
    # gitconfig, Makefiles, Debian control, netrc, resolv.conf and sysctl.
    if re.search(
        rb"(?m)^\s*(?:resource|variable|provider|module|terraform|locals|output|data|backend|dynamic)\b[^\n]*\{",
        head,
    ):
        return "hcl"
    if re.search(rb"(?m)^\s*(?:events|http|stream)\s*\{", head) or (
        re.search(rb"(?m)^\s*(?:server|location|upstream|http|events|stream)\b[^{}\n]*\{", head)
        and re.search(
            rb"(?m)^\s*(?:listen|server_name|proxy_pass|root|index|return|worker_processes)\s+[^;\n]+;",
            head,
        )
    ):
        return "nginx"
    apache_hits = re.findall(
        rb"(?m)^\s*(?:LoadModule|ServerRoot|DocumentRoot|Listen|ServerName|ErrorLog|CustomLog|DirectoryIndex|AllowOverride|Require|ProxyPass)\s+\S+",
        head,
    )
    if re.search(
        rb"(?m)^\s*<(?:VirtualHost|Directory|IfModule|Location|Files|Proxy)\b[^>]*>", head
    ) or len(apache_hits) >= 2:
        return "apacheconf"
    if re.search(rb'(?m)^\s*\[submodule\s+"[^"]+"\]\s*$', head) and re.search(
        rb"(?m)^\s*(?:path|url|branch|update|ignore)\s*=", head
    ):
        return "gitmodules"
    if re.search(
        rb'(?m)^\s*\[(?:core|remote|branch|user|alias|url|color|credential|http|https|merge|pull|push|include|submodule|diff|log|status|commit|tag|gpg|init|pack|receive|sendemail|advice|safe|protocol|filter|rerere|worktree|maintenance|gc|index|apply|checkout|clone|fetch|format|help|i18n|man|notes|sequence|showbranch|splitindex|transfer|uploadpack)(?:\s+"[^"]*")?\]\s*$',
        head,
    ):
        return "gitconfig"
    if re.search(rb"(?m)^\.PHONY\s*:", head) or (
        re.search(rb"(?m)^[A-Za-z0-9_./%$-]+(?:\s+[A-Za-z0-9_./%$-]+)*:\s*(?:\S.*)?$", head)
        and re.search(rb"(?m)^\t\S", head)
    ):
        return "makefile"
    deb_fields = set(
        re.findall(
            rb"(?m)^(Package|Source|Version|Architecture|Maintainer|Description|Depends|Section|Priority|Standards-Version|Homepage):",
            head,
        )
    )
    if len(deb_fields) >= 2 and deb_fields & {b"Package", b"Source"}:
        return "debcontrol"
    if re.search(rb"(?m)^\s*machine\s+\S+", head) and re.search(
        rb"(?m)^\s*(?:login|password|account)\s+\S+", head
    ):
        return "netrc"
    if re.search(rb"(?m)^\s*nameserver\s+\S+", head) and all(
        not line.strip()
        or line.strip().startswith((b"#", b";"))
        or re.match(rb"^\s*(?:nameserver|search|domain|options|sortlist)\b", line)
        for line in head.split(b"\n")[:10]
    ):
        return "resolv"
    sysctl_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith((b"#", b";"))
    ][:6]
    if len(sysctl_lines) >= 2 and all(
        re.match(rb"^-?[A-Za-z0-9_]+\.[A-Za-z0-9_.-]+\s*=", line)
        for line in sysctl_lines
    ):
        return "sysctl"
    # Configuration dialects: robots.txt, Xresources, WireGuard, pkg-config,
    # Dockerfiles, systemd units, SSH client config and DNS zones.
    if re.search(rb"(?im)^\s*user-agent\s*:\s*\S", head) and re.search(
        rb"(?im)^\s*(?:disallow|allow|sitemap|crawl-delay)\s*:", head
    ):
        return "robots"
    xresources_line = b""
    for raw_line in head.split(b"\n"):
        candidate_line = raw_line.strip()
        if not candidate_line or candidate_line.startswith((b"!", b"#")):
            continue
        xresources_line = candidate_line
        break
    if re.match(
        rb"^(?:\*[A-Za-z0-9_.*-]+|[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_.*-]+)+)\s*:\s*\S",
        xresources_line,
    ):
        return "xresources"
    if re.search(rb"(?im)^\s*\[Interface\]\s*$", head) and re.search(
        rb"(?im)^\s*(?:PrivateKey|Address|ListenPort)\s*=", head
    ):
        return "wireguard"
    pkgconfig_fields = re.findall(
        rb"(?m)^(?:Name|Version|Description|Libs|Cflags|Requires(?:\.private)?|Libs\.private)\s*:",
        head,
    )
    if len(pkgconfig_fields) >= 2 and re.search(rb"(?m)^(?:Name|Version)\s*:", head):
        return "pkgconfig"
    if head[:60].upper().startswith(b"# SYNTAX=DOCKER/DOCKERFILE"):
        return "dockerfile"
    docker_lines = [
        raw_line.strip()
        for raw_line in head.split(b"\n")
        if raw_line.strip() and not raw_line.strip().startswith(b"#")
    ]
    if (
        docker_lines
        and re.match(rb"(?i)^FROM\s+\S+", docker_lines[0])
        and any(
            re.match(
                rb"(?i)^(?:RUN|CMD|COPY|ADD|ENV|WORKDIR|EXPOSE|ENTRYPOINT|LABEL|ARG|USER|VOLUME|HEALTHCHECK|SHELL|STOPSIGNAL|ONBUILD)\s+",
                line,
            )
            for line in docker_lines[1:4]
        )
    ):
        return "dockerfile"
    if re.search(
        rb"(?m)^\s*\[(?:Unit|Service|Install|Socket|Timer|Mount|Automount|Path|Scope|Slice|Journal|Manager|Match)\]",
        head,
    ):
        return "systemd"
    if re.search(rb"(?im)^\s*Host\s+\S+", head):
        return "sshconfig"
    if re.search(rb"(?m)^\$(?:ORIGIN|TTL)\s+\S+", head) or re.search(
        rb"(?m)^\S+\s+(?:\d+\s+)?(?:IN\s+)?(?:A|AAAA|CNAME|MX|NS|PTR|TXT|SOA|SRV|CAA)\s+\S+",
        head,
    ):
        return "dns"
    # XML application formats must precede logfmt, which matches XML attributes.
    lower_xml_head = head.lower()
    if b"<phyloxml" in lower_xml_head:
        return "phyloxml"
    if b"<winampxml" in lower_xml_head or (
        b"<playlist" in lower_xml_head and b"playstring" in lower_xml_head
    ):
        return "b4s"
    if b"<definitions" in lower_xml_head and (
        b"<porttype" in lower_xml_head or b"xmlns:soap" in lower_xml_head
    ):
        return "wsdl"
    if b"<event" in lower_xml_head and b"sysmon" in lower_xml_head:
        return "sysmon"
    if b"<bom" in lower_xml_head and b"cyclonedx.org" in head[:1200].lower():
        return "cyclonedx"
    if b"<event" in lower_xml_head and (
        b"microsoft.com/windows/eventing" in head[:1200].lower()
        or (b"<system>" in lower_xml_head and b"<provider" in lower_xml_head)
    ) and b"sysmon" not in head[:1200].lower():
        return "winlog"
    # Linux auditd must precede logfmt ("type=... msg=audit(...)").
    if re.search(rb"(?m)^type=[A-Z_]+\s+msg=audit\(\d+(?:\.\d+)?:\d+\):", head):
        return "audit"
    # Observability text: logfmt and InfluxDB line protocol.
    first_line_text = head.split(b"\n", 1)[0].strip()
    if first_line_text.startswith(b"CEF:"):
        return "cef"
    logfmt_pairs = re.findall(
        rb"(?:^|\s)[A-Za-z_][A-Za-z0-9_.-]*=", first_line_text
    )
    if len(logfmt_pairs) >= 2:
        return "logfmt"
    if re.match(
        rb"^[A-Za-z_][A-Za-z0-9_.-]*(?:,[^ \n]+=[^ \n]+)*\s+"
        rb"[A-Za-z_][A-Za-z0-9_.-]*=[^ \n]+(?:\s+\d+)?\s*$",
        first_line_text,
    ):
        return "influx"
    # Ledger/hledger journals: date header followed by indented postings.
    if re.search(rb'(?m)^\d{4}-\d{2}-\d{2}\s+[*!]\s+"', head) or re.match(
        rb'^(?:option|include|plugin)\s+"', first_line_text
    ):
        return "beancount"
    ledger_lines = head.split(b"\n")[:4]
    if (
        ledger_lines
        and re.match(rb"^\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+(?:[*!]\s+)?\S", ledger_lines[0])
        and any(line[:1] in {b" ", b"\t"} and line.strip() for line in ledger_lines[1:])
    ):
        return "ledger"
    # XYZ molecular coordinates: atom count, title line, element x y z rows.
    xyz_lines = head.split(b"\n")
    if (
        len(xyz_lines) >= 3
        and xyz_lines[0].strip().isdigit()
        and re.match(
            rb"^[A-Za-z]{1,3}\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?\s*$",
            xyz_lines[2].strip(),
        )
    ):
        return "xyz"
    # GTF: 9 tab-separated columns with quoted key "value" attributes.
    for raw_line in head.split(b"\n"):
        gtf_line = raw_line.strip()
        if not gtf_line or gtf_line.startswith(b"#"):
            continue
        gtf_columns = gtf_line.split(b"\t")
        if len(gtf_columns) == 9 and re.search(
            rb'[A-Za-z_][A-Za-z0-9_.-]*\s+"', gtf_columns[8]
        ):
            return "gtf"
        break
    # roff man pages, BBCode, Textile, POD, Clustal, Stockholm and registry files.
    if re.search(rb"(?m)^\.TH\s+\S+", head):
        return "man"
    if re.search(
        rb"(?i)\[(?:b|i|u|url|img|quote|code)\b[^\]]*\][^\n]*?\[/(?:b|i|u|url|img|quote|code)\]",
        head,
    ):
        return "bbcode"
    if re.match(rb"^(?:h[1-6]|p|bq|bc|pre|note|table)\.\.?\s", first_line_text):
        return "textile"
    if re.search(rb"(?m)^=(?:head[1-6]|pod|over|item|begin)\b", head):
        return "pod"
    if first_line_text.upper().startswith((b"CLUSTAL", b"MUSCLE", b"MAFFT")):
        return "clustal"
    if text_head.startswith(b"# STOCKHOLM"):
        return "stockholm"
    phylip_lines = [line.strip() for line in head.split(b"\n") if line.strip()][:2]
    if (
        len(phylip_lines) == 2
        and re.match(rb"^\d+\s+\d+$", phylip_lines[0])
        and re.match(rb"^\S+\s+[A-Za-z*?.\-]{2,}", phylip_lines[1])
    ):
        return "phylip"
    if text_head.startswith(b"WINDOWS REGISTRY EDITOR VERSION") or text_head.startswith(b"REGEDIT4"):
        return "reg"
    if text_head.startswith(b"@<TRIPOS>MOLECULE"):
        return "mol2"
    # FIX protocol, CEF, LTSV, StatsD and Graphite telemetry lines.
    if re.match(rb"^8=FIX(?:T)?\.[0-9]+(?:\.[0-9]+)?[\x01|]", head):
        return "fix"
    if first_line_text.startswith(b"CEF:"):
        return "cef"
    ltsv_fields = first_line_text.split(b"\t")
    if len(ltsv_fields) >= 2 and all(
        b":" in field and re.match(rb"^[A-Za-z0-9_.-]+:", field) for field in ltsv_fields
    ):
        return "ltsv"
    if re.match(
        rb"(?i)^[A-Za-z0-9_.:-]+:[-+]?[0-9.eE+-]+(?::[-+]?[0-9.eE+-]+)*\|(?:c|g|ms|h|s)(?:\|[@#][^\s]+)*\s*$",
        first_line_text,
    ):
        return "statsd"
    if re.match(
        rb"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+\s+[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:\s+\d+)?\s*$",
        first_line_text,
    ):
        return "graphite"
    # CUE sheets: TRACK lines with AUDIO/MODE type plus INDEX or FILE.
    if re.search(rb"(?mi)^\s*TRACK\s+\d+\s+(?:AUDIO|MODE\d)", head) and (
        b"INDEX" in head.upper() or b"FILE " in head.upper()
    ):
        return "cue"
    # Bencode dictionaries/lists/integers (including .torrent files).
    if (
        re.match(rb"^d(?:\d+:|e)", head)
        or re.match(rb"^l(?:d|l|i|[0-9]|e)", head)
        or re.match(rb"^i-?\d+e", head)
    ):
        return "bencode"
    # InChI identifiers must precede SMILES (both contain "=" and "/").
    if head.lstrip().startswith(b"InChI="):
        return "inchi"
    smiles_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:5]
    smiles_pattern = re.compile(
        rb"^(?:[BCNOPSFI][A-Za-z0-9@+\-\[\]\(\)=#$:/\.%*]*|"
        rb"Cl[A-Za-z0-9@+\-\[\]\(\)=#$:/\.%*]+|"
        rb"Br[A-Za-z0-9@+\-\[\]\(\)=#$:/\.%*]+|"
        rb"\[[^\]]+\][A-Za-z0-9@+\-\[\]\(\)=#$:/\.%*]*|"
        rb"(?:c1|n1|o1|s1|b1|p1)[A-Za-z0-9@+\-\[\]\(\)=#$:/\.%*]*)"
        rb"(?:\s+\S.*)?$"
    )
    if (
        smiles_lines
        and not head.lstrip().startswith((b"{", b"["))
        and all(smiles_pattern.match(line) for line in smiles_lines)
        and any(
            re.search(rb"[\(\)=\[\]@#]", line.split(None, 1)[0])
            for line in smiles_lines
        )
    ):
        return "smiles"
    if re.match(rb"(?im)^\s*(?:@prefix|prefix)\s+[A-Za-z0-9_.-]*:\s*<[^>\s]+>", head):
        return "turtle"
    nq_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:5]
    if nq_lines and all(
        re.match(
            rb"^(?:<[^>\s]+>|_:[A-Za-z0-9_.-]+)\s+<[^>\s]+>\s+.+\s+(?:<[^>\s]+>|_:[A-Za-z0-9_.-]+)\s+\.\s*$",
            line,
        )
        for line in nq_lines
    ):
        return "nquads"
    nt_lines = [
        line.strip()
        for line in head.split(b"\n")
        if line.strip() and not line.strip().startswith(b"#")
    ][:5]
    if nt_lines and all(
        re.match(
            rb"^(?:<[^>\s]+>|_:[A-Za-z0-9_.-]+)\s+<[^>\s]+>\s+.+\s+\.\s*$",
            line,
        )
        for line in nt_lines
    ):
        return "ntriples"
    # logrotate configuration stanzas: path { directive ... }.
    if re.search(rb"(?m)^\s*(?:/[\w./*{}-]+|\"[^\"]+\")\s*\{", head) and re.search(
        rb"(?m)^\s*(?:rotate|daily|weekly|monthly|yearly|hourly|missingok|notifempty|compress|delaycompress|create|sharedscripts|postrotate|prerotate|size)\b",
        head,
    ):
        return "logrotate"
    # OpenAPI / Swagger YAML specifications (JSON uses the .json generic suffix).
    if (
        re.search(rb"(?m)^openapi\s*:", head) and re.search(rb"(?m)^paths\s*:", head)
    ) or (
        re.search(rb"(?m)^swagger\s*:", head) and re.search(rb"(?m)^paths\s*:", head)
    ):
        return "openapi"
    # GraphQL SDL definitions.
    if re.search(
        rb"(?m)^\s*(?:type|input|interface|enum|scalar|union|schema|directive)\s+[A-Za-z_]",
        head,
    ) and b"{" in head:
        return "graphql"
    # Citation File Format (CITATION.cff YAML).
    if re.search(rb"(?m)^cff-version\s*:", head):
        return "cff"
    # OBO ontology stanzas and phyloXML phylogenies.
    if re.search(rb"(?m)^format-version\s*:\s*1\.", head) and (
        b"[Term]" in head or b"[Typedef]" in head
    ):
        return "obo"
    # Grafana Loki streams.
    if (
        stripped_head.startswith(b"{")
        and b'"streams"' in head
        and b'"values"' in head
        and b'"format"' not in head[:200]
    ):
        return "loki"
    # PHP serialize and netstring payloads.
    if re.match(
        rb"^(?:[sibd]:\d+:|N;|a:\d+:\{|O:\d+:\"[^\"]+\":\d+:\{)",
        stripped_head,
    ):
        return "phpserialize"
    netstring_length = re.match(rb"^(\d+):", stripped_head)
    if netstring_length and len(netstring_length.group(1)) <= 9:
        payload_end = netstring_length.end() + int(netstring_length.group(1))
        if payload_end < len(stripped_head) and stripped_head[payload_end : payload_end + 1] == b",":
            return "netstring"
    # EditorConfig, gitattributes and Debian network interfaces.
    if re.search(rb"(?m)^root\s*=\s*(?:true|false)\s*$", head) and re.search(
        rb"(?m)^\s*(?:indent_style|indent_size|end_of_line|charset|trim_trailing_whitespace|insert_final_newline|tab_width|max_line_length)\s*=",
        head,
    ):
        return "editorconfig"
    if re.search(rb"(?m)^iface\s+\S+\s+inet6?\s+\S+", head) and re.search(
        rb"(?m)^\s*(?:auto\s+|allow-\S+|address\s+|netmask\s+|gateway\s+)", head
    ):
        return "interfaces"
    # Round 14 formats: git mailmap, Netplan, JSON Schema, PLINK, InChIKey,
    # perft, ECS, SQL dumps, newline-delimited GeoJSON and Caddyfile.
    mailmap_lines = [line.strip() for line in head.split(b"\n") if line.strip()][:5]
    if mailmap_lines and all(
        re.match(rb"^[^<]*<[^>]+>\s*(?:<[^>]+>)?\s*$", line) and b"@" in line
        for line in mailmap_lines
    ):
        return "mailmap"
    if (
        re.search(rb"(?m)^network\s*:", head)
        and re.search(rb"(?m)^\s*version\s*:\s*2\s*$", head)
        and re.search(rb"(?m)^\s*(?:ethernets|wifis|bonds|bridges|vlans|tunnels|routes)\s*:", head)
    ):
        return "netplan"
    if (
        stripped_head.startswith(b"{")
        and b'"$schema"' in head
        and (b'"properties"' in head or b'"type"' in head)
        and b'"format"' not in head[:200]
    ) or (
        re.search(rb"(?m)^\$schema\s*:", head)
        and re.search(rb"(?m)^(?:type|properties|required)\s*:", head)
    ):
        return "jsonschema"
    first_round14_line = head.split(b"\n", 1)[0].strip()
    if re.match(
        rb"^\S+\s+\S+\s+\S+\s+\S+\s+[012]\s+(?:[012]|-9)(?:\s|$)",
        first_round14_line,
    ):
        return "ped"
    if re.match(
        rb"^\S+\t\S+\t[0-9.+-]+\t\d+\t[ACGTNacgtn-]\t[ACGTNacgtn-](?:\t|$)",
        first_round14_line,
    ):
        return "bim"
    if re.fullmatch(rb"[A-Z]{14}-[A-Z]{10}-[NS]", first_round14_line):
        return "inchikey"
    perft_depths = re.findall(rb"(?m)^\s*depth\s+\d+\s*:\s*\d+", head)
    if len(perft_depths) >= 2 or (perft_depths and b"perft" in head.lower()):
        return "perft"
    if (
        stripped_head.startswith(b"{")
        and b'"ecs.version"' in head
        and b'"@timestamp"' in head
    ):
        return "ecs"
    if re.search(rb"(?im)^INSERT\s+INTO\s+[`\"\w.]+", head) and b"VALUES" in head.upper():
        return "sqldump"
    if re.search(rb"(?m)^\s*(?:[A-Za-z0-9.:/*-]+|@\w+)\s*\{\s*$", head) and re.search(
        rb"(?m)^\s*(?:reverse_proxy|file_server|respond|root|tls|encode|log|handle|redir|basic_auth|header|rewrite|@\w+)\b",
        head,
    ):
        return "caddy"
    # KDL documents: node blocks or nodes with typed key=value properties.
    if re.search(
        rb"(?m)^\s*[A-Za-z_][\w.-]*\s+[A-Za-z_][\w.-]*=(?:\"[^\"\n]*\"|[-+]?\d|true\b|false\b|null\b)",
        head,
    ) or (
        b"{" in head
        and b"}" in head
        and re.search(rb"(?m)^\s*[A-Za-z_][\w.-]*(?:\s+[^{\n]+)?\s*\{\s*$", head)
        and not re.search(rb"(?m)^\s*[A-Za-z_][\w.-]*\s+[^=\n]+;\s*$", head)
    ):
        return "kdl"
    # Round 15 text encodings and GeoHash codes. All require a single well-formed
    # token so ordinary prose, CSV rows or base64 payloads are never claimed.
    encoded_line = head.strip().split(b"\n", 1)[0].strip() if head.strip() else b""
    if len(head.strip().splitlines()) == 1 and re.fullmatch(
        rb"[0123456789bcdefghjkmnpqrstuvwxyz]{6,12}", encoded_line
    ) and (b"=" not in encoded_line and re.search(rb"[0-9]", encoded_line) or len(encoded_line) >= 8):
        return "geohash"
    if re.fullmatch(rb"[A-Z2-7]{16,}={0,6}", encoded_line) and len(encoded_line) % 8 == 0:
        return "base32"
    if (
        len(encoded_line) >= 16
        and re.fullmatch(rb"[0-9A-Za-z!#$%&()*+\-;<=>?@^_`{|}~]+", encoded_line)
        and re.search(rb"[!#$%&()*+\-;<=>?@^_`{|}~]", encoded_line)
    ):
        return "base85"
    return None


def detect(path: str | Path, hint: str | None = None) -> str:
    """Detect the format of an input path.

    Explicit hints win; otherwise use the extension, falling back to magic bytes.
    A directory is always reported as ``dir``.
    """
    if hint:
        return normalize(hint)
    path = Path(path)
    if path.is_dir():
        return "dir"
    ext = suffix_of(path)
    if ext in ALL_FORMATS:
        # Generic container suffixes hide the application format inside them:
        # sitemap.xml, trace.har.json and places.geojson.json are common. When
        # a specific container is detectable from content, prefer it over the
        # generic suffix; an explicit hint still wins above all.
        if ext in {"xml", "json", "txt", "log"}:
            guessed = sniff(path)
            if guessed and guessed in ALL_FORMATS and guessed != ext:
                return guessed
        return ext
    guessed = sniff(path)
    return guessed if guessed and guessed in ALL_FORMATS else ext or "txt"


def group_of(fmt: str) -> str:
    """Return the media group for a canonical format."""
    fmt = normalize(fmt)
    return GROUP_OF.get(fmt, "text" if fmt in GROUPS["text"] else "unknown")


def matches(token: str, fmt: str) -> bool:
    """Match a converter selector token against a format.

    Tokens beginning with ``@`` denote a whole group (e.g. ``@image``).
    """
    fmt = normalize(fmt)
    if token.startswith("@"):
        return fmt in GROUPS.get(token[1:], set())
    return normalize(token) == fmt


def expand(token: str) -> set[str]:
    """Expand a selector token into the set of formats it covers."""
    if token.startswith("@"):
        return set(GROUPS.get(token[1:], set()))
    return {normalize(token)}


def is_known(fmt: str) -> bool:
    return normalize(fmt) in ALL_FORMATS
