"""Extension aliases recognized by convert-anything.

These aliases map real-world file extensions onto the canonical formats in
``formats.GROUPS``. They make the skill accept 2,089 input format names while
keeping the routing graph small: every alias is resolved to one canonical
format before conversion. Text-style aliases are read as UTF-8 text; media
aliases are decoded by content sniffing in ffmpeg/Pillow.
"""

from __future__ import annotations

# Plain text and source-code extensions. All are handled by the text engine.
_TEXT = """
txt text asc ascii log out cfg conf config ini properties settings prefs env dotenv
gitignore gitattributes gitmodules gitkeep editorconfig npmignore dockerignore
eslintignore prettierignore stylelintignore helmignore hgignore svnignore ignore
license licence copyleft readme authors changelog changes history news notes todo
nfo me adoc asciidoc org rst rest tex latex sty cls bib idx ist dtx ins
py pyw pyi pyx pxd pyx rpy sage pyx
js jsx mjs cjs ts tsx mts cts coffee litcoffee
rb rake gemspec guardfile procfile
go mod sum rs java kt kts scala groovy gradle gvy
c h cc cpp cxx hpp hh hxx h++ cu cuh m mm
cs csx fs fsi fsx vb bas pas pp d di nim zig cr v sv svh vhd vhdl
asm s S f f03 f08 f90 f95 f77 for cob cbl ada adb ads agda idr lean
lisp lsp cl clj cljs cljc edn scm rkt ss el elm erl hrl ex exs lm lfe
pl pm t pod r rmd jl lua sql psql awk bash zsh fish csh ksh
php php3 php4 php5 phtml blade razor cshtml vbhtml pug jade haml slim erb
vue svelte astro hbs handlebars mustache ejs njk liquid twig
css scss sass less styl stylus postcss
graphql gql sparql rq ttl nt n3 owl rdf proto thrift avsc avdl capnp fbs
tf tfvars hcl nomad pkr bzl bazel buck make mk cmake ninja dockerfile
justfile rakefile gemfile podfile brewfile npmrc yarnrc pnpmfile
gitconfig hgrc sshconfig hosts passwd group fstab sudoers sysctl crontab
service socket timer target mount automount path scope slice desktop policy
rules link plist manifest xaml axml resx strings plist
sub sup
eml mbox msg mboxrd mboxo mbx
pem key pub crt cer csr pem ca-bundle
url urls webloc locator
patch diff

abap adb ads ahk als aml applescript arc as asy au3 awk bat bicep bzl
cbl cgi circom cljs cpx csh cson d dpr ebuild ecl elm ex exs factor fish
fsi g4 gd glsl gnu gvy hlsl hsc hxml idr kts l lsp matlab mli mts
nix nu pde perl pkl psm1 psd1 purs rake rmd sbt sc scm sml sol styl
svelte tcl toml vala vbs vhd vhdl xaml zig
ackrc agignore aliases bash_history bash_logout bash_profile bashrc
profile zprofile zshrc zsh_history zshsessions inputrc screenrc
tmux.conf vimrc gvimrc emacs spacemacs Xresources Xdefaults gitconfig
gitignore gitattributes gitmodules gitkeep mailmap yarnignore yarnrc
cvsrc curlrc wgetrc netrc dircolors known_hosts authorized_keys
sshconfig ssh_config sshd_config resolv.conf fstab sudoers sysctl.conf
crontab passwd group shadow gshadow services protocols rpc hosts
htaccess htpasswd nginxconf apacheconf squid.conf my.cnf my.ini cnf cf
netdev network
ics ical vcf vcard ldif textile creole mediawiki wiki rdoc pod man
man1 man3 todo readme authors news history changes changelog contributing
license copyleft codeowners
gpx kml osm xspf m3u m3u8 pls cue lst list idx ndx seq aln fasta fa fna
fastq fq sam bed gff gtf genbank gb embl pdb sdf smi inchi xyz cif
gro top itp mdp
justfile rakefile brewfile procfile guardfile props targets nuspec
podspec csproj fsproj vbproj vcproj vcxproj cmake makefile mk bazel ninja
lock cargo
coffee litcoffee iced res resi reason re rei antlr y lex bison wast wat
janet hy fnl xsh wsf nsi iss inf
jinja jinja2 j2 tpl tmpl template ftl vm tag tld dust swig php blade
ddl dml
"""

# Structured text formats with a dedicated converter.
_JSON = """
json jsonc jsonl ndjson geojson topojson jsonld jsonnet avsc
"""

_CSV = """
csv csvw dsv psv tsv tab dat
"""

_XML = """
xml xsd xsl xslt dtd sgml sgm wsdl xmi bpmn opml xspf plist sitemap
"""

_YAML = """
yaml yml
"""

_HTML = """
html htm xhtml shtml asp aspx jsp phtml
"""

_MD = """
md markdown mdown mkd mkdn mdwn mdtext mdx rmd
"""

_INI = """
ini cfg conf config properties settings prefs reg regedit desktop theme
"""

_ENCODED = """
base64 b64 hex urlencoded
"""

# Image formats recognized by Pillow or ffmpeg.
_IMAGE_JPG = """
jpg jpeg jpe jfif jif jfi pjpg
"""
_IMAGE_PNG = """
png apng
"""
_IMAGE_GIF = """
gif gif87a gif89a
"""
_IMAGE_BMP = """
bmp dib
"""
_IMAGE_WEBP = """
webp
"""
_IMAGE_TIFF = """
tif tiff
"""
_IMAGE_ICO = """
ico cur
"""
_IMAGE_OTHER = """
psd eps ps ai raw cr2 nef arw dng heic heif avif jxl dds exr hdr
"""
_IMAGE_PPM = """
ppm pnm
"""
_IMAGE_PGM = """
pgm
"""
_IMAGE_PBM = """
pbm
"""
_IMAGE_TGA = """
tga targa icb vda vst
"""

# Audio containers and codec names understood by ffmpeg.
_AUDIO_MP3 = """
mp3 mp2 mp1 mpga mpa
"""
_AUDIO_WAV = """
wav wave bwf rf64
"""
_AUDIO_FLAC = """
flac fla
"""
_AUDIO_M4A = """
m4a m4p m4r alac
"""
_AUDIO_OGG = """
ogg oga ogm spx
"""
_AUDIO_OPUS = """
opus
"""
_AUDIO_WMA = """
wma asf wm
"""
_AUDIO_AIFF = """
aiff aif aifc snd au ape mpc tta dts dtshd gsm voc
ra ram mka mid midi xspf m3u m3u8 pls cue dsf dff mp1
"""
_AUDIO_AC3 = """
ac3
"""
_AUDIO_EAC3 = """
eac3 ec3
"""
_AUDIO_M4B = """
m4b
"""
_AUDIO_CAF = """
caf
"""
_AUDIO_AMR = """
amr awb
"""
_AUDIO_WV = """
wv wavpack
"""

# Video containers and codec names understood by ffmpeg.
_VIDEO_MP4 = """
mp4 mp4v f4v
"""
_VIDEO_MKV = """
mkv mk3d mka mks
"""
_VIDEO_WEBM = """
webm
"""
_VIDEO_AVI = """
avi divx xvid
"""
_VIDEO_MOV = """
mov qt
"""
_VIDEO_FLV = """
flv
"""
_VIDEO_WMV = """
wmv asx
"""
_VIDEO_OTHER = """
mpg mpeg mpe m2v m1v dv mxf mvi nsv nut pva
pvr qcp roq shn smv swf tts vc1 vro wtv yuv dvr-ms rm rmvb asf
"""
_VIDEO_M4V = """
m4v
"""
_VIDEO_TS = """
ts mts m2ts m2t
"""
_VIDEO_OGV = """
ogv
"""
_VIDEO_3GP = """
3gp 3g2
"""
_VIDEO_VOB = """
vob
"""

_ARCHIVE_ZIP = """
zip jar war apk whl crx vsix ipa
"""
_ARCHIVE_TAR = """
tar
"""
_ARCHIVE_TAR_GZ = """
tar.gz tgz
"""
_ARCHIVE_TAR_BZ2 = """
tar.bz2 tbz tbz2
"""
_ARCHIVE_TAR_XZ = """
tar.xz txz
"""
_ARCHIVE_7Z = """
7z
"""
_ARCHIVE_GZ = """
gz gzip
"""
_ARCHIVE_BZ2 = """
bz2 bzip2
"""
_ARCHIVE_XZ = """
xz
"""
_DOCUMENT_DOCX = """
docx docm dotx dotm
"""
_DOCUMENT_XLSX = """
xlsx xlsm xlsb xltx xltm
"""
_DOCUMENT_PPTX = """
pptx pptm potx potm
"""
_DOCUMENT_ODF = """
odt ods odp odb
"""
_DOCUMENT_EPUB = """
epub
"""
_DOCUMENT_RTF = """
rtf
"""
_DOCUMENT_IPYNB = """
ipynb
"""
_DOCUMENT_FB2 = """
fb2
"""
_SUBTITLE_SRT = """
srt
"""
_SUBTITLE_VTT = """
vtt webvtt
"""
_SUBTITLE_ASS = """
ass
"""
_SUBTITLE_SSA = """
ssa
"""
_SUBTITLE_SBV = """
sbv
"""
_SUBTITLE_LRC = """
lrc
"""

_GROUPS: dict[str, str] = {
    "txt": _TEXT,
    "json": _JSON,
    "csv": _CSV,
    "xml": _XML,
    "yaml": _YAML,
    "html": _HTML,
    "md": _MD,
    "ini": _INI,
    "base64": _ENCODED,
    "jpg": _IMAGE_JPG,
    "png": _IMAGE_PNG,
    "gif": _IMAGE_GIF,
    "bmp": _IMAGE_BMP,
    "webp": _IMAGE_WEBP,
    "tiff": _IMAGE_TIFF,
    "ico": _IMAGE_ICO,
    "ppm": _IMAGE_PPM,
    "pgm": _IMAGE_PGM,
    "pbm": _IMAGE_PBM,
    "tga": _IMAGE_TGA,
    "pdf": _IMAGE_OTHER,
    "mp3": _AUDIO_MP3,
    "wav": _AUDIO_WAV,
    "flac": _AUDIO_FLAC,
    "m4a": _AUDIO_M4A,
    "ogg": _AUDIO_OGG,
    "opus": _AUDIO_OPUS,
    "wma": _AUDIO_WMA,
    "aiff": _AUDIO_AIFF,
    "ac3": _AUDIO_AC3,
    "eac3": _AUDIO_EAC3,
    "m4b": _AUDIO_M4B,
    "caf": _AUDIO_CAF,
    "amr": _AUDIO_AMR,
    "wv": _AUDIO_WV,
    "mp4": _VIDEO_MP4 + "\n" + _VIDEO_OTHER,
    "mkv": _VIDEO_MKV,
    "webm": _VIDEO_WEBM,
    "avi": _VIDEO_AVI,
    "mov": _VIDEO_MOV,
    "flv": _VIDEO_FLV,
    "wmv": _VIDEO_WMV,
    "m4v": _VIDEO_M4V,
    "ts": _VIDEO_TS,
    "ogv": _VIDEO_OGV,
    "3gp": _VIDEO_3GP,
    "vob": _VIDEO_VOB,
    "zip": _ARCHIVE_ZIP,
    "tar": _ARCHIVE_TAR,
    "tar.gz": _ARCHIVE_TAR_GZ,
    "tar.bz2": _ARCHIVE_TAR_BZ2,
    "tar.xz": _ARCHIVE_TAR_XZ,
    "7z": _ARCHIVE_7Z,
    "gz": _ARCHIVE_GZ,
    "bz2": _ARCHIVE_BZ2,
    "xz": _ARCHIVE_XZ,
    "docx": _DOCUMENT_DOCX,
    "xlsx": _DOCUMENT_XLSX,
    "pptx": _DOCUMENT_PPTX,
    "odt": _DOCUMENT_ODF,
    "epub": _DOCUMENT_EPUB,
    "rtf": _DOCUMENT_RTF,
    "ipynb": _DOCUMENT_IPYNB,
    "fb2": _DOCUMENT_FB2,
    "srt": _SUBTITLE_SRT,
    "vtt": _SUBTITLE_VTT,
    "ass": _SUBTITLE_ASS,
    "ssa": _SUBTITLE_SSA,
    "sbv": _SUBTITLE_SBV,
    "lrc": _SUBTITLE_LRC,
}

EXTENSION_ALIASES: dict[str, str] = {}
for _canonical, _blob in _GROUPS.items():
    for _token in _blob.split():
        _token = _token.strip().lower().lstrip(".")
        if _token:
            EXTENSION_ALIASES.setdefault(_token, _canonical)

# Newly added canonical formats. Some of these tokens existed as broad aliases
# (jsonl -> json, toml -> txt, eps -> pdf); direct assignment promotes them to
# first-class formats so the router can model real conversions instead of a
# generic text/passthrough fallback.
_CANONICAL_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "jsonl": ("jsonl", "ndjson", "jsonlines"),
    "toml": ("toml", "tml"),
    "ttml": ("ttml", "dfxp", "ttml2"),
    "zst": ("zst", "zstd", "zstd22"),
    "br": ("br", "brotli"),
    "eps": ("eps", "epsi", "epsf"),
    "xbm": ("xbm",),
    "plist": ("plist", "bplist"),
    "properties": ("properties", "props"),
    "sqlite": ("sqlite", "sqlite3", "db", "db3", "s3db"),
    "eml": ("eml", "emlx"),
    "mbox": ("mbox", "mbx"),
    "ics": ("ics", "ical", "ifb"),
    "vcf": ("vcf", "vcard"),
    "gpx": ("gpx", "gpx1", "gpx2"),
    "sub": ("sub", "subviewer"),
    "smi": ("smi", "sami"),
    "kml": ("kml", "kmlxml"),
    "geojson": ("geojson", "geo.json"),
    "wkt": ("wkt", "ewkt"),
    "rss": ("rss", "rss2", "rss1"),
    "atom": ("atom", "atom1"),
    "sitemap": ("sitemap", "sitemapxml"),
    "har": ("har", "harfile"),
    "junit": ("junit", "junitxml"),
    "dot": ("dot", "gv", "graphviz"),
    "dotenv": ("dotenv", "env"),
    "fasta": ("fasta", "fa", "fna", "faa", "fas", "fsa", "seq", "fasta.gz"),
    "fastq": ("fastq", "fq"),
    "bed": ("bed", "bedgraph", "bg"),
    "gff": ("gff", "gff3", "gff2"),
    "genbank": ("genbank", "gb", "gbk", "genbank.gz"),
    "qif": ("qif", "qft"),
    "ofx": ("ofx", "ofc"),
    "mermaid": ("mermaid", "mmd", "mermaid.md"),
    "rst": ("rst", "rest", "restructuredtext"),
    "org": ("org", "orgmode", "emacs-org"),
    "syslog": ("syslog", "sysloglog", "messages"),
    "accesslog": ("accesslog", "apachelog", "nginxlog", "access.log"),
    "hosts": ("hosts", "hostfile", "etchosts"),
    "arff": ("arff",),
    "libsvm": ("libsvm", "svm"),
    "obj": ("obj", "wavefront", "wavefront-obj"),
    "stl": ("stl", "stlascii"),
    "ply": ("ply", "stanford-ply"),
    "off": ("off", "offmesh"),
    "patch": ("patch", "diff", "udiff", "unified-diff"),
    "mt940": ("mt940",),
    "bib": ("bib", "bibtex"),
    "ris": ("ris",),
    "cbor": ("cbor",),
    "msgpack": ("msgpack", "mpk"),
    "bson": ("bson",),
    "pdb": ("pdb",),
    "sam": ("sam",),
    "newick": ("newick", "nwk"),
    "crontab": ("crontab", "cron"),
    "fstab": ("fstab",),
    "ldif": ("ldif",),
    "desktop": ("desktop",),
    "adoc": ("adoc", "asciidoc"),
    "mediawiki": ("mediawiki", "wikitext"),
    "tex": ("tex", "latex"),
    "prometheus": ("prometheus", "prom"),
    "pcap": ("pcap",),
    "sdf": ("sdf",),
    "osm": ("osm",),
    "jsonc": ("jsonc",),
    "pbtxt": ("pbtxt", "textproto", "prototxt", "textformat"),
    "systemd": ("systemd", "unit", "service", "socket", "timer", "target", "mount", "automount", "scope", "slice"),
    "sshconfig": ("sshconfig", "ssh_config", "ssh-config"),
    "dns": ("dns", "zone", "zonefile", "bindzone", "dnszone"),
    "logfmt": ("logfmt",),
    "influx": ("influx", "influxdb", "influx-line-protocol"),
    "ledger": ("ledger", "hledger"),
    "camt": ("camt", "camt053", "camt.053", "camt052", "camt.052", "camt054", "camt.054", "iso20022"),
    "gtf": ("gtf",),
    "xyz": ("xyz",),
    "pgn": ("pgn",),
    "sgf": ("sgf",),
    "tcx": ("tcx",),
    "nmea": ("nmea", "nmea0183"),
    "opml": ("opml",),
    "gcode": ("gcode", "g-code", "gco", "ngc"),
    "mhtml": ("mhtml", "mht", "mhtl"),
    "warc": ("warc",),
    "bbcode": ("bbcode",),
    "man": ("man", "manpage", "roff", "nroff", "troff"),
    "reg": ("reg", "winreg"),
    "pem": ("pem", "pemfile"),
    "der": ("der",),
    "statsd": ("statsd",),
    "graphite": ("graphite",),
    "cef": ("cef",),
    "ltsv": ("ltsv",),
    "fix": ("fix",),
    "beancount": ("beancount",),
    "mol2": ("mol2",),
    "clustal": ("clustal", "clustalw", "clustal-omega", "aln"),
    "stockholm": ("stockholm", "sto"),
    "pcapng": ("pcapng",),
    "textile": ("textile",),
    "creole": ("creole",),
    "pod": ("pod",),
    "m3u": ("m3u", "m3u8"),
    "pls": ("pls",),
    "xspf": ("xspf",),
    "cue": ("cue", "cuesheet"),
    "xresources": ("xresources", "xrdb", "xdefaults"),
    "dockerfile": ("dockerfile", "containerfile"),
    "pkgconfig": ("pkgconfig", "pc", "pkg-config"),
    "wireguard": ("wireguard", "wgconf", "wg"),
    "robots": ("robots", "robotstxt"),
    "errorlog": ("errorlog", "apacherelog", "nginxerrorlog", "iiserrorlog"),
    "w3clog": ("w3clog", "w3c", "iislog", "w3cextended"),
    "netflow": ("netflow", "nf5", "netflow5", "netflowv5"),
    "nmap": ("nmap", "nmapxml", "nmap-xml"),
    "npy": ("npy", "numpy"),
    "wig": ("wig", "wiggle"),
    "phylip": ("phylip", "phy", "phylip-relaxed", "phylip-interleaved"),
    "cml": ("cml", "cmlxml", "xml-cml"),
    "sexp": ("sexp", "s-expr", "s-expression"),
    "bencode": ("bencode", "benc", "torrent"),
    "jwt": ("jwt", "jws"),
    "rdoc": ("rdoc",),
    "spdx": ("spdx", "spdxtv", "spdx-tag-value"),
    "po": ("po", "pot", "gettext"),
    "gedcom": ("gedcom", "ged", "gedcom5", "gedcom551"),
    "hcl": ("hcl", "hcl2", "tf", "tfvars", "terraform"),
    "nginx": ("nginx", "nginxconf", "nginx.conf", "nginxconfig"),
    "apacheconf": ("apacheconf", "apache", "httpd", "httpdconf", "htaccess", "apache2"),
    "gitconfig": ("gitconfig", "gitconfigfile"),
    "makefile": ("makefile", "make", "mk", "gnumake"),
    "debcontrol": ("debcontrol", "deb822", "dsc", "control"),
    "netrc": ("netrc", "netrcfile"),
    "resolv": ("resolv", "resolvconf", "resolv.conf"),
    "sysctl": ("sysctl", "sysctlconf", "sysctl.conf"),
    "sshpubkey": ("sshpubkey", "pubkey", "authorized_keys", "authorizedkeys", "id_rsa.pub", "id_ed25519.pub", "id_ecdsa.pub"),
    "knownhosts": ("knownhosts", "known_hosts", "sshknownhosts"),
    "leef": ("leef", "qradar", "leeflog"),
    "zeek": ("zeek", "bro", "zeeklog", "zeektsv"),
    "snort": ("snort", "snortalert", "snortlog", "suricata"),
    "nexus": ("nexus", "nex", "nxs", "nexusfile"),
    "mmcif": ("mmcif", "cif", "pdbx", "mmcifile"),
    "smiles": ("smiles", "cansmiles", "isomericsmiles"),
    "edn": ("edn", "clojure", "clj", "cljs", "cljc"),
    "gml": ("gml", "gmlgraph", "graphmodeling"),
    "ntriples": ("ntriples", "nt", "ntriple", "rdfnt"),
    "dotm": ("dotm", "wordmacrotemplate"),
    "xltm": ("xltm", "excelmacrotemplate"),
    "xlam": ("xlam", "exceladdin"),
    "potm": ("potm", "powerpointmacrotemplate"),
    "ppsx": ("ppsx", "ppshow"),
    "ppsm": ("ppsm", "ppshowmacro"),
    "fodt": ("fodt", "flatodt", "flatoft"),
    "fods": ("fods", "flatods"),
    "fodp": ("fodp", "flatodp"),
    "wordml": ("wordml", "word2003xml", "wordprocessingml"),
    "spreadsheetml": ("spreadsheetml", "excel2003xml", "excelxml"),
    "xps": ("xps", "oxps"),
    "ofd": ("ofd", "ofdx"),
    "sylk": ("sylk", "slk"),
    "dif": ("dif", "difdata"),
    "dbf": ("dbf", "dbase", "dbase3", "dbaseiv"),
    "gnumeric": ("gnumeric", "gnm"),
    "vsdx": ("vsdx",),
    "drawio": ("drawio", "dio", "diagramsnet"),
    "msg": ("msg", "outlookmsg", "outlook"),
    "mobi": ("mobi", "mobipocket", "kindle", "azw"),
    "azw3": ("azw3", "kf8"),
    "emlx": ("emlx", "applemail"),
    "abw": ("abw", "abiword"),
    "csljson": ("csljson", "csl", "csljsonbiblio"),
    "nbib": ("nbib", "medline", "pubmed"),
    "endnote": ("endnote", "enw", "endnoteenl"),
    "mods": ("mods", "modsxml"),
    "ttf": ("ttf", "truetype", "sfnt"),
    "otf": ("otf", "opentype"),
    "woff": ("woff", "webfont"),
    "paf": ("paf", "pairwise"),
    "gfa": ("gfa", "gfa1", "gfa2"),
    "embl": ("embl", "emblflatfile"),
    "nquads": ("nquads", "nq", "rdfnquads"),
    "turtle": ("turtle", "ttl", "rdfturtle"),
    "asx": ("asx", "asxplaylist"),
    "wpl": ("wpl", "wplplaylist"),
    "scc": ("scc", "scenarist", "cea608"),
    "mpl2": ("mpl2", "mpl2subtitle"),
    "doc": ("doc", "word97", "wordbinary", "msword"),
    "xls": ("xls", "excel97", "excelbinary", "msexcel"),
    "ppt": ("ppt", "powerpoint97", "powerpointbinary", "mspowerpoint"),
    "ar": ("ar", "unixar", "ararchive"),
    "cpio": ("cpio", "newc", "odc"),
    "lzma": ("lzma", "lzmaalone"),
    "lzip": ("lzip", "lz"),
    "ttc": ("ttc", "ttcollection", "truetypecollection"),
    "bdf": ("bdf", "bitmapfont"),
    "mol": ("mol", "molfile", "mdlmol"),
    "pdbqt": ("pdbqt", "autodock", "autodockpdbqt"),
    "fen": ("fen", "forsythedwards"),
    "epd": ("epd", "extendedposition"),
    "json5": ("json5", "json5file"),
    "hjson": ("hjson", "humanjson"),
    "ubjson": ("ubjson", "universalbinaryjson", "ubj"),
    "3mf": ("3mf", "threemf"),
    "gltf": ("gltf", "gltf2"),
    "smil": ("smil", "smilplaylist"),
    "usf": ("usf", "universalsubtitle", "usfsubtitle"),
}
for _canonical, _tokens in _CANONICAL_EXTENSIONS.items():
    for _token in _tokens:
        EXTENSION_ALIASES[_token] = _canonical

# ffmpeg demuxer/container names accepted as input format identifiers.
_FFMPEG_ALIASES = {
    "3dostr": "mp4",
    "4xm": "mp4",
    "aa": "mp4",
    "aac": "wav",
    "aax": "mp4",
    "ac3": "wav",
    "ac4": "mp4",
    "ace": "mp3",
    "acm": "mp4",
    "act": "mp3",
    "adf": "mp4",
    "adp": "mp4",
    "ads": "mp4",
    "adx": "mp4",
    "aea": "mp3",
    "afc": "mp4",
    "aiff": "mp3",
    "aix": "mp4",
    "alaw": "wav",
    "alias_pix": "png",
    "alp": "mp4",
    "amr": "mp4",
    "amrnb": "mp4",
    "amrwb": "mp4",
    "anm": "mp4",
    "apac": "mp4",
    "apc": "mp4",
    "ape": "mp3",
    "apm": "mp4",
    "apng": "mp4",
    "aptx": "wav",
    "aptx_hd": "wav",
    "aqtitle": "mp4",
    "argo_asf": "mp4",
    "argo_brp": "mp4",
    "argo_cvg": "mp4",
    "asf": "mp4",
    "asf_o": "mp4",
    "ass": "mp4",
    "ast": "mp3",
    "au": "mp4",
    "av1": "mp4",
    "avi": "mp3",
    "avisynth": "mp4",
    "avr": "mp3",
    "avs": "mp4",
    "avs2": "mp4",
    "avs3": "mp4",
    "bethsoftvid": "mp4",
    "bfi": "mp4",
    "bfstm": "mp4",
    "bin": "mp4",
    "bink": "mp4",
    "binka": "mp3",
    "bit": "mp4",
    "bitpacked": "mp4",
    "bmp_pipe": "png",
    "bmv": "mp4",
    "boa": "mp3",
    "bonk": "mp4",
    "brender_pix": "png",
    "brstm": "mp4",
    "c93": "mp4",
    "caf": "mp3",
    "cavsvideo": "wav",
    "cdg": "mp4",
    "cdxl": "mp4",
    "cine": "mp4",
    "codec2": "mp4",
    "codec2raw": "mp4",
    "concat": "mp4",
    "cri_pipe": "mp4",
    "dash": "mp4",
    "data": "mp4",
    "daud": "mp3",
    "dcstr": "mp4",
    "dds_pipe": "mp4",
    "derf": "mp4",
    "dfa": "mp4",
    "dfpwm": "mp4",
    "dhav": "mp4",
    "dirac": "mp4",
    "dnxhd": "mp4",
    "dpx_pipe": "mp4",
    "dsf": "mp4",
    "dshow": "mp4",
    "dsicin": "mp4",
    "dss": "mp3",
    "dts": "mp4",
    "dtshd": "mp4",
    "dv": "mp4",
    "dvbsub": "mp4",
    "dvbtxt": "mp4",
    "dxa": "mp4",
    "ea": "mp4",
    "ea_cdata": "mp4",
    "eac3": "wav",
    "epaf": "mp3",
    "evc": "mp4",
    "exr_pipe": "mp4",
    "f32be": "wav",
    "f32le": "wav",
    "f64be": "wav",
    "f64le": "wav",
    "ffmetadata": "mp4",
    "film_cpk": "mp4",
    "filmstrip": "mp4",
    "fits": "png",
    "flac": "wav",
    "flic": "mp4",
    "flv": "mp4",
    "frm": "mp4",
    "fsb": "mp4",
    "fwse": "mp3",
    "g722": "mp4",
    "g723_1": "mp4",
    "g726": "mp4",
    "g726le": "mp4",
    "g729": "mp4",
    "gdigrab": "mp4",
    "gdv": "mp4",
    "gem_pipe": "mp4",
    "genh": "mp4",
    "gif": "png",
    "gif_pipe": "png",
    "gsm": "mp4",
    "gxf": "mp4",
    "h261": "mp4",
    "h263": "mp4",
    "h264": "mp4",
    "hca": "mp4",
    "hcom": "mp4",
    "hdr_pipe": "mp4",
    "hevc": "mp4",
    "hls": "mp4",
    "hnm": "mp4",
    "iamf": "wav",
    "ico": "mp4",
    "idcin": "mp4",
    "idf": "mp4",
    "iff": "mp4",
    "ifv": "mp4",
    "ilbc": "mp4",
    "image2": "png",
    "image2pipe": "png",
    "imf": "mp4",
    "ingenient": "png",
    "ipmovie": "mp4",
    "ipu": "mp4",
    "ircam": "mp3",
    "iss": "mp4",
    "iv8": "mp4",
    "ivf": "mp4",
    "ivr": "mp4",
    "j2k_pipe": "mp4",
    "jacosub": "mp4",
    "jpeg_pipe": "png",
    "jpegls_pipe": "png",
    "jpegxl_anim": "png",
    "jpegxl_pipe": "png",
    "jv": "png",
    "kux": "mp4",
    "kvag": "mp4",
    "laf": "mp3",
    "lavfi": "mp4",
    "lc3": "mp4",
    "libcdio": "mp4",
    "libgme": "mp3",
    "libmodplug": "mp4",
    "libopenmpt": "mp4",
    "live_flv": "mp4",
    "lmlm4": "mp4",
    "loas": "mp3",
    "lrc": "mp4",
    "luodat": "mp4",
    "lvf": "mp4",
    "lxf": "mp4",
    "m4v": "mp4",
    "matroska,webm": "mp4",
    "mca": "mp3",
    "mcc": "mp4",
    "mgsts": "mp4",
    "microdvd": "mp4",
    "mjpeg": "png",
    "mjpeg_2000": "png",
    "mlp": "mp4",
    "mlv": "mp4",
    "mm": "mp4",
    "mmf": "mp4",
    "mods": "mp4",
    "moflex": "mp4",
    "mov,mp4,m4a,3gp,3g2,mj2": "mp4",
    "mp3": "mp3",
    "mpc": "mp4",
    "mpc8": "mp4",
    "mpeg": "mp4",
    "mpegts": "mp4",
    "mpegtsraw": "mp4",
    "mpegvideo": "mp4",
    "mpjpeg": "png",
    "mpl2": "mp4",
    "mpsub": "mp4",
    "msf": "mp4",
    "msnwctcp": "mp4",
    "msp": "mp4",
    "mtaf": "mp4",
    "mtv": "mp4",
    "mulaw": "wav",
    "musx": "mp4",
    "mv": "png",
    "mvi": "png",
    "mxf": "mp4",
    "mxg": "mp4",
    "nc": "mp4",
    "nistsphere": "mp3",
    "nsp": "mp3",
    "nsv": "mp4",
    "nut": "mp4",
    "nuv": "mp4",
    "obu": "mp4",
    "ogg": "mp4",
    "oma": "mp3",
    "osq": "mp4",
    "paf": "mp4",
    "pam_pipe": "mp4",
    "pbm_pipe": "mp4",
    "pcx_pipe": "mp4",
    "pdv": "mp4",
    "pfm_pipe": "mp4",
    "pgm_pipe": "mp4",
    "pgmyuv_pipe": "mp4",
    "pgx_pipe": "mp4",
    "phm_pipe": "mp4",
    "photocd_pipe": "mp4",
    "pictor_pipe": "mp4",
    "pjs": "mp4",
    "pmp": "mp4",
    "png_pipe": "png",
    "pp_bnk": "mp3",
    "ppm_pipe": "mp4",
    "psd_pipe": "mp4",
    "psxstr": "mp4",
    "pva": "mp4",
    "pvf": "mp3",
    "qcp": "mp4",
    "qdraw_pipe": "mp4",
    "qoa": "mp4",
    "qoi_pipe": "mp4",
    "r3d": "mp4",
    "rawvideo": "mp4",
    "rcwt": "mp4",
    "realtext": "mp4",
    "redspark": "mp4",
    "rka": "mp3",
    "rl2": "mp4",
    "rm": "mp4",
    "roq": "mp4",
    "rpl": "mp4",
    "rsd": "mp4",
    "rso": "mp4",
    "rtp": "mp4",
    "rtsp": "mp4",
    "s16be": "wav",
    "s16le": "wav",
    "s24be": "wav",
    "s24le": "wav",
    "s32be": "wav",
    "s32le": "wav",
    "s337m": "mp4",
    "s8": "wav",
    "sami": "mp4",
    "sap": "mp4",
    "sbc": "mp4",
    "sbg": "mp4",
    "scc": "mp4",
    "scd": "mp4",
    "sdns": "mp4",
    "sdp": "mp4",
    "sdr2": "mp4",
    "sds": "mp3",
    "sdx": "mp4",
    "ser": "zip",
    "sga": "png",
    "sgi_pipe": "mp4",
    "shn": "mp4",
    "siff": "mp4",
    "simbiosis_imx": "mp4",
    "sln": "wav",
    "smjpeg": "png",
    "smk": "mp4",
    "smush": "mp4",
    "sol": "mp4",
    "sox": "mp3",
    "spdif": "mp4",
    "srt": "mp4",
    "stl": "mp4",
    "subviewer": "mp4",
    "subviewer1": "mp4",
    "sunrast_pipe": "mp4",
    "sup": "mp4",
    "svag": "mp4",
    "svg_pipe": "mp4",
    "svs": "mp4",
    "swf": "mp4",
    "tak": "mp4",
    "tedcaptions": "mp4",
    "thp": "mp4",
    "tiertexseq": "mp4",
    "tiff_pipe": "png",
    "tmv": "mp4",
    "truehd": "mp4",
    "tta": "mp3",
    "tty": "mp4",
    "txd": "mp4",
    "ty": "mp4",
    "u16be": "wav",
    "u16le": "wav",
    "u24be": "wav",
    "u24le": "wav",
    "u32be": "wav",
    "u32le": "wav",
    "u8": "wav",
    "usm": "mp4",
    "v210": "zip",
    "v210x": "zip",
    "vag": "mp4",
    "vbn_pipe": "mp4",
    "vc1": "mp4",
    "vc1test": "mp4",
    "vfwcap": "mp4",
    "vidc": "wav",
    "vividas": "mp4",
    "vivo": "mp4",
    "vmd": "mp4",
    "vobsub": "mp4",
    "voc": "mp3",
    "vpk": "mp4",
    "vplayer": "mp4",
    "vqf": "mp4",
    "vvc": "mp4",
    "w64": "mp4",
    "wady": "mp4",
    "wav": "mp3",
    "wavarc": "zip",
    "wc3movie": "mp4",
    "webm_dash_manifest": "mp4",
    "webp_pipe": "png",
    "webvtt": "mp4",
    "wsaud": "mp3",
    "wsd": "mp4",
    "wsvqa": "mp4",
    "wtv": "mp4",
    "wv": "mp4",
    "wve": "mp3",
    "xa": "mp4",
    "xbin": "mp4",
    "xbm_pipe": "mp4",
    "xmd": "mp4",
    "xmv": "mp4",
    "xpm_pipe": "mp4",
    "xvag": "mp4",
    "xwd_pipe": "mp4",
    "xwma": "mp4",
    "yop": "mp4",
    "yuv4mpegpipe": "mp4",
}
for _k, _v in _FFMPEG_ALIASES.items():
    EXTENSION_ALIASES.setdefault(_k, _v)

# Codec and container family names users say out loud.
_CODEC_ALIASES = {
    "h264": "mp4",
    "h265": "mp4",
    "hevc": "mp4",
    "avc": "mp4",
    "matroska": "mkv",
    "vp8": "webm",
    "vp9": "webm",
    "av1": "webm",
    "x264": "mp4",
    "x265": "mp4",
}
for _k, _v in _CODEC_ALIASES.items():
    EXTENSION_ALIASES.setdefault(_k, _v)

# Round 9 aliases: ODF templates/graphics, Debian packages, Unix compress,
# MicroDVD, COLLADA/AMF, XPM/PSD, MP2/AU/MPG, KDL, TAP, AFM, IGC and logrotate.
_EXTRA_ALIASES = {
    "odg": ("odg", "opendocumentgraphics", "odgraphics"),
    "fodg": ("fodg", "flatodg", "flatodgraphics"),
    "ott": ("ott", "opendocumenttexttemplate", "odttemplate"),
    "ots": ("ots", "opendocumentspreadsheettemplate", "odstemplate"),
    "otp": ("otp", "opendocumentpresentationtemplate", "odptemplate"),
    "deb": ("deb", "debian", "debianpackage", "udeb"),
    "z": ("z", "unixcompress"),
    "microdvd": ("microdvd", "microdvdsub", "mvd"),
    "dae": ("dae", "collada", "colladaxml"),
    "amf": ("amf", "amfxml", "additivemanufacturing"),
    "xpm": ("xpm", "xpixmap", "xpixmapimage"),
    "psd": ("psd", "photoshop", "photoshopdocument"),
    "mp2": ("mp2", "mpeg2audio", "mpa"),
    "au": ("au", "snd", "sunaudio", "nextaudio"),
    "mpg": ("mpg", "mpegps", "mpeg1", "mpeg2", "mpegvideo", "mpegprogramstream"),
    "kdl": ("kdl", "kdlfile"),
    "tap": ("tap", "testanything", "testanythingprotocol"),
    "afm": ("afm", "adobefontmetrics", "fontmetrics"),
    "igc": ("igc", "igcfile", "flightlog"),
    "logrotate": ("logrotate", "logrotateconf", "logrotateconfig"),
}
for _canonical, _names in _EXTRA_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 10 aliases: cursor/FLI images, MP1/Voc, raw MPEG video, ZIP-based
# packages, DocBook/PostScript, SARIF/Gherkin, GROMACS/PQR, proxy and DNS
# service configs, RON, UCI move lists and NumPy archives.
_EXTRA_ALIASES = {
    "cur": ("cur", "cursor", "wincursor"),
    "fli": ("fli", "flic", "autodeskfli"),
    "gsm": ("gsm", "gsm610", "gsmaudio"),
    "voc": ("voc", "creativevoice", "soundblastervoice"),
    "m1v": ("m1v", "rawmpeg1", "mpeg1video"),
    "m2v": ("m2v", "rawmpeg2", "mpeg2video"),
    "jar": ("jar", "javaarchive"),
    "apk": ("apk", "androidpackage"),
    "whl": ("whl", "wheel", "pythonwheel"),
    "docbook": ("docbook", "dbk", "docbookxml"),
    "ps": ("ps", "postscript", "epsf"),
    "sarif": ("sarif", "sarifjson"),
    "cucumber": ("cucumber", "gherkin", "feature"),
    "gro": ("gro", "gromacs"),
    "pqr": ("pqr",),
    "haproxy": ("haproxy", "haproxyconf"),
    "dnsmasq": ("dnsmasq", "dnsmasqconf"),
    "ron": ("ron", "rustyobjectnotation"),
    "uci": ("uci", "ucimoves", "ucichess"),
    "npz": ("npz", "numpyarchive"),
}
for _canonical, _names in _EXTRA_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 11 aliases: IM/MSP images, ALAC/G722 audio, H.261/H.263 video,
# ISO 9660 and Python eggs, ODF charts/master documents, TestNG/NUnit reports,
# bedGraph/MAF, Gaussian input, sudoers/squid, journal, ARC and JWK.
_EXTRA_ALIASES = {
    "im": ("im", "imimage"),
    "msp": ("msp", "mspaint"),
    "alac": ("alac", "applelossless"),
    "g722": ("g722", "g722audio"),
    "h261": ("h261", "h261video"),
    "h263": ("h263", "h263video"),
    "iso": ("iso", "iso9660", "cdimage"),
    "egg": ("egg", "pythonegg"),
    "odc": ("odc", "opendocumentchart"),
    "odm": ("odm", "opendocumentmaster"),
    "testng": ("testng", "testngresults"),
    "nunit": ("nunit", "nunitresults"),
    "bedgraph": ("bedgraph", "bedgraphtrack"),
    "maf": ("maf", "multiplealignment"),
    "gjf": ("gjf", "gaussianinput"),
    "sudoers": ("sudoers", "sudoersfile"),
    "squid": ("squid", "squidconf"),
    "journal": ("journal", "journalctl", "systemdjournal"),
    "arc": ("arc", "internetarchivearc"),
    "jwk": ("jwk", "jsonwebkey"),
}
for _canonical, _names in _EXTRA_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 12 aliases: Speex, H.264/HEVC, RPM, code-quality and coverage reports,
# GFF3/BEDPE, ignore/npm/CMake/Kubernetes configs, OpenTelemetry/GELF and PlantUML.
_EXTRA_ALIASES = {
    "spx": ("spx", "speex", "speexaudio"),
    "h264": ("h264", "avc", "h264video", "mpeg4avc"),
    "hevc": ("hevc", "h265", "hevcvideo", "h265video"),
    "rpm": ("rpm", "rpmpackage", "redhatpackage"),
    "cobertura": ("cobertura", "coberturacoverage", "coberturaxml"),
    "trx": ("trx", "visualstudioresults", "mstestresults"),
    "xunit": ("xunit", "xunitresults", "dotnettestresults"),
    "checkstyle": ("checkstyle", "checkstylexml"),
    "pmd": ("pmd", "pmdreport", "pmdxml"),
    "lcov": ("lcov", "lcovcoverage", "lcovinfo"),
    "clover": ("clover", "clovercoverage", "cloverxml"),
    "gff3": ("gff3", "gffversion3"),
    "bedpe": ("bedpe", "pairedendbed"),
    "gitignore": ("gitignore", "gitIgnore"),
    "npmrc": ("npmrc", "npmconfig"),
    "cmake": ("cmake", "cmakelists"),
    "k8s": ("k8s", "kubernetes", "k8smanifest"),
    "otel": ("otel", "opentelemetry", "oteltrace"),
    "gelf": ("gelf", "graylog", "graylogextendedlogformat"),
    "plantuml": ("plantuml", "puml", "plantumldiagram", "umltext"),
}
for _canonical, _names in _EXTRA_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 13 aliases: text encodings, developer configs, HTTP/API specs,
# CITATION.cff, OBO/phyloXML, InChI, PBN, audit/Loki, PHP serialize/netstring
# and Winamp B4S playlists.
_EXTRA_ALIASES = {
    "uu": ("uu", "uuencode", "uudecode"),
    "a85": ("a85", "ascii85", "base85", "adobeascii85"),
    "qp": ("qp", "quotedprintable", "quoted-printable"),
    "editorconfig": ("editorconfig", "editorconfigini", "editorconfigfile"),
    "gitattributes": ("gitattributes", "gitattrs"),
    "gitmodules": ("gitmodules", "gitsubmodules"),
    "interfaces": ("interfaces", "networkinterfaces", "debianinterfaces"),
    "http": ("http", "httpmessage", "httpraw", "httprequest", "httpresponse"),
    "openapi": ("openapi", "openapispec", "swagger", "swagger2", "openapi3"),
    "graphql": ("graphql", "gql", "graphqlschema", "graphqlsdl"),
    "cff": ("cff", "citationfile", "citationcff"),
    "obo": ("obo", "obofile", "ontologyobo", "geneontology"),
    "phyloxml": ("phyloxml", "phyloxmlfile", "phylogenyxml"),
    "inchi": ("inchi", "inchi1s", "iupacinchi"),
    "pbn": ("pbn", "portablebridgenotebook", "bridgenotation", "bridge"),
    "audit": ("audit", "auditlog", "linuxaudit", "auditd"),
    "loki": ("loki", "lokilog", "grafanaloki", "lokistream"),
    "phpserialize": ("phpserialize", "php_serialized", "phpser", "serializedphp"),
    "netstring": ("netstring", "netstrings", "djbnetstring"),
    "b4s": ("b4s", "winampb4s", "b4splaylist"),
}
for _canonical, _names in _EXTRA_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 14 aliases: yEnc/XXencode, Git and Docker configs, Netplan/Caddy,
# JSON Schema/WSDL, PLINK PED/BIM, InChIKey, perft, ECS/Sysmon, SQL dumps,
# FontForge SFD, JWE, StarWriter SXW and newline-delimited GeoJSON.
_EXTRA_ALIASES = {
    "yenc": ("yenc", "yencode", "yencencoded"),
    "xxencode": ("xxencode", "xxenc", "xx"),
    "mailmap": ("mailmap", "gitmailmap"),
    "codeowners": ("codeowners", "githubcodeowners"),
    "dockerignore": ("dockerignore", "dockerignorefile"),
    "netplan": ("netplan", "netplanconf", "netplanyaml"),
    "jsonschema": ("jsonschema", "jsonschemafile", "schemadoc"),
    "wsdl": ("wsdl", "webservicesdescription"),
    "ped": ("ped", "plinkped", "pedigree"),
    "bim": ("bim", "plinkbim", "bimarker"),
    "inchikey": ("inchikey", "inchikeyhash", "iupacinchikey"),
    "perft": ("perft", "perftresults", "movecount"),
    "ecs": ("ecs", "elasticcommonschema", "ecsevent"),
    "sysmon": ("sysmon", "sysmonxml", "windowssysmon"),
    "sqldump": ("sqldump", "sqlinsert", "sqlscript"),
    "sfd": ("sfd", "fontforge", "splinefontdb"),
    "jwe": ("jwe", "jsonwebencryption", "jwecompact"),
    "sxw": ("sxw", "starwriter", "openofficesxw"),
    "geojsonl": ("geojsonl", "ndgeojson", "geojsonlines"),
    "caddy": ("caddy", "caddyfile", "caddyconf"),
}
for _canonical, _names in _EXTRA_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 15 aliases: Base32/Base85, IDL and Web wire formats, HOCON/Sieve,
# WKB/GeoHash, binary glTF, pickle opcodes, PKCS#10 CSR, OpenPGP, MPD,
# X11 PCF, WOFF2 and JATS article XML.
_ROUND15_ALIASES = {
    "base32": ("base32", "base32encode", "b32"),
    "base85": ("base85", "base85encode", "b85", "rfc1924"),
    "proto": ("proto", "protobuf", "protodef", "protoschema"),
    "thrift": ("thrift", "thriftidl", "apachethrift"),
    "hocon": ("hocon", "hoconconf", "typesafeconfig"),
    "sieve": ("sieve", "sievefilter", "sievescript"),
    "jsonrpc": ("jsonrpc", "jsonrpc2", "jsonrpcrequest"),
    "xmlrpc": ("xmlrpc", "xmlrpcrequest", "xmlrpcmsg"),
    "sse": ("sse", "serversentevents", "eventsource"),
    "jsonld": ("jsonld", "jsonlinkeddata", "ldjson"),
    "wkb": ("wkb", "wellknownbinary", "ewkb"),
    "geohash": ("geohash", "geohashcode", "geocodehash"),
    "glb": ("glb", "binarygltf", "gltf2binary"),
    "pickle": ("pickle", "pypickle", "pickletools"),
    "csr": ("csr", "pkcs10", "certsigningrequest", "csrpem"),
    "pgp": ("pgp", "openpgp", "pgparmored", "pgpmsg"),
    "mpd": ("mpd", "mpdplaylist", "musicplayerdaemon"),
    "pcf": ("pcf", "x11pcf", "pcfbitmap"),
    "woff2": ("woff2", "webopenfontformat2", "woff2font"),
    "jats": ("jats", "jatsxml", "nlmxml", "pmcxml"),
}
for _canonical, _names in _ROUND15_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Round 16 aliases: NCBI AGP, BLAT PSL, ABI chromatograms, BAI2/NACHA,
# PKCS#7/CMS, PEM CRL, JSPF, PSF/PFB fonts, FITS/DCX/BLP/GBR images,
# passwd/os-release/Procfile, CycloneDX SBOM, Djot and Windows Event Log.
_ROUND16_ALIASES = {
    "agp": ("agp", "ncbiagp", "assemblygap"),
    "psl": ("psl", "blatpsl", "ucscpsl"),
    "ab1": ("ab1", "abif", "abichromatogram"),
    "bai2": ("bai2", "bai", "bankadministration"),
    "nacha": ("nacha", "achfile", "achnacha"),
    "pkcs7": ("pkcs7", "pkcs7pem", "cms"),
    "crl": ("crl", "certrevocationlist", "pemcrl"),
    "jspf": ("jspf", "jsonplaylist", "jsonplaylistformat"),
    "psf": ("psf", "psf1", "psf2", "pcscreenfont"),
    "pfb": ("pfb", "type1font", "postscripttype1"),
    "fits": ("fits", "fitsimage", "flexibleimagetransport"),
    "dcx": ("dcx", "inteldcx", "dcxpcx"),
    "blp": ("blp", "blizzardblp", "blp1", "blp2"),
    "gbr": ("gbr", "gimpbrush", "gimpbrushfile"),
    "passwd": ("passwd", "etcpasswd", "unixpasswd"),
    "osrelease": ("osrelease", "etcosrelease", "lsbrelease"),
    "procfile": ("procfile", "herokuprocfile", "procfiletext"),
    "cyclonedx": ("cyclonedx", "sbomcyclonedx", "cyclonedxsbom"),
    "djot": ("djot", "djotmarkup", "djotmd"),
    "winlog": ("winlog", "winevent", "wineventlog"),
}
for _canonical, _names in _ROUND16_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

_ROUND17_ALIASES = {
    "x12": ("x12", "ansix12", "edix12"),
    "edifact": ("edifact", "unedifact", "edi"),
    "hl7": ("hl7", "hl7v2", "hl7message"),
    "xbrl": ("xbrl", "ixbrl", "xbrlreport"),
    "taskpaper": ("taskpaper", "tasklist", "taskpaperfile"),
    "gemtext": ("gemtext", "gmi", "gemini"),
    "htpasswd": ("htpasswd", "apachehtpasswd", "htpasswdfile"),
    "group": ("group", "etcgroup", "unixgroup"),
    "sourceslist": ("sourceslist", "aptsources", "sources"),
    "requirements": ("requirements", "piprequirements", "requirementstxt"),
    "exports": ("exports", "nfsexports", "etcexports"),
    "iptables": ("iptables", "iptablessave", "netfilter"),
    "dmesg": ("dmesg", "kernellog", "dmesglog"),
    "strace": ("strace", "stracelog", "syscalltrace"),
    "vw": ("vw", "vowpalwabbit", "vowpal"),
    "axt": ("axt", "ucscaxt", "pairwisealign"),
    "chain": ("chain", "ucscchain", "chainfile"),
    "pfa": ("pfa", "type1ascii", "postscriptfontascii"),
    "poscar": ("poscar", "vaspposcar", "vaspstructure"),
    "gpkg": ("gpkg", "geopackage", "ogcgeopackage"),
}
for _canonical, _names in _ROUND17_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

_ROUND18_ALIASES = {
    "exe": ("exe", "dll", "ocx"),
    "elf": ("elf", "so", "axf"),
    "macho": ("macho", "mach-o", "dylib"),
    "wasm": ("wasm", "webassembly", "wsm"),
    "class": ("class", "javaclass", "classfile"),
    "lnk": ("lnk", "shelllink", "windowslink"),
    "dcm": ("dcm", "dicom", "dicomfile"),
    "swf": ("swf", "shockwave", "flash"),
    "jxl": ("jxl", "jpegxl", "jpeg-xl"),
    "xcf": ("xcf", "gimpxcf", "gimp"),
    "dta": ("dta", "stata", "statadta"),
    "dmg": ("dmg", "udif", "appledmg"),
    "cab": ("cab", "mscab", "cabinet"),
    "dxf": ("dxf", "autocaddxf", "dxfdrawing"),
    "pom": ("pom", "mavenpom", "pomxml"),
    "topojson": ("topojson", "topology", "topo"),
    "urlfile": ("urlfile", "internetshortcut", "msurl"),
    "strings": ("strings", "appstrings", "osxstrings"),
    "webloc": ("webloc", "macoswebloc", "urlplist"),
    "htaccess": ("htaccess", "apachehtaccess", "dothtaccess"),
}
for _canonical, _names in _ROUND18_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

_ROUND19_ALIASES = {
    "mid": ("mid", "midi", "smf"),
    "hdr": ("hdr", "rgbe", "radiance"),
    "ktx2": ("ktx2", "ktx20", "khronostexture"),
    "ase": ("ase", "aseprite", "asepritefile"),
    "lz4": ("lz4", "lz4frame", "lz4f"),
    "chm": ("chm", "htmlhelp", "compiledhtml"),
    "avro": ("avro", "avroocf", "avrocontainer"),
    "parquet": ("parquet", "parq", "pq"),
    "sas7bdat": ("sas7bdat", "sasdata", "sasdataset"),
    "sav": ("sav", "spss", "spssdata"),
    "shp": ("shp", "shapefile", "esrishapefile"),
    "kmz": ("kmz", "googleearth", "kmlzip"),
    "las": ("las", "lidar", "laspointcloud"),
    "pcd": ("pcd", "pointcloud", "pclpointcloud"),
    "bam": ("bam", "binarysam", "bamalignment"),
    "ipfix": ("ipfix", "netflowv10", "flowipfix"),
    "sflow": ("sflow", "sflowv5", "sampledflow"),
    "nftables": ("nftables", "nft", "nftablesconf"),
    "dex": ("dex", "dalvik", "androiddex"),
    "djvu": ("djvu", "djv", "djvumultipage"),
}
for _canonical, _names in _ROUND19_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

_ROUND20_ALIASES = {
    "hdf5": ("hdf5", "h5", "hdf"),
    "mat": ("mat", "matlab", "matlabdata"),
    "rdata": ("rdata", "rds", "rworkspace"),
    "netcdf": ("netcdf", "nc", "cdf"),
    "duckdb": ("duckdb", "ddb", "duckdbfile"),
    "arrow": ("arrow", "arrowipc", "feather"),
    "orc": ("orc", "orcfile", "apacheorc"),
    "pyc": ("pyc", "pyo", "pythonbytecode"),
    "rar": ("rar", "rar4", "rar5"),
    "sz": ("sz", "snappy", "snappyframe"),
    "vhd": ("vhd", "vhdx", "virtualharddisk"),
    "qcow2": ("qcow2", "qcow", "qemu"),
    "p12": ("p12", "pfx", "pkcs12"),
    "step": ("step", "stp", "iso10303"),
    "iges": ("iges", "igs", "igesfile"),
    "blend": ("blend", "blender", "blenderfile"),
    "exr": ("exr", "openexr", "exrimage"),
    "mzml": ("mzml", "mzmlfile", "massspec"),
    "rego": ("rego", "opa", "policyrego"),
    "ninja": ("ninja", "ninjabuild", "buildninja"),
}
for _canonical, _names in _ROUND20_ALIASES.items():
    for _name in _names:
        EXTENSION_ALIASES[_name] = _canonical

# Keep canonical names authoritative even if they appeared in a blob above.
for _canonical in (
    "txt", "md", "html", "xml", "json", "csv", "tsv", "yaml", "ini",
    "base64", "hex", "url", "log", "png", "jpg", "webp", "bmp", "gif",
    "tiff", "ico", "svg", "pdf", "mp3", "wav", "flac", "aac", "m4a",
    "ogg", "opus", "wma", "aiff", "mp4", "mkv", "webm", "avi", "mov",
    "flv", "wmv", "m4v", "ts", "ogv", "3gp", "vob", "zip", "tar", "tar.gz",
    "tar.bz2", "tar.xz", "7z", "gz", "bz2", "xz",
    "ppm", "pgm", "pbm", "tga", "ac3", "eac3", "m4b", "caf", "amr", "wv",
    "docx", "xlsx", "pptx", "odt", "epub", "rtf", "ipynb", "fb2",
    "srt", "vtt", "ass", "ssa", "sbv", "lrc",
    "jsonl", "toml", "ttml", "zst", "br", "eps", "xbm",
    "plist", "properties", "sqlite", "eml", "mbox", "ics", "vcf",
    "gpx", "sub", "smi",
    "kml", "geojson", "wkt", "rss", "atom", "sitemap",
    "har", "junit", "dot", "dotenv",
    "fasta", "fastq", "bed", "gff", "genbank", "qif", "ofx", "mermaid",
    "rst", "org", "syslog", "accesslog", "hosts", "arff", "libsvm",
    "obj", "stl", "ply", "off", "patch",
    "mt940", "bib", "ris", "cbor", "msgpack", "bson", "pdb", "sam", "newick",
    "crontab", "fstab", "ldif", "desktop", "adoc", "mediawiki", "tex",
    "prometheus", "pcap", "sdf", "osm",
    "jsonc", "pbtxt", "systemd", "sshconfig", "dns", "logfmt", "influx",
    "ledger", "camt", "gtf", "xyz", "pgn", "sgf", "tcx", "nmea", "opml",
    "gcode", "mhtml", "warc", "bbcode", "man",
    "reg", "pem", "der", "statsd", "graphite", "cef", "ltsv", "fix",
    "beancount", "mol2", "clustal", "stockholm", "pcapng", "textile",
    "creole", "pod", "m3u", "pls", "xspf", "cue",
    "xresources", "dockerfile", "pkgconfig", "wireguard", "robots", "errorlog", "w3clog", "netflow", "nmap", "npy",
    "wig", "phylip", "cml", "sexp", "bencode", "jwt", "rdoc", "spdx", "po", "gedcom",
    "hcl", "nginx", "apacheconf", "gitconfig", "makefile", "debcontrol", "netrc", "resolv", "sysctl",
    "sshpubkey", "knownhosts", "leef", "zeek", "snort", "nexus", "mmcif", "smiles", "edn", "gml", "ntriples",
    "dotm", "xltm", "xlam", "potm", "ppsx", "ppsm", "fodt", "fods", "fodp", "wordml", "spreadsheetml",
    "xps", "ofd", "sylk", "dif", "dbf", "gnumeric", "vsdx", "drawio", "msg",
    "mobi", "azw3", "emlx", "abw", "csljson", "nbib", "endnote", "mods",
    "ttf", "otf", "woff", "paf", "gfa", "embl", "nquads", "turtle",
    "asx", "wpl", "scc", "mpl2",
    "doc", "xls", "ppt", "ar", "cpio", "lzma", "lzip",
    "ttc", "bdf", "mol", "pdbqt", "fen", "epd", "json5", "hjson", "ubjson",
    "3mf", "gltf", "smil", "usf",
    "odg", "fodg", "ott", "ots", "otp", "deb", "z", "microdvd",
    "dae", "amf", "xpm", "psd", "mp2", "au", "mpg", "kdl", "tap", "afm",
    "igc", "logrotate",
    "cur", "fli", "gsm", "voc", "m1v", "m2v", "jar", "apk", "whl",
    "docbook", "ps", "sarif", "cucumber", "gro", "pqr", "haproxy",
    "dnsmasq", "ron", "uci", "npz",
    "im", "msp", "alac", "g722", "h261", "h263", "iso", "egg",
    "odc", "odm", "testng", "nunit", "bedgraph", "maf", "gjf",
    "sudoers", "squid", "journal", "arc", "jwk",
    "spx", "h264", "hevc", "rpm", "cobertura", "trx", "xunit",
    "checkstyle", "pmd", "lcov", "clover", "gff3", "bedpe",
    "gitignore", "npmrc", "cmake", "k8s", "otel", "gelf", "plantuml",
    "uu", "a85", "qp", "editorconfig", "gitattributes", "gitmodules",
    "interfaces", "http", "openapi", "graphql", "cff", "obo", "phyloxml",
    "inchi", "pbn", "audit", "loki", "phpserialize", "netstring", "b4s",
    "yenc", "xxencode", "mailmap", "codeowners", "dockerignore", "netplan",
    "jsonschema", "wsdl", "ped", "bim", "inchikey", "perft", "ecs",
    "sysmon", "sqldump", "sfd", "jwe", "sxw", "geojsonl", "caddy",
    "base32", "base85", "proto", "thrift", "hocon", "sieve",
    "jsonrpc", "xmlrpc", "sse", "jsonld", "wkb", "geohash",
    "glb", "pickle", "csr", "pgp", "mpd", "pcf", "woff2", "jats",
    "agp", "psl", "ab1", "bai2", "nacha", "pkcs7", "crl", "jspf",
    "psf", "pfb", "fits", "dcx", "blp", "gbr", "passwd", "osrelease",
    "procfile", "cyclonedx", "djot", "winlog",
    "x12", "edifact", "hl7", "xbrl", "taskpaper", "gemtext",
    "htpasswd", "group", "sourceslist", "requirements", "exports",
    "iptables", "dmesg", "strace", "vw", "axt", "chain", "pfa",
    "poscar", "gpkg",
    "exe", "elf", "macho", "wasm", "class", "lnk", "dcm", "swf",
    "jxl", "xcf", "dta", "dmg", "cab", "dxf", "pom", "topojson",
    "urlfile", "strings", "webloc", "htaccess",
    "mid", "hdr", "ktx2", "ase", "lz4", "chm", "avro", "parquet",
    "sas7bdat", "sav", "shp", "kmz", "las", "pcd", "bam", "ipfix",
    "sflow", "nftables", "dex", "djvu",
    "hdf5", "mat", "rdata", "netcdf", "duckdb", "arrow", "orc", "pyc",
    "rar", "sz", "vhd", "qcow2", "p12", "step", "iges", "blend", "exr",
    "mzml", "rego", "ninja",
):
    EXTENSION_ALIASES[_canonical] = _canonical
