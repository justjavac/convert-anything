"""End-to-end tests for the converter registry, router and CLI."""

from __future__ import annotations

import base64
import gzip
import io
import json
import pickle
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from convert_anything import batch_convert, convert, doctor, find_route, probe
from convert_anything.cli import main
from convert_anything.errors import ConversionFailed, UnsupportedConversion
from convert_anything.formats import detect, normalize, sniff

ROOT = Path(__file__).resolve().parents[1]


def _ffmpeg_has_encoder(name: str) -> bool:
    import shutil

    binary = shutil.which("ffmpeg")
    if not binary:
        return False
    process = subprocess.run(
        [binary, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    for line in process.stdout.splitlines():
        parts = line.split()
        if (
            len(parts) >= 2
            and len(parts[0]) == 6
            and parts[0][0] in "VAS"
            and parts[1] == name
        ):
            return True
    return False


class ConversionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_text_data_conversions(self) -> None:
        source = self.work / "data.json"
        source.write_text(json.dumps([{"name": "Ada", "score": 10}, {"name": "Lin", "score": 9}]), encoding="utf-8")
        csv_path = convert(source, self.work / "data.csv").target
        self.assertIn("name", csv_path.read_text(encoding="utf-8"))
        json_path = convert(csv_path, self.work / "back.json").target
        self.assertEqual(json.loads(json_path.read_text(encoding="utf-8"))[0]["name"], "Ada")
        yaml_path = convert(json_path, self.work / "data.yaml").target
        self.assertIn("name:", yaml_path.read_text(encoding="utf-8"))

    def test_markdown_and_encoding(self) -> None:
        source = self.work / "note.md"
        source.write_text("# Title\n\n**bold** text\n", encoding="utf-8")
        html_path = convert(source, self.work / "note.html").target
        self.assertIn("<h1>Title</h1>", html_path.read_text(encoding="utf-8"))
        encoded = convert(source, self.work / "note.base64").target
        self.assertTrue(encoded.read_text(encoding="ascii").endswith("=") or encoded.stat().st_size > 0)
        decoded = convert(encoded, self.work / "decoded.txt", source_format="base64").target
        self.assertIn("# Title", decoded.read_text(encoding="utf-8"))

    def test_image_conversions(self) -> None:
        from PIL import Image

        source = self.work / "source.png"
        Image.new("RGB", (40, 30), "navy").save(source)
        jpg = convert(source, self.work / "out.jpg", options={"quality": "85"}).target
        self.assertEqual(detect(jpg), "jpg")
        webp = convert(jpg, self.work / "out.webp").target
        with Image.open(webp) as image:
            self.assertEqual(image.size, (40, 30))
        text = convert(webp, self.work / "art.txt", options={"width": "20"}).target
        self.assertGreater(len(text.read_text(encoding="utf-8").splitlines()), 1)

    def test_text_to_image_and_pdf(self) -> None:
        source = self.work / "hello.txt"
        source.write_text("hello convert-anything\nsecond line", encoding="utf-8")
        image = convert(source, self.work / "hello.png").target
        self.assertEqual(detect(image), "png")
        pdf = convert(source, self.work / "hello.pdf").target
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))

    def test_audio_conversion(self) -> None:
        try:
            import shutil

            if not shutil.which("ffmpeg"):
                self.skipTest("ffmpeg not installed")
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(self.work / "tone.wav")],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            self.skipTest(f"ffmpeg fixture unavailable: {exc}")
        mp3 = convert(self.work / "tone.wav", self.work / "tone.mp3").target
        self.assertGreater(mp3.stat().st_size, 100)
        info = probe(mp3)
        self.assertEqual(info["format"], "mp3")
        self.assertIn("media", info)

    def test_video_to_image(self) -> None:
        import shutil

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        movie = self.work / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(movie)],
            check=True,
        )
        frame = convert(movie, self.work / "frame.png", options={"time": "0.5"}).target
        self.assertEqual(detect(frame), "png")
        gif = convert(movie, self.work / "clip.gif", options={"duration": "0.5"}).target
        self.assertTrue(gif.read_bytes().startswith(b"GIF"))

    def test_archive_roundtrip(self) -> None:
        folder = self.work / "folder"
        folder.mkdir()
        (folder / "a.txt").write_text("alpha", encoding="utf-8")
        archive = convert(folder, self.work / "folder.zip").target
        restored = convert(archive, self.work / "restored").target
        self.assertEqual((restored / "a.txt").read_text(encoding="utf-8"), "alpha")

    def test_router(self) -> None:
        chain = find_route("mp4", "mp3")
        self.assertEqual(chain[-1].target_format, "mp3")
        self.assertEqual(find_route("png", "png"), [])
        with self.assertRaises(UnsupportedConversion):
            find_route("zzz", "mp3")

    def test_custom_converter_extension(self) -> None:
        from pathlib import Path

        from convert_anything.converters.base import Converter, register

        class MyConverter(Converter):
            name = "my-converter"
            sources = frozenset({"txt"})
            targets = frozenset({"myfmt"})
            cost = 5

            def run(self, source: Path, target: Path, ctx) -> None:
                target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

        register(MyConverter())
        source = self.work / "extension.txt"
        source.write_text("custom format", encoding="utf-8")
        result = convert(source, self.work / "extension.myfmt")
        self.assertEqual(result.target.read_text(encoding="utf-8"), "custom format")

    def test_document_text_extraction(self) -> None:
        import zipfile

        docx = self.work / "sample.docx"
        with zipfile.ZipFile(docx, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:t>你好文档</w:t></w:p></w:body></w:document>",
            )
        text = convert(docx, self.work / "sample.txt").target
        self.assertIn("你好文档", text.read_text(encoding="utf-8"))

        xlsx = self.work / "sample.xlsx"
        with zipfile.ZipFile(xlsx, "w") as archive:
            archive.writestr(
                "xl/sharedStrings.xml",
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<si><t>name</t></si><si><t>Ada</t></si></sst>',
            )
            archive.writestr(
                "xl/workbook.xml",
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheets><sheet name="People"/></sheets></workbook>',
            )
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row></sheetData></worksheet>',
            )
        data = convert(xlsx, self.work / "sample.json").target
        self.assertIn("Ada", data.read_text(encoding="utf-8"))

    def test_pdf_text_extraction(self) -> None:
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("pypdf not installed")
        pdf = self.work / "blank.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        with open(pdf, "wb") as handle:
            writer.write(handle)
        result = convert(pdf, self.work / "blank.txt")
        self.assertEqual(result.converters, ["pdf-text"])

    def test_subtitle_roundtrip(self) -> None:
        srt = self.work / "clip.srt"
        srt.write_text(
            "1\n00:00:01,000 --> 00:00:02,500\nHello\n\n",
            encoding="utf-8",
        )
        vtt = convert(srt, self.work / "clip.vtt").target
        self.assertIn("WEBVTT", vtt.read_text(encoding="utf-8"))
        self.assertIn("00:00:01.000", vtt.read_text(encoding="utf-8"))
        back = convert(vtt, self.work / "back.srt").target
        self.assertIn("00:00:01,000", back.read_text(encoding="utf-8"))

    def test_webvtt_cue_crossing_hour_boundary(self) -> None:
        vtt = self.work / "clip.vtt"
        vtt.write_text(
            "WEBVTT\n\n"
            "59:57.000 --> 59:58.500\nBefore\n\n"
            "59:59.500 --> 01:00:01.000 align:start\nAcross the hour\n\n"
            "01:00:02.000 --> 01:00:03.000\nAfter\n",
            encoding="utf-8",
        )
        srt = convert(vtt, self.work / "clip.srt").target
        self.assertEqual(
            srt.read_text(encoding="utf-8").splitlines(),
            [
                "1", "00:59:57,000 --> 00:59:58,500", "Before", "",
                "2", "00:59:59,500 --> 01:00:01,000", "Across the hour", "",
                "3", "01:00:02,000 --> 01:00:03,000", "After",
            ],
        )

    def test_compressed_tar_variants(self) -> None:
        folder = self.work / "payload"
        folder.mkdir()
        (folder / "x.txt").write_text("compressed", encoding="utf-8")
        for ext in ("tar.bz2", "tar.xz"):
            archive_path = convert(folder, self.work / f"payload.{ext}").target
            extracted = convert(archive_path, self.work / f"restored-{ext.replace('.', '-')}").target
            self.assertEqual((extracted / "x.txt").read_text(encoding="utf-8"), "compressed")

    def test_7z_roundtrip(self) -> None:
        try:
            import py7zr  # noqa: F401
        except ImportError:
            self.skipTest("py7zr not installed")
        folder = self.work / "seven"
        folder.mkdir()
        (folder / "a.txt").write_text("seven", encoding="utf-8")
        archive_path = convert(folder, self.work / "seven.7z").target
        extracted = convert(archive_path, self.work / "seven-restored").target
        self.assertEqual((extracted / "a.txt").read_text(encoding="utf-8"), "seven")

    def test_svg_rasterization(self) -> None:
        from convert_anything.converters.base import direct_converters

        if not any(c.name == "svg-rasterize" and c.available() for c in direct_converters("svg", "png")):
            self.skipTest("no SVG rasterizer backend installed")
        svg = self.work / "icon.svg"
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="10">'
            '<rect width="20" height="10" fill="red"/></svg>',
            encoding="utf-8",
        )
        image = convert(svg, self.work / "icon.png").target
        self.assertEqual(detect(image), "png")

    def test_image_extra_formats(self) -> None:
        from PIL import Image

        source = self.work / "seed.png"
        Image.new("RGB", (16, 12), "navy").save(source)
        tga = convert(source, self.work / "image.tga").target
        self.assertEqual(detect(tga), "tga")
        pgm = convert(tga, self.work / "image.pgm").target
        self.assertEqual(pgm.read_bytes()[:2], b"P5")
        pbm = convert(pgm, self.work / "image.pbm").target
        self.assertEqual(pbm.read_bytes()[:2], b"P4")
        ppm = convert(pbm, self.work / "image.ppm").target
        self.assertEqual(ppm.read_bytes()[:2], b"P6")
        back = convert(ppm, self.work / "image-back.png").target
        self.assertEqual(detect(back), "png")

    def test_audio_extra_formats(self) -> None:
        import shutil

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        wav = self.work / "tone.wav"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(wav)],
            check=True,
        )
        codecs = {
            "ac3": "ac3", "eac3": "eac3", "m4b": "aac",
            "caf": "pcm_s16le", "amr": "libopencore_amrnb", "wv": "wavpack",
        }
        tested = 0
        for ext, codec in codecs.items():
            if not _ffmpeg_has_encoder(codec):
                continue
            out = convert(wav, self.work / f"tone.{ext}").target
            self.assertEqual(detect(out), ext)
            self.assertGreater(out.stat().st_size, 100)
            tested += 1
        if not tested:
            self.skipTest("no optional audio encoders available")

    def test_video_extra_formats(self) -> None:
        import shutil

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        if not _ffmpeg_has_encoder("libx264"):
            self.skipTest("ffmpeg lacks the libx264 encoder")
        movie = self.work / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=176x144:rate=10",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(movie)],
            check=True,
        )
        codecs = {
            "m4v": ("libx264", "aac"),
            "ts": ("libx264", "aac"),
            "ogv": ("libtheora", "libvorbis"),
            "3gp": ("libx264", "aac"),
            "vob": ("mpeg2video", "ac3"),
        }
        tested = 0
        for ext, (vcodec, acodec) in codecs.items():
            if not (_ffmpeg_has_encoder(vcodec) and _ffmpeg_has_encoder(acodec)):
                continue
            out = convert(movie, self.work / f"clip.{ext}").target
            self.assertEqual(detect(out), ext)
            self.assertGreater(out.stat().st_size, 1000)
            tested += 1
        if not tested:
            self.skipTest("no optional video encoders available")

    def test_single_file_bz2_xz(self) -> None:
        source = self.work / "payload.txt"
        source.write_text("compress me", encoding="utf-8")
        for ext in ("bz2", "xz"):
            packed = convert(source, self.work / f"payload.{ext}").target
            restored = convert(packed, self.work / f"restored-{ext}.txt").target
            self.assertEqual(restored.read_text(encoding="utf-8"), "compress me")

    def test_document_extra_formats(self) -> None:
        rtf = self.work / "sample.rtf"
        rtf.write_text(
            r"{\rtf1\ansi{\fonttbl\f0 Arial;}\f0 Hello \b RTF\b0\par Second line\par}",
            encoding="utf-8",
        )
        rtf_text = convert(rtf, self.work / "sample-rtf.txt").target
        self.assertIn("Hello RTF", rtf_text.read_text(encoding="utf-8"))
        self.assertIn("Second line", rtf_text.read_text(encoding="utf-8"))

        notebook = self.work / "sample.ipynb"
        notebook.write_text(
            json.dumps({
                "cells": [
                    {"cell_type": "markdown", "source": ["# Title"]},
                    {"cell_type": "code", "source": ["print(1)"], "outputs": [{"text": ["1"]}]},
                ]
            }),
            encoding="utf-8",
        )
        markdown = convert(notebook, self.work / "sample-ipynb.md").target
        self.assertIn("# Title", markdown.read_text(encoding="utf-8"))
        self.assertIn("print(1)", markdown.read_text(encoding="utf-8"))

        fb2 = self.work / "sample.fb2"
        fb2.write_text(
            '<?xml version="1.0" encoding="utf-8"?><FictionBook><body><section>'
            "<title><p>Book</p></title><p>First paragraph.</p></section></body></FictionBook>",
            encoding="utf-8",
        )
        fb2_text = convert(fb2, self.work / "sample-fb2.txt").target
        self.assertIn("First paragraph.", fb2_text.read_text(encoding="utf-8"))

    def test_subtitle_extra_formats(self) -> None:
        srt = self.work / "sample.srt"
        srt.write_text(
            "1\n00:00:01,000 --> 00:00:02,500\nHello\n\n"
            "2\n00:00:03,000 --> 00:00:04,000\nWorld\n",
            encoding="utf-8",
        )
        ass = convert(srt, self.work / "sample.ass").target
        self.assertIn("[Events]", ass.read_text(encoding="utf-8"))
        self.assertIn("0:00:02.50", ass.read_text(encoding="utf-8"))
        sbv = convert(ass, self.work / "sample.sbv").target
        self.assertIn("0:00:01.000,0:00:02.500", sbv.read_text(encoding="utf-8"))
        lrc = convert(sbv, self.work / "sample.lrc").target
        self.assertIn("[00:01.00]Hello", lrc.read_text(encoding="utf-8"))
        vtt = convert(lrc, self.work / "sample.vtt").target
        self.assertIn("WEBVTT", vtt.read_text(encoding="utf-8"))

    def test_forced_source_format_is_honored(self) -> None:
        import zipfile

        payload = self.work / "report.bin"
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>FORCED DOCX</w:t></w:r></w:p></w:body></w:document>",
            )
        text = convert(payload, self.work / "forced.txt", source_format="docx").target
        self.assertIn("FORCED DOCX", text.read_text(encoding="utf-8"))
        self.assertEqual(probe(payload, "docx")["format"], "docx")

        captions = self.work / "captions.txt"
        captions.write_text(
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Forced cue\n",
            encoding="utf-8",
        )
        srt = convert(captions, self.work / "forced.srt", source_format="ass").target
        self.assertIn("Forced cue", srt.read_text(encoding="utf-8"))

    def test_ods_text_extraction(self) -> None:
        import zipfile

        ods = self.work / "sheet.ods"
        content = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:spreadsheet><table:table>"
            "<table:table-row><table:table-cell><text:p>CellA1</text:p></table:table-cell>"
            "<table:table-cell><text:p>CellB1</text:p></table:table-cell></table:table-row>"
            "</table:table></office:spreadsheet></office:body></office:document-content>"
        )
        with zipfile.ZipFile(ods, "w") as archive:
            archive.writestr("content.xml", content)
        text = convert(ods, self.work / "sheet.txt").target
        self.assertIn("CellA1", text.read_text(encoding="utf-8"))

    def test_document_to_image_route_uses_text(self) -> None:
        chain = [step.target_format for step in find_route("docx", "png")]
        self.assertIn("txt", chain)
        self.assertNotIn("json", chain)

    def test_empty_subtitle_reports_failure(self) -> None:
        from convert_anything.errors import ConversionFailed

        bad = self.work / "bad.srt"
        bad.write_text("this is not a subtitle\n", encoding="utf-8")
        with self.assertRaises(ConversionFailed):
            convert(bad, self.work / "bad.vtt")

    def test_pdf_without_text_layer_is_reported(self) -> None:
        from PIL import Image

        try:
            import pypdf  # noqa: F401
        except ImportError:
            self.skipTest("pypdf is not installed")
        blank = self.work / "blank.pdf"
        Image.new("RGB", (20, 20), "white").save(blank)
        result = convert(blank, self.work / "blank.txt")
        self.assertEqual(result.converters, ["pdf-text"])
        self.assertTrue(any("no extractable text" in note for note in result.notes))

    def test_sniff_riff_webp(self) -> None:
        from PIL import Image

        from convert_anything.formats import sniff

        source = self.work / "picture.webp"
        Image.new("RGB", (4, 4), "blue").save(source)
        extensionless = self.work / "picture"
        extensionless.write_bytes(source.read_bytes())
        self.assertEqual(sniff(extensionless), "webp")

    def test_image_to_audio_route_is_rejected(self) -> None:
        from convert_anything.errors import UnsupportedConversion

        for source in ("png", "txt", "pdf"):
            with self.assertRaises(UnsupportedConversion) as caught:
                find_route(source, "mp3")
            self.assertIn("silent", str(caught.exception))
        self.assertEqual([step.target_format for step in find_route("gz", "mp3")], ["mp3"])

    def test_batch_reports_partial_failures(self) -> None:
        inbox = self.work / "inbox"
        inbox.mkdir()
        (inbox / "ok.txt").write_text("payload", encoding="utf-8")
        (inbox / "broken.png").write_bytes(b"not an image")

        report = batch_convert(inbox, self.work / "out", "md")
        self.assertEqual(len(report.results), 1)
        self.assertEqual(len(report.failures), 1)
        self.assertTrue((self.work / "out" / "ok.md").exists())
        self.assertIn("broken.png", str(report.failures[0].source))

        fast = batch_convert(inbox, self.work / "out-fast", "md", fail_fast=True)
        self.assertEqual(len(fast.results), 0)
        self.assertEqual(len(fast.failures), 1)

    def test_cli(self) -> None:
        source = self.work / "cli.txt"
        source.write_text("cli payload", encoding="utf-8")
        self.assertEqual(main(["probe", str(source), "--json"]), 0)
        self.assertEqual(main(["route", "txt", "png"]), 0)
        self.assertEqual(main(["convert", str(source), str(self.work / "cli.html")]), 0)
        self.assertTrue((self.work / "cli.html").exists())
        self.assertEqual(main(["doctor", "--json"]), 0)

    def test_route_output_is_a_compact_chain(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        buffer = StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main(["route", "docx", "pdf"]), 0)
        chain = buffer.getvalue().strip()
        self.assertTrue(chain.startswith("docx -> "))
        self.assertIn("(document-text)", chain)
        self.assertIn("pdf (text-to-pdf)", chain)
        self.assertNotIn("txt -> txt", chain)

    # -- cross-platform and newly added formats --------------------------
    def test_canonical_names_survive_the_alias_table(self) -> None:
        from convert_anything.formats import normalize

        for fmt in (
            "docm", "dotx", "xlsm", "xltx", "pptm", "potx", "ods", "odp",
            "avif", "heic", "dds", "jp2", "qoi", "pcx", "sgi", "icns",
            "mka", "tta", "m2ts", "asf", "f4v",
        ):
            self.assertEqual(normalize(fmt), fmt, f"{fmt} must not be rewritten")
        # Broad aliases still apply to non-canonical extensions.
        self.assertEqual(normalize("jpeg"), "jpg")
        self.assertEqual(normalize(".htm"), "html")

    def test_text_to_pdf_keeps_latin_text_selectable(self) -> None:
        try:
            from pypdf import PdfReader
        except ImportError:
            self.skipTest("pypdf is not installed")
        source = self.work / "report.md"
        source.write_text("# Heading\n\nBody paragraph for the PDF.\n", encoding="utf-8")
        result = convert(source, self.work / "report.pdf")
        self.assertEqual(result.converters, ["text-to-pdf"])
        self.assertEqual(result.notes, [])
        reader = PdfReader(str(result.target))
        self.assertIn("Body paragraph for the PDF.", reader.pages[0].extract_text())

    def test_non_latin_text_pdf_is_rasterized_with_a_note(self) -> None:
        source = self.work / "cjk.txt"
        source.write_text("中文内容测试\n第二行\n", encoding="utf-8")
        result = convert(source, self.work / "cjk.pdf")
        self.assertGreater(result.target.stat().st_size, 1000)
        self.assertTrue(any("rasterized" in note for note in result.notes))

    def test_pdf_render_to_image(self) -> None:
        from PIL import Image

        try:
            import pypdfium2  # noqa: F401
        except ImportError:
            self.skipTest("pypdfium2 is not installed")
        from convert_anything.errors import ConversionFailed

        pdf = self.work / "page.pdf"
        Image.new("RGB", (200, 100), "white").save(pdf)
        result = convert(pdf, self.work / "page.png")
        self.assertEqual(result.converters, ["pdf-render"])
        with Image.open(result.target) as rendered:
            self.assertGreater(rendered.width, 200)
        with self.assertRaises(ConversionFailed):
            convert(pdf, self.work / "page2.png", options={"page": "9"})

    def test_image_modern_formats(self) -> None:
        from PIL import Image

        from convert_anything.converters.image import WRITABLE

        source = self.work / "seed.png"
        Image.new("RGB", (24, 18), "teal").save(source)
        checked = 0
        for ext in ("avif", "jp2", "qoi", "pcx", "sgi", "dds", "icns", "heic"):
            if ext not in WRITABLE:
                continue
            target = convert(source, self.work / f"modern.{ext}").target
            self.assertGreater(target.stat().st_size, 0, ext)
            back = convert(target, self.work / f"modern-{ext}.png").target
            self.assertEqual(detect(back), "png")
            checked += 1
        self.assertGreater(checked, 0, "no modern image format is writable")

    def test_sheet_export_to_csv(self) -> None:
        import zipfile

        from convert_anything.errors import ConversionFailed

        xlsx = self.work / "book.xlsx"
        rows = [["name", "qty"], ["apple", "3"], ["pear", "5"]]
        sheet = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>',
        ]
        for index, row in enumerate(rows, 1):
            sheet.append(f'<row r="{index}">')
            for column, value in enumerate(row):
                ref = f"{chr(65 + column)}{index}"
                sheet.append(f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')
            sheet.append("</row>")
        sheet.append("</sheetData></worksheet>")
        with zipfile.ZipFile(xlsx, "w") as archive:
            archive.writestr(
                "xl/workbook.xml",
                '<?xml version="1.0"?><workbook '
                'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>',
            )
            archive.writestr(
                "xl/_rels/workbook.xml.rels",
                '<?xml version="1.0"?><Relationships '
                'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
                "</Relationships>",
            )
            archive.writestr("xl/worksheets/sheet1.xml", "".join(sheet))

        result = convert(xlsx, self.work / "book.csv")
        self.assertEqual(result.converters, ["sheet-to-table"])
        lines = result.target.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "name,qty")
        self.assertEqual(lines[2], "pear,5")

        with self.assertRaises(ConversionFailed):
            convert(xlsx, self.work / "missing.csv", options={"sheet": "Nope"})

    def test_ods_export_to_csv(self) -> None:
        import zipfile

        ods = self.work / "sheet2.ods"
        content = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:spreadsheet>"
            '<table:table table:name="Cities">'
            "<table:table-row><table:table-cell><text:p>city</text:p></table:table-cell>"
            '<table:table-cell office:value-type="float" office:value="700000"><text:p>700000</text:p>'
            "</table:table-cell></table:table-row>"
            "<table:table-row><table:table-cell><text:p>Oslo</text:p></table:table-cell>"
            '<table:table-cell table:number-columns-repeated="1024"/></table:table-row>'
            "</table:table></office:spreadsheet></office:body></office:document-content>"
        )
        with zipfile.ZipFile(ods, "w") as archive:
            archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
            archive.writestr("content.xml", content)
        result = convert(ods, self.work / "sheet2.csv")
        self.assertEqual(result.target.read_text(encoding="utf-8").splitlines()[0], "city,700000")

    def test_media_container_additions(self) -> None:
        import shutil

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        wav = self.work / "tone.wav"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(wav)],
            check=True,
        )
        for ext in ("mka", "tta"):
            target = convert(wav, self.work / f"tone.{ext}").target
            self.assertGreater(target.stat().st_size, 0)
            self.assertEqual(detect(target), ext)
        lossless = convert(wav, self.work / "tone-alac.m4a", options={"codec": "alac"}).target
        self.assertEqual(probe(lossless)["media"]["streams"][0]["codec_name"], "alac")

    def test_missing_dependency_is_named(self) -> None:
        from convert_anything.converters.base import Converter, register, unregister
        from convert_anything.errors import MissingDependency

        class FakeBridge(Converter):
            name = "fake-bridge"
            sources = frozenset({"dds"})
            targets = frozenset({"vtt"})
            cost = 1
            requires = ("definitely_not_installed",)

            def run(self, source, target, ctx):  # pragma: no cover - never runs
                raise NotImplementedError

        bridge = FakeBridge()
        register(bridge)
        try:
            with self.assertRaises(MissingDependency) as caught:
                find_route("dds", "vtt")
            self.assertIn("definitely_not_installed", str(caught.exception))
        finally:
            unregister(bridge)

    def test_font_resolution_and_wrapping(self) -> None:
        from convert_anything.converters.special import wrap_line
        from convert_anything.fonts import load_font, needs_cjk

        self.assertTrue(needs_cjk("中文"))
        self.assertFalse(needs_cjk("plain ascii"))
        font = load_font(20, "Test 测试")
        self.assertGreater(font.getlength("abc"), 0)
        lines = wrap_line("word " * 40, font, 200)
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(font.getlength(line), 201)

    def test_pdf_text_fallback_notes_the_missing_renderer(self) -> None:
        from unittest.mock import patch

        from PIL import Image

        from convert_anything import deps
        from convert_anything.core import clear_route_cache
        from convert_anything.errors import MissingDependency

        pdf = self.work / "fallback.pdf"
        Image.new("RGB", (60, 40), "white").save(pdf)
        real_require = deps.require

        def fake_require(name: str) -> str:
            if name == "pypdfium2":
                raise MissingDependency(name, deps.install_hint(name))
            return real_require(name)

        # Availability is cached; re-probe under the patched dependency state.
        clear_route_cache()
        try:
            with patch.object(deps, "require", fake_require):
                result = convert(pdf, self.work / "fallback.png")
        finally:
            clear_route_cache()
        self.assertIn("text-to-image", result.converters)
        self.assertTrue(any("page layout" in note for note in result.notes))

    def test_formats_report_availability(self) -> None:
        from convert_anything.core import formats

        rows = [row for group in formats().values() for row in group]
        self.assertTrue(all("available" in row for row in rows))
        self.assertTrue(any(row["format"] == "pdf" and row["available"] for row in rows))

    def test_failed_conversion_leaves_no_output(self) -> None:
        from pathlib import Path

        from convert_anything.converters.base import Converter, register, unregister
        from convert_anything.errors import ConversionFailed

        class BrokenConverter(Converter):
            name = "broken-converter"
            sources = frozenset({"txt"})
            targets = frozenset({"bad"})
            cost = 1

            def run(self, source: Path, target: Path, ctx) -> None:
                target.write_text("partial", encoding="utf-8")
                raise RuntimeError("simulated failure")

        broken = BrokenConverter()
        register(broken)
        source = self.work / "input.txt"
        source.write_text("content", encoding="utf-8")
        target = self.work / "result.bad"
        try:
            with self.assertRaises(ConversionFailed):
                convert(source, target)
            self.assertFalse(target.exists(), "failed conversion must not leave an output")
            leftovers = [p for p in self.work.glob(".*.bad")]
            self.assertEqual(leftovers, [], "staging files must be cleaned up")
        finally:
            unregister(broken)

    def test_archive_rejects_oversized_member(self) -> None:
        import zipfile

        from convert_anything.converters import archive as archive_mod

        packed = self.work / "bomb.zip"
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("big.txt", b"x" * 4096)
        original = archive_mod._MAX_MEMBER_BYTES
        archive_mod._MAX_MEMBER_BYTES = 1024
        try:
            with self.assertRaises(Exception) as caught:
                convert(packed, self.work / "bomb-out", target_format="dir")
            self.assertIn("limit", str(caught.exception))
        finally:
            archive_mod._MAX_MEMBER_BYTES = original

    def test_route_cache_invalidates_on_registry_change(self) -> None:
        from convert_anything.converters.base import Converter, register, unregister
        from convert_anything.core import find_route

        # Prime the cache for this pair.
        before = find_route("txt", "md")
        self.assertTrue(before)

        class NewBridge(Converter):
            name = "new-bridge-test"
            sources = frozenset({"txt"})
            targets = frozenset({"md"})
            cost = 0

            def run(self, source, target, ctx):  # pragma: no cover - not executed
                raise NotImplementedError

        bridge = NewBridge()
        register(bridge)
        try:
            after = find_route("txt", "md")
            self.assertEqual(after[-1].converter.name, "new-bridge-test")
        finally:
            unregister(bridge)
        restored = find_route("txt", "md")
        self.assertNotEqual(restored[-1].converter.name, "new-bridge-test")

    def test_result_has_structured_warnings(self) -> None:
        from PIL import Image

        pdf = self.work / "scanned.pdf"
        Image.new("RGB", (40, 30), "white").save(pdf)
        result = convert(pdf, self.work / "scanned.txt")
        payload = result.to_dict()
        self.assertIn("warnings", payload)
        self.assertIn("pdf-no-text-layer", payload["warnings"])

    def test_bundled_runtime_matches_source(self) -> None:
        script = ROOT / "scripts" / "check_sync.py"
        process = subprocess.run(
            [sys.executable, str(script)], capture_output=True, text=True
        )
        self.assertEqual(process.returncode, 0, process.stderr)
    def test_doctor_reports_outdated_pillow(self) -> None:
        from unittest.mock import patch

        from convert_anything import deps

        with patch.object(deps, "module_version", return_value="9.5.0"):
            self.assertFalse(deps.meets_min_version("pillow"))
            report = doctor()
        self.assertEqual(report["versions"]["pillow"], "9.5.0")
        self.assertTrue(any("below the required 10.1" in hint for hint in report["hints"]))

        with patch.object(deps, "module_version", return_value="10.1.0"):
            self.assertTrue(deps.meets_min_version("pillow"))

    def test_text_routes_produce_valid_content(self) -> None:
        source = self.work / "table.csv"
        source.write_text("name,age\nAda,36\n", encoding="utf-8")

        html = convert(source, self.work / "table.html")
        body = html.target.read_text(encoding="utf-8")
        self.assertIn("<pre>", body)
        self.assertIn("Ada,36", body)

        xml = convert(source, self.work / "table.xml")
        markup = xml.target.read_text(encoding="utf-8")
        self.assertIn("<name>Ada</name>", markup)

    def test_plain_text_to_structured_data_is_rejected(self) -> None:
        source = self.work / "notes.txt"
        source.write_text("just prose", encoding="utf-8")
        for target in ("json", "yaml"):
            with self.subTest(target=target):
                with self.assertRaises(UnsupportedConversion):
                    convert(source, self.work / f"notes.{target}")

    def test_sniff_identifies_zip_based_document_containers(self) -> None:
        import zipfile

        from convert_anything.formats import sniff

        for member, expected in (
            ("word/document.xml", "docx"),
            ("xl/workbook.xml", "xlsx"),
            ("ppt/presentation.xml", "pptx"),
        ):
            with self.subTest(expected=expected):
                path = self.work / f"container-{expected}"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr(member, "<root/>")
                self.assertEqual(sniff(path), expected)

        for mime, expected in (
            ("application/epub+zip", "epub"),
            ("application/vnd.oasis.opendocument.text", "odt"),
            ("application/vnd.oasis.opendocument.spreadsheet", "ods"),
        ):
            with self.subTest(expected=expected):
                path = self.work / f"mime-{expected}"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("mimetype", mime)
                    archive.writestr("content.xml", "<root/>")
                self.assertEqual(sniff(path), expected)

        plain = self.work / "plain-container"
        with zipfile.ZipFile(plain, "w") as archive:
            archive.writestr("a.txt", "hello")
        self.assertEqual(sniff(plain), "zip")

    def test_jsonl_roundtrip_and_bridges(self) -> None:
        source = self.work / "records.json"
        records = [{"name": "Ada", "score": 10}, {"name": "Lin", "score": 9}]
        source.write_text(json.dumps(records), encoding="utf-8")

        jsonl = convert(source, self.work / "records.jsonl").target
        lines = jsonl.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["name"], "Ada")

        restored = convert(jsonl, self.work / "restored.json").target
        self.assertEqual(json.loads(restored.read_text(encoding="utf-8")), records)

        delimited = convert(jsonl, self.work / "records.csv").target
        self.assertIn("name,score", delimited.read_text(encoding="utf-8"))
        self.assertNotIn("\r", delimited.read_text(encoding="utf-8"))

    def test_toml_roundtrip(self) -> None:
        source = self.work / "config.toml"
        source.write_text(
            'title = "Demo"\ncount = 3\n[owner]\nname = "Ada"\n', encoding="utf-8"
        )
        as_json = convert(source, self.work / "config.json").target
        data = json.loads(as_json.read_text(encoding="utf-8"))
        self.assertEqual(data["owner"]["name"], "Ada")
        self.assertEqual(data["count"], 3)

        restored = convert(as_json, self.work / "restored.toml").target
        text = restored.read_text(encoding="utf-8")
        self.assertIn('title = "Demo"', text)
        self.assertIn("[owner]", text)

    def test_ttml_roundtrip(self) -> None:
        source = self.work / "sample.srt"
        source.write_text(
            "1\n00:00:01,000 --> 00:00:03,000\nHello\n\n"
            "2\n00:00:04,500 --> 00:00:06,000\nWorld\n",
            encoding="utf-8",
        )
        ttml = convert(source, self.work / "sample.ttml").target
        markup = ttml.read_text(encoding="utf-8")
        self.assertIn("http://www.w3.org/ns/ttml", markup)
        self.assertIn('begin="00:00:01.000"', markup)

        restored = convert(ttml, self.work / "restored.srt").target
        self.assertIn("00:00:01,000 --> 00:00:03,000", restored.read_text(encoding="utf-8"))

    def test_modern_compression_roundtrip(self) -> None:
        source = self.work / "payload.txt"
        source.write_text("zstandard and brotli " * 40, encoding="utf-8")
        for fmt in ("zst", "br"):
            with self.subTest(fmt=fmt):
                packed = convert(source, self.work / f"payload.{fmt}").target
                restored = convert(packed, self.work / f"restored-{fmt}.txt").target
                self.assertEqual(
                    restored.read_text(encoding="utf-8"),
                    source.read_text(encoding="utf-8"),
                )

    def test_modern_compression_is_not_a_route_detour(self) -> None:
        with self.assertRaises(UnsupportedConversion):
            find_route("txt", "json")

    def test_pillow_extra_image_formats(self) -> None:
        from PIL import Image

        source = self.work / "source.png"
        Image.new("RGB", (24, 16), "teal").save(source)

        xbm = convert(source, self.work / "source.xbm").target
        self.assertEqual(detect(xbm), "xbm")
        restored = convert(xbm, self.work / "restored.png").target
        self.assertEqual(Image.open(restored).size, (24, 16))

        eps = convert(source, self.work / "source.eps", overwrite=True).target
        self.assertEqual(detect(eps), "eps")
        # EPS decoding needs Ghostscript, so it must not be advertised as a source.
        with self.assertRaises(UnsupportedConversion):
            find_route("eps", "png")

    def test_encoding_formats_cannot_be_used_as_route_detours(self) -> None:
        # base64 used to act as a universal detour: txt -> base64 -> json
        # decoded the source verbatim into a file with a .json suffix.
        with self.assertRaises(UnsupportedConversion):
            find_route("txt", "json")
        self.assertEqual(
            [step.target_format for step in find_route("csv", "xml")],
            ["json", "xml"],
        )


class ApplicationFormatTests(unittest.TestCase):
    """Formats emitted by concrete software ecosystems."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_plist_conversion_and_sniffing(self) -> None:
        from convert_anything.formats import sniff

        source = self.work / "settings.json"
        payload = {"Name": "Demo", "Enabled": True, "items": [{"id": 1}]}
        source.write_text(json.dumps(payload), encoding="utf-8")

        plist_path = convert(source, self.work / "settings.plist").target
        self.assertTrue(plist_path.read_bytes().startswith(b"<?xml"))
        self.assertEqual(sniff(plist_path), "plist")
        restored = convert(plist_path, self.work / "restored.json").target
        self.assertEqual(json.loads(restored.read_text(encoding="utf-8")), payload)

        binary = convert(
            source, self.work / "settings.bin.plist", options={"binary": "1"}
        ).target
        self.assertEqual(sniff(binary), "plist")
        self.assertEqual(
            json.loads(convert(binary, self.work / "from-binary.json").target.read_text(encoding="utf-8")),
            payload,
        )

    def test_java_properties_conversion(self) -> None:
        source = self.work / "app.properties"
        source.write_text(
            "# comment\napp.name=Demo\napp.label=Hello\\ World\napp.path=C\\:\\\\tmp\n",
            encoding="utf-8",
        )
        data = convert(source, self.work / "app.json").target
        values = json.loads(data.read_text(encoding="utf-8"))
        self.assertEqual(values["app.name"], "Demo")
        self.assertEqual(values["app.label"], "Hello World")

        back = convert(data, self.work / "back.properties").target
        self.assertIn("app.name=Demo", back.read_text(encoding="utf-8"))

    def test_calendar_and_contact_conversion(self) -> None:
        from convert_anything.formats import sniff

        ics = self.work / "events.ics"
        ics.write_bytes(
            b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
            b"SUMMARY:Meeting\r\nDTSTART:20261210T090000Z\r\n"
            b"END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        self.assertEqual(sniff(ics), "ics")
        rows = json.loads(convert(ics, self.work / "events.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["summary"], "Meeting")
        self.assertIn("Meeting", convert(ics, self.work / "events.md").target.read_text(encoding="utf-8"))

        vcf = self.work / "contacts.vcf"
        vcf.write_bytes(
            b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Alice\r\n"
            b"EMAIL:alice@example.com\r\nEND:VCARD\r\n"
        )
        self.assertEqual(sniff(vcf), "vcf")
        csv_path = convert(vcf, self.work / "contacts.csv").target
        self.assertIn("alice@example.com", csv_path.read_text(encoding="utf-8"))

    def test_gpx_conversion(self) -> None:
        source = self.work / "track.gpx"
        source.write_text(
            '<gpx version="1.1" creator="test" '
            'xmlns="http://www.topografix.com/GPX/1/1">'
            '<trk><trkseg><trkpt lat="1.5" lon="2.5">'
            "<ele>10</ele><name>A</name></trkpt></trkseg></trk></gpx>",
            encoding="utf-8",
        )
        data = convert(source, self.work / "track.json").target
        point = json.loads(data.read_text(encoding="utf-8"))[0]
        self.assertEqual((point["lat"], point["lon"]), ("1.5", "2.5"))
        restored = convert(data, self.work / "restored.gpx").target
        self.assertIn("<trkpt", restored.read_text(encoding="utf-8"))

    def test_sqlite_conversion(self) -> None:
        import sqlite3

        from convert_anything.formats import sniff

        source = self.work / "people.sqlite"
        connection = sqlite3.connect(source)
        connection.execute("CREATE TABLE people (name TEXT, age INTEGER)")
        connection.executemany(
            "INSERT INTO people VALUES (?,?)", [("Alice", 30), ("Bob", 25)]
        )
        connection.commit()
        connection.close()
        self.assertEqual(sniff(source), "sqlite")

        data = convert(source, self.work / "people.json").target
        self.assertEqual(json.loads(data.read_text(encoding="utf-8"))["people"][1]["name"], "Bob")
        csv_path = convert(source, self.work / "people.csv").target
        self.assertIn("Alice,30", csv_path.read_text(encoding="utf-8"))
        rebuilt = convert(data, self.work / "rebuilt.sqlite").target
        self.assertEqual(sniff(rebuilt), "sqlite")

    def test_email_and_mailbox_conversion(self) -> None:
        source = self.work / "mail.eml"
        source.write_bytes(
            b"From: a@example.com\r\nTo: b@example.com\r\nSubject: Hello\r\n\r\nBody text\r\n"
        )
        data = convert(source, self.work / "mail.json").target
        parsed = json.loads(data.read_text(encoding="utf-8"))
        self.assertEqual(parsed["subject"], "Hello")
        self.assertIn("Body text", parsed["body"])
        markdown = convert(source, self.work / "mail.md").target
        self.assertIn("**Subject: Hello**", markdown.read_text(encoding="utf-8"))
        rebuilt = convert(data, self.work / "rebuilt.eml").target
        self.assertIn(b"Subject: Hello", rebuilt.read_bytes())

        mailbox = self.work / "archive.mbox"
        mailbox.write_bytes(
            b"From a@example.com Mon Dec  9 10:00:00 2024\nFrom: a@example.com\n"
            b"Subject: One\n\nFirst body\n\n"
            b"From b@example.com Mon Dec  9 11:00:00 2024\nFrom: b@example.com\n"
            b"Subject: Two\n\nSecond body\n"
        )
        rows = json.loads(convert(mailbox, self.work / "archive.json").target.read_text(encoding="utf-8"))
        self.assertEqual([row["subject"] for row in rows], ["One", "Two"])
        rebuilt_box = convert(self.work / "archive.json", self.work / "rebuilt.mbox").target
        self.assertIn("Subject: One", rebuilt_box.read_text(encoding="utf-8"))

    def test_subviewer_and_sami_roundtrip(self) -> None:
        source = self.work / "sample.srt"
        source.write_text(
            "1\n00:00:01,000 --> 00:00:03,000\nHello\n\n"
            "2\n00:00:04,000 --> 00:00:06,000\nWorld\n",
            encoding="utf-8",
        )
        sub = convert(source, self.work / "sample.sub").target
        markup = sub.read_text(encoding="utf-8")
        self.assertIn("[00:00:01.00,00:00:03.00]", markup)

        smi = convert(source, self.work / "sample.smi").target
        self.assertIn("<SYNC Start=1000>", smi.read_text(encoding="utf-8"))
        restored = convert(smi, self.work / "restored.vtt").target
        self.assertIn("00:00:01.000 --> 00:00:03.000", restored.read_text(encoding="utf-8"))
        self.assertIn(
            "00:00:01,000 --> 00:00:03,000",
            convert(sub, self.work / "restored.srt").target.read_text(encoding="utf-8"),
        )

    def test_new_application_pairs_are_routable(self) -> None:
        for source, target in (
            ("plist", "json"), ("json", "plist"),
            ("properties", "yaml"), ("ics", "csv"),
            ("vcf", "json"), ("gpx", "csv"),
            ("sqlite", "json"), ("eml", "md"),
            ("mbox", "json"), ("srt", "sub"),
            ("sub", "smi"), ("smi", "srt"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class GeoWebFormatTests(unittest.TestCase):
    """GIS data, web feeds and developer toolchain formats."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_kml_to_structured_formats(self) -> None:
        from convert_anything.formats import sniff

        source = self.work / "places.kml"
        source.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
            "<Placemark><name>Cafe</name><description>Near park</description>"
            "<Point><coordinates>121.5,25.1,0</coordinates></Point>"
            "</Placemark></Document></kml>",
            encoding="utf-8",
        )
        self.assertEqual(sniff(source), "kml")
        data = convert(source, self.work / "places.json").target
        rows = json.loads(data.read_text(encoding="utf-8"))
        self.assertEqual((rows[0]["lon"], rows[0]["lat"]), (121.5, 25.1))
        self.assertIn("Cafe", convert(source, self.work / "places.csv").target.read_text(encoding="utf-8"))

        geojson = convert(source, self.work / "places.geojson").target
        features = json.loads(geojson.read_text(encoding="utf-8"))["features"]
        self.assertEqual(features[0]["geometry"]["coordinates"], [121.5, 25.1])
        restored = convert(geojson, self.work / "back.kml").target
        self.assertIn("<name>Cafe</name>", restored.read_text(encoding="utf-8"))

    def test_geojson_wkt_and_csv_roundtrip(self) -> None:
        from convert_anything.formats import sniff

        source = self.work / "points.geojson"
        source.write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "properties": {"name": "A"},
                            "geometry": {"type": "Point", "coordinates": [10.0, 20.0]},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(sniff(source), "geojson")
        wkt = convert(source, self.work / "points.wkt").target
        self.assertEqual(wkt.read_text(encoding="utf-8").strip(), "POINT (10.0 20.0)")
        restored = convert(wkt, self.work / "from-wkt.geojson").target
        self.assertEqual(
            json.loads(restored.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"],
            [10.0, 20.0],
        )
        self.assertIn("A,Point,POINT (10.0 20.0)", convert(source, self.work / "points.csv").target.read_text(encoding="utf-8"))

    def test_wkt_sniffing_and_parsing(self) -> None:
        from convert_anything.formats import sniff

        source = self.work / "shapes.wkt"
        source.write_text("LINESTRING (1 2, 3 4)\nPOINT (5 6)\n", encoding="utf-8")
        self.assertEqual(sniff(source), "wkt")
        rows = json.loads(convert(source, self.work / "shapes.json").target.read_text(encoding="utf-8"))
        self.assertEqual([row["geometry"] for row in rows], ["LINESTRING", "POINT"])
        self.assertEqual(
            convert(self.work / "shapes.json", self.work / "back.wkt").target.read_text(encoding="utf-8").splitlines()[0],
            "LINESTRING (1 2, 3 4)",
        )

    def test_rss_and_atom_extraction(self) -> None:
        from convert_anything.formats import sniff

        rss = self.work / "feed.rss"
        rss.write_text(
            '<rss version="2.0"><channel><title>News</title>'
            "<item><title>First</title><link>https://example.com/1</link>"
            "<description>Hello &lt;b&gt;world&lt;/b&gt;</description></item>"
            "</channel></rss>",
            encoding="utf-8",
        )
        self.assertEqual(sniff(rss), "rss")
        rows = json.loads(convert(rss, self.work / "feed.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["description"], "Hello world")
        self.assertIn("https://example.com/1", convert(rss, self.work / "feed.md").target.read_text(encoding="utf-8"))

        atom = self.work / "feed.atom"
        atom.write_text(
            '<feed xmlns="http://www.w3.org/2005/Atom"><title>Log</title>'
            '<entry><title>Entry</title><link href="https://example.com/e"/>'
            "<summary>Summary</summary></entry></feed>",
            encoding="utf-8",
        )
        self.assertEqual(sniff(atom), "atom")
        self.assertIn("Entry", convert(atom, self.work / "atom.csv").target.read_text(encoding="utf-8"))

    def test_sitemap_generic_xml_suffix_is_refined(self) -> None:
        from convert_anything.formats import detect, sniff

        source = self.work / "sitemap.xml"
        source.write_text(
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://example.com/</loc><lastmod>2026-12-01</lastmod></url>"
            "</urlset>",
            encoding="utf-8",
        )
        self.assertEqual(sniff(source), "sitemap")
        self.assertEqual(detect(source), "sitemap")
        rows = json.loads(convert(source, self.work / "urls.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["loc"], "https://example.com/")
        self.assertEqual(
            convert(source, self.work / "urls.txt").target.read_text(encoding="utf-8").strip(),
            "https://example.com/",
        )

    def test_har_and_junit_extraction(self) -> None:
        from convert_anything.formats import sniff

        har = self.work / "trace.har"
        har.write_text(
            json.dumps(
                {
                    "log": {
                        "version": "1.2",
                        "entries": [
                            {
                                "startedDateTime": "2026-12-12T10:00:00Z",
                                "request": {"method": "GET", "url": "https://example.com"},
                                "response": {"status": 200, "content": {"mimeType": "text/html"}},
                                "time": 12.5,
                            }
                        ],
                    }
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(sniff(har), "har")
        self.assertIn("GET", convert(har, self.work / "trace.csv").target.read_text(encoding="utf-8"))

        junit = self.work / "results.xml"
        junit.write_text(
            '<testsuites><testsuite name="suite"><testcase classname="A" name="t1" time="0.1"/>'
            '<testcase classname="A" name="t2"><failure message="oops"/></testcase>'
            "</testsuite></testsuites>",
            encoding="utf-8",
        )
        self.assertEqual(sniff(junit), "junit")
        rows = json.loads(convert(junit, self.work / "results.json").target.read_text(encoding="utf-8"))
        self.assertEqual([row["status"] for row in rows], ["passed", "failure"])
        self.assertIn("FAILURE", convert(junit, self.work / "results.md").target.read_text(encoding="utf-8"))

    def test_graphviz_dot_roundtrip(self) -> None:
        from convert_anything.formats import sniff

        source = self.work / "graph.gv"
        source.write_text('digraph G { "a" -> "b"; "a" [label="Alpha"]; }', encoding="utf-8")
        self.assertEqual(sniff(source), "dot")
        document = json.loads(convert(source, self.work / "graph.json").target.read_text(encoding="utf-8"))
        self.assertEqual(document["edges"][0]["from"], "a")
        self.assertEqual(document["nodes"][0]["label"], "Alpha")
        rebuilt = convert(self.work / "graph.json", self.work / "rebuilt.dot").target
        self.assertIn('"a" -> "b"', rebuilt.read_text(encoding="utf-8"))

    def test_dotenv_conversion(self) -> None:
        source = self.work / "config.env"
        source.write_text(
            "export APP_NAME=demo\n# comment\nDEBUG=true\nQUOTED=\"hello world\"\n",
            encoding="utf-8",
        )
        data = json.loads(convert(source, self.work / "config.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data, {"APP_NAME": "demo", "DEBUG": "true", "QUOTED": "hello world"})
        ini = convert(source, self.work / "config.ini").target.read_text(encoding="utf-8")
        self.assertIn("[default]", ini)
        self.assertIn("app_name = demo", ini)
        self.assertIn('APP_NAME: "demo"', convert(source, self.work / "config.yaml").target.read_text(encoding="utf-8"))
        self.assertEqual(
            convert(self.work / "config.json", self.work / "back.env").target.read_text(encoding="utf-8").count("="),
            3,
        )

    def test_new_geoweb_pairs_are_routable(self) -> None:
        for source, target in (
            ("kml", "geojson"), ("geojson", "wkt"), ("wkt", "csv"),
            ("rss", "md"), ("atom", "json"), ("sitemap", "csv"),
            ("har", "csv"), ("junit", "md"), ("dot", "json"),
            ("json", "dot"), ("dotenv", "yaml"), ("ini", "dotenv"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class DomainFormatTests(unittest.TestCase):
    """FASTA/FASTQ/BED/GFF/GenBank, QIF/OFX and Mermaid/RST/Org."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-domains-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str) -> Path:
        path = self.work / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_fasta_roundtrip_and_tabular(self) -> None:
        source = self.write(
            "seq.fa", ">seq1 first\nACGTACGT\n>seq2 second\nTTTTGGGG\n"
        )
        data = json.loads(
            convert(source, self.work / "seq.json").target.read_text(encoding="utf-8")
        )
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["id"], "seq1")
        back = convert(self.work / "seq.json", self.work / "back.fa").target.read_text(encoding="utf-8")
        self.assertIn(">seq1 first", back)
        self.assertIn("ACGTACGT", back)
        csv_text = convert(source, self.work / "seq.csv").target.read_text(encoding="utf-8")
        self.assertIn("id,description,sequence", csv_text)

    def test_fastq_quality_roundtrip(self) -> None:
        source = self.write("reads.fq", "@r1 desc\nACGT\n+\nIIII\n@r2\nTT\n+\n!!\n")
        data = json.loads(
            convert(source, self.work / "reads.json").target.read_text(encoding="utf-8")
        )
        self.assertEqual(data[0]["quality"], "IIII")
        back = convert(self.work / "reads.json", self.work / "back.fq").target.read_text(encoding="utf-8")
        self.assertIn("IIII", back)

    def test_bed_gff_interval_conversion(self) -> None:
        bed = self.write("regions.bed", "chr1\t100\t200\tgeneA\t0\t+\n")
        gff = convert(bed, self.work / "regions.gff").target.read_text(encoding="utf-8")
        self.assertIn("##gff-version 3", gff)
        self.assertIn("\t101\t200\t", gff)
        back = convert(self.work / "regions.gff", self.work / "back.bed").target.read_text(encoding="utf-8")
        self.assertIn("chr1\t100\t200", back)

    def test_genbank_to_fasta(self) -> None:
        source = self.write(
            "record.gb",
            "LOCUS       SCU49845     5028 bp    DNA     linear   PLN 21-JUN-1999\n"
            "ORIGIN\n        1 gatcaccatg gccatt\n//\n",
        )
        fasta = convert(source, self.work / "record.fa").target.read_text(encoding="utf-8")
        self.assertIn(">SCU49845", fasta)
        self.assertIn("GATCACCATGGCCATT", fasta)

    def test_qif_ofx_and_tabular(self) -> None:
        qif = self.write(
            "ledger.qif",
            "!Type:Bank\nD2024-01-05\nT-19.99\nPStore\nMGroceries\n^\n"
            "D2024-01-06\nT1000.00\nPSalary\n^\n",
        )
        data = json.loads(
            convert(qif, self.work / "ledger.json").target.read_text(encoding="utf-8")
        )
        self.assertEqual(len(data), 2)
        self.assertAlmostEqual(data[0]["amount"], -19.99)
        ofx = convert(self.work / "ledger.json", self.work / "ledger.ofx").target.read_text(encoding="utf-8")
        self.assertIn("<STMTTRN>", ofx)
        back = convert(self.work / "ledger.ofx", self.work / "back.qif").target.read_text(encoding="utf-8")
        self.assertIn("!Type:Bank", back)
        self.assertIn("PStore", back)

    def test_ofx_parsing(self) -> None:
        source = self.write(
            "stmt.ofx",
            '<?xml version="1.0"?><OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS>'
            '<BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT</TRNTYPE>'
            '<DTPOSTED>20240105120000</DTPOSTED><TRNAMT>-19.99</TRNAMT>'
            '<NAME>Store</NAME></STMTTRN></BANKTRANLIST></STMTRS>'
            '</STMTTRNRS></BANKMSGSRSV1></OFX>',
        )
        data = json.loads(
            convert(source, self.work / "stmt.json").target.read_text(encoding="utf-8")
        )
        self.assertEqual(data[0]["payee"], "Store")
        self.assertEqual(data[0]["date"], "20240105")
        self.assertNotIn("type", data[0])

    def test_mermaid_dot_roundtrip_keeps_direction(self) -> None:
        source = self.write("flow.mmd", "graph LR\n  A --> B\n  B --> C\n")
        dot = convert(source, self.work / "flow.dot").target.read_text(encoding="utf-8")
        self.assertIn("rankdir=LR", dot)
        back = convert(self.work / "flow.dot", self.work / "back.mmd").target.read_text(encoding="utf-8")
        self.assertIn("flowchart LR", back)

    def test_rst_org_markdown(self) -> None:
        rst = self.write("doc.rst", "Title\n=====\n\nSome **bold** text.\n\nSection\n-------\n\nBody.\n")
        markdown = convert(rst, self.work / "doc.md").target.read_text(encoding="utf-8")
        self.assertIn("# Title", markdown)
        self.assertIn("## Section", markdown)
        org = convert(rst, self.work / "doc.org").target.read_text(encoding="utf-8")
        self.assertIn("* Title", org)
        source_org = self.write("notes.org", "* Heading\n  Body.\n\n** Child\n  More.\n")
        back_md = convert(source_org, self.work / "notes.md").target.read_text(encoding="utf-8")
        self.assertIn("# Heading", back_md)
        self.assertIn("## Child", back_md)

    def test_new_domain_pairs_are_routable(self) -> None:
        for source, target in (
            ("fasta", "json"), ("json", "fasta"), ("fastq", "csv"),
            ("bed", "gff"), ("gff", "bed"), ("genbank", "fasta"),
            ("qif", "ofx"), ("ofx", "qif"), ("mermaid", "dot"),
            ("dot", "mermaid"), ("rst", "md"), ("org", "md"), ("md", "rst"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class OpsMlMeshVcsTests(unittest.TestCase):
    """Syslog/access log/hosts, ARFF/LIBSVM, 3D meshes and unified diffs."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-opsml-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str) -> Path:
        path = self.work / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_syslog_roundtrip(self) -> None:
        source = self.write(
            "s.syslog",
            "<134>Dec 13 10:00:00 host sshd[123]: Accepted password\n"
            "<34>Dec 13 10:01:00 host kernel: boot\n",
        )
        data = json.loads(convert(source, self.work / "s.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["facility"], "local0")
        self.assertEqual(data[0]["severity"], "info")
        back = convert(self.work / "s.json", self.work / "back.syslog").target.read_text(encoding="utf-8")
        self.assertIn("<134>", back)
        self.assertIn("sshd[123]:", back)

    def test_accesslog_and_hosts(self) -> None:
        access = self.write(
            "a.log",
            '127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET / HTTP/1.0" 200 2326 "http://x" "Mozilla"\n',
        )
        self.assertEqual(detect(access), "accesslog")
        data = json.loads(convert(access, self.work / "a.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data[0]["status"], "200")
        hosts = self.write("hosts", "127.0.0.1 localhost\n192.168.1.1 router.local router\n")
        hdata = json.loads(
            convert(hosts, self.work / "h.json", source_format="hosts").target.read_text(encoding="utf-8")
        )
        self.assertEqual(hdata[1]["names"], ["router.local", "router"])

    def test_arff_roundtrip_and_csv(self) -> None:
        source = self.write(
            "d.arff",
            "% comment\n@RELATION test\n@ATTRIBUTE x numeric\n@ATTRIBUTE y {a,b}\n@DATA\n1,a\n2,b\n",
        )
        data = json.loads(convert(source, self.work / "d.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data["relation"], "test")
        self.assertEqual(len(data["attributes"]), 2)
        back = convert(self.work / "d.json", self.work / "back.arff").target.read_text(encoding="utf-8")
        self.assertIn("@RELATION test", back)
        csv_text = convert(source, self.work / "d.csv").target.read_text(encoding="utf-8")
        self.assertIn("x,y", csv_text)

    def test_libsvm_to_json_is_json(self) -> None:
        source = self.write("t.libsvm", "1 1:0.5 3:2.0\n-1 2:1.0\n")
        data = json.loads(convert(source, self.work / "t.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["features"]["1"], 0.5)

    def test_mesh_formats_and_csv_roundtrip(self) -> None:
        obj = self.write("m.obj", "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        mesh = json.loads(convert(obj, self.work / "m.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(mesh["vertices"]), 3)
        for target in ("stl", "ply", "off"):
            with self.subTest(target=target):
                output = convert(self.work / "m.json", self.work / f"m.{target}").target
                self.assertTrue(output.read_text(encoding="utf-8").strip())
        csv_text = convert(obj, self.work / "m.csv").target.read_text(encoding="utf-8")
        self.assertIn("vertex,0,0,0", csv_text)
        back = convert(self.work / "m.csv", self.work / "back.obj").target.read_text(encoding="utf-8")
        self.assertIn("v 0 0 0", back)
        self.assertIn("f 1 2 3", back)

    def test_patch_roundtrip(self) -> None:
        source = self.write(
            "p.patch",
            "--- a/f.txt\n+++ b/f.txt\n@@ -1,2 +1,2 @@ func\n-old\n+new\n context\n",
        )
        data = json.loads(convert(source, self.work / "p.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data[0]["new_file"], "b/f.txt")
        back = convert(self.work / "p.json", self.work / "back.patch").target.read_text(encoding="utf-8")
        self.assertIn("@@ -1,2 +1,2 @@", back)
        self.assertIn("+new", back)

    def test_new_ops_pairs_are_routable(self) -> None:
        for source, target in (
            ("syslog", "json"), ("json", "syslog"), ("accesslog", "csv"),
            ("hosts", "json"), ("arff", "json"), ("json", "arff"),
            ("libsvm", "json"), ("arff", "libsvm"), ("obj", "ply"),
            ("stl", "obj"), ("off", "json"), ("csv", "obj"),
            ("patch", "json"), ("json", "patch"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class ExpandedFormatTests(unittest.TestCase):
    """Citation, serialization, bio, config, markup, telemetry, chemistry and OSM formats."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-expanded-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def test_citation_formats(self) -> None:
        source = self.write(
            "refs.bib",
            "@article{smith2020,\n"
            "  title = {A {Great} Paper},\n"
            "  author = {Smith, John and Doe, Jane},\n"
            "  year = {2020},\n"
            "  journal = {Journal of Tests},\n"
            "}\n",
        )
        data = json.loads(convert(source, self.work / "refs.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data[0]["key"], "smith2020")
        self.assertEqual(data[0]["fields"]["title"], "A {Great} Paper")
        ris = convert(source, self.work / "refs.ris").target.read_text(encoding="utf-8")
        self.assertIn("TY  - JOUR", ris)
        self.assertIn("AU  - Smith, John", ris)
        back = convert(self.work / "refs.ris", self.work / "back.bib").target.read_text(encoding="utf-8")
        self.assertIn("title = {A {Great} Paper}", back)
        self.assertIn("author = {Smith, John and Doe, Jane}", back)
        csv_text = convert(source, self.work / "refs.csv").target.read_text(encoding="utf-8")
        self.assertIn("article,smith2020", csv_text)

    def test_binary_serialization_roundtrip(self) -> None:
        payload = {
            "a": 1,
            "b": [True, None, "x", -5],
            "nested": {"k": 2.5},
            "bytes": {"$bytes": "AQID"},
        }
        source = self.write("data.json", json.dumps(payload))
        for fmt in ("cbor", "msgpack", "bson"):
            with self.subTest(fmt=fmt):
                binary = convert(source, self.work / f"data.{fmt}").target
                self.assertTrue(binary.read_bytes())
                back = json.loads(
                    convert(binary, self.work / f"back-{fmt}.json").target.read_text(encoding="utf-8")
                )
                self.assertEqual(back, payload)
        self.assertTrue(find_route("cbor", "msgpack"))

    def test_binary_serialization_rejects_malformed_input(self) -> None:
        bad = self.write("bad.cbor", data=b"\xff\xff")
        with self.assertRaises(ConversionFailed):
            convert(bad, self.work / "bad.json")

    def test_pdb_sam_and_newick(self) -> None:
        pdb = self.write(
            "atom.pdb",
            "ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C\nEND\n",
        )
        pdb_data = json.loads(convert(pdb, self.work / "pdb.json").target.read_text(encoding="utf-8"))
        self.assertEqual(pdb_data[0]["atom"], "CA")
        self.assertEqual(pdb_data[0]["residue"], "ALA")
        self.assertEqual(pdb_data[0]["chain"], "A")
        pdb_back = convert(self.work / "pdb.json", self.work / "back.pdb").target.read_text(encoding="utf-8")
        self.assertIn("ATOM", pdb_back)
        self.assertIn("1.000", pdb_back)

        sam = self.write(
            "reads.sam",
            "@HD\tVN:1.6\n"
            "read1\t0\tchr1\t100\t60\t4M\t*\t0\t0\tACGT\tIIII\tNM:i:0\n",
        )
        sam_data = json.loads(convert(sam, self.work / "sam.json").target.read_text(encoding="utf-8"))
        self.assertEqual(sam_data[0]["qname"], "read1")
        self.assertEqual(sam_data[0]["tags"], ["NM:i:0"])
        sam_back = convert(self.work / "sam.json", self.work / "back.sam").target.read_text(encoding="utf-8")
        self.assertIn("read1\t0\tchr1\t100", sam_back)

        newick = self.write("tree.nwk", "(A:0.1,B:0.2,(C:0.3,D:0.4)E:0.5);\n")
        tree = json.loads(convert(newick, self.work / "tree.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(tree["children"]), 3)
        self.assertEqual(tree["children"][2]["name"], "E")
        newick_back = convert(self.work / "tree.json", self.work / "back.nwk").target.read_text(encoding="utf-8")
        self.assertIn("E:0.5", newick_back)
        self.assertTrue(newick_back.strip().endswith(";"))

    def test_system_configuration_formats(self) -> None:
        crontab = self.write(
            "mycron",
            "MAILTO=root\n"
            "# comment\n"
            "0 5 * * * /usr/bin/backup --full\n"
            "@reboot /usr/local/bin/start.sh\n",
        )
        cron_data = json.loads(
            convert(crontab, self.work / "cron.json", source_format="crontab").target.read_text(encoding="utf-8")
        )
        self.assertEqual(cron_data["env"]["MAILTO"], "root")
        self.assertEqual(cron_data["jobs"][0]["schedule"], "0 5 * * *")
        cron_back = convert(self.work / "cron.json", self.work / "back.crontab").target.read_text(encoding="utf-8")
        self.assertIn("MAILTO=root", cron_back)
        self.assertIn("@reboot /usr/local/bin/start.sh", cron_back)

        fstab = self.write("fstab.txt", "/dev/sda1 / ext4 defaults 0 1\nUUID=abc /data xfs noatime 0 2\n")
        fstab_data = json.loads(
            convert(fstab, self.work / "fstab.json", source_format="fstab").target.read_text(encoding="utf-8")
        )
        self.assertEqual(fstab_data[1]["device"], "UUID=abc")
        self.assertEqual(fstab_data[1]["fstype"], "xfs")

        ldif = self.write(
            "users.ldif",
            "dn: cn=Alice,dc=example,dc=com\n"
            "cn: Alice\n"
            "sn: Smith\n"
            "objectClass: person\n"
            "mail: alice@example.com\n"
            "\n"
            "dn: cn=Bob,dc=example,dc=com\n"
            "cn: Bob\n"
            "sn: Brown\n"
            "objectClass: person\n",
        )
        ldif_data = json.loads(convert(ldif, self.work / "ldif.json").target.read_text(encoding="utf-8"))
        self.assertEqual(ldif_data[0]["cn"], ["Alice"])
        self.assertEqual(ldif_data[1]["dn"], "cn=Bob,dc=example,dc=com")
        ldif_back = convert(self.work / "ldif.json", self.work / "back.ldif").target.read_text(encoding="utf-8")
        self.assertIn("dn: cn=Alice,dc=example,dc=com", ldif_back)
        self.assertIn("objectClass: person", ldif_back)

        desktop = self.write(
            "app.desktop",
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Test\n"
            "Name[zh_CN]=测试\n"
            "Exec=test %U\n"
            "Categories=Utility;\n",
        )
        desktop_data = json.loads(convert(desktop, self.work / "desktop.json").target.read_text(encoding="utf-8"))
        self.assertEqual(desktop_data["Desktop Entry"]["Name[zh_CN]"], "测试")
        desktop_back = convert(self.work / "desktop.json", self.work / "back.desktop").target.read_text(encoding="utf-8")
        self.assertIn("[Desktop Entry]", desktop_back)
        self.assertIn("Name[zh_CN]=测试", desktop_back)

    def test_markup_formats(self) -> None:
        adoc = self.write(
            "doc.adoc",
            "= Title\n\n== Section\n\nSome *bold* and _italic_ text.\n\n* item one\n* item two\n\n----\ncode\n----\n",
        )
        markdown = convert(adoc, self.work / "doc.md").target.read_text(encoding="utf-8")
        self.assertIn("# Title", markdown)
        self.assertIn("## Section", markdown)
        self.assertIn("**bold**", markdown)
        self.assertIn("- item one", markdown)
        adoc_back = convert(self.work / "doc.md", self.work / "back.adoc").target.read_text(encoding="utf-8")
        self.assertIn("= Title", adoc_back)
        self.assertIn("* item one", adoc_back)

        wiki = self.write(
            "doc.wiki",
            "== Heading ==\n\nSome '''bold''' and ''italic'' text with [[Page|Label]].\n\n* item\n",
        )
        wiki_md = convert(wiki, self.work / "wiki.md").target.read_text(encoding="utf-8")
        self.assertIn("## Heading", wiki_md)
        self.assertIn("**bold**", wiki_md)
        self.assertIn("[Label](Page)", wiki_md)
        wiki_back = convert(self.work / "wiki.md", self.work / "back.mediawiki").target.read_text(encoding="utf-8")
        self.assertIn("[[Page|Label]]", wiki_back)

        tex = self.write(
            "doc.tex",
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\section{Intro}\n"
            "Hello \\textbf{bold} and \\emph{italic}.\n"
            "\\begin{itemize}\n\\item One\n\\item Two\n\\end{itemize}\n"
            "\\end{document}\n",
        )
        tex_md = convert(tex, self.work / "tex.md").target.read_text(encoding="utf-8")
        self.assertIn("# Intro", tex_md)
        self.assertIn("**bold**", tex_md)
        self.assertIn("*italic*", tex_md)
        self.assertIn("- One", tex_md)
        tex_back = convert(self.work / "tex.md", self.work / "back.tex").target.read_text(encoding="utf-8")
        self.assertIn("\\section{Intro}", tex_back)
        self.assertIn("\\textbf{bold}", tex_back)
        self.assertIn("\\begin{itemize}", tex_back)

    def test_prometheus_and_pcap(self) -> None:
        prometheus = self.write(
            "metrics.prom",
            "# HELP http_requests_total Total requests\n"
            "# TYPE http_requests_total counter\n"
            'http_requests_total{method="GET",code="200"} 1027 1700000000000\n',
        )
        samples = json.loads(convert(prometheus, self.work / "metrics.json").target.read_text(encoding="utf-8"))
        self.assertEqual(samples[0]["name"], "http_requests_total")
        self.assertEqual(samples[0]["labels"], {"method": "GET", "code": "200"})
        self.assertEqual(samples[0]["type"], "counter")
        self.assertEqual(samples[0]["help"], "Total requests")
        prom_back = convert(self.work / "metrics.json", self.work / "back.prometheus").target.read_text(encoding="utf-8")
        self.assertIn("# TYPE http_requests_total counter", prom_back)
        self.assertIn('http_requests_total{method="GET",code="200"} 1027 1700000000000', prom_back)

        ethernet = bytes.fromhex("00112233445566778899aabb0800")
        ipv4 = bytes.fromhex("4500001c0001000040110000c0a80001c0a80002")
        udp = struct.pack(">HHHH", 1234, 53, 8, 0)
        packet = ethernet + ipv4 + udp
        capture = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
        capture += struct.pack("<IIII", 1700000000, 123456, len(packet), len(packet)) + packet
        pcap = self.write("traffic.pcap", data=capture)
        packets = json.loads(convert(pcap, self.work / "traffic.json").target.read_text(encoding="utf-8"))
        self.assertEqual(packets[0]["protocol"], "UDP")
        self.assertEqual(packets[0]["src"], "192.168.0.1")
        self.assertEqual(packets[0]["dst_port"], 53)
        csv_text = convert(pcap, self.work / "traffic.csv").target.read_text(encoding="utf-8")
        self.assertIn("protocol", csv_text)
        self.assertIn("UDP", csv_text)

    def test_mt940_and_sdf(self) -> None:
        mt940 = self.write(
            "statement.mt940",
            ":20:STMT001\n"
            ":25:DE89370400440532013000\n"
            ":28C:1/1\n"
            ":60F:C240101EUR100,00\n"
            ":61:2401050105D19,99NTRFINV-1//BANKREF\n"
            ":86:Store purchase\n"
            ":62F:C240105EUR80,01\n"
            "-\n",
        )
        transactions = json.loads(convert(mt940, self.work / "statement.json").target.read_text(encoding="utf-8"))
        self.assertAlmostEqual(transactions[0]["amount"], -19.99)
        self.assertEqual(transactions[0]["reference"], "INV-1")
        self.assertEqual(transactions[0]["details"], "Store purchase")
        mt_back = convert(self.work / "statement.json", self.work / "back.mt940").target.read_text(encoding="utf-8")
        self.assertIn(":61:2401050105D19,99NTRFINV-1", mt_back)
        self.assertIn(":62F:D240105EUR19,99", mt_back)
        qif = convert(mt940, self.work / "statement.qif").target.read_text(encoding="utf-8")
        self.assertIn("!Type:Bank", qif)
        self.assertIn("T-19.99", qif)

        sdf = self.write(
            "molecule.sdf",
            "Methane\n"
            "  test\n\n"
            "  2  1  0  0  0  0  0  0  0  0999 V2000\n"
            "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
            "    1.0000    0.0000    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0\n"
            "  1  2  1  0  0  0  0\n"
            "M  END\n"
            ">  <ID>\nM1\n\n$$$$\n",
        )
        molecules = json.loads(convert(sdf, self.work / "molecule.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(molecules[0]["atoms"]), 2)
        self.assertEqual(molecules[0]["bonds"][0]["a"], 1)
        self.assertEqual(molecules[0]["properties"]["ID"], "M1")
        sdf_back = convert(self.work / "molecule.json", self.work / "back.sdf").target.read_text(encoding="utf-8")
        self.assertIn("V2000", sdf_back)
        self.assertIn("M  END", sdf_back)
        sdf_csv = convert(sdf, self.work / "molecule.csv").target.read_text(encoding="utf-8")
        self.assertIn("atom", sdf_csv)
        sdf_from_csv = convert(self.work / "molecule.csv", self.work / "from-csv.sdf").target.read_text(encoding="utf-8")
        self.assertIn("  2  1  0  0  0  0  0  0  0  0999 V2000", sdf_from_csv)

    def test_osm_conversions(self) -> None:
        osm = self.write(
            "map.osm",
            '<?xml version="1.0"?><osm version="0.6">'
            '<node id="1" lat="51.5" lon="-0.1"><tag k="name" v="A"/></node>'
            '<node id="2" lat="51.6" lon="-0.2"/>'
            '<way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="path"/></way>'
            "</osm>",
        )
        geojson = json.loads(convert(osm, self.work / "map.geojson").target.read_text(encoding="utf-8"))
        self.assertEqual(geojson["type"], "FeatureCollection")
        geometry_types = [feature["geometry"]["type"] for feature in geojson["features"]]
        self.assertIn("Point", geometry_types)
        self.assertIn("LineString", geometry_types)
        osm_back = convert(self.work / "map.geojson", self.work / "back.osm").target.read_text(encoding="utf-8")
        self.assertIn("<osm", osm_back)
        self.assertIn("<way", osm_back)
        osm_json = json.loads(convert(osm, self.work / "map.json").target.read_text(encoding="utf-8"))
        self.assertEqual(osm_json[2]["type"], "way")
        osm_from_json = convert(self.work / "map.json", self.work / "from-json.osm").target.read_text(encoding="utf-8")
        self.assertIn('id="1"', osm_from_json)

    def test_new_formats_sniff_and_aliases(self) -> None:
        samples = {
            "desktop": "[Desktop Entry]\nType=Application\nName=Test\n",
            "ldif": "dn: cn=Alice,dc=example,dc=com\ncn: Alice\n",
            "mt940": ":20:STMT001\n:25:ACCOUNT\n:60F:C240101EUR0,00\n",
            "bib": "@article{key,\n  title = {T},\n}\n",
            "ris": "TY  - JOUR\nTI  - Title\nER  - \n",
            "pdb": "ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C\n",
            "sam": "@HD\tVN:1.6\nread1\t0\tchr1\t100\t60\t4M\t*\t0\t0\tACGT\tIIII\n",
            "prometheus": "# HELP x test\n# TYPE x gauge\nx 1\n",
            "adoc": "= Title\n\nBody.\n",
            "mediawiki": "== Heading ==\n\nText.\n",
            "tex": "\\documentclass{article}\n\\begin{document}\nHi\n\\end{document}\n",
            "sdf": "Methane\n\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\nM  END\n$$$$\n",
            "osm": '<?xml version="1.0"?><osm version="0.6"><node id="1" lat="1" lon="2"/></osm>',
            "crontab": "0 5 * * * /usr/bin/backup\n",
            "fstab": "/dev/sda1 / ext4 defaults 0 1\n",
            "newick": "(A:0.1,B:0.2);\n",
        }
        for expected, text in samples.items():
            with self.subTest(format=expected):
                path = self.write(f"sniff-{expected}.txt", text)
                self.assertEqual(sniff(path), expected)
        capture = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
        self.assertEqual(sniff(self.write("sniff.pcap", data=capture)), "pcap")
        for alias, canonical in (
            ("latex", "tex"), ("asciidoc", "adoc"), ("bibtex", "bib"),
            ("mdlmol", "mol"), ("nwk", "newick"), ("prom", "prometheus"),
            ("cron", "crontab"), ("mpk", "msgpack"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("bib", "ris"), ("ris", "bib"), ("bib", "json"), ("json", "bib"),
            ("cbor", "json"), ("json", "cbor"), ("msgpack", "json"),
            ("json", "bson"), ("cbor", "msgpack"),
            ("pdb", "json"), ("json", "pdb"), ("sam", "csv"),
            ("newick", "json"), ("json", "newick"),
            ("crontab", "json"), ("json", "crontab"), ("fstab", "json"),
            ("ldif", "json"), ("desktop", "json"), ("json", "desktop"),
            ("adoc", "md"), ("md", "adoc"), ("mediawiki", "md"),
            ("md", "mediawiki"), ("tex", "md"), ("md", "tex"),
            ("prometheus", "json"), ("json", "prometheus"),
            ("pcap", "json"), ("pcap", "csv"),
            ("mt940", "json"), ("json", "mt940"), ("mt940", "qif"),
            ("sdf", "json"), ("json", "sdf"), ("sdf", "csv"),
            ("osm", "geojson"), ("geojson", "osm"), ("osm", "json"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class ExtendedFormatTests(unittest.TestCase):
    """JSONC, pbtxt, config, observability, finance, bio, games, GPS and archive formats."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-extended-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def test_jsonc_and_pbtxt(self) -> None:
        jsonc = self.write(
            "config.jsonc",
            "{\n"
            "  // line comment\n"
            '  "name": "demo",\n'
            "  'items': [1, 2, 3,],\n"
            "  unquoted: true,\n"
            "  /* block\n"
            "     comment */\n"
            '  "nested": {"a": null,},\n'
            "}\n",
        )
        data = json.loads(convert(jsonc, self.work / "config.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data, {"name": "demo", "items": [1, 2, 3], "unquoted": True, "nested": {"a": None}})
        back = convert(self.work / "config.json", self.work / "back.jsonc").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-config.json").target.read_text(encoding="utf-8")),
            data,
        )
        bad = self.write("broken.jsonc", "{unterminated: [1, 2}\n")
        with self.assertRaises(ConversionFailed):
            convert(bad, self.work / "broken.json")

        pbtxt = self.write(
            "model.pbtxt",
            'name: "demo"\n'
            "version: 2\n"
            "ratio: 0.5\n"
            'items { id: 1 name: "a" }\n'
            'items { id: 2 name: "b" }\n'
            "flags: [true, false]\n"
            'nested < key: "v" >\n',
        )
        message = json.loads(convert(pbtxt, self.work / "model.json").target.read_text(encoding="utf-8"))
        self.assertEqual(message["name"], "demo")
        self.assertEqual(message["version"], 2)
        self.assertEqual(message["ratio"], 0.5)
        self.assertEqual(message["items"], [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}])
        self.assertEqual(message["flags"], [True, False])
        self.assertEqual(message["nested"], {"key": "v"})
        back = convert(self.work / "model.json", self.work / "back.pbtxt").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-pbtxt.json").target.read_text(encoding="utf-8")),
            message,
        )

    def test_systemd_sshconfig_and_dns(self) -> None:
        systemd = self.write(
            "demo.service",
            "[Unit]\n"
            "Description=Demo Service\n"
            "After=network.target\n"
            "\n"
            "[Service]\n"
            "ExecStart=/usr/bin/demo --flag\n"
            "ExecStartPre=/bin/echo start\n"
            "ExecStartPre=/bin/echo prep\n"
            "Restart=on-failure\n"
            'Environment="A=1" "B=2"\n'
            "\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n",
        )
        sections = json.loads(convert(systemd, self.work / "systemd.json").target.read_text(encoding="utf-8"))
        self.assertEqual(sections["Unit"]["Description"], "Demo Service")
        self.assertEqual(sections["Service"]["ExecStartPre"], ["/bin/echo start", "/bin/echo prep"])
        back = convert(self.work / "systemd.json", self.work / "back.systemd").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-systemd.json").target.read_text(encoding="utf-8")),
            sections,
        )
        csv_text = convert(systemd, self.work / "systemd.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.systemd").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-systemd.json").target.read_text(encoding="utf-8")),
            sections,
        )

        ssh = self.write(
            "config.sshconfig",
            "# global options\n"
            "ServerAliveInterval 60\n"
            "\n"
            "Host example.com *.example.com\n"
            "    HostName example.com\n"
            "    User alice\n"
            "    IdentityFile ~/.ssh/id_a\n"
            "    IdentityFile ~/.ssh/id_b\n"
            "\n"
            "Host internal\n"
            "    HostName 10.0.0.5\n"
            "    User bob\n",
        )
        blocks = json.loads(convert(ssh, self.work / "ssh.json").target.read_text(encoding="utf-8"))
        self.assertEqual(blocks[0]["match"], "Global")
        self.assertEqual(blocks[0]["options"]["ServerAliveInterval"], "60")
        self.assertEqual(blocks[1]["patterns"], ["example.com", "*.example.com"])
        self.assertEqual(blocks[1]["options"]["IdentityFile"], ["~/.ssh/id_a", "~/.ssh/id_b"])
        back = convert(self.work / "ssh.json", self.work / "back.sshconfig").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-ssh.json").target.read_text(encoding="utf-8")),
            blocks,
        )

        dns = self.write(
            "example.zone",
            "$ORIGIN example.com.\n"
            "$TTL 3600\n"
            "@ IN SOA ns1.example.com. hostmaster.example.com. (\n"
            "    2024010101 7200 3600 1209600 3600 )\n"
            "@ IN NS ns1.example.com.\n"
            "@ IN MX 10 mail\n"
            "www 300 IN A 192.0.2.10\n"
            "mail IN A 192.0.2.20\n"
            'txt IN TXT "v=spf1 -all"\n',
        )
        records = json.loads(convert(dns, self.work / "dns.json").target.read_text(encoding="utf-8"))
        self.assertEqual(records[0]["type"], "SOA")
        self.assertEqual(records[0]["name"], "example.com.")
        self.assertTrue(records[0]["data"].startswith("ns1.example.com. hostmaster.example.com. 2024010101"))
        self.assertEqual(records[2]["data"], "10 mail.example.com.")
        self.assertEqual(records[3]["ttl"], 300)
        self.assertEqual(records[5]["data"], "v=spf1 -all")
        back = convert(self.work / "dns.json", self.work / "back.zone").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-dns.json").target.read_text(encoding="utf-8")),
            records,
        )
        csv_text = convert(dns, self.work / "dns.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.zone").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-dns.json").target.read_text(encoding="utf-8")),
            records,
        )

    def test_logfmt_and_influx(self) -> None:
        logfmt = self.write(
            "app.logfmt",
            'level=info msg="server started" port=8080\n'
            'level=error msg="failed to connect" err="dial tcp: timeout" code=500\n',
        )
        rows = json.loads(convert(logfmt, self.work / "logfmt.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0], {"level": "info", "msg": "server started", "port": "8080"})
        back = convert(self.work / "logfmt.json", self.work / "back.logfmt").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-logfmt.json").target.read_text(encoding="utf-8")),
            rows,
        )
        csv_text = convert(logfmt, self.work / "logfmt.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.logfmt").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-logfmt.json").target.read_text(encoding="utf-8")),
            rows,
        )

        influx = self.write(
            "metrics.influx",
            "cpu,host=server01,region=us usage=0.64,count=42i,active=true 1700000000000000000\n"
            "cpu,host=server02 usage=0.31 1700000000000000001\n"
            'weather,location=us-midwest temperature="too warm",ok=true\n',
        )
        points = json.loads(convert(influx, self.work / "influx.json").target.read_text(encoding="utf-8"))
        self.assertEqual(points[0]["measurement"], "cpu")
        self.assertEqual(points[0]["tags"], {"host": "server01", "region": "us"})
        self.assertEqual(points[0]["fields"], {"usage": 0.64, "count": 42, "active": True})
        self.assertEqual(points[0]["timestamp"], 1700000000000000000)
        self.assertEqual(points[2]["fields"]["temperature"], "too warm")
        back = convert(self.work / "influx.json", self.work / "back.influx").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-influx.json").target.read_text(encoding="utf-8")),
            points,
        )
        csv_text = convert(influx, self.work / "influx.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.influx").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-influx.json").target.read_text(encoding="utf-8")),
            points,
        )

    def test_ledger_and_camt(self) -> None:
        ledger = self.write(
            "journal.ledger",
            "2024-01-05 * Store\n"
            "    Expenses:Food    $19.99\n"
            "    Assets:Checking\n"
            "\n"
            "2024-01-06 ! Employer\n"
            "    Assets:Checking    1000.00 USD\n"
            "    Income:Salary    -1000.00 USD\n",
        )
        transactions = json.loads(convert(ledger, self.work / "ledger.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(transactions), 2)
        self.assertEqual(transactions[0]["status"], "*")
        self.assertEqual(transactions[0]["payee"], "Store")
        self.assertEqual(
            transactions[0]["postings"][0],
            {"account": "Expenses:Food", "amount": 19.99, "commodity": "$"},
        )
        self.assertIsNone(transactions[0]["postings"][1]["amount"])
        self.assertEqual(transactions[1]["postings"][1]["amount"], -1000.0)
        back = convert(self.work / "ledger.json", self.work / "back.ledger").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-ledger.json").target.read_text(encoding="utf-8")),
            transactions,
        )
        csv_text = convert(ledger, self.work / "ledger.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.ledger").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-ledger.json").target.read_text(encoding="utf-8")),
            transactions,
        )

        camt = self.write(
            "statement.xml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">\n'
            "  <BkToCstmrStmt>\n"
            "    <Stmt>\n"
            "      <Id>STMT001</Id>\n"
            "      <Acct><Id><IBAN>DE89370400440532013000</IBAN></Id></Acct>\n"
            "      <Ntry>\n"
            '        <Amt Ccy="EUR">19.99</Amt>\n'
            "        <CdtDbtInd>DBIT</CdtDbtInd>\n"
            "        <BookgDt><Dt>2024-01-05</Dt></BookgDt>\n"
            "        <NtryDtls><TxDtls>\n"
            "          <Refs><AcctSvcrRef>INV-1</AcctSvcrRef></Refs>\n"
            "          <RltdPties><Cdtr><Nm>Store</Nm></Cdtr></RltdPties>\n"
            "          <RmtInf><Ustrd>Store purchase</Ustrd></RmtInf>\n"
            "        </TxDtls></NtryDtls>\n"
            "      </Ntry>\n"
            "      <Ntry>\n"
            '        <Amt Ccy="EUR">100.00</Amt>\n'
            "        <CdtDbtInd>CRDT</CdtDbtInd>\n"
            "        <BookgDt><Dt>2024-01-06</Dt></BookgDt>\n"
            "        <NtryDtls><TxDtls>\n"
            "          <Refs><AcctSvcrRef>SAL-1</AcctSvcrRef></Refs>\n"
            "          <RmtInf><Ustrd>Salary</Ustrd></RmtInf>\n"
            "        </TxDtls></NtryDtls>\n"
            "      </Ntry>\n"
            "    </Stmt>\n"
            "  </BkToCstmrStmt>\n"
            "</Document>\n",
        )
        rows = json.loads(convert(camt, self.work / "camt.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["amount"], -19.99)
        self.assertEqual(rows[0]["currency"], "EUR")
        self.assertEqual(rows[0]["reference"], "INV-1")
        self.assertEqual(rows[0]["details"], "Store purchase")
        self.assertEqual(rows[0]["account"], "DE89370400440532013000")
        back = convert(self.work / "camt.json", self.work / "back.camt").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-camt.json").target.read_text(encoding="utf-8")),
            rows,
        )
        mt940 = convert(camt, self.work / "from-camt.mt940").target.read_text(encoding="utf-8")
        self.assertIn(":20:STMT001", mt940)
        self.assertIn("D19,99", mt940)
        qif = convert(camt, self.work / "from-camt.qif").target.read_text(encoding="utf-8")
        self.assertIn("T-19.99", qif)

    def test_gtf_xyz_and_gcode(self) -> None:
        gtf = self.write(
            "genes.gtf",
            "#!genome-build test\n"
            'chr1\tsource\tgene\t100\t500\t.\t+\t.\tgene_id "G1"; gene_name "ABC";\n'
            'chr1\tsource\texon\t100\t200\t.\t+\t.\tgene_id "G1"; transcript_id "T1";\n',
        )
        rows = json.loads(convert(gtf, self.work / "gtf.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["attributes"], {"gene_id": "G1", "gene_name": "ABC"})
        self.assertEqual(rows[1]["start"], "100")
        back = convert(self.work / "gtf.json", self.work / "back.gtf").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-gtf.json").target.read_text(encoding="utf-8")),
            rows,
        )
        gff = convert(gtf, self.work / "genes.gff").target.read_text(encoding="utf-8")
        self.assertIn("##gff-version 3", gff)
        gtf_from_gff = convert(self.work / "genes.gff", self.work / "from-gff.gtf").target.read_text(encoding="utf-8")
        self.assertIn('gene_id "G1"', gtf_from_gff)

        xyz = self.write(
            "water.xyz",
            "3\n"
            "Water molecule\n"
            "O 0.000000 0.000000 0.117300\n"
            "H 0.000000 0.757200 -0.469200\n"
            "H 0.000000 -0.757200 -0.469200\n",
        )
        molecules = json.loads(convert(xyz, self.work / "xyz.json").target.read_text(encoding="utf-8"))
        self.assertEqual(molecules[0]["title"], "Water molecule")
        self.assertEqual(len(molecules[0]["atoms"]), 3)
        self.assertEqual(molecules[0]["atoms"][0]["element"], "O")
        back = convert(self.work / "xyz.json", self.work / "back.xyz").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-xyz.json").target.read_text(encoding="utf-8")),
            molecules,
        )
        csv_text = convert(xyz, self.work / "xyz.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.xyz").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-xyz.json").target.read_text(encoding="utf-8")),
            molecules,
        )

        gcode = self.write(
            "part.gcode",
            "; header comment\n"
            "G21 ; millimeters\n"
            "G90\n"
            "G1 X10.5 Y20.0 F1200 ; move\n"
            "M104 S200\n"
            "G1 X0 Y0 E1.5\n",
        )
        commands = json.loads(convert(gcode, self.work / "gcode.json").target.read_text(encoding="utf-8"))
        self.assertEqual(commands[1]["command"], "G21")
        self.assertEqual(commands[1]["comment"], "millimeters")
        self.assertEqual(commands[3]["params"], {"X": 10.5, "Y": 20.0, "F": 1200})
        back = convert(self.work / "gcode.json", self.work / "back.gcode").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-gcode.json").target.read_text(encoding="utf-8")),
            commands,
        )
        csv_text = convert(gcode, self.work / "gcode.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.gcode").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-gcode.json").target.read_text(encoding="utf-8")),
            commands,
        )

    def test_pgn_and_sgf(self) -> None:
        pgn = self.write(
            "game.pgn",
            '[Event "Test Match"]\n'
            '[Site "Local"]\n'
            '[Date "2024.01.05"]\n'
            '[White "Alice"]\n'
            '[Black "Bob"]\n'
            '[Result "1-0"]\n'
            "\n"
            "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0\n",
        )
        games = json.loads(convert(pgn, self.work / "pgn.json").target.read_text(encoding="utf-8"))
        self.assertEqual(games[0]["tags"]["White"], "Alice")
        self.assertEqual(games[0]["moves"], ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"])
        self.assertEqual(games[0]["result"], "1-0")
        back = convert(self.work / "pgn.json", self.work / "back.pgn").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-pgn.json").target.read_text(encoding="utf-8")),
            games,
        )

        sgf = self.write("game.sgf", "(;FF[4]GM[1]SZ[19]PB[Black]PW[White];B[pd];W[dd];B[qp])\n")
        sgf_games = json.loads(convert(sgf, self.work / "sgf.json").target.read_text(encoding="utf-8"))
        self.assertEqual(sgf_games[0]["properties"]["SZ"], ["19"])
        self.assertEqual(sgf_games[0]["nodes"], [{"B": ["pd"]}, {"W": ["dd"]}, {"B": ["qp"]}])
        back = convert(self.work / "sgf.json", self.work / "back.sgf").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-sgf.json").target.read_text(encoding="utf-8")),
            sgf_games,
        )

    def test_tcx_nmea_and_opml(self) -> None:
        tcx = self.write(
            "run.tcx",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">\n'
            '  <Activities><Activity Sport="Running"><Id>2024-01-05T08:00:00Z</Id>\n'
            '    <Lap StartTime="2024-01-05T08:00:00Z"><Track>\n'
            "      <Trackpoint><Time>2024-01-05T08:00:00Z</Time>"
            "<Position><LatitudeDegrees>51.5</LatitudeDegrees><LongitudeDegrees>-0.1</LongitudeDegrees></Position>"
            "<AltitudeMeters>10.0</AltitudeMeters><DistanceMeters>0</DistanceMeters>"
            "<HeartRateBpm><Value>120</Value></HeartRateBpm></Trackpoint>\n"
            "      <Trackpoint><Time>2024-01-05T08:00:10Z</Time>"
            "<Position><LatitudeDegrees>51.501</LatitudeDegrees><LongitudeDegrees>-0.101</LongitudeDegrees></Position>"
            "<AltitudeMeters>11.0</AltitudeMeters><DistanceMeters>20</DistanceMeters>"
            "<HeartRateBpm><Value>125</Value></HeartRateBpm></Trackpoint>\n"
            "    </Track></Lap>\n"
            "  </Activity></Activities>\n"
            "</TrainingCenterDatabase>\n",
        )
        rows = json.loads(convert(tcx, self.work / "tcx.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["lat"], "51.5")
        self.assertEqual(rows[0]["hr"], "120")
        self.assertEqual(rows[0]["sport"], "Running")
        back = convert(self.work / "tcx.json", self.work / "back.tcx").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-tcx.json").target.read_text(encoding="utf-8")),
            rows,
        )
        gpx = convert(tcx, self.work / "run.gpx").target.read_text(encoding="utf-8")
        self.assertIn("<trkpt", gpx)
        self.assertIn("51.5", gpx)

        nmea = self.write(
            "track.nmea",
            "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\n"
            "$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\n",
        )
        rows = json.loads(convert(nmea, self.work / "nmea.json").target.read_text(encoding="utf-8"))
        self.assertTrue(rows[0]["checksum_ok"])
        self.assertEqual(rows[0]["type"], "GGA")
        self.assertAlmostEqual(rows[0]["lat"], 48.1173, places=3)
        self.assertAlmostEqual(rows[0]["lon"], 11.5167, places=3)
        self.assertEqual(rows[1]["status"], "A")
        self.assertEqual(rows[1]["date"], "230394")
        back = convert(self.work / "nmea.json", self.work / "back.nmea").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-nmea.json").target.read_text(encoding="utf-8")),
            rows,
        )
        csv_text = convert(nmea, self.work / "nmea.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.nmea").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-nmea.json").target.read_text(encoding="utf-8")),
            rows,
        )

        opml = self.write(
            "feeds.opml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<opml version="2.0">\n'
            "  <head><title>My Feeds</title></head>\n"
            "  <body>\n"
            '    <outline text="Tech">\n'
            '      <outline type="rss" text="Example" xmlUrl="https://example.com/feed.xml" htmlUrl="https://example.com/"/>\n'
            "    </outline>\n"
            '    <outline type="rss" text="News" xmlUrl="https://news.example.com/rss"/>\n'
            "  </body>\n"
            "</opml>\n",
        )
        document = json.loads(convert(opml, self.work / "opml.json").target.read_text(encoding="utf-8"))
        self.assertEqual(document["title"], "My Feeds")
        self.assertEqual(document["outlines"][0]["children"][0]["xmlUrl"], "https://example.com/feed.xml")
        back = convert(self.work / "opml.json", self.work / "back.opml").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-opml.json").target.read_text(encoding="utf-8")),
            document,
        )
        csv_text = convert(opml, self.work / "opml.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.opml").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-opml.json").target.read_text(encoding="utf-8"))["outlines"],
            document["outlines"],
        )

    def test_mhtml_and_warc(self) -> None:
        mhtml_bytes = (
            "MIME-Version: 1.0\r\n"
            'Content-Type: multipart/related; boundary="----=_NextPart_01"; type="text/html"\r\n'
            "Subject: Test Page\r\n"
            "\r\n"
            "------=_NextPart_01\r\n"
            'Content-Type: text/html; charset="utf-8"\r\n'
            "Content-Transfer-Encoding: quoted-printable\r\n"
            "Content-Location: https://example.com/index.html\r\n"
            "\r\n"
            "<html><body><h1>Hello</h1><p>Welcome to <b>MHTML</b>.</p></body></html>\r\n"
            "\r\n"
            "------=_NextPart_01--\r\n"
        ).encode("utf-8")
        mhtml = self.write("page.mhtml", data=mhtml_bytes)
        html_out = convert(mhtml, self.work / "page.html").target.read_text(encoding="utf-8")
        self.assertIn("<h1>Hello</h1>", html_out)
        markdown = convert(mhtml, self.work / "page.md").target.read_text(encoding="utf-8")
        self.assertIn("Hello", markdown)
        self.assertIn("MHTML", markdown)
        text_out = convert(mhtml, self.work / "page.txt").target.read_text(encoding="utf-8")
        self.assertIn("Welcome to", text_out)
        document = json.loads(convert(mhtml, self.work / "mhtml.json").target.read_text(encoding="utf-8"))
        self.assertEqual(document["subject"], "Test Page")
        self.assertEqual(document["parts"][0]["content_type"], "text/html")
        self.assertEqual(document["parts"][0]["location"], "https://example.com/index.html")

        body = b"<html><body>Hello WARC</body></html>"
        warc_bytes = (
            b"WARC/1.0\r\n"
            b"WARC-Type: response\r\n"
            b"WARC-Target-URI: https://example.com/\r\n"
            b"Content-Type: text/html\r\n"
            + f"Content-Length: {len(body)}\r\n".encode("ascii")
            + b"\r\n"
            + body
            + b"\r\n\r\n"
        )
        warc = self.write("capture.warc", data=warc_bytes)
        records = json.loads(convert(warc, self.work / "warc.json").target.read_text(encoding="utf-8"))
        self.assertEqual(records[0]["headers"]["WARC-Type"], "response")
        self.assertEqual(records[0]["headers"]["Content-Length"], str(len(body)))
        back = convert(self.work / "warc.json", self.work / "back.warc").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-warc.json").target.read_text(encoding="utf-8")),
            records,
        )
        self.assertEqual(back.read_bytes(), warc_bytes)

    def test_bbcode_and_man(self) -> None:
        bbcode = self.write(
            "post.bbcode",
            "[b]Bold[/b] and [i]italic[/i] with [url=https://example.com]link[/url].\n"
            "[list]\n"
            "[*]One\n"
            "[*]Two\n"
            "[/list]\n"
            "[quote]Quoted text[/quote]\n"
            '[code]print("hi")[/code]\n',
        )
        markdown = convert(bbcode, self.work / "post.md").target.read_text(encoding="utf-8")
        self.assertIn("**Bold**", markdown)
        self.assertIn("*italic*", markdown)
        self.assertIn("[link](https://example.com)", markdown)
        self.assertIn("- One", markdown)
        self.assertIn("> Quoted text", markdown)
        self.assertIn("```", markdown)
        back = convert(self.work / "post.md", self.work / "back.bbcode").target.read_text(encoding="utf-8")
        self.assertIn("[b]Bold[/b]", back)
        self.assertIn("[i]italic[/i]", back)
        self.assertIn("[url=https://example.com]link[/url]", back)
        self.assertIn("[list]", back)
        self.assertIn("[quote]Quoted text[/quote]", back)
        self.assertIn("[code]", back)

        man = self.write(
            "demo.man",
            '.TH DEMO 1 "January 2024" "demo 1.0"\n'
            ".SH NAME\n"
            "demo \\- demonstrate conversions\n"
            ".SH SYNOPSIS\n"
            ".B demo\n"
            "[\\fB\\-\\-verbose\\fR] \\fIfile\\fR\n"
            ".SH DESCRIPTION\n"
            "This is a \\fBbold\\fR and \\fIitalic\\fR word.\n"
            ".PP\n"
            "Another paragraph.\n"
            ".SH EXAMPLES\n"
            ".nf\n"
            "demo --verbose input.txt\n"
            ".fi\n",
        )
        man_md = convert(man, self.work / "demo.md").target.read_text(encoding="utf-8")
        self.assertIn("# DEMO(1)", man_md)
        self.assertIn("## NAME", man_md)
        self.assertIn("**demo**", man_md)
        self.assertIn("**bold**", man_md)
        self.assertIn("*italic*", man_md)
        self.assertIn("```", man_md)
        self.assertIn("demo --verbose input.txt", man_md)
        man_txt = convert(man, self.work / "demo.txt").target.read_text(encoding="utf-8")
        self.assertIn("demonstrate conversions", man_txt)

    def test_new_formats_sniff_and_aliases(self) -> None:
        samples = {
            "systemd": "[Unit]\nDescription=Demo\n[Service]\nExecStart=/bin/true\n",
            "sshconfig": "Host example.com\n    HostName example.com\n    User alice\n",
            "dns": "$ORIGIN example.com.\nwww IN A 192.0.2.10\n",
            "logfmt": 'level=info msg="hello world" port=8080\n',
            "influx": "cpu,host=server01 usage=0.64 1700000000000000000\n",
            "ledger": "2024-01-05 * Store\n    Expenses:Food    $19.99\n    Assets:Checking\n",
            "camt": '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt><Id>S</Id><Ntry><Amt Ccy="EUR">1.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2024-01-05</Dt></BookgDt></Ntry></Stmt></BkToCstmrStmt></Document>',
            "gtf": 'chr1\tsrc\tgene\t1\t10\t.\t+\t.\tgene_id "G1";\n',
            "xyz": "1\nWater\nO 0.0 0.0 0.1\n",
            "pgn": '[Event "Test"]\n[White "A"]\n[Black "B"]\n\n1. e4 e5 1-0\n',
            "sgf": "(;FF[4]GM[1]SZ[19];B[pd];W[dd])\n",
            "tcx": '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"><Activities><Activity Sport="Running"><Id>x</Id></Activity></Activities></TrainingCenterDatabase>',
            "nmea": "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\n",
            "opml": '<opml version="2.0"><head><title>T</title></head><body><outline text="A"/></body></opml>',
            "gcode": "; header\nG21\nG1 X10 Y20\n",
            "bbcode": "[b]Bold[/b] and [i]italic[/i]\n",
            "man": ".TH DEMO 1\n.SH NAME\ndemo \\- test\n",
        }
        for expected, text in samples.items():
            with self.subTest(format=expected):
                path = self.write(f"sniff-{expected}.txt", text)
                self.assertEqual(sniff(path), expected)
        mhtml_bytes = (
            "MIME-Version: 1.0\r\n"
            'Content-Type: multipart/related; boundary="b"\r\n\r\n'
            "--b\r\nContent-Type: text/html\r\nContent-Location: https://example.com/\r\n\r\n<p>Hi</p>\r\n--b--\r\n"
        ).encode("utf-8")
        self.assertEqual(sniff(self.write("sniff-mhtml.bin", data=mhtml_bytes)), "mhtml")
        self.assertEqual(sniff(self.write("sniff-warc.bin", data=b"WARC/1.0\r\nWARC-Type: warcinfo\r\nContent-Length: 0\r\n\r\n\r\n\r\n")), "warc")

        for alias, canonical in (
            ("json5file", "json5"), ("textproto", "pbtxt"), ("service", "systemd"),
            ("ssh_config", "sshconfig"), ("zone", "dns"), ("influxdb", "influx"),
            ("hledger", "ledger"), ("camt053", "camt"), ("roff", "man"),
            ("mht", "mhtml"), ("g-code", "gcode"), ("nmea0183", "nmea"),
            ("gtf", "gtf"), ("xyz", "xyz"), ("opml", "opml"), ("man", "man"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("jsonc", "json"), ("json", "jsonc"), ("pbtxt", "json"), ("json", "pbtxt"),
            ("systemd", "json"), ("json", "systemd"), ("systemd", "csv"),
            ("sshconfig", "json"), ("json", "sshconfig"),
            ("dns", "json"), ("json", "dns"), ("csv", "dns"),
            ("logfmt", "json"), ("json", "logfmt"), ("logfmt", "csv"),
            ("influx", "json"), ("json", "influx"), ("csv", "influx"),
            ("ledger", "json"), ("json", "ledger"), ("ledger", "csv"),
            ("camt", "json"), ("json", "camt"), ("camt", "mt940"), ("camt", "qif"),
            ("gtf", "json"), ("gtf", "gff"), ("gff", "gtf"), ("gtf", "csv"),
            ("xyz", "json"), ("json", "xyz"), ("xyz", "csv"),
            ("pgn", "json"), ("json", "pgn"), ("sgf", "json"), ("json", "sgf"),
            ("tcx", "json"), ("json", "tcx"), ("tcx", "gpx"),
            ("nmea", "json"), ("json", "nmea"), ("nmea", "csv"),
            ("opml", "json"), ("json", "opml"), ("opml", "csv"),
            ("gcode", "json"), ("json", "gcode"), ("gcode", "csv"),
            ("mhtml", "html"), ("mhtml", "md"), ("mhtml", "json"),
            ("warc", "json"), ("json", "warc"),
            ("bbcode", "md"), ("md", "bbcode"), ("bbcode", "txt"),
            ("man", "md"), ("man", "txt"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RegistryCryptoPlaylistTests(unittest.TestCase):
    """Registry, crypto, telemetry, finance, chemistry, alignment, markup and playlist formats."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-registry-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def test_reg_and_beancount(self) -> None:
        reg = self.write(
            "demo.reg",
            "Windows Registry Editor Version 5.00\n"
            "\n"
            "; comment\n"
            "[HKEY_CURRENT_USER\\Software\\Demo]\n"
            '"Name"="Value"\n'
            '"Number"=dword:0000002a\n'
            '"Binary"=hex:01,02,03\n'
            '"Multi"=hex(7):61,00,00,00,62,00,00,00,00,00\n'
            '"Expand"=hex(2):25,00,50,00,41,00,54,00,48,00,25,00,00,00\n'
            '"Qword"=hex(b):2a,00,00,00,00,00,00,00\n'
            '@="Default value"\n'
            "\n"
            "[HKEY_CURRENT_USER\\Software\\Demo\\Sub]\n"
            '"Enabled"=dword:00000001\n',
        )
        data = json.loads(convert(reg, self.work / "reg.json").target.read_text(encoding="utf-8"))
        section = data["HKEY_CURRENT_USER\\Software\\Demo"]
        self.assertEqual(section["Name"], {"type": "sz", "data": "Value"})
        self.assertEqual(section["Number"], {"type": "dword", "data": 42})
        self.assertEqual(section["Binary"], {"type": "hex", "data": "01,02,03"})
        self.assertEqual(section["Multi"], {"type": "multi_sz", "data": ["a", "b"]})
        self.assertEqual(section["Expand"], {"type": "expand_sz", "data": "%PATH%"})
        self.assertEqual(section["Qword"], {"type": "qword", "data": 42})
        self.assertEqual(section["@"], {"type": "sz", "data": "Default value"})
        self.assertEqual(data["HKEY_CURRENT_USER\\Software\\Demo\\Sub"]["Enabled"]["data"], 1)
        back = convert(self.work / "reg.json", self.work / "back.reg").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-reg.json").target.read_text(encoding="utf-8")),
            data,
        )
        csv_text = convert(reg, self.work / "reg.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.reg").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-reg.json").target.read_text(encoding="utf-8")),
            data,
        )

        beancount = self.write(
            "journal.beancount",
            'option "title" "Demo"\n'
            "\n"
            "2024-01-01 open Assets:Checking USD\n"
            "\n"
            '2024-01-05 * "Store" "Groceries"\n'
            "  Expenses:Food  19.99 USD\n"
            "  Assets:Checking  -19.99 USD\n"
            "\n"
            '2024-01-06 ! "Employer"\n'
            "  Assets:Checking  1000.00 USD\n"
            "  Income:Salary\n",
        )
        transactions = json.loads(
            convert(beancount, self.work / "beancount.json").target.read_text(encoding="utf-8")
        )
        self.assertEqual(len(transactions), 2)
        self.assertEqual(transactions[0]["payee"], "Store")
        self.assertEqual(transactions[0]["narration"], "Groceries")
        self.assertEqual(
            transactions[0]["postings"][0],
            {"account": "Expenses:Food", "amount": 19.99, "currency": "USD"},
        )
        self.assertEqual(transactions[1]["flag"], "!")
        self.assertEqual(transactions[1]["payee"], "")
        self.assertEqual(transactions[1]["narration"], "Employer")
        self.assertEqual(
            transactions[1]["postings"][1],
            {"account": "Income:Salary", "amount": None, "currency": ""},
        )
        back = convert(self.work / "beancount.json", self.work / "back.beancount").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-beancount.json").target.read_text(encoding="utf-8")),
            transactions,
        )
        csv_text = convert(beancount, self.work / "beancount.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.beancount").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-beancount.json").target.read_text(encoding="utf-8")),
            transactions,
        )

    def test_pem_and_der(self) -> None:
        pem = self.write(
            "bundle.pem",
            "-----BEGIN CERTIFICATE-----\n"
            "Y2VydGRhdGE=\n"
            "-----END CERTIFICATE-----\n"
            "-----BEGIN PRIVATE KEY-----\n"
            "a2V5ZGF0YQ==\n"
            "-----END PRIVATE KEY-----\n",
        )
        blocks = json.loads(convert(pem, self.work / "pem.json").target.read_text(encoding="utf-8"))
        self.assertEqual([block["label"] for block in blocks], ["CERTIFICATE", "PRIVATE KEY"])
        self.assertEqual(blocks[0]["der_base64"], "Y2VydGRhdGE=")
        back = convert(self.work / "pem.json", self.work / "back.pem").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-pem.json").target.read_text(encoding="utf-8")),
            blocks,
        )
        single = self.write(
            "cert.pem",
            "-----BEGIN CERTIFICATE-----\nY2VydGRhdGE=\n-----END CERTIFICATE-----\n",
        )
        der = convert(single, self.work / "cert.der").target
        self.assertEqual(der.read_bytes(), b"certdata")
        with self.assertRaises(ConversionFailed):
            convert(pem, self.work / "bundle.der")
        wrapped = convert(der, self.work / "wrapped.pem").target.read_text(encoding="utf-8")
        self.assertIn("-----BEGIN CERTIFICATE-----", wrapped)
        key_pem = convert(der, self.work / "key.pem", options={"label": "PRIVATE KEY"}).target
        self.assertIn("-----BEGIN PRIVATE KEY-----", key_pem.read_text(encoding="utf-8"))
        key_data = json.loads(convert(key_pem, self.work / "key.json").target.read_text(encoding="utf-8"))
        self.assertEqual(key_data[0]["label"], "PRIVATE KEY")

    def test_statsd_graphite_cef_and_ltsv(self) -> None:
        statsd = self.write(
            "metrics.statsd",
            "requests:1|c\n"
            "requests:+5|g|@0.5|#env:prod,region:us\n"
            "response.time:120|ms\n"
            "users:alice|s\n"
            "temperature:-3.5|g\n",
        )
        points = json.loads(convert(statsd, self.work / "statsd.json").target.read_text(encoding="utf-8"))
        self.assertEqual(
            points[0],
            {"metric": "requests", "value": 1, "type": "c", "sample_rate": None, "tags": {}, "relative": False},
        )
        self.assertEqual(points[1]["value"], 5)
        self.assertEqual(points[1]["sample_rate"], 0.5)
        self.assertEqual(points[1]["tags"], {"env": "prod", "region": "us"})
        self.assertTrue(points[1]["relative"])
        self.assertEqual(points[2]["type"], "ms")
        self.assertEqual(points[3]["value"], "alice")
        self.assertEqual(points[3]["type"], "s")
        self.assertEqual(points[4]["value"], -3.5)
        self.assertTrue(points[4]["relative"])
        back = convert(self.work / "statsd.json", self.work / "back.statsd").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-statsd.json").target.read_text(encoding="utf-8")),
            points,
        )
        csv_text = convert(statsd, self.work / "statsd.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.statsd").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-statsd.json").target.read_text(encoding="utf-8")),
            points,
        )

        graphite = self.write(
            "metrics.graphite",
            "servers.web01.cpu 0.64 1700000000\n"
            "servers.web01.mem 512\n",
        )
        gpoints = json.loads(convert(graphite, self.work / "graphite.json").target.read_text(encoding="utf-8"))
        self.assertEqual(gpoints[0], {"metric": "servers.web01.cpu", "value": 0.64, "timestamp": 1700000000})
        self.assertIsNone(gpoints[1]["timestamp"])
        self.assertEqual(gpoints[1]["value"], 512.0)
        back = convert(self.work / "graphite.json", self.work / "back.graphite").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-graphite.json").target.read_text(encoding="utf-8")),
            gpoints,
        )
        converted = convert(graphite, self.work / "from-graphite.statsd").target.read_text(encoding="utf-8")
        self.assertIn("servers.web01.cpu:0.64|g", converted)

        cef = self.write(
            "events.cef",
            "CEF:0|Security|threatmanager|1.0|100|detected a \\| attack|10|"
            "src=10.0.0.1 dst=2.1.2.2 spt=1234 dpt=80 msg=hello world\n",
        )
        events = json.loads(convert(cef, self.work / "cef.json").target.read_text(encoding="utf-8"))
        self.assertEqual(events[0]["vendor"], "Security")
        self.assertEqual(events[0]["name"], "detected a | attack")
        self.assertEqual(
            events[0]["extension"],
            {"src": "10.0.0.1", "dst": "2.1.2.2", "spt": "1234", "dpt": "80", "msg": "hello world"},
        )
        back = convert(self.work / "cef.json", self.work / "back.cef").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-cef.json").target.read_text(encoding="utf-8")),
            events,
        )
        csv_text = convert(cef, self.work / "cef.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.cef").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-cef.json").target.read_text(encoding="utf-8")),
            events,
        )

        ltsv = self.write(
            "access.ltsv",
            "host:127.0.0.1\tuser:alice\ttime:[10/Oct/2000:13:55:36 -0700]\trequest:GET / HTTP/1.0\tstatus:200\n"
            "host:127.0.0.1\tuser:bob\tstatus:404\n",
        )
        rows = json.loads(convert(ltsv, self.work / "ltsv.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["host"], "127.0.0.1")
        self.assertEqual(rows[0]["request"], "GET / HTTP/1.0")
        self.assertEqual(rows[1]["status"], "404")
        back = convert(self.work / "ltsv.json", self.work / "back.ltsv").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-ltsv.json").target.read_text(encoding="utf-8")),
            rows,
        )
        csv_text = convert(ltsv, self.work / "ltsv.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.ltsv").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-ltsv.json").target.read_text(encoding="utf-8")),
            rows,
        )

    def test_fix_protocol(self) -> None:
        def make_fix(fields: list[tuple[str, str]]) -> str:
            body = "".join(f"{tag}={value}\x01" for tag, value in fields)
            head = "8=FIX.4.4\x01" + f"9={len(body.encode('utf-8'))}\x01" + body
            checksum = sum(head.encode("utf-8")) % 256
            return head + f"10={checksum:03d}\x01"

        message = make_fix(
            [
                ("35", "D"),
                ("49", "CLIENT"),
                ("56", "BROKER"),
                ("34", "1"),
                ("52", "20240105-12:00:00"),
                ("11", "ORD-1"),
                ("55", "AAPL"),
                ("54", "1"),
                ("38", "100"),
                ("40", "1"),
            ]
        )
        fix = self.write("order.fix", message + "\n")
        messages = json.loads(convert(fix, self.work / "fix.json").target.read_text(encoding="utf-8"))
        self.assertEqual(messages[0]["msg_type"], "D")
        self.assertTrue(messages[0]["checksum_ok"])
        self.assertTrue(messages[0]["length_ok"])
        self.assertEqual(messages[0]["fields"]["55"], "AAPL")
        back = convert(self.work / "fix.json", self.work / "back.fix").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-fix.json").target.read_text(encoding="utf-8")),
            messages,
        )
        pipe = self.write("order.pipe.fix", message.replace("\x01", "|"))
        pipe_messages = json.loads(convert(pipe, self.work / "pipe.json").target.read_text(encoding="utf-8"))
        self.assertTrue(pipe_messages[0]["checksum_ok"])
        self.assertEqual(pipe_messages[0]["fields"]["35"], "D")

    def test_mol2_and_alignments(self) -> None:
        mol2 = self.write(
            "methane.mol2",
            "@<TRIPOS>MOLECULE\n"
            "methane\n"
            " 2 1 0 0 0\n"
            "SMALL\n"
            "NO_CHARGES\n"
            "\n"
            "@<TRIPOS>ATOM\n"
            "      1 C1          0.0000    0.0000    0.0000 C.3       1  MOL1      0.0000\n"
            "      2 H1          1.0890    0.0000    0.0000 H         1  MOL1      0.0000\n"
            "@<TRIPOS>BOND\n"
            "     1    1    2 1\n"
            "@<TRIPOS>SUBSTRUCTURE\n"
            "     1 MOL1 1 TEMP 0 ****  ****    0 ROOT\n",
        )
        molecules = json.loads(convert(mol2, self.work / "mol2.json").target.read_text(encoding="utf-8"))
        self.assertEqual(molecules[0]["title"], "methane")
        self.assertEqual(len(molecules[0]["atoms"]), 2)
        self.assertEqual(molecules[0]["atoms"][0]["element"], "C")
        self.assertEqual(molecules[0]["atoms"][0]["type"], "C.3")
        self.assertEqual(molecules[0]["atoms"][0]["subst_name"], "MOL1")
        self.assertEqual(molecules[0]["atoms"][0]["charge"], 0.0)
        self.assertEqual(molecules[0]["bonds"], [{"id": 1, "a": 1, "b": 2, "order": 1}])
        back = convert(self.work / "mol2.json", self.work / "back.mol2").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-mol2.json").target.read_text(encoding="utf-8")),
            molecules,
        )
        csv_text = convert(mol2, self.work / "mol2.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.mol2").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-mol2.json").target.read_text(encoding="utf-8")),
            molecules,
        )
        sdf = convert(mol2, self.work / "methane.sdf").target.read_text(encoding="utf-8")
        self.assertIn("V2000", sdf)
        self.assertIn("M  END", sdf)

        clustal = self.write(
            "alignment.aln",
            "CLUSTAL W (1.83) multiple sequence alignment\n"
            "\n"
            "seq1      ACGTACGT--ACGT\n"
            "seq2      ACGTACGT--ACGT\n"
            "seq3      ACG-ACGT--ACGT\n"
            "\n"
            "seq1      TTAA\n"
            "seq2      TTAA\n"
            "seq3      TTAA\n",
        )
        rows = json.loads(convert(clustal, self.work / "clustal.json").target.read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in rows], ["seq1", "seq2", "seq3"])
        self.assertEqual(rows[0]["sequence"], "ACGTACGT--ACGTTTAA")
        self.assertEqual(rows[2]["sequence"], "ACG-ACGT--ACGTTTAA")
        back = convert(self.work / "clustal.json", self.work / "back.aln").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-clustal.json").target.read_text(encoding="utf-8")),
            rows,
        )
        csv_text = convert(clustal, self.work / "clustal.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.aln").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-clustal.json").target.read_text(encoding="utf-8")),
            rows,
        )

        stockholm = self.write(
            "alignment.sto",
            "# STOCKHOLM 1.0\n"
            "#=GF ID PF00001\n"
            "#=GF DE Demo alignment\n"
            "#=GS seq1 AC DE\n"
            "seq1 ACGTACGT\n"
            "seq2 ACGT-CGT\n"
            "#=GC SS_cons <<<<>>>>\n"
            "//\n",
        )
        records = json.loads(convert(stockholm, self.work / "stockholm.json").target.read_text(encoding="utf-8"))
        self.assertEqual(records[0]["gf"], {"ID": "PF00001", "DE": "Demo alignment"})
        self.assertEqual(records[0]["gs"], {"seq1": {"AC": "DE"}})
        self.assertEqual(records[0]["gc"], {"SS_cons": "<<<<>>>>"})
        self.assertEqual(
            records[0]["sequences"],
            [{"id": "seq1", "sequence": "ACGTACGT"}, {"id": "seq2", "sequence": "ACGT-CGT"}],
        )
        back = convert(self.work / "stockholm.json", self.work / "back.sto").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-stockholm.json").target.read_text(encoding="utf-8")),
            records,
        )
        csv_text = convert(stockholm, self.work / "stockholm.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.sto").target
        csv_records = json.loads(
            convert(csv_back, self.work / "from-csv-stockholm.json").target.read_text(encoding="utf-8")
        )
        self.assertEqual(csv_records[0]["sequences"], records[0]["sequences"])

    def test_pcapng(self) -> None:
        ethernet = bytes.fromhex("00112233445566778899aabb0800")
        ipv4 = bytes.fromhex("4500001c0001000040110000c0a80001c0a80002")
        udp = struct.pack(">HHHH", 1234, 53, 8, 0)
        packet = ethernet + ipv4 + udp
        shb = struct.pack("<IIIHHqI", 0x0A0D0D0A, 28, 0x1A2B3C4D, 1, 0, -1, 28)
        idb = struct.pack("<IIHHII", 1, 20, 1, 0, 65535, 20)
        ticks = 1700000000 * 1_000_000 + 123456
        padded = packet + b"\x00" * ((4 - len(packet) % 4) % 4)
        epb_body = (
            struct.pack("<IIIII", 0, ticks >> 32, ticks & 0xFFFFFFFF, len(packet), len(packet))
            + padded
        )
        epb_len = 8 + len(epb_body) + 4
        epb = struct.pack("<II", 6, epb_len) + epb_body + struct.pack("<I", epb_len)
        capture = self.write("capture.pcapng", data=shb + idb + epb)
        rows = json.loads(convert(capture, self.work / "pcapng.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["protocol"], "UDP")
        self.assertEqual(rows[0]["src"], "192.168.0.1")
        self.assertEqual(rows[0]["dst_port"], 53)
        self.assertAlmostEqual(rows[0]["timestamp"], 1700000000.123456, places=3)
        csv_text = convert(capture, self.work / "pcapng.csv").target.read_text(encoding="utf-8")
        self.assertIn("UDP", csv_text)

    def test_textile_creole_and_pod(self) -> None:
        textile = self.write(
            "post.textile",
            "h1. Title\n"
            "\n"
            'A *bold* and _italic_ word with a "link":https://example.com and @code@.\n'
            "\n"
            "* First item\n"
            "* Second item\n"
            "\n"
            "bq. Quoted text\n"
            "\n"
            'bc. print("hi")\n',
        )
        markdown = convert(textile, self.work / "post.md").target.read_text(encoding="utf-8")
        self.assertIn("# Title", markdown)
        self.assertIn("**bold**", markdown)
        self.assertIn("*italic*", markdown)
        self.assertIn("[link](https://example.com)", markdown)
        self.assertIn("`code`", markdown)
        self.assertIn("- First item", markdown)
        self.assertIn("> Quoted text", markdown)
        self.assertIn("```", markdown)
        back = convert(self.work / "post.md", self.work / "back.textile").target.read_text(encoding="utf-8")
        self.assertIn("h1. Title", back)
        self.assertIn("*bold*", back)
        self.assertIn("_italic_", back)
        self.assertIn('"link":https://example.com', back)
        self.assertIn("@code@", back)
        self.assertIn("bq. Quoted text", back)

        creole = self.write(
            "page.creole",
            "= Title =\n"
            "\n"
            "Some **bold** and //italic// text with [[Page|Label]] and [[https://example.com|Link]].\n"
            "\n"
            "* Item one\n"
            "* Item two\n"
            "\n"
            "{{{\n"
            'print("hi")\n'
            "}}}\n",
        )
        markdown = convert(creole, self.work / "creole.md").target.read_text(encoding="utf-8")
        self.assertIn("# Title", markdown)
        self.assertIn("**bold**", markdown)
        self.assertIn("*italic*", markdown)
        self.assertIn("[Label](Page)", markdown)
        self.assertIn("[Link](https://example.com)", markdown)
        self.assertIn("- Item one", markdown)
        self.assertIn("```", markdown)
        back = convert(self.work / "creole.md", self.work / "back.creole").target.read_text(encoding="utf-8")
        self.assertIn("= Title =", back)
        self.assertIn("**bold**", back)
        self.assertIn("//italic//", back)
        self.assertIn("[[Page|Label]]", back)
        self.assertIn("[[https://example.com|Link]]", back)
        self.assertIn("* Item one", back)
        self.assertIn("{{{", back)

        pod = self.write(
            "Module.pod",
            "=pod\n"
            "\n"
            "=head1 NAME\n"
            "\n"
            "My::Module - demo module\n"
            "\n"
            "=head1 DESCRIPTION\n"
            "\n"
            "This is a B<bold> and I<italic> word with C<code> and L<link|https://example.com>.\n"
            "\n"
            "=over 4\n"
            "\n"
            "=item * First item\n"
            "\n"
            "=item * Second item\n"
            "\n"
            "=back\n"
            "\n"
            "=head1 SYNOPSIS\n"
            "\n"
            "    my $x = 1;\n"
            "    print $x;\n"
            "\n"
            "=cut\n",
        )
        pod_md = convert(pod, self.work / "pod.md").target.read_text(encoding="utf-8")
        self.assertIn("# NAME", pod_md)
        self.assertIn("# DESCRIPTION", pod_md)
        self.assertIn("**bold**", pod_md)
        self.assertIn("*italic*", pod_md)
        self.assertIn("`code`", pod_md)
        self.assertIn("[link](https://example.com)", pod_md)
        self.assertIn("- First item", pod_md)
        self.assertIn("```", pod_md)
        self.assertIn("my $x = 1;", pod_md)
        pod_txt = convert(pod, self.work / "pod.txt").target.read_text(encoding="utf-8")
        self.assertIn("demo module", pod_txt)

    def test_playlists(self) -> None:
        m3u = self.write(
            "list.m3u",
            "#EXTM3U\n"
            "#EXTINF:180,Artist - Track One\n"
            "track1.mp3\n"
            "#EXTINF:-1,Live Stream\n"
            "http://example.com/stream\n",
        )
        entries = json.loads(convert(m3u, self.work / "m3u.json").target.read_text(encoding="utf-8"))
        self.assertEqual(entries[0], {"duration": 180, "title": "Artist - Track One", "path": "track1.mp3"})
        self.assertEqual(entries[1]["duration"], -1)
        self.assertEqual(entries[1]["path"], "http://example.com/stream")
        back = convert(self.work / "m3u.json", self.work / "back.m3u").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-m3u.json").target.read_text(encoding="utf-8")),
            entries,
        )
        csv_text = convert(m3u, self.work / "m3u.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.m3u").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-m3u.json").target.read_text(encoding="utf-8")),
            entries,
        )
        pls_out = convert(m3u, self.work / "from-m3u.pls").target.read_text(encoding="utf-8")
        self.assertIn("[playlist]", pls_out)
        self.assertIn("File1=track1.mp3", pls_out)

        pls = self.write(
            "list.pls",
            "[playlist]\n"
            "NumberOfEntries=2\n"
            "File1=track1.mp3\n"
            "Title1=Artist - Track One\n"
            "Length1=180\n"
            "File2=http://example.com/stream\n"
            "Title2=Live Stream\n"
            "Length2=-1\n"
            "Version=2\n",
        )
        pls_entries = json.loads(convert(pls, self.work / "pls.json").target.read_text(encoding="utf-8"))
        self.assertEqual(pls_entries, entries)
        back = convert(self.work / "pls.json", self.work / "back.pls").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-pls.json").target.read_text(encoding="utf-8")),
            pls_entries,
        )

        xspf = self.write(
            "list.xspf",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<playlist version="1" xmlns="http://xspf.org/ns/0/">\n'
            "  <title>Demo Playlist</title>\n"
            "  <trackList>\n"
            "    <track><location>file:///music/track1.mp3</location><title>Track One</title><duration>180000</duration><creator>Artist</creator></track>\n"
            "    <track><location>https://example.com/stream</location><title>Live Stream</title></track>\n"
            "  </trackList>\n"
            "</playlist>\n",
        )
        document = json.loads(convert(xspf, self.work / "xspf.json").target.read_text(encoding="utf-8"))
        self.assertEqual(document["title"], "Demo Playlist")
        self.assertEqual(len(document["tracks"]), 2)
        self.assertEqual(document["tracks"][0]["duration"], 180000)
        self.assertEqual(document["tracks"][0]["creator"], "Artist")
        self.assertEqual(document["tracks"][1]["duration"], "")
        back = convert(self.work / "xspf.json", self.work / "back.xspf").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-xspf.json").target.read_text(encoding="utf-8")),
            document,
        )
        csv_text = convert(xspf, self.work / "xspf.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.xspf").target
        csv_doc = json.loads(convert(csv_back, self.work / "from-csv-xspf.json").target.read_text(encoding="utf-8"))
        self.assertEqual(csv_doc["tracks"], document["tracks"])

        cue = self.write(
            "album.cue",
            "REM GENRE Rock\n"
            'PERFORMER "Artist"\n'
            'TITLE "Album"\n'
            'FILE "album.flac" WAVE\n'
            "  TRACK 01 AUDIO\n"
            '    TITLE "Track One"\n'
            '    PERFORMER "Artist"\n'
            "    INDEX 01 00:00:00\n"
            "  TRACK 02 AUDIO\n"
            '    TITLE "Track Two"\n'
            "    INDEX 01 03:45:00\n",
        )
        cue_doc = json.loads(convert(cue, self.work / "cue.json").target.read_text(encoding="utf-8"))
        self.assertEqual(cue_doc["title"], "Album")
        self.assertEqual(cue_doc["performer"], "Artist")
        self.assertEqual(cue_doc["genre"], "Rock")
        self.assertEqual(cue_doc["file"], "album.flac")
        self.assertEqual(cue_doc["file_type"], "WAVE")
        self.assertEqual(
            cue_doc["tracks"][0],
            {
                "number": 1,
                "type": "AUDIO",
                "title": "Track One",
                "performer": "Artist",
                "index01": "00:00:00",
            },
        )
        self.assertEqual(cue_doc["tracks"][1]["number"], 2)
        self.assertEqual(cue_doc["tracks"][1]["index01"], "03:45:00")
        back = convert(self.work / "cue.json", self.work / "back.cue").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-cue.json").target.read_text(encoding="utf-8")),
            cue_doc,
        )
        csv_text = convert(cue, self.work / "cue.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.cue").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-cue.json").target.read_text(encoding="utf-8")),
            cue_doc,
        )

    def test_new_formats_sniff_and_aliases(self) -> None:
        samples = {
            "reg": "Windows Registry Editor Version 5.00\n\n[HKEY_CURRENT_USER\\Software\\Demo]\n\"Name\"=\"Value\"\n",
            "pem": "-----BEGIN CERTIFICATE-----\nY2VydGRhdGE=\n-----END CERTIFICATE-----\n",
            "statsd": "requests:1|c\n",
            "graphite": "servers.web01.cpu 0.64 1700000000\n",
            "cef": "CEF:0|Security|threatmanager|1.0|100|event|10|src=10.0.0.1\n",
            "ltsv": "host:127.0.0.1\tstatus:200\n",
            "fix": "8=FIX.4.4\x019=5\x0135=0\x0110=000\x01\n",
            "beancount": '2024-01-05 * "Store" "Groceries"\n  Expenses:Food  19.99 USD\n',
            "mol2": "@<TRIPOS>MOLECULE\nmethane\n 1 0 0 0 0\nSMALL\nNO_CHARGES\n",
            "clustal": "CLUSTAL W (1.83) multiple sequence alignment\n\nseq1 ACGT\nseq2 ACGT\n",
            "stockholm": "# STOCKHOLM 1.0\nseq1 ACGT\nseq2 ACGT\n//\n",
            "textile": "h1. Title\n\nBody.\n",
            "creole": "= Title =\n\nBody.\n",
            "pod": "=pod\n\n=head1 NAME\n\nDemo\n\n=cut\n",
            "m3u": "#EXTM3U\n#EXTINF:1,Track\nfile.mp3\n",
            "pls": "[playlist]\nFile1=file.mp3\n",
            "xspf": '<?xml version="1.0"?><playlist version="1" xmlns="http://xspf.org/ns/0/"><trackList><track><location>file.mp3</location></track></trackList></playlist>',
            "cue": 'FILE "album.flac" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n',
        }
        for expected, text in samples.items():
            with self.subTest(format=expected):
                path = self.write(f"sniff-{expected}.txt", text)
                self.assertEqual(sniff(path), expected)
        self.assertEqual(sniff(self.write("sniff-pcapng.bin", data=b"\x0a\x0d\x0d\x0a" + b"\x00" * 24)), "pcapng")

        for alias, canonical in (
            ("winreg", "reg"), ("pemfile", "pem"), ("der", "der"),
            ("statsd", "statsd"), ("graphite", "graphite"), ("cef", "cef"),
            ("ltsv", "ltsv"), ("fix", "fix"), ("beancount", "beancount"),
            ("mol2", "mol2"), ("clustalw", "clustal"), ("aln", "clustal"),
            ("sto", "stockholm"), ("pcapng", "pcapng"), ("textile", "textile"),
            ("creole", "creole"), ("pod", "pod"), ("m3u8", "m3u"),
            ("pls", "pls"), ("xspf", "xspf"), ("cuesheet", "cue"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("reg", "json"), ("json", "reg"), ("reg", "csv"),
            ("pem", "json"), ("json", "pem"), ("pem", "der"), ("der", "pem"),
            ("statsd", "json"), ("json", "statsd"), ("statsd", "csv"),
            ("graphite", "json"), ("json", "graphite"), ("graphite", "csv"),
            ("graphite", "statsd"),
            ("cef", "json"), ("json", "cef"), ("cef", "csv"),
            ("ltsv", "json"), ("json", "ltsv"), ("ltsv", "csv"),
            ("fix", "json"), ("json", "fix"),
            ("beancount", "json"), ("json", "beancount"), ("beancount", "csv"),
            ("mol2", "json"), ("json", "mol2"), ("mol2", "csv"), ("mol2", "sdf"),
            ("clustal", "json"), ("json", "clustal"), ("clustal", "csv"),
            ("stockholm", "json"), ("json", "stockholm"), ("stockholm", "csv"),
            ("pcapng", "json"), ("pcapng", "csv"),
            ("textile", "md"), ("md", "textile"), ("textile", "txt"),
            ("creole", "md"), ("md", "creole"), ("creole", "txt"),
            ("pod", "md"), ("pod", "txt"),
            ("m3u", "json"), ("json", "m3u"), ("m3u", "csv"), ("m3u", "pls"),
            ("pls", "json"), ("json", "pls"), ("pls", "csv"),
            ("xspf", "json"), ("json", "xspf"), ("xspf", "csv"),
            ("cue", "json"), ("json", "cue"), ("cue", "csv"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class SoftwareNetworkScienceTests(unittest.TestCase):
    """Dockerfile, pkg-config, WireGuard, logs, NetFlow, Nmap, NumPy, WIG, PHYLIP, CML, S-expressions, bencode, JWT, RDoc, SPDX, PO and GEDCOM."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-software-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def test_xresources_dockerfile_and_pkgconfig(self) -> None:
        xres = self.write(
            "theme.Xresources",
            "! palette\n#define COLOR #ffffff\n*background: #000000\n"
            "URxvt.font: xft:Monospace:size=10\n",
        )
        self.assertEqual(detect(xres), "xresources")
        data = json.loads(convert(xres, self.work / "theme.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data["defines"], {"COLOR": "#ffffff"})
        self.assertEqual(data["resources"][0], {"key": "*background", "value": "#000000"})
        back = convert(self.work / "theme.json", self.work / "back.xresources").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-x.json").target.read_text(encoding="utf-8")),
            data,
        )
        csv_text = convert(xres, self.work / "theme.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.xresources").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-x.json").target.read_text(encoding="utf-8")),
            data,
        )

        docker = self.write(
            "Dockerfile",
            "# syntax=docker/dockerfile:1\nFROM python:3.12-slim AS build\n"
            "WORKDIR /app\nRUN pip install \\\n    requests\nCOPY . .\n"
            'CMD ["python", "app.py"]\n',
        )
        self.assertEqual(detect(docker), "dockerfile")
        doc = json.loads(convert(docker, self.work / "docker.json").target.read_text(encoding="utf-8"))
        self.assertEqual(
            [item["instruction"] for item in doc["instructions"]],
            ["FROM", "WORKDIR", "RUN", "COPY", "CMD"],
        )
        self.assertIn("pip install requests", doc["instructions"][2]["arguments"])
        back = convert(self.work / "docker.json", self.work / "back.dockerfile").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-d.json").target.read_text(encoding="utf-8")),
            doc,
        )

        pc = self.write(
            "demo.pc",
            "prefix=/usr\nexec_prefix=${prefix}\nlibdir=${exec_prefix}/lib\n\n"
            "Name: demo\nDescription: Demo library\nVersion: 1.2.3\n"
            "Libs: -L${libdir} -ldemo\nCflags: -I${includedir}\n",
        )
        self.assertEqual(detect(pc), "pkgconfig")
        pdoc = json.loads(convert(pc, self.work / "pc.json").target.read_text(encoding="utf-8"))
        self.assertEqual(pdoc["fields"]["Name"], "demo")
        self.assertEqual(pdoc["variables"]["prefix"], "/usr")
        back = convert(self.work / "pc.json", self.work / "back.pkgconfig").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-p.json").target.read_text(encoding="utf-8")),
            pdoc,
        )
        pcsv = convert(pc, self.work / "pc.csv").target
        pcsv_back = convert(pcsv, self.work / "from-csv.pkgconfig").target
        self.assertEqual(
            json.loads(convert(pcsv_back, self.work / "from-csv-p.json").target.read_text(encoding="utf-8")),
            pdoc,
        )

    def test_wireguard_and_robots(self) -> None:
        wg = self.write(
            "wg0.wireguard",
            "[Interface]\nPrivateKey = secretkey\nAddress = 10.0.0.2/32\nListenPort = 51820\n\n"
            "[Peer]\nPublicKey = peer1\nAllowedIPs = 0.0.0.0/0\nEndpoint = vpn.example.com:51820\n\n"
            "[Peer]\nPublicKey = peer2\nAllowedIPs = 10.0.0.0/24\n",
        )
        self.assertEqual(detect(wg), "wireguard")
        data = json.loads(convert(wg, self.work / "wg.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data["interface"]["ListenPort"], "51820")
        self.assertEqual(len(data["peers"]), 2)
        back = convert(self.work / "wg.json", self.work / "back.wireguard").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-w.json").target.read_text(encoding="utf-8")),
            data,
        )
        csv_text = convert(wg, self.work / "wg.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.wireguard").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-w.json").target.read_text(encoding="utf-8")),
            data,
        )

        robots = self.write(
            "robots.robots",
            "User-agent: *\nDisallow: /private/\nAllow: /public/\nCrawl-delay: 10\n\n"
            "User-agent: BadBot\nDisallow: /\n\nSitemap: https://example.com/sitemap.xml\n",
        )
        self.assertEqual(detect(robots), "robots")
        doc = json.loads(convert(robots, self.work / "robots.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(doc["groups"]), 2)
        self.assertEqual(doc["groups"][0]["user_agents"], ["*"])
        self.assertEqual(doc["groups"][0]["rules"][2], {"directive": "Crawl-delay", "value": "10"})
        self.assertEqual(doc["sitemaps"], ["https://example.com/sitemap.xml"])
        back = convert(self.work / "robots.json", self.work / "back.robots").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-r.json").target.read_text(encoding="utf-8")),
            doc,
        )

    def test_errorlog_and_w3clog(self) -> None:
        err = self.write(
            "error.errorlog",
            "[Wed Oct 11 14:32:52 2000] [error] [client 127.0.0.1] client denied by server configuration\n"
            "[Wed Oct 11 14:32:53 2000] [core:error] [pid 123:tid 456] [client 10.0.0.1] AH00128: File does not exist\n"
            "2023/10/11 14:32:54 [error] 1234#0: *1 connect() failed\n",
        )
        self.assertEqual(detect(err), "errorlog")
        rows = json.loads(convert(err, self.work / "err.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["client"], "127.0.0.1")
        self.assertEqual(rows[1]["pid"], "123")
        self.assertEqual(rows[2]["message"], "connect() failed")
        back = convert(self.work / "err.json", self.work / "back.errorlog").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-e.json").target.read_text(encoding="utf-8")),
            rows,
        )
        csv_text = convert(err, self.work / "err.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.errorlog").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-e.json").target.read_text(encoding="utf-8")),
            rows,
        )

        w3c = self.write(
            "iis.w3clog",
            "#Software: Microsoft Internet Information Services 10.0\n#Version: 1.0\n"
            "#Fields: date time c-ip cs-method cs-uri-stem sc-status\n"
            "2023-10-11 00:00:01 10.0.0.1 GET /index.html 200\n"
            "2023-10-11 00:00:02 10.0.0.2 POST /api 500\n",
        )
        self.assertEqual(detect(w3c), "w3clog")
        doc = json.loads(convert(w3c, self.work / "w3c.json").target.read_text(encoding="utf-8"))
        self.assertEqual(doc["headers"]["Version"], "1.0")
        self.assertEqual(doc["records"][1]["sc-status"], "500")
        back = convert(self.work / "w3c.json", self.work / "back.w3clog").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-w3.json").target.read_text(encoding="utf-8")),
            doc,
        )
        csv_text = convert(w3c, self.work / "w3c.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.w3clog").target
        csv_doc = json.loads(convert(csv_back, self.work / "from-csv-w3.json").target.read_text(encoding="utf-8"))
        self.assertEqual(csv_doc["records"], doc["records"])

    def test_netflow_and_nmap(self) -> None:
        header = struct.pack(">HHIIIIBBH", 5, 1, 100000, 1700000000, 0, 42, 0, 0, 1)
        record = struct.pack(
            ">IIIHHIIIIHHBBBBHHBBH",
            0x0A000001, 0x0A000002, 0x0A0000FE, 1, 2, 10, 1500, 99000, 99500,
            12345, 80, 0, 0x18, 6, 0, 65001, 65002, 24, 24, 0,
        )
        flow = self.write("flow.netflow", data=header + record)
        self.assertEqual(sniff(flow), "netflow")
        rows = json.loads(convert(flow, self.work / "flow.json").target.read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["src_ip"], "10.0.0.1")
        self.assertEqual(rows[0]["dst_port"], 80)
        self.assertEqual(rows[0]["protocol"], 6)
        self.assertEqual(rows[0]["start_time"], 1699999999.0)
        csv_text = convert(flow, self.work / "flow.csv").target.read_text(encoding="utf-8")
        self.assertIn("10.0.0.1", csv_text)

        nmap = self.write(
            "scan.nmap",
            '<?xml version="1.0"?>\n'
            '<nmaprun scanner="nmap" args="nmap -sV 10.0.0.1" xmloutputversion="1.05">\n'
            "  <host>\n"
            '    <status state="up" reason="syn-ack"/>\n'
            '    <address addr="10.0.0.1" addrtype="ipv4"/>\n'
            '    <hostnames><hostname name="example.local" type="PTR"/></hostnames>\n'
            "    <ports>\n"
            '      <port protocol="tcp" portid="80"><state state="open"/>'
            '<service name="http" product="nginx" version="1.24"/></port>\n'
            "    </ports>\n"
            "  </host>\n"
            "</nmaprun>\n",
        )
        self.assertEqual(detect(nmap), "nmap")
        doc = json.loads(convert(nmap, self.work / "nmap.json").target.read_text(encoding="utf-8"))
        host = doc["hosts"][0]
        self.assertEqual(host["hostname"], "example.local")
        self.assertEqual(host["ports"][0]["product"], "nginx")
        back = convert(self.work / "nmap.json", self.work / "back.nmap").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-n.json").target.read_text(encoding="utf-8")),
            doc,
        )

    def test_npy_arrays(self) -> None:
        source = self.write(
            "array.json",
            json.dumps({"dtype": "<f8", "shape": [2, 2], "data": [[1.5, 2.0], [3.25, 4.0]]}),
        )
        npy = convert(source, self.work / "array.npy").target
        self.assertEqual(sniff(npy), "npy")
        data = json.loads(convert(npy, self.work / "back.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data["dtype"], "<f8")
        self.assertEqual(data["shape"], [2, 2])
        self.assertEqual(data["data"], [[1.5, 2.0], [3.25, 4.0]])
        csv_text = convert(npy, self.work / "array.csv").target.read_text(encoding="utf-8")
        self.assertIn("1.5", csv_text)

        fortran = self.write(
            "fortran.json",
            json.dumps({"dtype": ">i4", "fortran_order": True, "shape": [2, 2], "data": [[1, 2], [3, 4]]}),
        )
        npy2 = convert(fortran, self.work / "fortran.npy").target
        data2 = json.loads(convert(npy2, self.work / "fortran-back.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data2["data"], [[1, 2], [3, 4]])
        self.assertTrue(data2["fortran_order"])
        self.assertEqual(data2["dtype"], ">i4")

    def test_wig_and_phylip(self) -> None:
        wig = self.write(
            "track.wig",
            'track type=wiggle_0 name="demo track" description="demo"\n'
            "variableStep chrom=chr1 span=5\n100 1.5\n105 2.5\n"
            "fixedStep chrom=chr2 start=1 step=10\n0.5\n1.5\n",
        )
        self.assertEqual(detect(wig), "wig")
        doc = json.loads(convert(wig, self.work / "wig.json").target.read_text(encoding="utf-8"))
        self.assertEqual(doc["track"]["name"], "demo track")
        self.assertEqual(len(doc["blocks"]), 2)
        self.assertEqual(doc["blocks"][1]["points"][1], {"position": 11, "value": 1.5})
        back = convert(self.work / "wig.json", self.work / "back.wig").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-wig.json").target.read_text(encoding="utf-8")),
            doc,
        )
        csv_text = convert(wig, self.work / "wig.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.wig").target
        csv_doc = json.loads(convert(csv_back, self.work / "from-csv-wig.json").target.read_text(encoding="utf-8"))
        values = [point["value"] for block in csv_doc["blocks"] for point in block["points"]]
        self.assertEqual(values, [1.5, 2.5, 0.5, 1.5])

        phy = self.write(
            "aln.phylip",
            "4 10\nseq1 ACGTACGTAC\nseq2 ACGTACGTAC\nseq3 ACGTACGTAC\nseq4 ACGTACGTAC\n",
        )
        self.assertEqual(detect(phy), "phylip")
        records = json.loads(convert(phy, self.work / "phy.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(records), 4)
        self.assertEqual(records[0], {"id": "seq1", "sequence": "ACGTACGTAC"})
        back = convert(self.work / "phy.json", self.work / "back.phylip").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-phy.json").target.read_text(encoding="utf-8")),
            records,
        )
        interleaved = self.write(
            "inter.phylip",
            "2 10\nseq1 ACGT\nseq2 TGCA\n\nACGT\nTGCA\nAC\nCA\n",
        )
        inter = json.loads(convert(interleaved, self.work / "inter.json").target.read_text(encoding="utf-8"))
        self.assertEqual(inter[0]["sequence"], "ACGTACGTAC")
        self.assertEqual(inter[1]["sequence"], "TGCATGCACA")

    def test_cml_and_sexp(self) -> None:
        cml = self.write(
            "mol.cml",
            '<?xml version="1.0"?>\n'
            '<cml xmlns="http://www.xml-cml.org/schema">\n'
            '  <molecule title="Methane">\n'
            "    <atomArray>\n"
            '      <atom id="a1" elementType="C" x3="0.0" y3="0.0" z3="0.0"/>\n'
            '      <atom id="a2" elementType="H" x3="1.0" y3="0.0" z3="0.0"/>\n'
            "    </atomArray>\n"
            "    <bondArray>\n"
            '      <bond atomRefs2="a1 a2" order="1"/>\n'
            "    </bondArray>\n"
            "  </molecule>\n"
            "</cml>\n",
        )
        self.assertEqual(detect(cml), "cml")
        molecules = json.loads(convert(cml, self.work / "cml.json").target.read_text(encoding="utf-8"))
        self.assertEqual(molecules[0]["title"], "Methane")
        self.assertEqual(len(molecules[0]["atoms"]), 2)
        self.assertEqual(molecules[0]["bonds"], [{"a": 1, "b": 2, "order": 1}])
        back = convert(self.work / "cml.json", self.work / "back.cml").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-c.json").target.read_text(encoding="utf-8")),
            molecules,
        )
        xyz = convert(cml, self.work / "mol.xyz").target
        self.assertIn("C", xyz.read_text(encoding="utf-8"))
        from_xyz = convert(xyz, self.work / "from-xyz.cml").target
        self.assertEqual(
            len(json.loads(convert(from_xyz, self.work / "from-xyz.json").target.read_text(encoding="utf-8"))[0]["atoms"]),
            2,
        )

        sexp = self.write(
            "code.sexp",
            "; comment\n(define (square x) (* x x))\n"
            '(greeting "hello world" 42 nil #t)\n',
        )
        self.assertEqual(detect(sexp), "sexp")
        forms = json.loads(convert(sexp, self.work / "sexp.json").target.read_text(encoding="utf-8"))
        self.assertEqual(forms[0], ["define", ["square", "x"], ["*", "x", "x"]])
        self.assertEqual(forms[1], ["greeting", "hello world", 42, None, True])
        back = convert(self.work / "sexp.json", self.work / "back.sexp").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-s.json").target.read_text(encoding="utf-8")),
            forms,
        )

    def test_bencode_and_jwt(self) -> None:
        import base64

        raw = b"d3:bar4:spam3:bin2:\xff\xfe3:fooi42e4:listli1ei2eee"
        source = self.write("data.bencode", data=raw)
        self.assertEqual(sniff(source), "bencode")
        data = json.loads(convert(source, self.work / "bencode.json").target.read_text(encoding="utf-8"))
        self.assertEqual(data["foo"], 42)
        self.assertEqual(data["bar"], "spam")
        self.assertEqual(data["list"], [1, 2])
        self.assertIn("$bytes", data["bin"])
        back = convert(self.work / "bencode.json", self.work / "back.bencode").target
        self.assertEqual(back.read_bytes(), raw)

        def b64url(value: bytes) -> str:
            return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

        token = (
            b64url(b'{"alg":"HS256","typ":"JWT"}')
            + "."
            + b64url(b'{"sub":"1234567890","name":"John Doe","admin":true}')
            + "."
            + b64url(b"signature")
            + "\n"
        )
        jwt = self.write("token.jwt", token)
        self.assertEqual(sniff(jwt), "jwt")
        doc = json.loads(convert(jwt, self.work / "jwt.json").target.read_text(encoding="utf-8"))
        self.assertEqual(doc["header"]["alg"], "HS256")
        self.assertEqual(doc["payload"]["admin"], True)
        self.assertEqual(doc["signature"], b64url(b"signature"))
        back = convert(self.work / "jwt.json", self.work / "back.jwt").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-j.json").target.read_text(encoding="utf-8")),
            doc,
        )

    def test_rdoc_and_spdx(self) -> None:
        rdoc = self.write(
            "doc.rdoc",
            "= Demo API\n\nThis is *bold* and _italic_ and +code+ with <tt>tt</tt>.\n\n"
            "== Usage\n\n* item one\n* item two\n# first\n# second\n\n"
            '  puts "hello"\n\n:title: Demo\n',
        )
        self.assertEqual(detect(rdoc), "rdoc")
        markdown = convert(rdoc, self.work / "doc.md").target.read_text(encoding="utf-8")
        self.assertIn("# Demo API", markdown)
        self.assertIn("**bold**", markdown)
        self.assertIn("*italic*", markdown)
        self.assertIn("`code`", markdown)
        self.assertIn("- item one", markdown)
        self.assertIn("```", markdown)
        text = convert(rdoc, self.work / "doc.txt").target.read_text(encoding="utf-8")
        self.assertIn("Demo API", text)

        spdx = self.write(
            "sbom.spdx",
            "SPDXVersion: SPDX-2.3\nDataLicense: CC0-1.0\nSPDXID: SPDXRef-DOCUMENT\n"
            "DocumentName: demo\nDocumentNamespace: https://example.com/demo\n"
            "Creator: Tool: demo-tool\nCreator: Organization: Example\n\n"
            "PackageName: demo-lib\nSPDXID: SPDXRef-Package-demo\n"
            "PackageVersion: 1.0.0\nPackageLicenseConcluded: MIT\n",
        )
        self.assertEqual(detect(spdx), "spdx")
        doc = json.loads(convert(spdx, self.work / "spdx.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(doc["stanzas"]), 2)
        self.assertEqual(
            doc["stanzas"][0]["Creator"],
            ["Tool: demo-tool", "Organization: Example"],
        )
        back = convert(self.work / "spdx.json", self.work / "back.spdx").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-spdx.json").target.read_text(encoding="utf-8")),
            doc,
        )

    def test_po_and_gedcom(self) -> None:
        po = self.write(
            "messages.po",
            'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
            "# translator note\n#: app.py:10\nmsgid \"Hello\"\nmsgstr \"Bonjour\"\n\n"
            'msgctxt "menu"\nmsgid "File"\nmsgstr "Fichier"\n\n'
            'msgid "One file"\nmsgid_plural "%d files"\n'
            'msgstr[0] "Un fichier"\nmsgstr[1] "%d fichiers"\n',
        )
        self.assertEqual(detect(po), "po")
        entries = json.loads(convert(po, self.work / "po.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries[1]["msgstr"], "Bonjour")
        self.assertEqual(entries[1]["comments"], ["translator note"])
        self.assertEqual(entries[1]["references"], ["app.py:10"])
        self.assertEqual(entries[2]["msgctxt"], "menu")
        self.assertEqual(entries[3]["msgstr_plural"]["1"], "%d fichiers")
        back = convert(self.work / "po.json", self.work / "back.po").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-po.json").target.read_text(encoding="utf-8")),
            entries,
        )
        csv_text = convert(po, self.work / "po.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.po").target
        csv_entries = json.loads(convert(csv_back, self.work / "from-csv-po.json").target.read_text(encoding="utf-8"))
        self.assertEqual(csv_entries[1]["msgid"], "Hello")
        self.assertEqual(csv_entries[1]["msgstr"], "Bonjour")

        gedcom = self.write(
            "family.gedcom",
            "0 HEAD\n1 SOUR demo\n1 GEDC\n2 VERS 5.5.1\n"
            "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1 JAN 1900\n2 PLAC London\n"
            "0 @F1@ FAM\n1 HUSB @I1@\n0 TRLR\n",
        )
        self.assertEqual(detect(gedcom), "gedcom")
        records = json.loads(convert(gedcom, self.work / "ged.json").target.read_text(encoding="utf-8"))
        self.assertEqual(len(records), 4)
        self.assertEqual(records[1]["xref"], "@I1@")
        self.assertEqual(records[1]["children"][1]["children"][0]["tag"], "DATE")
        back = convert(self.work / "ged.json", self.work / "back.gedcom").target
        self.assertEqual(
            json.loads(convert(back, self.work / "back-ged.json").target.read_text(encoding="utf-8")),
            records,
        )
        csv_text = convert(gedcom, self.work / "ged.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.gedcom").target
        self.assertEqual(
            json.loads(convert(csv_back, self.work / "from-csv-ged.json").target.read_text(encoding="utf-8")),
            records,
        )

    def test_new_formats_sniff_and_aliases(self) -> None:
        samples = {
            "xresources": "*background: #000000\nURxvt.font: xft:Monospace:size=10\n",
            "dockerfile": "FROM alpine:3.19\nRUN echo hi\n",
            "pkgconfig": "Name: demo\nDescription: Demo\nVersion: 1.0\nLibs: -ldemo\n",
            "wireguard": "[Interface]\nPrivateKey = abc\nAddress = 10.0.0.1/32\n",
            "robots": "User-agent: *\nDisallow: /admin/\n",
            "errorlog": "[Wed Oct 11 14:32:52 2000] [error] something failed\n",
            "w3clog": "#Fields: date time c-ip\n2023-10-11 00:00:01 10.0.0.1\n",
            "nmap": '<?xml version="1.0"?><nmaprun scanner="nmap"><host/></nmaprun>',
            "wig": "variableStep chrom=chr1\n100 1.5\n",
            "phylip": "2 4\nseq1 ACGT\nseq2 TGCT\n",
            "cml": '<molecule><atomArray><atom id="a1" elementType="C"/></atomArray></molecule>',
            "sexp": "(define x 1)\n",
            "jwt": (
                "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
                "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
                "c2lnbmF0dXJl"
            ),
            "rdoc": "= Title\n\nText *bold*.\n\n:title: Demo\n",
            "spdx": "SPDXVersion: SPDX-2.3\nDataLicense: CC0-1.0\n",
            "po": 'msgid "Hello"\nmsgstr "Bonjour"\n',
            "gedcom": "0 HEAD\n1 SOUR demo\n0 TRLR\n",
        }
        for expected, text in samples.items():
            with self.subTest(format=expected):
                path = self.write(f"sniff-{expected}.txt", text)
                self.assertEqual(sniff(path), expected)
        netflow = self.write(
            "sniff-netflow.bin",
            data=struct.pack(">HHIIIIBBH", 5, 0, 0, 1700000000, 0, 0, 0, 0, 0),
        )
        self.assertEqual(sniff(netflow), "netflow")
        npy = self.write(
            "sniff-npy.bin",
            data=b"\x93NUMPY\x01\x00" + b" " * 20,
        )
        self.assertEqual(sniff(npy), "npy")
        bencode = self.write("sniff-bencode.bin", data=b"d3:foo3:bare")
        self.assertEqual(sniff(bencode), "bencode")

        for alias, canonical in (
            ("xrdb", "xresources"), ("xdefaults", "xresources"),
            ("containerfile", "dockerfile"), ("pc", "pkgconfig"),
            ("pkg-config", "pkgconfig"), ("wgconf", "wireguard"),
            ("wg", "wireguard"), ("robotstxt", "robots"),
            ("apacherelog", "errorlog"), ("iislog", "w3clog"),
            ("netflowv5", "netflow"), ("nmapxml", "nmap"),
            ("numpy", "npy"), ("wiggle", "wig"), ("phy", "phylip"),
            ("cmlxml", "cml"), ("s-expr", "sexp"), ("s-expression", "sexp"),
            ("torrent", "bencode"), ("benc", "bencode"),
            ("jws", "jwt"), ("rdoc", "rdoc"), ("spdxtv", "spdx"),
            ("pot", "po"), ("gettext", "po"), ("ged", "gedcom"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("xresources", "json"), ("json", "xresources"), ("xresources", "csv"),
            ("dockerfile", "json"), ("json", "dockerfile"), ("dockerfile", "csv"),
            ("pkgconfig", "json"), ("json", "pkgconfig"), ("pkgconfig", "csv"),
            ("wireguard", "json"), ("json", "wireguard"), ("wireguard", "csv"),
            ("robots", "json"), ("json", "robots"),
            ("errorlog", "json"), ("json", "errorlog"), ("errorlog", "csv"),
            ("w3clog", "json"), ("json", "w3clog"), ("w3clog", "csv"),
            ("netflow", "json"), ("netflow", "csv"),
            ("nmap", "json"), ("json", "nmap"),
            ("npy", "json"), ("json", "npy"), ("npy", "csv"),
            ("wig", "json"), ("json", "wig"), ("wig", "csv"),
            ("phylip", "json"), ("json", "phylip"), ("phylip", "csv"),
            ("cml", "json"), ("json", "cml"), ("cml", "csv"),
            ("cml", "xyz"), ("xyz", "cml"),
            ("sexp", "json"), ("json", "sexp"),
            ("bencode", "json"), ("json", "bencode"),
            ("jwt", "json"), ("json", "jwt"),
            ("rdoc", "md"), ("rdoc", "txt"),
            ("spdx", "json"), ("json", "spdx"),
            ("po", "json"), ("json", "po"), ("po", "csv"),
            ("gedcom", "json"), ("json", "gedcom"), ("gedcom", "csv"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class DeveloperOpsScienceTests(unittest.TestCase):
    """HCL, nginx, Apache, gitconfig, Makefile, Debian control, netrc, resolv.conf, sysctl, SSH keys, LEEF, Zeek, Snort, NEXUS, mmCIF, SMILES, EDN, GML and N-Triples."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-devops-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_hcl_nginx_and_apacheconf(self) -> None:
        hcl = self.write(
            "main.hcl",
            'resource "aws_instance" "web" {\n  ami = "ami-1"\n  tags = { Name = "web" }\n}\n'
            'variable "region" {\n  default = "us-east-1"\n}\n',
        )
        self.assertEqual(detect(hcl), "hcl")
        doc = self.load(convert(hcl, self.work / "main.json").target)
        self.assertEqual(doc["blocks"][0]["type"], "resource")
        self.assertEqual(doc["blocks"][0]["labels"], ["aws_instance", "web"])
        self.assertEqual(doc["blocks"][0]["body"]["attributes"]["tags"], {"Name": "web"})
        back = convert(self.work / "main.json", self.work / "back.hcl").target
        self.assertEqual(self.load(convert(back, self.work / "back-hcl.json").target), doc)

        nginx = self.write(
            "site.nginx",
            "events {\n  worker_connections 1024;\n}\n"
            "http {\n  server {\n    listen 80;\n    server_name example.com;\n  }\n}\n",
        )
        self.assertEqual(detect(nginx), "nginx")
        ndoc = self.load(convert(nginx, self.work / "nginx.json").target)
        self.assertEqual(ndoc["directives"][0]["name"], "events")
        server = ndoc["directives"][1]["block"][0]
        self.assertEqual(server["name"], "server")
        self.assertEqual(server["block"][0], {"name": "listen", "args": ["80"]})
        nback = convert(self.work / "nginx.json", self.work / "back.nginx").target
        self.assertEqual(self.load(convert(nback, self.work / "back-nginx.json").target), ndoc)

        apache = self.write(
            "httpd.apacheconf",
            '<VirtualHost *:80>\n  DocumentRoot "/var/www"\n  ServerName example.com\n</VirtualHost>\n',
        )
        self.assertEqual(detect(apache), "apacheconf")
        adoc = self.load(convert(apache, self.work / "apache.json").target)
        self.assertEqual(adoc["directives"][0]["name"], "VirtualHost")
        self.assertEqual(adoc["directives"][0]["args"], ["*:80"])
        self.assertEqual(adoc["directives"][0]["block"][0], {"name": "DocumentRoot", "args": ["/var/www"]})
        aback = convert(self.work / "apache.json", self.work / "back.apacheconf").target
        self.assertEqual(self.load(convert(aback, self.work / "back-apache.json").target), adoc)

    def test_gitconfig_and_makefile(self) -> None:
        gitconfig = self.write(
            "repo.gitconfig",
            "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"
            '[remote "origin"]\n\turl = https://example.com/repo.git\n'
            "[alias]\n\tco = checkout\n",
        )
        self.assertEqual(detect(gitconfig), "gitconfig")
        doc = self.load(convert(gitconfig, self.work / "git.json").target)
        self.assertEqual(len(doc["sections"]), 3)
        self.assertEqual(doc["sections"][1]["subsection"], "origin")
        self.assertEqual(doc["sections"][1]["entries"][0], {"key": "url", "value": "https://example.com/repo.git"})
        back = convert(self.work / "git.json", self.work / "back.gitconfig").target
        self.assertEqual(self.load(convert(back, self.work / "back-git.json").target), doc)
        csv_text = convert(gitconfig, self.work / "git.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.gitconfig").target
        self.assertEqual(self.load(convert(csv_back, self.work / "from-csv-git.json").target), doc)

        makefile = self.write(
            "Makefile.makefile",
            "CC := gcc\nCFLAGS ?= -O2\nexport PREFIX = /usr/local\n\n"
            "all: app\n\t$(CC) $(CFLAGS) -o app main.o\n\n"
            "app: main.o\n\t$(CC) -o app main.o\n",
        )
        self.assertEqual(detect(makefile), "makefile")
        mdoc = self.load(convert(makefile, self.work / "make.json").target)
        self.assertEqual(mdoc["variables"][0], {"name": "CC", "operator": ":=", "value": "gcc"})
        self.assertEqual(mdoc["variables"][2]["name"], "PREFIX")
        self.assertEqual(mdoc["rules"][0]["targets"], ["all"])
        self.assertEqual(mdoc["rules"][0]["recipe"], ["$(CC) $(CFLAGS) -o app main.o"])
        mback = convert(self.work / "make.json", self.work / "back.makefile").target
        self.assertEqual(self.load(convert(mback, self.work / "back-make.json").target), mdoc)

    def test_debcontrol_netrc_and_resolv(self) -> None:
        deb = self.write(
            "control.debcontrol",
            "Package: demo\nVersion: 1.0\nArchitecture: amd64\nDescription: Demo package\n"
            " long description line\n .\n second paragraph\n",
        )
        self.assertEqual(detect(deb), "debcontrol")
        doc = self.load(convert(deb, self.work / "deb.json").target)
        self.assertEqual(doc["stanzas"][0]["Package"], "demo")
        self.assertEqual(
            doc["stanzas"][0]["Description"],
            "Demo package\nlong description line\n.\nsecond paragraph",
        )
        back = convert(self.work / "deb.json", self.work / "back.debcontrol").target
        self.assertEqual(self.load(convert(back, self.work / "back-deb.json").target), doc)
        csv_text = convert(deb, self.work / "deb.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.debcontrol").target
        self.assertEqual(self.load(convert(csv_back, self.work / "from-csv-deb.json").target), doc)

        netrc = self.write(
            "netrc.netrc",
            "machine example.com\n\tlogin ada\n\tpassword secret\n\ndefault\n\tlogin guest\n",
        )
        self.assertEqual(detect(netrc), "netrc")
        ndoc = self.load(convert(netrc, self.work / "netrc.json").target)
        self.assertEqual(ndoc["entries"][0]["password"], "secret")
        self.assertEqual(ndoc["entries"][1]["machine"], "default")
        nback = convert(self.work / "netrc.json", self.work / "back.netrc").target
        self.assertEqual(self.load(convert(nback, self.work / "back-netrc.json").target), ndoc)

        resolv = self.write(
            "resolv.conf.resolv",
            "nameserver 1.1.1.1\nnameserver 8.8.8.8\nsearch example.com\noptions rotate timeout:2\n",
        )
        self.assertEqual(detect(resolv), "resolv")
        rdoc = self.load(convert(resolv, self.work / "resolv.json").target)
        self.assertEqual(rdoc["directives"][0], {"keyword": "nameserver", "values": ["1.1.1.1"]})
        self.assertEqual(rdoc["directives"][3]["values"], ["rotate", "timeout:2"])
        rback = convert(self.work / "resolv.json", self.work / "back.resolv").target
        self.assertEqual(self.load(convert(rback, self.work / "back-resolv.json").target), rdoc)

    def test_sysctl(self) -> None:
        sysctl = self.write(
            "sysctl.conf.sysctl",
            'net.ipv4.ip_forward = 1\nkernel.hostname = "my host"\n',
        )
        self.assertEqual(detect(sysctl), "sysctl")
        doc = self.load(convert(sysctl, self.work / "sysctl.json").target)
        self.assertEqual(doc["settings"][1], {"key": "kernel.hostname", "value": "my host"})
        back = convert(self.work / "sysctl.json", self.work / "back.sysctl").target
        self.assertEqual(self.load(convert(back, self.work / "back-sysctl.json").target), doc)
        csv_text = convert(sysctl, self.work / "sysctl.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.sysctl").target
        self.assertEqual(self.load(convert(csv_back, self.work / "from-csv-sysctl.json").target), doc)

    def test_sshpubkey_and_knownhosts(self) -> None:
        import base64

        blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(32))
        b64 = base64.b64encode(blob).decode("ascii")

        pubkey = self.write("id.sshpubkey", f"ssh-ed25519 {b64} ada@laptop\n")
        self.assertEqual(detect(pubkey), "sshpubkey")
        doc = self.load(convert(pubkey, self.work / "pub.json").target)
        key = doc["keys"][0]
        self.assertEqual(key["type"], "ssh-ed25519")
        self.assertEqual(key["comment"], "ada@laptop")
        self.assertEqual(key["bits"], 256)
        back = convert(self.work / "pub.json", self.work / "back.sshpubkey").target
        self.assertEqual(self.load(convert(back, self.work / "back-pub.json").target), doc)

        knownhosts = self.write(
            "known.knownhosts",
            f"example.com,[example.com]:2222 ssh-ed25519 {b64}\n"
            f"@cert-authority *.example.org ssh-ed25519 {b64} ca@host\n",
        )
        self.assertEqual(detect(knownhosts), "knownhosts")
        kdoc = self.load(convert(knownhosts, self.work / "known.json").target)
        self.assertEqual(kdoc["entries"][0]["hosts"], ["example.com", "[example.com]:2222"])
        self.assertEqual(kdoc["entries"][0]["bits"], 256)
        self.assertEqual(kdoc["entries"][1]["marker"], "@cert-authority")
        self.assertEqual(kdoc["entries"][1]["hosts"], ["*.example.org"])
        kback = convert(self.work / "known.json", self.work / "back.knownhosts").target
        self.assertEqual(self.load(convert(kback, self.work / "back-known.json").target), kdoc)

    def test_leef(self) -> None:
        leef = self.write(
            "events.leef",
            "LEEF:2.0|IBM|QRadar|1.0|1001|^|src=10.0.0.1^dst=10.0.0.2^user=ada\n"
            "LEEF:1.0|IBM|QRadar|1.0|1002|src=10.0.0.3\tdst=10.0.0.4\n",
        )
        self.assertEqual(detect(leef), "leef")
        doc = self.load(convert(leef, self.work / "leef.json").target)
        self.assertEqual(len(doc), 2)
        self.assertEqual(doc[0]["delimiter"], "^")
        self.assertEqual(doc[0]["attributes"]["src"], "10.0.0.1")
        self.assertEqual(doc[1]["leef_version"], "1.0")
        self.assertEqual(doc[1]["attributes"]["dst"], "10.0.0.4")
        back = convert(self.work / "leef.json", self.work / "back.leef").target
        self.assertEqual(self.load(convert(back, self.work / "back-leef.json").target), doc)
        csv_text = convert(leef, self.work / "leef.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.leef").target
        csv_doc = self.load(convert(csv_back, self.work / "from-csv-leef.json").target)
        self.assertEqual(csv_doc[0]["attributes"]["src"], "10.0.0.1")
        self.assertEqual(csv_doc[1]["event_id"], "1002")

    def test_zeek_and_snort(self) -> None:
        zeek = self.write(
            "conn.zeek",
            "#separator \\x09\n#set_separator\t,\n#empty_field\t(empty)\n#unset_field\t-\n"
            "#path\tconn\n#fields\tts\tuid\tid.orig_h\tid.orig_p\n#types\ttime\tstring\taddr\tport\n"
            "1700000000.0\tC1\t10.0.0.1\t52345\n#close\n",
        )
        self.assertEqual(detect(zeek), "zeek")
        doc = self.load(convert(zeek, self.work / "zeek.json").target)
        self.assertEqual(doc["path"], "conn")
        self.assertEqual(doc["fields"], ["ts", "uid", "id.orig_h", "id.orig_p"])
        self.assertEqual(doc["records"][0]["id.orig_h"], "10.0.0.1")
        back = convert(self.work / "zeek.json", self.work / "back.zeek").target
        self.assertEqual(self.load(convert(back, self.work / "back-zeek.json").target), doc)
        csv_text = convert(zeek, self.work / "zeek.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.zeek").target
        csv_doc = self.load(convert(csv_back, self.work / "from-csv-zeek.json").target)
        self.assertEqual(csv_doc["records"], doc["records"])

        snort = self.write(
            "alert.snort",
            "12/19-04:28:02.123456  [**] [1:1000001:1] Test Alert [**] "
            "[Classification: Attempted Admin] [Priority: 1] {TCP} 192.168.1.10:1234 -> 10.0.0.1:80\n"
            "12/19-04:28:03.000000  [**] [1:1000002:1] Second [**] "
            "[Priority: 2] {UDP} [2001:db8::1]:53 -> 10.0.0.1:53\n",
        )
        self.assertEqual(detect(snort), "snort")
        rows = self.load(convert(snort, self.work / "snort.json").target)
        self.assertEqual(rows[0]["sid"], 1000001)
        self.assertEqual(rows[0]["classification"], "Attempted Admin")
        self.assertEqual(rows[0]["src_port"], 1234)
        self.assertEqual(rows[1]["classification"], "")
        self.assertEqual(rows[1]["src_ip"], "2001:db8::1")
        sback = convert(self.work / "snort.json", self.work / "back.snort").target
        self.assertEqual(self.load(convert(sback, self.work / "back-snort.json").target), rows)
        scsv = convert(snort, self.work / "snort.csv").target
        scsv_back = convert(scsv, self.work / "from-csv.snort").target
        self.assertEqual(self.load(convert(scsv_back, self.work / "from-csv-snort.json").target), rows)

    def test_nexus_and_mmcif(self) -> None:
        nexus = self.write(
            "tree.nexus",
            "#NEXUS\nBEGIN DATA;\n  DIMENSIONS NTAX=3 NCHAR=4;\n"
            "  FORMAT DATATYPE=DNA MISSING=? GAP=-;\n  MATRIX\n"
            "    tax1 ACGT\n    tax2 ACGA\n    tax3 ACGG\n  ;\nEND;\n",
        )
        self.assertEqual(detect(nexus), "nexus")
        doc = self.load(convert(nexus, self.work / "nexus.json").target)
        self.assertEqual(doc["taxa"][0], {"name": "tax1", "sequence": "ACGT"})
        self.assertEqual(doc["taxa"][2]["sequence"], "ACGG")
        back = convert(self.work / "nexus.json", self.work / "back.nexus").target
        self.assertEqual(self.load(convert(back, self.work / "back-nexus.json").target), doc)
        csv_text = convert(nexus, self.work / "nexus.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.nexus").target
        csv_doc = self.load(convert(csv_back, self.work / "from-csv-nexus.json").target)
        self.assertEqual(csv_doc["taxa"], doc["taxa"])

        mmcif = self.write(
            "1abc.mmcif",
            "data_1ABC\n#\n_entry.id 1ABC\n#\nloop_\n_atom_site.group_PDB\n"
            "_atom_site.id\n_atom_site.type_symbol\n_atom_site.x\n"
            "ATOM 1 C 1.0\nATOM 2 N 2.5\n#\n",
        )
        self.assertEqual(detect(mmcif), "mmcif")
        mdoc = self.load(convert(mmcif, self.work / "mmcif.json").target)
        block = mdoc["data_blocks"][0]
        self.assertEqual(block["name"], "1ABC")
        self.assertEqual(block["loops"][0]["rows"][1]["_atom_site.type_symbol"], "N")
        mback = convert(self.work / "mmcif.json", self.work / "back.mmcif").target
        self.assertEqual(self.load(convert(mback, self.work / "back-mmcif.json").target), mdoc)
        csv_text = convert(mmcif, self.work / "mmcif.csv").target.read_text(encoding="utf-8")
        self.assertIn("atom_site.type_symbol", csv_text)

    def test_smiles_and_edn(self) -> None:
        smiles = self.write("mols.smiles", "CCO\tethanol\nc1ccccc1\tbenzene\nCC(=O)O\n")
        self.assertEqual(detect(smiles), "smiles")
        doc = self.load(convert(smiles, self.work / "smiles.json").target)
        self.assertEqual(doc["molecules"][0], {"smiles": "CCO", "name": "ethanol"})
        self.assertEqual(doc["molecules"][2], {"smiles": "CC(=O)O", "name": ""})
        back = convert(self.work / "smiles.json", self.work / "back.smiles").target
        self.assertEqual(self.load(convert(back, self.work / "back-smiles.json").target), doc)
        csv_text = convert(smiles, self.work / "smiles.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.smiles").target
        self.assertEqual(self.load(convert(csv_back, self.work / "from-csv-smiles.json").target), doc)

        edn = self.write(
            "config.edn",
            '{:name "Ada" :tags #{:a :b} :nums [1 2.5] :nested {:ok true}}\n',
        )
        self.assertEqual(detect(edn), "edn")
        edoc = self.load(convert(edn, self.work / "edn.json").target)
        self.assertEqual(edoc[":name"], "Ada")
        self.assertEqual(edoc[":tags"], {"$set": [":a", ":b"]})
        self.assertEqual(edoc[":nums"], [1, 2.5])
        self.assertEqual(edoc[":nested"], {":ok": True})
        eback = convert(self.work / "edn.json", self.work / "back.edn").target
        self.assertEqual(self.load(convert(eback, self.work / "back-edn.json").target), edoc)

    def test_gml_and_ntriples(self) -> None:
        gml = self.write(
            "graph.gml",
            'graph [\n  directed 1\n  node [ id 0 label "A" ]\n'
            '  node [ id 1 label "B" ]\n  edge [ source 0 target 1 weight 2.5 ]\n]\n',
        )
        self.assertEqual(detect(gml), "gml")
        doc = self.load(convert(gml, self.work / "gml.json").target)
        self.assertEqual(len(doc["graph"]["node"]), 2)
        self.assertEqual(doc["graph"]["edge"]["weight"], 2.5)
        back = convert(self.work / "gml.json", self.work / "back.gml").target
        self.assertEqual(self.load(convert(back, self.work / "back-gml.json").target), doc)

        ntriples = self.write(
            "data.ntriples",
            '<http://example.org/s> <http://example.org/p> "hello"@en .\n'
            '<http://example.org/s> <http://example.org/n> "42"^^<http://www.w3.org/2001/XMLSchema#integer> .\n'
            '_:b1 <http://example.org/q> <http://example.org/o> .\n',
        )
        self.assertEqual(detect(ntriples), "ntriples")
        rows = self.load(convert(ntriples, self.work / "nt.json").target)
        self.assertEqual(rows[0]["language"], "en")
        self.assertEqual(rows[1]["datatype"], "http://www.w3.org/2001/XMLSchema#integer")
        self.assertEqual(rows[2]["subject_type"], "bnode")
        self.assertEqual(rows[2]["object_type"], "iri")
        csv_text = convert(ntriples, self.work / "nt.csv").target
        csv_back = convert(csv_text, self.work / "from-csv.ntriples").target
        self.assertEqual(self.load(convert(csv_back, self.work / "from-csv-nt.json").target), rows)

    def test_new_formats_sniff_and_aliases(self) -> None:
        import base64

        blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(32))
        b64 = base64.b64encode(blob).decode("ascii")
        samples = {
            "hcl": 'resource "aws_instance" "web" {\n  ami = "ami-1"\n}\n',
            "nginx": "events {\n  worker_connections 1024;\n}\n",
            "apacheconf": '<VirtualHost *:80>\n  DocumentRoot "/var/www"\n</VirtualHost>\n',
            "gitconfig": "[core]\n\trepositoryformatversion = 0\n",
            "makefile": "all: main.o\n\tgcc -o app main.o\n",
            "debcontrol": "Package: demo\nVersion: 1.0\nArchitecture: amd64\n",
            "netrc": "machine example.com\n\tlogin ada\n\tpassword secret\n",
            "resolv": "nameserver 1.1.1.1\noptions rotate\n",
            "sysctl": "net.ipv4.ip_forward = 1\nkernel.sysrq = 1\n",
            "sshpubkey": f"ssh-ed25519 {b64} ada@laptop\n",
            "knownhosts": f"example.com ssh-ed25519 {b64}\n",
            "leef": "LEEF:1.0|IBM|QRadar|1.0|1001|src=10.0.0.1\n",
            "zeek": "#separator \\x09\n#fields ts\tuid\n1700000000.0\tC1\n",
            "snort": (
                "12/19-04:28:02.123456  [**] [1:1000001:1] Test [**] "
                "[Priority: 1] {TCP} 1.2.3.4:80 -> 5.6.7.8:443\n"
            ),
            "nexus": "#NEXUS\nBEGIN DATA;\nMATRIX\n a ACGT\n;\nEND;\n",
            "mmcif": "data_1ABC\n#\n_entry.id 1ABC\n",
            "smiles": "CC(=O)O\tacetic acid\n",
            "edn": "{:a 1}\n",
            "gml": "graph [\n  directed 1\n]\n",
            "ntriples": "<http://example.org/s> <http://example.org/p> <http://example.org/o> .\n",
        }
        for expected, text in samples.items():
            with self.subTest(format=expected):
                path = self.write(f"sniff-{expected}.txt", text)
                self.assertEqual(sniff(path), expected)

        for alias, canonical in (
            ("tf", "hcl"), ("terraform", "hcl"), ("hcl2", "hcl"),
            ("nginx.conf", "nginx"), ("nginxconf", "nginx"),
            ("httpd", "apacheconf"), ("apache2", "apacheconf"), ("apacheconf", "apacheconf"),
            ("gitconfigfile", "gitconfig"),
            ("mk", "makefile"), ("gnumake", "makefile"),
            ("control", "debcontrol"), ("deb822", "debcontrol"),
            ("netrcfile", "netrc"),
            ("resolv.conf", "resolv"), ("resolvconf", "resolv"),
            ("sysctl.conf", "sysctl"),
            ("authorized_keys", "sshpubkey"), ("id_rsa.pub", "sshpubkey"),
            ("known_hosts", "knownhosts"),
            ("qradar", "leef"), ("bro", "zeek"), ("suricata", "snort"),
            ("nex", "nexus"), ("nxs", "nexus"), ("cif", "mmcif"), ("pdbx", "mmcif"),
            ("clj", "edn"), ("clojure", "edn"),
            ("nt", "ntriples"), ("rdfnt", "ntriples"),
            ("cansmiles", "smiles"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("hcl", "json"), ("json", "hcl"),
            ("nginx", "json"), ("json", "nginx"),
            ("apacheconf", "json"), ("json", "apacheconf"),
            ("gitconfig", "json"), ("json", "gitconfig"), ("gitconfig", "csv"),
            ("csv", "gitconfig"), ("gitconfig", "tsv"), ("tsv", "gitconfig"),
            ("makefile", "json"), ("json", "makefile"),
            ("debcontrol", "json"), ("json", "debcontrol"), ("debcontrol", "csv"),
            ("csv", "debcontrol"), ("debcontrol", "tsv"), ("tsv", "debcontrol"),
            ("netrc", "json"), ("json", "netrc"),
            ("resolv", "json"), ("json", "resolv"),
            ("sysctl", "json"), ("json", "sysctl"), ("sysctl", "csv"),
            ("csv", "sysctl"), ("sysctl", "tsv"), ("tsv", "sysctl"),
            ("sshpubkey", "json"), ("json", "sshpubkey"),
            ("knownhosts", "json"), ("json", "knownhosts"),
            ("leef", "json"), ("json", "leef"), ("leef", "csv"), ("csv", "leef"),
            ("leef", "tsv"), ("tsv", "leef"),
            ("zeek", "json"), ("json", "zeek"), ("zeek", "csv"), ("csv", "zeek"),
            ("zeek", "tsv"), ("tsv", "zeek"),
            ("snort", "json"), ("json", "snort"), ("snort", "csv"), ("csv", "snort"),
            ("snort", "tsv"), ("tsv", "snort"),
            ("nexus", "json"), ("json", "nexus"), ("nexus", "csv"), ("csv", "nexus"),
            ("nexus", "tsv"), ("tsv", "nexus"),
            ("mmcif", "json"), ("json", "mmcif"), ("mmcif", "csv"), ("csv", "mmcif"),
            ("mmcif", "tsv"), ("tsv", "mmcif"),
            ("smiles", "json"), ("json", "smiles"), ("smiles", "csv"), ("csv", "smiles"),
            ("smiles", "tsv"), ("tsv", "smiles"),
            ("edn", "json"), ("json", "edn"),
            ("gml", "json"), ("json", "gml"),
            ("ntriples", "json"), ("json", "ntriples"), ("ntriples", "csv"),
            ("csv", "ntriples"), ("ntriples", "tsv"), ("tsv", "ntriples"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class OfficeFormatTests(unittest.TestCase):
    """OOXML variants, flat ODF, WordprocessingML, SpreadsheetML, XPS, OFD, SYLK, DIF, DBF, Gnumeric, Visio, draw.io and Outlook MSG."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-office-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def zip_bytes(self, parts: dict[str, str | bytes]) -> bytes:
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, content in parts.items():
                archive.writestr(name, content)
        return buffer.getvalue()

    def csv_rows(self, path: Path) -> list[list[str]]:
        import csv

        with open(path, encoding="utf-8", newline="") as handle:
            return list(csv.reader(handle))

    def test_ooxml_macro_and_show_variants(self) -> None:
        word = self.write(
            "template.dotm",
            data=self.zip_bytes(
                {
                    "[Content_Types].xml": '<Types><Override ContentType="application/vnd.ms-word.template.macroEnabledTemplate.main+xml"/></Types>',
                    "word/document.xml": (
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        "<w:body><w:p><w:r><w:t>Template body</w:t></w:r></w:p></w:body></w:document>"
                    ),
                }
            ),
        )
        self.assertEqual(sniff(word), "dotm")
        self.assertEqual(detect(word), "dotm")
        self.assertEqual(
            convert(word, self.work / "template.txt").target.read_text(encoding="utf-8").strip(),
            "Template body",
        )

        sheet_parts = {
            "xl/workbook.xml": (
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheets><sheet name="Data" sheetId="1"/></sheets></workbook>'
            ),
            "xl/worksheets/sheet1.xml": (
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                '<row r="1"><c t="inlineStr"><is><t>Item</t></is></c><c t="inlineStr"><is><t>Qty</t></is></c></row>'
                '<row r="2"><c t="inlineStr"><is><t>Pen</t></is></c><c><v>3</v></c></row>'
                "</sheetData></worksheet>"
            ),
        }
        for filename, content_type, fmt in (
            ("template.xltm", "application/vnd.ms-excel.template.macroEnabled.main+xml", "xltm"),
            ("addin.xlam", "application/vnd.ms-excel.addin.macroEnabled.main+xml", "xlam"),
        ):
            path = self.write(
                filename,
                data=self.zip_bytes(
                    {
                        "[Content_Types].xml": f'<Types><Override ContentType="{content_type}"/></Types>',
                        **sheet_parts,
                    }
                ),
            )
            self.assertEqual(sniff(path), fmt)
            self.assertEqual(detect(path), fmt)
            rows = self.csv_rows(convert(path, self.work / f"{fmt}.csv").target)
            self.assertEqual(rows[1], ["Pen", "3"])

        slides = {
            "ppt/presentation.xml": '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
            "ppt/slides/slide1.xml": (
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp>'
                "<p:txBody><a:p><a:r><a:t>Quarterly review</a:t></a:r></a:p></p:txBody></p:sp>"
                "</p:spTree></p:cSld></p:sld>"
            ),
        }
        for filename, content_type, fmt in (
            ("template.potm", "application/vnd.ms-powerpoint.template.macroEnabled.main+xml", "potm"),
            ("show.ppsx", "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml", "ppsx"),
            ("show.ppsm", "application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml", "ppsm"),
        ):
            path = self.write(
                filename,
                data=self.zip_bytes(
                    {
                        "[Content_Types].xml": f'<Types><Override ContentType="{content_type}"/></Types>',
                        **slides,
                    }
                ),
            )
            self.assertEqual(sniff(path), fmt)
            self.assertEqual(detect(path), fmt)
            self.assertIn(
                "Quarterly review",
                convert(path, self.work / f"{fmt}.txt").target.read_text(encoding="utf-8"),
            )

    def test_flat_odf_documents_and_sheets(self) -> None:
        fodt = self.write(
            "notes.fodt",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:text><text:h text:outline-level=\"1\">Meeting notes</text:h>"
            "<text:p>Action items for the team.</text:p></office:text></office:body></office:document>\n",
        )
        self.assertEqual(sniff(fodt), "fodt")
        self.assertEqual(detect(fodt), "fodt")
        doc = self.load(convert(fodt, self.work / "notes.json").target)
        self.assertIn("Meeting notes", doc["text"])
        self.assertIn("Action items", doc["text"])

        fods = self.write(
            "budget.fods",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:spreadsheet>'
            '<table:table table:name="Budget"><table:table-row>'
            '<table:table-cell office:value-type="string"><text:p>Item</text:p></table:table-cell>'
            '<table:table-cell office:value-type="string"><text:p>Cost</text:p></table:table-cell></table:table-row>'
            '<table:table-row><table:table-cell office:value-type="string"><text:p>Hosting</text:p></table:table-cell>'
            '<table:table-cell office:value-type="float" office:value="120"><text:p>120</text:p></table:table-cell>'
            "</table:table-row></table:table>"
            '<table:table table:name="Extra"><table:table-row>'
            '<table:table-cell office:value-type="string"><text:p>Other</text:p></table:table-cell>'
            "</table:table-row></table:table>"
            "</office:spreadsheet></office:body></office:document>\n",
        )
        self.assertEqual(sniff(fods), "fods")
        self.assertEqual(
            self.csv_rows(convert(fods, self.work / "budget.csv").target),
            [["Item", "Cost"], ["Hosting", "120"]],
        )
        self.assertEqual(
            self.csv_rows(convert(fods, self.work / "extra.csv", options={"sheet": "Extra"}).target),
            [["Other"]],
        )
        sheets = self.load(convert(fods, self.work / "budget.json").target)["sheets"]
        self.assertEqual([sheet["name"] for sheet in sheets], ["Budget", "Extra"])

        fodp = self.write(
            "deck.fodp",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"><office:body><office:presentation>'
            '<draw:page draw:name="Slide 1"><draw:frame><draw:text-box><text:p>Welcome to the team</text:p>'
            "</draw:text-box></draw:frame></draw:page></office:presentation></office:body></office:document>\n",
        )
        self.assertEqual(sniff(fodp), "fodp")
        self.assertIn("Welcome", convert(fodp, self.work / "deck.md").target.read_text(encoding="utf-8"))

    def test_wordml_and_spreadsheetml(self) -> None:
        wordml = self.write(
            "letter.wordml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<?mso-application progid="Word.Document"?>\n'
            '<w:wordDocument xmlns:w="http://schemas.microsoft.com/office/word/2003/wordml"><w:body>'
            "<w:p><w:r><w:t>Dear customer,</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Your invoice is ready.</w:t></w:r></w:p>"
            "</w:body></w:wordDocument>\n",
        )
        self.assertEqual(sniff(wordml), "wordml")
        text = convert(wordml, self.work / "letter.md").target.read_text(encoding="utf-8")
        self.assertIn("Dear customer", text)
        self.assertIn("invoice is ready", text)

        spreadsheetml = self.write(
            "sales.spreadsheetml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
            'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
            '<Worksheet ss:Name="Sales"><Table>'
            '<Row><Cell><Data ss:Type="String">Region</Data></Cell><Cell><Data ss:Type="String">Total</Data></Cell></Row>'
            '<Row><Cell><Data ss:Type="String">North</Data></Cell><Cell><Data ss:Type="Number">42</Data></Cell></Row>'
            "</Table></Worksheet></Workbook>\n",
        )
        self.assertEqual(sniff(spreadsheetml), "spreadsheetml")
        self.assertEqual(
            convert(spreadsheetml, self.work / "sales.tsv").target.read_text(encoding="utf-8").splitlines(),
            ["Region\tTotal", "North\t42"],
        )
        doc = self.load(convert(spreadsheetml, self.work / "sales.json").target)
        self.assertEqual(doc["sheets"][0]["name"], "Sales")

    def test_xps_and_ofd_packages(self) -> None:
        xps = self.write(
            "report.xps",
            data=self.zip_bytes(
                {
                    "FixedDocumentSequence.fdseq": (
                        '<FixedDocumentSequence xmlns="http://schemas.microsoft.com/xps/2005/06">'
                        '<DocumentReference Source="/Documents/1/FixedDocument.fdoc"/></FixedDocumentSequence>'
                    ),
                    "Documents/1/FixedDocument.fdoc": (
                        '<FixedDocument xmlns="http://schemas.microsoft.com/xps/2005/06">'
                        '<PageContent Source="Pages/1.fpage"/></FixedDocument>'
                    ),
                    "Documents/1/Pages/1.fpage": (
                        '<FixedPage xmlns="http://schemas.microsoft.com/xps/2005/06">'
                        '<Glyphs UnicodeString="Annual report"/><Glyphs UnicodeString="Revenue grew 12%"/></FixedPage>'
                    ),
                }
            ),
        )
        self.assertEqual(sniff(xps), "xps")
        self.assertEqual(detect(xps), "xps")
        doc = self.load(convert(xps, self.work / "report.json").target)
        self.assertIn("Annual report", doc["pages"][0]["text"])
        self.assertIn("Revenue grew 12%", doc["pages"][0]["text"])
        self.assertIn("Annual report", convert(xps, self.work / "report.txt").target.read_text(encoding="utf-8"))

        ofd = self.write(
            "contract.ofd",
            data=self.zip_bytes(
                {
                    "OFD.xml": (
                        '<ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016"><ofd:DocBody>'
                        "<ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot></ofd:DocBody></ofd:OFD>"
                    ),
                    "Doc_0/Document.xml": (
                        '<ofd:Document xmlns:ofd="http://www.ofdspec.org/2016"><ofd:Pages>'
                        '<ofd:Page ID="1" BaseLoc="Pages/Page_0/Content.xml"/></ofd:Pages></ofd:Document>'
                    ),
                    "Doc_0/Pages/Page_0/Content.xml": (
                        '<ofd:Page xmlns:ofd="http://www.ofdspec.org/2016"><ofd:Content><ofd:Layer>'
                        '<ofd:TextObject ID="2"><ofd:TextCode X="10" Y="10">Purchase contract</ofd:TextCode>'
                        "</ofd:TextObject></ofd:Layer></ofd:Content></ofd:Page>"
                    ),
                }
            ),
        )
        self.assertEqual(sniff(ofd), "ofd")
        self.assertEqual(detect(ofd), "ofd")
        self.assertIn("Purchase contract", convert(ofd, self.work / "contract.txt").target.read_text(encoding="utf-8"))
        doc = self.load(convert(ofd, self.work / "contract.json").target)
        self.assertEqual(doc["pages"][0]["text"], "Purchase contract")

    def test_sylk_and_dif_roundtrip(self) -> None:
        table = self.write(
            "table.csv",
            'Name,Score,Note\n"Ada",36,"said ""hi"""\n"Bob",,plain\n',
        )
        expected = [["Name", "Score", "Note"], ["Ada", "36", 'said "hi"'], ["Bob", "", "plain"]]
        self.assertEqual(self.csv_rows(table), expected)

        sylk = convert(table, self.work / "table.sylk").target
        text = sylk.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("ID;P"))
        self.assertIn("K36", text)
        self.assertEqual(sniff(sylk), "sylk")
        self.assertEqual(self.csv_rows(convert(sylk, self.work / "sylk.csv").target), expected)
        doc = self.load(convert(sylk, self.work / "sylk.json").target)
        self.assertEqual(doc["rows"][1], ["Ada", "36", 'said "hi"'])
        back = convert(self.work / "sylk.json", self.work / "back.sylk").target
        self.assertEqual(self.csv_rows(convert(back, self.work / "back.csv").target), expected)

        dif = convert(table, self.work / "table.dif").target
        text = dif.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("TABLE\n0,1\n"))
        self.assertIn("BOT", text)
        self.assertIn("EOD", text)
        self.assertEqual(sniff(dif), "dif")
        self.assertEqual(self.csv_rows(convert(dif, self.work / "dif.csv").target), expected)
        doc = self.load(convert(dif, self.work / "dif.json").target)
        self.assertEqual(doc["rows"][2], ["Bob", "", "plain"])

    def test_dbf_roundtrip(self) -> None:
        table = self.write(
            "table.csv",
            'Name,Score,Note\n"Ada",36,"said ""hi"""\n"Bob",,plain\n',
        )
        dbf = convert(table, self.work / "table.dbf").target
        self.assertEqual(dbf.read_bytes()[:1], b"\x03")
        self.assertEqual(sniff(dbf), "dbf")
        self.assertEqual(detect(dbf), "dbf")
        doc = self.load(convert(dbf, self.work / "table.json").target)
        self.assertEqual([field["type"] for field in doc["fields"]], ["C", "N", "C"])
        self.assertEqual(doc["records"][0], {"NAME": "Ada", "SCORE": "36", "NOTE": 'said "hi"'})
        rows = self.csv_rows(convert(dbf, self.work / "dbf.csv").target)
        self.assertEqual(rows[0], ["NAME", "SCORE", "NOTE"])
        self.assertEqual(rows[1], ["Ada", "36", 'said "hi"'])
        rebuilt = convert(dbf, self.work / "rebuilt.csv").target
        back = convert(rebuilt, self.work / "rebuilt.dbf").target
        self.assertEqual(sniff(back), "dbf")
        self.assertEqual(
            self.load(convert(back, self.work / "rebuilt.json").target)["records"],
            doc["records"],
        )

    def test_gnumeric_roundtrip(self) -> None:
        import gzip

        table = self.write("table.csv", "Name,Score\nAda,36\nBob,28\n")
        gnumeric = convert(table, self.work / "table.gnumeric").target
        raw = gnumeric.read_bytes()
        self.assertEqual(raw[:2], b"\x1f\x8b")
        self.assertIn(b"<gnumeric", gzip.decompress(raw))
        self.assertEqual(sniff(gnumeric), "gnumeric")
        self.assertEqual(detect(gnumeric), "gnumeric")
        self.assertEqual(self.csv_rows(convert(gnumeric, self.work / "gnm.csv").target), self.csv_rows(table))
        doc = self.load(convert(gnumeric, self.work / "gnm.json").target)
        self.assertEqual(doc["sheets"][0]["name"], "Sheet1")
        self.assertEqual(doc["sheets"][0]["rows"][1], ["Ada", "36"])

        workbook = self.write(
            "workbook.json",
            json.dumps(
                {
                    "sheets": [
                        {"name": "First", "rows": [["A", "B"], ["1", "2"]]},
                        {"name": "Second", "rows": [["C"], ["3"]]},
                    ]
                }
            ),
        )
        packed = convert(workbook, self.work / "workbook.gnumeric").target
        self.assertEqual(
            self.csv_rows(convert(packed, self.work / "second.csv", options={"sheet": "Second"}).target),
            [["C"], ["3"]],
        )

    def test_vsdx_export(self) -> None:
        vsdx = self.write(
            "process.vsdx",
            data=self.zip_bytes(
                {
                    "visio/document.xml": '<VisioDocument xmlns="http://schemas.microsoft.com/office/visio/2012/main"/>',
                    "visio/pages/pages.xml": (
                        '<Pages xmlns="http://schemas.microsoft.com/office/visio/2012/main" '
                        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                        '<Page ID="0" Name="Flow"><Rel r:id="rId1"/></Page></Pages>'
                    ),
                    "visio/pages/_rels/pages.xml.rels": (
                        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        '<Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/page" '
                        'Target="page1.xml"/></Relationships>'
                    ),
                    "visio/pages/page1.xml": (
                        '<PageContents xmlns="http://schemas.microsoft.com/office/visio/2012/main"><Shapes>'
                        '<Shape ID="1" NameU="Start" Type="Shape"><Text>Receive order</Text>'
                        '<Cell N="PinX" V="2"/></Shape>'
                        '<Shape ID="2" NameU="End" Type="Shape"><Text>Ship order</Text>'
                        '<Cell N="PinX" V="5"/></Shape></Shapes><Connects>'
                        '<Connect FromSheet="3" FromCell="BeginX" ToSheet="1" ToCell="PinX"/>'
                        '<Connect FromSheet="3" FromCell="EndX" ToSheet="2" ToCell="PinX"/>'
                        "</Connects></PageContents>"
                    ),
                }
            ),
        )
        self.assertEqual(sniff(vsdx), "vsdx")
        self.assertEqual(detect(vsdx), "vsdx")
        doc = self.load(convert(vsdx, self.work / "process.json").target)
        page = doc["pages"][0]
        self.assertEqual(page["name"], "Flow")
        self.assertEqual([shape["text"] for shape in page["shapes"]], ["Receive order", "Ship order"])
        self.assertEqual(len(page["connects"]), 2)
        text = convert(vsdx, self.work / "process.txt").target.read_text(encoding="utf-8")
        self.assertIn("Receive order", text)
        self.assertIn("Ship order", text)

    def test_drawio_roundtrip_and_compressed_pages(self) -> None:
        import base64
        import urllib.parse
        import zlib

        drawio = self.write(
            "flow.drawio",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<mxfile host="app.diagrams.net"><diagram id="p1" name="Flow"><mxGraphModel><root>'
            '<mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="2" value="Approve invoice" style="rounded=1;" vertex="1" parent="1">'
            '<mxGeometry x="40" y="20" width="120" height="60" as="geometry"/></mxCell>'
            '<mxCell id="3" value="Pay vendor" vertex="1" parent="1">'
            '<mxGeometry x="220" y="20" width="120" height="60" as="geometry"/></mxCell>'
            '<mxCell id="4" value="" edge="1" parent="1" source="2" target="3">'
            '<mxGeometry relative="1" as="geometry"/></mxCell>'
            "</root></mxGraphModel></diagram></mxfile>\n",
        )
        self.assertEqual(sniff(drawio), "drawio")
        self.assertEqual(detect(drawio), "drawio")
        doc = self.load(convert(drawio, self.work / "flow.json").target)
        cells = doc["pages"][0]["cells"]
        self.assertEqual(len(cells), 5)
        self.assertEqual(cells[2]["value"], "Approve invoice")
        self.assertEqual(cells[2]["geometry"]["width"], 120)
        self.assertEqual((cells[4]["source"], cells[4]["target"]), ("2", "3"))
        rebuilt = convert(self.work / "flow.json", self.work / "rebuilt.drawio").target
        self.assertEqual(sniff(rebuilt), "drawio")
        again = self.load(convert(rebuilt, self.work / "flow2.json").target)
        self.assertEqual(len(again["pages"][0]["cells"]), 5)
        self.assertIn("Approve invoice", convert(drawio, self.work / "flow.md").target.read_text(encoding="utf-8"))

        model = (
            '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="2" value="Compressed label" vertex="1" parent="1"/></root></mxGraphModel>'
        )
        compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
        payload = compressor.compress(urllib.parse.quote(model).encode("utf-8")) + compressor.flush()
        packed = self.write(
            "packed.drawio",
            f'<mxfile><diagram name="Packed">{base64.b64encode(payload).decode("ascii")}</diagram></mxfile>',
        )
        self.assertIn("Compressed label", convert(packed, self.work / "packed.txt").target.read_text(encoding="utf-8"))

    def test_outlook_msg_extraction(self) -> None:
        msg = self.work / "mail.msg"
        self.build_cfb(
            msg,
            [
                ("__substg1.0_0037001F", "Quarterly report".encode("utf-16-le")),
                ("__substg1.0_1000001F", "Please review the attached budget.".encode("utf-16-le")),
            ],
        )
        self.assertEqual(sniff(msg), "msg")
        self.assertEqual(detect(msg), "msg")
        doc = self.load(convert(msg, self.work / "mail.json").target)
        self.assertEqual(doc["subject"], "Quarterly report")
        self.assertEqual(doc["body"], "Please review the attached budget.")
        text = convert(msg, self.work / "mail.txt").target.read_text(encoding="utf-8")
        self.assertIn("Subject: Quarterly report", text)
        self.assertIn("Please review", text)
        markdown = convert(msg, self.work / "mail.md").target.read_text(encoding="utf-8")
        self.assertTrue(markdown.startswith("# Quarterly report"))

    def build_cfb(self, path: Path, streams: list[tuple[str, bytes]]) -> None:
        sector = 512
        self.assertLessEqual(len(streams), 3)

        def dir_entry(name: str, kind: int, start: int, size: int) -> bytes:
            raw = bytearray(128)
            encoded = name.encode("utf-16-le") + b"\x00\x00"
            raw[: len(encoded)] = encoded
            struct.pack_into("<H", raw, 64, len(encoded))
            raw[66] = kind
            struct.pack_into("<I", raw, 116, start)
            struct.pack_into("<Q", raw, 120, size)
            return bytes(raw)

        entries = [dir_entry("Root Entry", 5, 0xFFFFFFFE, 0)]
        start = 2
        fat = [0xFFFFFFFE, 0xFFFFFFFD] + [0xFFFFFFFF] * 126
        data_sectors: list[bytes] = []
        for name, payload in streams:
            padded_len = max(4096, ((len(payload) + sector - 1) // sector) * sector)
            padded = payload + b"\x00" * (padded_len - len(payload))
            count = padded_len // sector
            for index in range(count):
                fat[start + index] = start + index + 1 if index + 1 < count else 0xFFFFFFFE
                data_sectors.append(padded[index * sector:(index + 1) * sector])
            entries.append(dir_entry(name, 2, start, len(padded)))
            start += count
        while len(entries) < 4:
            entries.append(bytes(128))
        header = bytearray(sector)
        header[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        struct.pack_into("<H", header, 24, 0x003E)
        struct.pack_into("<H", header, 26, 0x0003)
        struct.pack_into("<H", header, 28, 0xFFFE)
        struct.pack_into("<H", header, 30, 9)
        struct.pack_into("<H", header, 32, 6)
        struct.pack_into("<I", header, 44, 1)
        struct.pack_into("<I", header, 48, 0)
        struct.pack_into("<I", header, 56, 4096)
        struct.pack_into("<I", header, 60, 0xFFFFFFFE)
        struct.pack_into("<I", header, 64, 0)
        struct.pack_into("<I", header, 68, 0xFFFFFFFE)
        struct.pack_into("<I", header, 72, 0)
        for index in range(109):
            struct.pack_into("<I", header, 76 + 4 * index, 0xFFFFFFFF)
        struct.pack_into("<I", header, 76, 1)
        fat_sector = struct.pack("<128I", *fat)
        directory = b"".join(entries)
        path.write_bytes(bytes(header) + directory + fat_sector + b"".join(data_sectors))

    def test_new_formats_sniff_and_aliases(self) -> None:
        samples = {
            "fodt": (
                '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0">'
                "<office:body><office:text><text:p>Hi</text:p></office:text></office:body></office:document>"
            ),
            "fods": (
                '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0">'
                "<office:body><office:spreadsheet><table:table/></office:spreadsheet></office:body></office:document>"
            ),
            "fodp": (
                '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0">'
                "<office:body><office:presentation><draw:page/></office:presentation></office:body></office:document>"
            ),
            "wordml": '<w:wordDocument xmlns:w="http://schemas.microsoft.com/office/word/2003/wordml"><w:body/></w:wordDocument>',
            "spreadsheetml": (
                '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet><Table/></Worksheet></Workbook>'
            ),
            "sylk": "ID;P\nC;Y1;X1;K1\nE\n",
            "dif": "TABLE\n0,1\n\"Sheet1\"\nVECTORS\n0,1\n\"\"\nDATA\n0,0\n\"\"\n-1,0\nEOD\n",
            "drawio": '<mxfile><diagram name="Page-1"><mxGraphModel><root/></mxGraphModel></diagram></mxfile>',
        }
        for expected, content in samples.items():
            with self.subTest(format=expected):
                path = self.write(f"sniff-{expected}.txt", content)
                self.assertEqual(sniff(path), expected)

        for alias, canonical in (
            ("wordmacrotemplate", "dotm"), ("excelmacrotemplate", "xltm"), ("exceladdin", "xlam"),
            ("powerpointmacrotemplate", "potm"), ("ppshow", "ppsx"), ("ppshowmacro", "ppsm"),
            ("flatodt", "fodt"), ("flatoft", "fodt"), ("flatods", "fods"), ("flatodp", "fodp"),
            ("word2003xml", "wordml"), ("wordprocessingml", "wordml"),
            ("excel2003xml", "spreadsheetml"), ("excelxml", "spreadsheetml"),
            ("oxps", "xps"), ("ofdx", "ofd"), ("slk", "sylk"), ("difdata", "dif"),
            ("dbase", "dbf"), ("dbaseiv", "dbf"), ("gnm", "gnumeric"), ("dio", "drawio"),
            ("diagramsnet", "drawio"), ("outlookmsg", "msg"), ("outlook", "msg"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("dotm", "txt"), ("dotm", "json"), ("xltm", "csv"), ("xlam", "tsv"),
            ("potm", "json"), ("ppsx", "txt"), ("ppsm", "md"),
            ("fodt", "txt"), ("fodt", "md"), ("fodt", "json"),
            ("fods", "csv"), ("fods", "tsv"), ("fods", "json"),
            ("fodp", "txt"), ("fodp", "json"),
            ("wordml", "txt"), ("wordml", "md"), ("wordml", "json"),
            ("spreadsheetml", "csv"), ("spreadsheetml", "tsv"), ("spreadsheetml", "json"),
            ("xps", "txt"), ("xps", "md"), ("xps", "json"),
            ("ofd", "txt"), ("ofd", "md"), ("ofd", "json"),
            ("sylk", "csv"), ("csv", "sylk"), ("sylk", "tsv"), ("tsv", "sylk"),
            ("sylk", "json"), ("json", "sylk"), ("sylk", "md"),
            ("dif", "csv"), ("csv", "dif"), ("dif", "tsv"), ("tsv", "dif"),
            ("dif", "json"), ("json", "dif"), ("dif", "md"),
            ("dbf", "csv"), ("csv", "dbf"), ("dbf", "tsv"), ("tsv", "dbf"),
            ("dbf", "json"), ("json", "dbf"), ("dbf", "md"),
            ("gnumeric", "csv"), ("csv", "gnumeric"), ("gnumeric", "tsv"), ("tsv", "gnumeric"),
            ("gnumeric", "json"), ("json", "gnumeric"), ("gnumeric", "md"),
            ("vsdx", "txt"), ("vsdx", "md"), ("vsdx", "json"),
            ("drawio", "json"), ("json", "drawio"), ("drawio", "txt"), ("drawio", "md"),
            ("msg", "txt"), ("msg", "md"), ("msg", "json"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class EbookFontCitationTests(unittest.TestCase):
    """MOBI/AZW3, EMLX, AbiWord, fonts, citation, bio, RDF, playlist and subtitle additions."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round7-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def build_mobi(self, path: Path, html_text: str, compression: int = 1) -> None:
        text_bytes = html_text.encode("utf-8")
        mobi_length = 232
        header = bytearray(16 + mobi_length)
        struct.pack_into(">H", header, 0, compression)
        struct.pack_into(">I", header, 4, len(text_bytes))
        struct.pack_into(">H", header, 8, 1)
        struct.pack_into(">H", header, 10, 4096)
        header[16:20] = b"MOBI"
        struct.pack_into(">I", header, 20, mobi_length)
        struct.pack_into(">I", header, 28, 65001)
        title = "Demo Book"
        author = "Ada Lovelace"
        exth_entries = b""
        for record_type, payload in ((100, author), (503, title)):
            encoded = payload.encode("utf-8")
            exth_entries += struct.pack(">II", record_type, 8 + len(encoded)) + encoded
        exth = b"EXTH" + struct.pack(">II", 12 + len(exth_entries), 2) + exth_entries
        name_offset = len(header) + len(exth)
        encoded_title = title.encode("utf-8")
        struct.pack_into(">I", header, 84, name_offset)
        struct.pack_into(">I", header, 88, len(encoded_title))
        record0 = bytes(header) + exth + encoded_title
        records = [record0, text_bytes]
        palm = bytearray(78)
        palm[:8] = b"testbook"
        palm[60:68] = b"BOOKMOBI"
        struct.pack_into(">H", palm, 76, len(records))
        offset = 78 + 8 * len(records)
        table = b""
        for index, record in enumerate(records):
            table += struct.pack(">II", offset, index)
            offset += len(record)
        path.write_bytes(bytes(palm) + table + b"".join(records))

    def build_font(self, flavor: int) -> bytes:
        entries = [
            (1, "Demo Sans"),
            (2, "Regular"),
            (4, "Demo Sans Regular"),
            (6, "DemoSans-Regular"),
        ]
        string_offset = 6 + len(entries) * 12
        name_data = struct.pack(">HHH", 0, len(entries), string_offset)
        payload = b""
        for name_id, value in entries:
            encoded = value.encode("utf-16-be")
            name_data += struct.pack(
                ">HHHHHH", 3, 1, 0x409, name_id, len(encoded), len(payload)
            )
            payload += encoded
        name_table = name_data + payload
        head_table = bytearray(54)
        struct.pack_into(">H", head_table, 18, 1000)
        maxp_table = struct.pack(">IH", 0x00005000, 42) + b"\x00\x00\x00\x00"
        os2_table = struct.pack(">HHHH", 0, 500, 400, 5)
        tables = [
            (b"OS/2", os2_table),
            (b"head", bytes(head_table)),
            (b"maxp", maxp_table),
            (b"name", name_table),
        ]
        count = len(tables)
        offset = 12 + 16 * count
        directory = b""
        blobs = b""
        for tag, raw in tables:
            padded = raw + b"\x00" * (-len(raw) % 4)
            directory += tag + struct.pack(">III", 0, offset, len(raw))
            blobs += padded
            offset += len(padded)
        header = struct.pack(">IHHHH", flavor, count, 0, 0, 0)
        return header + directory + blobs

    def test_mobi_and_azw3_extraction(self) -> None:
        mobi = self.work / "book.mobi"
        self.build_mobi(mobi, "<html><body><h1>Mobi</h1><p>Hello MOBI world.</p></body></html>")
        azw3 = self.work / "book.azw3"
        self.build_mobi(azw3, "<p>AZW3 content here.</p>")
        self.assertEqual(sniff(mobi), "mobi")
        self.assertEqual(sniff(azw3), "mobi")
        self.assertEqual(detect(mobi), "mobi")
        document = self.load(convert(mobi, self.work / "book.json").target)
        self.assertEqual(document["type"], "mobi")
        self.assertEqual(document["title"], "Demo Book")
        self.assertEqual(document["authors"], ["Ada Lovelace"])
        self.assertIn("Hello MOBI world.", document["text"])
        markdown = convert(mobi, self.work / "book.md").target.read_text(encoding="utf-8")
        self.assertIn("# Demo Book", markdown)
        self.assertIn("*By Ada Lovelace*", markdown)
        text = convert(azw3, self.work / "book.txt").target.read_text(encoding="utf-8")
        self.assertIn("AZW3 content here.", text)
        self.assertEqual(self.load(convert(azw3, self.work / "azw3.json").target)["type"], "azw3")

    def test_emlx_message_extraction(self) -> None:
        message = (
            b"From: Ada <ada@example.com>\r\nTo: Lin <lin@example.com>\r\n"
            b"Subject: Quarterly report\r\nDate: Sun, 20 Dec 2026 10:00:00 +0800\r\n"
            b"MIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
            b"Hello from Apple Mail.\r\n"
        )
        raw = str(len(message)).encode() + b"\n" + message + b"<plist version=\"1.0\"><dict/></plist>"
        emlx = self.write("mail.emlx", data=raw)
        self.assertEqual(sniff(emlx), "emlx")
        self.assertEqual(detect(emlx), "emlx")
        document = self.load(convert(emlx, self.work / "mail.json").target)
        self.assertEqual(document["subject"], "Quarterly report")
        self.assertEqual(document["from"], "Ada <ada@example.com>")
        self.assertIn("Hello from Apple Mail.", document["body"])
        markdown = convert(emlx, self.work / "mail.md").target.read_text(encoding="utf-8")
        self.assertIn("# Quarterly report", markdown)
        self.assertIn("- **From:** Ada <ada@example.com>", markdown)
        text = convert(emlx, self.work / "mail.txt").target.read_text(encoding="utf-8")
        self.assertIn("Subject: Quarterly report", text)

    def test_abw_plain_and_gzip(self) -> None:
        import gzip

        xml = (
            '<?xml version="1.0"?><abiword><section>'
            "<p>First paragraph.</p><p>Second paragraph.</p>"
            "</section></abiword>"
        )
        plain = self.write("doc.abw", text=xml)
        compressed = self.write("doc2.abw", data=gzip.compress(xml.encode("utf-8")))
        self.assertEqual(sniff(plain), "abw")
        self.assertEqual(sniff(compressed), "abw")
        document = self.load(convert(plain, self.work / "doc.json").target)
        self.assertEqual(document["type"], "abw")
        self.assertEqual(document["paragraphs"], ["First paragraph.", "Second paragraph."])
        text = convert(compressed, self.work / "doc.txt").target.read_text(encoding="utf-8")
        self.assertEqual(text.strip(), "First paragraph.\n\nSecond paragraph.")
        md = convert(compressed, self.work / "doc.md").target.read_text(encoding="utf-8")
        self.assertIn("First paragraph.", md)

    def test_font_metadata_and_woff_roundtrip(self) -> None:
        ttf = self.write("demo.ttf", data=self.build_font(0x00010000))
        otf = self.write("demo.otf", data=self.build_font(0x4F54544F))
        self.assertEqual(sniff(ttf), "ttf")
        self.assertEqual(sniff(otf), "otf")
        meta = self.load(convert(ttf, self.work / "font.json").target)
        self.assertEqual(meta["format"], "ttf")
        self.assertEqual(meta["outline"], "truetype")
        self.assertEqual(meta["family"], "Demo Sans")
        self.assertEqual(meta["subfamily"], "Regular")
        self.assertEqual(meta["full_name"], "Demo Sans Regular")
        self.assertEqual(meta["postscript_name"], "DemoSans-Regular")
        self.assertEqual(meta["units_per_em"], 1000)
        self.assertEqual(meta["num_glyphs"], 42)
        self.assertEqual(meta["weight_class"], 400)
        self.assertEqual(meta["width_class"], 5)
        self.assertIn("name", meta["tables"])
        md = convert(ttf, self.work / "font.md").target.read_text(encoding="utf-8")
        self.assertIn("# Demo Sans", md)
        self.assertIn("- **Family:** Demo Sans", md)
        txt = convert(ttf, self.work / "font.txt").target.read_text(encoding="utf-8")
        self.assertIn("Family: Demo Sans", txt)

        woff = convert(ttf, self.work / "demo.woff").target
        self.assertEqual(sniff(woff), "woff")
        meta_woff = self.load(convert(woff, self.work / "font2.json").target)
        self.assertEqual(meta_woff["format"], "woff")
        self.assertEqual(meta_woff["family"], "Demo Sans")
        back = convert(woff, self.work / "back.ttf").target
        self.assertEqual(back.read_bytes()[:4], b"\x00\x01\x00\x00")
        self.assertEqual(self.load(convert(back, self.work / "font3.json").target)["family"], "Demo Sans")

        woff_otf = convert(otf, self.work / "demo2.woff").target
        self.assertEqual(sniff(woff_otf), "woff")
        self.assertEqual(self.load(convert(woff_otf, self.work / "font4.json").target)["outline"], "opentype-cff")
        back_otf = convert(woff_otf, self.work / "back.otf").target
        self.assertEqual(back_otf.read_bytes()[:4], b"OTTO")
        with self.assertRaises(ConversionFailed):
            convert(woff_otf, self.work / "wrong.ttf")

    def test_citation_formats_roundtrip(self) -> None:
        csl = self.write(
            "refs.csljson",
            text=json.dumps(
                [
                    {
                        "id": "smith2020",
                        "type": "article-journal",
                        "title": "Deep Conversion",
                        "author": [{"given": "Ada", "family": "Smith"}],
                        "issued": {"date-parts": [[2020]]},
                        "container-title": "Journal of Formats",
                        "volume": "12",
                        "issue": "3",
                        "page": "45-67",
                        "DOI": "10.1000/jf.2020",
                    }
                ]
            ),
        )
        nbib = self.write(
            "refs.nbib",
            text=(
                "PMID- 12345678\nTI  - Deep Conversion.\nAU  - Smith A\nAU  - Lin B\n"
                "JT  - Journal of Formats\nDP  - 2020\nVI  - 12\nIP  - 3\nPG  - 45-67\n"
                "LID - 10.1000/jf.2020 [doi]\nER  - \n"
            ),
        )
        endnote = self.write(
            "refs.enw",
            text=(
                "%0 Journal Article\n%A Smith, Ada\n%T Deep Conversion\n%J Journal of Formats\n"
                "%D 2020\n%V 12\n%N 3\n%P 45-67\n%R 10.1000/jf.2020\n"
            ),
        )
        mods = self.write(
            "refs.mods",
            text=(
                '<?xml version="1.0"?>\n'
                '<modsCollection xmlns="http://www.loc.gov/mods/v3">\n<mods>\n'
                "<titleInfo><title>Deep Conversion</title></titleInfo>\n"
                '<name type="personal"><namePart type="given">Ada</namePart>'
                '<namePart type="family">Smith</namePart></name>\n'
                "<genre>article</genre>\n"
                "<originInfo><dateIssued>2020</dateIssued><publisher>Format Press</publisher></originInfo>\n"
                '<identifier type="doi">10.1000/jf.2020</identifier>\n'
                "<recordIdentifier>smith2020</recordIdentifier>\n"
                '<relatedItem type="host"><titleInfo><title>Journal of Formats</title></titleInfo>'
                '<part><detail type="volume"><number>12</number></detail>'
                '<detail type="issue"><number>3</number></detail>'
                '<extent unit="pages">45-67</extent></part></relatedItem>\n'
                "<abstract>An abstract.</abstract>\n</mods>\n</modsCollection>\n"
            ),
        )
        for fmt, path in (
            ("csljson", csl),
            ("nbib", nbib),
            ("endnote", endnote),
            ("mods", mods),
        ):
            with self.subTest(fmt=fmt):
                self.assertEqual(sniff(path), fmt)
                self.assertEqual(detect(path), fmt)
                bib = convert(path, self.work / f"{fmt}.bib").target.read_text(encoding="utf-8")
                self.assertIn("Deep Conversion", bib)
                self.assertIn("Smith", bib)
                item = self.load(convert(path, self.work / f"{fmt}.csljson").target)[0]
                self.assertIn("Deep Conversion", item["title"])
                self.assertEqual(item["DOI"], "10.1000/jf.2020")
                self.assertEqual(item["author"][0]["family"], "Smith")
                ris = convert(path, self.work / f"{fmt}.ris").target.read_text(encoding="utf-8")
                self.assertIn("TY  - ", ris)
                rows = self.load(convert(path, self.work / f"{fmt}.json").target)
                self.assertIsInstance(rows, list)
        # Round-trip between the new formats through BibTeX.
        endnote_from_nbib = convert(nbib, self.work / "roundtrip.enw").target.read_text(encoding="utf-8")
        self.assertIn("%0 ", endnote_from_nbib)
        self.assertIn("%T Deep Conversion", endnote_from_nbib)
        mods_from_csl = convert(csl, self.work / "roundtrip.mods").target.read_text(encoding="utf-8")
        self.assertIn("<modsCollection", mods_from_csl)
        self.assertIn("Deep Conversion", mods_from_csl)

    def test_bio_alignment_graph_embl(self) -> None:
        paf = self.write(
            "aln.paf",
            text="q1\t100\t10\t90\t+\tchr1\t1000\t100\t180\t80\t80\t60\ttp:A:P\n",
        )
        gfa = self.write(
            "graph.gfa",
            text=(
                "H\tVN:Z:1.0\nS\tseq1\tACGTACGT\nS\tseq2\tTTTT\n"
                "L\tseq1\t+\tseq2\t+\t0M\nP\tpath1\tseq1+,seq2+\t*\t*\n"
            ),
        )
        embl = self.write(
            "seq.embl",
            text=(
                "ID   X12345; SV 1; linear; genomic DNA; STD; UNC; 12 BP.\n"
                "AC   X12345;\nDE   Demo sequence.\nOS   Homo sapiens (human).\n"
                "SQ   Sequence 12 BP;\n     acgtacgtac gt                                 12\n//\n"
            ),
        )
        self.assertEqual(sniff(paf), "paf")
        self.assertEqual(sniff(gfa), "gfa")
        self.assertEqual(sniff(embl), "embl")
        rows = self.load(convert(paf, self.work / "aln.json").target)
        self.assertEqual(rows[0]["query"], "q1")
        self.assertEqual(rows[0]["target"], "chr1")
        self.assertEqual(rows[0]["mapq"], 60)
        self.assertEqual(rows[0]["tags"], ["tp:A:P"])
        paf_back = convert(paf, self.work / "aln.tsv").target
        self.assertIn("q1", paf_back.read_text(encoding="utf-8"))
        self.assertEqual(len(convert(self.work / "aln.tsv", self.work / "aln2.paf").target.read_text(encoding="utf-8").splitlines()), 1)

        graph = self.load(convert(gfa, self.work / "graph.json").target)
        self.assertEqual([item["name"] for item in graph["segments"]], ["seq1", "seq2"])
        self.assertEqual(graph["links"][0]["overlap"], "0M")
        fasta = convert(gfa, self.work / "graph.fasta").target.read_text(encoding="utf-8")
        self.assertIn(">seq1\nACGTACGT", fasta)
        self.assertIn(">seq2\nTTTT", fasta)
        gfa_back = convert(self.work / "graph.json", self.work / "back.gfa").target.read_text(encoding="utf-8")
        self.assertIn("S\tseq1\tACGTACGT", gfa_back)

        record = self.load(convert(embl, self.work / "seq.json").target)[0]
        self.assertEqual(record["id"], "X12345")
        self.assertEqual(record["sequence"], "ACGTACGTACGT")
        embl_fasta = convert(embl, self.work / "seq.fasta").target
        self.assertIn(">X12345", embl_fasta.read_text(encoding="utf-8"))
        embl_back = convert(embl_fasta, self.work / "back.embl").target.read_text(encoding="utf-8")
        self.assertTrue(embl_back.startswith("ID   X12345; SV 1;"))

    def test_rdf_nquads_and_turtle(self) -> None:
        nq = self.write(
            "data.nq",
            text='<http://example.org/a> <http://example.org/p> "x" <http://example.org/g> .\n',
        )
        ttl = self.write(
            "data.ttl",
            text=(
                '@prefix ex: <http://example.org/> .\n'
                "ex:alice ex:name \"Alice\" ; ex:age 30 .\n"
            ),
        )
        self.assertEqual(sniff(nq), "nquads")
        self.assertEqual(sniff(ttl), "turtle")
        quad = self.load(convert(nq, self.work / "nq.json").target)[0]
        self.assertEqual(quad["graph"], "http://example.org/g")
        nt = convert(nq, self.work / "out.nt").target.read_text(encoding="utf-8")
        self.assertEqual(
            nt.strip(),
            '<http://example.org/a> <http://example.org/p> "x" .',
        )
        triples = self.load(convert(ttl, self.work / "ttl.json").target)
        self.assertEqual(len(triples), 2)
        self.assertEqual(triples[0]["subject"], "http://example.org/alice")
        self.assertEqual(triples[0]["predicate"], "http://example.org/name")
        self.assertEqual(triples[0]["object"], "Alice")
        self.assertEqual(triples[1]["object"], "30")
        self.assertTrue(triples[1]["datatype"].endswith("#integer"))
        nt_ttl = convert(ttl, self.work / "out2.nt").target.read_text(encoding="utf-8")
        self.assertIn("<http://example.org/alice> <http://example.org/name> \"Alice\" .", nt_ttl)
        turtle_back = convert(self.work / "out2.nt", self.work / "back.ttl").target.read_text(encoding="utf-8")
        self.assertIn('"Alice"', turtle_back)
        nquads_back = convert(self.work / "out2.nt", self.work / "back.nq").target.read_text(encoding="utf-8")
        self.assertTrue(nquads_back.strip().endswith(" ."))
        csv_text = convert(ttl, self.work / "ttl.csv").target.read_text(encoding="utf-8")
        self.assertIn("http://example.org/alice", csv_text)

    def test_playlist_asx_wpl(self) -> None:
        asx = self.write(
            "list.asx",
            text=(
                '<?xml version="1.0"?>\n<asx version="3.0"><title>Demo</title>\n'
                '<entry><title>Track One</title><ref href="one.mp3"/>'
                '<duration value="00:03:30.000"/></entry>\n</asx>\n'
            ),
        )
        wpl = self.write(
            "list.wpl",
            text=(
                '<?wpl version="1.0"?>\n<wpl version="1.0"><head><title>Demo</title></head>'
                '<body><seq><media src="C:\\Music\\one.mp3" title="Track One" duration="210"/>'
                "</seq></body></wpl>\n"
            ),
        )
        self.assertEqual(sniff(asx), "asx")
        self.assertEqual(sniff(wpl), "wpl")
        entries = self.load(convert(asx, self.work / "asx.json").target)
        self.assertEqual(entries[0]["title"], "Track One")
        self.assertEqual(entries[0]["path"], "one.mp3")
        self.assertEqual(entries[0]["duration"], 210)
        entries_wpl = self.load(convert(wpl, self.work / "wpl.json").target)
        self.assertEqual(entries_wpl[0]["title"], "Track One")
        self.assertEqual(entries_wpl[0]["duration"], 210)
        asx_out = convert(asx, self.work / "out.asx").target.read_text(encoding="utf-8")
        self.assertIn("<asx", asx_out)
        self.assertIn("00:03:30.000", asx_out)
        wpl_out = convert(wpl, self.work / "out.wpl").target.read_text(encoding="utf-8")
        self.assertIn("<wpl", wpl_out)
        self.assertIn("one.mp3", wpl_out)
        self.assertIn("Track One", convert(asx, self.work / "asx.csv").target.read_text(encoding="utf-8"))

    def test_subtitle_mpl2_and_scc(self) -> None:
        mpl2 = self.write("sub.mpl2", text="[10][25]Hello|World\n")
        scc = self.write(
            "sub.scc",
            text=(
                "Scenarist_SCC V1.0\n\n"
                "00:00:01:00\t9420 9420 94ae 94ae c8c5 cccc cf80 942f 942f\n"
                "00:00:03:00\t942c 942c\n"
            ),
        )
        self.assertEqual(sniff(mpl2), "mpl2")
        self.assertEqual(sniff(scc), "scc")
        srt = convert(mpl2, self.work / "sub.srt").target.read_text(encoding="utf-8")
        self.assertIn("00:00:01,000 --> 00:00:02,500", srt)
        self.assertIn("Hello\nWorld", srt)
        vtt = convert(scc, self.work / "sub.vtt").target.read_text(encoding="utf-8")
        self.assertIn("00:00:01.000 --> 00:00:03.000", vtt)
        self.assertIn("HELLO", vtt)
        back_scc = convert(self.work / "sub.srt", self.work / "back.scc").target.read_text(encoding="utf-8")
        self.assertTrue(back_scc.startswith("Scenarist_SCC V1.0"))
        back_mpl2 = convert(self.work / "sub.srt", self.work / "back.mpl2").target.read_text(encoding="utf-8")
        self.assertEqual(back_mpl2.strip(), "[10][25]Hello|World")

    def test_new_format_aliases(self) -> None:
        for alias, canonical in (
            ("mobipocket", "mobi"), ("kindle", "mobi"), ("azw", "mobi"),
            ("kf8", "azw3"), ("applemail", "emlx"), ("abiword", "abw"),
            ("csl", "csljson"), ("medline", "nbib"), ("pubmed", "nbib"),
            ("enw", "endnote"), ("endnoteenl", "endnote"), ("modsxml", "mods"),
            ("truetype", "ttf"), ("sfnt", "ttf"), ("opentype", "otf"),
            ("webfont", "woff"), ("pairwise", "paf"), ("gfa1", "gfa"),
            ("emblflatfile", "embl"), ("nq", "nquads"), ("rdfnquads", "nquads"),
            ("ttl", "turtle"), ("rdfturtle", "turtle"),
            ("asxplaylist", "asx"), ("wplplaylist", "wpl"),
            ("scenarist", "scc"), ("cea608", "scc"), ("mpl2subtitle", "mpl2"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)

    def test_new_pairs_are_routable(self) -> None:
        for source, target in (
            ("mobi", "txt"), ("mobi", "md"), ("mobi", "json"),
            ("azw3", "txt"), ("azw3", "md"), ("azw3", "json"),
            ("emlx", "txt"), ("emlx", "md"), ("emlx", "json"),
            ("abw", "txt"), ("abw", "md"), ("abw", "json"),
            ("csljson", "bib"), ("csljson", "ris"), ("csljson", "json"),
            ("nbib", "bib"), ("nbib", "ris"), ("nbib", "csljson"), ("nbib", "endnote"),
            ("endnote", "bib"), ("endnote", "ris"), ("endnote", "mods"),
            ("mods", "bib"), ("mods", "csljson"), ("mods", "json"),
            ("ttf", "woff"), ("woff", "ttf"), ("otf", "woff"), ("woff", "otf"),
            ("ttf", "txt"), ("ttf", "md"), ("ttf", "json"),
            ("otf", "json"), ("woff", "json"), ("woff", "md"),
            ("paf", "json"), ("paf", "csv"), ("paf", "tsv"), ("json", "paf"),
            ("gfa", "fasta"), ("gfa", "json"), ("gfa", "csv"), ("json", "gfa"),
            ("embl", "fasta"), ("embl", "json"), ("embl", "csv"), ("fasta", "embl"),
            ("nquads", "ntriples"), ("nquads", "json"), ("ntriples", "nquads"),
            ("turtle", "ntriples"), ("turtle", "json"), ("turtle", "csv"),
            ("ntriples", "turtle"), ("json", "nquads"),
            ("asx", "json"), ("asx", "csv"), ("asx", "m3u"), ("json", "asx"),
            ("wpl", "json"), ("wpl", "csv"), ("wpl", "m3u"), ("json", "wpl"),
            ("mpl2", "srt"), ("mpl2", "vtt"), ("srt", "mpl2"),
            ("scc", "vtt"), ("scc", "srt"), ("srt", "scc"), ("vtt", "scc"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class LegacyExtendedFormatTests(unittest.TestCase):
    """Word/Excel/PowerPoint 97-2003, archive, font, chemistry, chess and serialization additions."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round8-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def make_cfb(self, streams: dict[str, bytes]) -> bytes:
        sector = 512
        fat_entries = [0xFFFFFFFD, 0xFFFFFFFE]
        next_sector = 2
        data = bytearray()
        entries = []
        for name, raw in streams.items():
            if len(raw) < 4096:
                raw = raw + b"\x00" * (4096 - len(raw))
            raw = raw + b"\x00" * (-len(raw) % sector)
            count = len(raw) // sector
            start = next_sector
            for index in range(count):
                fat_entries.append(
                    next_sector + 1 if index + 1 < count else 0xFFFFFFFE
                )
                next_sector += 1
            data += raw
            entries.append((name, start, len(raw)))
        while len(fat_entries) < 128:
            fat_entries.append(0xFFFFFFFF)
        header = bytearray(512)
        header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        struct.pack_into("<HHH", header, 24, 0x003E, 0x0003, 0xFFFE)
        struct.pack_into("<HH", header, 30, 9, 6)
        struct.pack_into("<I", header, 44, 1)
        struct.pack_into("<I", header, 48, 1)
        struct.pack_into("<I", header, 56, 4096)
        struct.pack_into("<I", header, 60, 0xFFFFFFFE)
        struct.pack_into("<I", header, 68, 0xFFFFFFFE)
        header[76:76 + 436] = struct.pack("<109I", 0, *([0xFFFFFFFF] * 108))

        def dir_entry(name: str, kind: int, start: int, size: int, right: int = 0xFFFFFFFF) -> bytes:
            entry = bytearray(128)
            encoded = name.encode("utf-16-le") + b"\x00\x00"
            entry[:min(len(encoded), 64)] = encoded[:64]
            struct.pack_into("<H", entry, 64, min(len(encoded), 64))
            entry[66] = kind
            entry[67] = 1
            struct.pack_into("<I", entry, 68, 0xFFFFFFFF)
            struct.pack_into("<I", entry, 72, right)
            struct.pack_into("<I", entry, 76, 0xFFFFFFFF)
            struct.pack_into("<I", entry, 116, start)
            struct.pack_into("<Q", entry, 120, size)
            return bytes(entry)

        directory = bytearray()
        directory += dir_entry("Root Entry", 5, 0xFFFFFFFE, 0, right=0xFFFFFFFF)
        # Root child pointer is patched after the directory entries are known.
        root = bytearray(dir_entry("Root Entry", 5, 0xFFFFFFFE, 0))
        struct.pack_into("<I", root, 76, 1 if entries else 0xFFFFFFFF)
        directory = bytearray(root)
        for index, (name, start, size) in enumerate(entries):
            right = index + 2 if index + 2 <= len(entries) else 0xFFFFFFFF
            directory += dir_entry(name, 2, start, size, right=right)
        while len(directory) < sector:
            directory += b"\x00" * 128
        directory = directory[:sector]
        fat_bytes = struct.pack("<128I", *fat_entries)
        return bytes(header) + fat_bytes + bytes(directory) + bytes(data)

    def make_doc(self) -> bytes:
        word = bytearray(4096)
        struct.pack_into("<H", word, 0, 0xA5EC)
        struct.pack_into("<H", word, 0x0A, 0x0200)
        text = "Hello Word\rSecond paragraph"
        encoded = text.encode("utf-16-le")
        word[0x400:0x400 + len(encoded)] = encoded
        piece_table = struct.pack("<II", 0, len(text)) + struct.pack("<HHI", 0, 0x400, 0)
        clx = b"\x02" + struct.pack("<I", len(piece_table)) + piece_table
        table = bytearray(4096)
        table[0x20:0x20 + len(clx)] = clx
        struct.pack_into("<I", word, 0x01A2, 0x20)
        struct.pack_into("<I", word, 0x01A6, len(clx))
        return self.make_cfb({"WordDocument": bytes(word), "1Table": bytes(table)})

    def make_xls(self) -> bytes:
        def record(opcode: int, payload: bytes) -> bytes:
            return struct.pack("<HH", opcode, len(payload)) + payload

        def bof(dt: int) -> bytes:
            return record(0x0809, struct.pack("<HHHHII", 0x0600, dt, 0, 0, 0, 0))

        strings = [b"Name", b"Score", b"Alice", b"Bob"]
        sst = struct.pack("<II", len(strings), len(strings))
        for value in strings:
            sst += struct.pack("<HB", len(value), 0) + value
        globals_part = bof(0x0005)
        sheet_start = (
            len(globals_part) + 4 + 8 + len("Sheet1") + len(record(0x00FC, sst)) + 4
        )
        globals_part += record(
            0x0085, struct.pack("<IHBB", sheet_start, 0, 6, 0) + b"Sheet1"
        )
        globals_part += record(0x00FC, sst)
        globals_part += record(0x000A, b"")
        sheet = bof(0x0010)
        sheet += record(0x00FD, struct.pack("<HHHI", 0, 0, 0, 0))
        sheet += record(0x00FD, struct.pack("<HHHI", 0, 1, 0, 1))
        sheet += record(0x00FD, struct.pack("<HHHI", 1, 0, 0, 2))
        sheet += record(0x0203, struct.pack("<HHH", 1, 1, 0) + struct.pack("<d", 42.0))
        sheet += record(0x00FD, struct.pack("<HHHI", 2, 0, 0, 3))
        sheet += record(0x027E, struct.pack("<HHHI", 2, 1, 0, (7 << 2) | 2))
        sheet += record(0x000A, b"")
        return self.make_cfb({"Workbook": globals_part + sheet})

    def make_ppt(self) -> bytes:
        def record(ver_inst: int, rec_type: int, payload: bytes) -> bytes:
            return struct.pack("<HHI", ver_inst, rec_type, len(payload)) + payload

        text1 = "Slide title".encode("utf-16-le")
        text2 = b"Second line"
        slide = record(0, 4000, text1) + record(0, 4008, text2)
        slide_container = record(0x000F, 1006, slide)
        document = record(0x000F, 1000, slide_container)
        return self.make_cfb({"PowerPoint Document": document})

    def build_sfnt(self, flavor: int, family: str, base: int) -> bytes:
        entries = [
            (1, family),
            (2, "Regular"),
            (4, family + " Regular"),
            (6, family.replace(" ", "") + "-Regular"),
        ]
        string_offset = 6 + len(entries) * 12
        name_data = struct.pack(">HHH", 0, len(entries), string_offset)
        payload = b""
        for name_id, value in entries:
            encoded = value.encode("utf-16-be")
            name_data += struct.pack(
                ">HHHHHH", 3, 1, 0x409, name_id, len(encoded), len(payload)
            )
            payload += encoded
        tables = [
            (b"name", name_data + payload),
            (b"head", struct.pack(">I", 0x00010000) + b"\x00" * 12 + struct.pack(">H", 1000) + b"\x00" * 32),
            (b"maxp", struct.pack(">IH", 0x5000, 42) + b"\x00" * 4),
        ]
        count = len(tables)
        offset = 12 + 16 * count
        directory = b""
        blobs = b""
        for tag, raw in tables:
            directory += tag + struct.pack(">III", 0, base + offset, len(raw))
            padded = raw + b"\x00" * (-len(raw) % 4)
            blobs += padded
            offset += len(padded)
        return struct.pack(">IHHHH", flavor, count, 0, 0, 0) + directory + blobs

    def test_legacy_office_documents(self) -> None:
        doc = self.write("legacy.doc", data=self.make_doc())
        self.assertEqual(sniff(doc), "doc")
        self.assertEqual(convert(doc, self.work / "legacy.txt").target.read_text(encoding="utf-8"),
                         "Hello Word\nSecond paragraph\n")
        doc_json = self.load(convert(doc, self.work / "legacy.json").target)
        self.assertEqual(doc_json["type"], "doc")
        self.assertEqual(doc_json["text"], "Hello Word\nSecond paragraph")

        xls = self.write("legacy.xls", data=self.make_xls())
        self.assertEqual(sniff(xls), "xls")
        self.assertEqual(convert(xls, self.work / "legacy.csv").target.read_text(encoding="utf-8"),
                         "Name,Score\nAlice,42\nBob,7\n")
        xls_json = self.load(convert(xls, self.work / "legacy-xls.json").target)
        self.assertEqual(xls_json["type"], "xls")
        self.assertEqual(xls_json["sheets"][0]["name"], "Sheet1")
        self.assertEqual(xls_json["sheets"][0]["rows"][0], ["Name", "Score"])

        ppt = self.write("legacy.ppt", data=self.make_ppt())
        self.assertEqual(sniff(ppt), "ppt")
        self.assertEqual(convert(ppt, self.work / "legacy-ppt.txt").target.read_text(encoding="utf-8"),
                         "Slide title\n\nSecond line\n")
        ppt_json = self.load(convert(ppt, self.work / "legacy-ppt.json").target)
        self.assertEqual(ppt_json["type"], "ppt")
        self.assertEqual(ppt_json["slides"], ["Slide title", "Second line"])

    def test_archive_and_compression_formats(self) -> None:
        source = self.work / "bundle"
        (source / "nested").mkdir(parents=True)
        (source / "a.txt").write_text("hello ar\n", encoding="utf-8")
        (source / "nested" / "b.bin").write_bytes(bytes(range(64)))
        for ext in ("ar", "cpio"):
            archive = self.work / f"bundle.{ext}"
            convert(source, archive)
            self.assertEqual(sniff(archive), ext)
            output = self.work / f"out-{ext}"
            convert(archive, output)
            self.assertEqual((output / "a.txt").read_text(encoding="utf-8"), "hello ar\n")
            self.assertEqual((output / "nested" / "b.bin").read_bytes(), bytes(range(64)))

        data = self.write("payload.txt", "lzma and lzip test " * 40)
        for ext in ("lzma", "lzip"):
            packed = self.work / f"payload.{ext}"
            convert(data, packed)
            self.assertEqual(sniff(packed), ext)
            restored = self.work / f"restored-{ext}.txt"
            convert(packed, restored)
            self.assertEqual(restored.read_bytes(), data.read_bytes())

    def test_font_collection_and_bdf(self) -> None:
        offset1 = 20
        first = self.build_sfnt(0x00010000, "Demo Sans", offset1)
        offset2 = offset1 + len(first)
        second = self.build_sfnt(0x4F54544F, "Demo CFF", offset2)
        ttc = (
            b"ttcf" + struct.pack(">II", 0x00010000, 2)
            + struct.pack(">II", offset1, offset2) + first + second
        )
        path = self.write("collection.ttc", data=ttc)
        self.assertEqual(sniff(path), "ttc")
        info = self.load(convert(path, self.work / "collection.json").target)
        self.assertEqual(info["family"], "Demo Sans")
        self.assertEqual(info["collection_size"], 2)
        self.assertEqual(info["font_index"], 0)
        self.assertEqual(info["outline"], "truetype")
        second_info = self.load(
            convert(path, self.work / "collection-1.json", options={"index": "1"}).target
        )
        self.assertEqual(second_info["family"], "Demo CFF")
        self.assertEqual(second_info["font_index"], 1)
        self.assertEqual(second_info["outline"], "opentype-cff")
        ttf = convert(path, self.work / "extracted.ttf").target
        self.assertEqual(ttf.read_bytes()[:4], b"\x00\x01\x00\x00")
        otf = convert(path, self.work / "extracted.otf", options={"index": "1"}).target
        self.assertEqual(otf.read_bytes()[:4], b"OTTO")

        bdf_text = (
            "STARTFONT 2.1\n"
            "FONT -demo-medium-r-normal--12-120-75-75-c-60-iso8859-1\n"
            "SIZE 12 75 75\n"
            "FONTBOUNDINGBOX 6 12 0 -2\n"
            "CHARS 1\n"
            "STARTCHAR A\n"
            "ENCODING 65\n"
            "DWIDTH 6 0\n"
            "BBX 6 12 0 -2\n"
            "BITMAP\n"
            "70\n"
            "88\n"
            "ENDCHAR\n"
            "ENDFONT\n"
        )
        bdf = self.write("demo.bdf", bdf_text)
        self.assertEqual(sniff(bdf), "bdf")
        glyphs = self.load(convert(bdf, self.work / "demo.json").target)
        self.assertEqual(glyphs["font"], "-demo-medium-r-normal--12-120-75-75-c-60-iso8859-1")
        self.assertEqual(glyphs["size"], [12, 75, 75])
        self.assertEqual(glyphs["chars"][0]["encoding"], 65)
        self.assertEqual(glyphs["chars"][0]["rows"], ["70", "88"])
        text = convert(bdf, self.work / "demo.txt").target.read_text(encoding="utf-8")
        self.assertIn("Glyphs: 1", text)
        markdown = convert(bdf, self.work / "demo.md").target.read_text(encoding="utf-8")
        self.assertTrue(markdown.startswith("# -demo-medium-r-normal"))

    def test_chemistry_mol_and_pdbqt(self) -> None:
        mol_text = (
            "Demo molecule\n"
            "  convert-anything\n"
            "\n"
            "  2  1  0  0  0  0  0  0  0  0999 V2000\n"
            "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
            "    1.5000    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0\n"
            "  1  2  1  0  0  0  0\n"
            "M  END\n"
        )
        mol = self.write("molecule.mol", mol_text)
        self.assertEqual(sniff(mol), "mol")
        molecules = self.load(convert(mol, self.work / "molecule.json").target)
        self.assertEqual(len(molecules), 1)
        self.assertEqual(molecules[0]["title"], "Demo molecule")
        self.assertEqual([atom["element"] for atom in molecules[0]["atoms"]], ["C", "O"])
        self.assertEqual(molecules[0]["bonds"][0]["order"], 1)
        sdf = convert(mol, self.work / "molecule.sdf").target.read_text(encoding="utf-8")
        self.assertTrue(sdf.endswith("$$$$\n"))
        back_mol = convert(self.work / "molecule.sdf", self.work / "molecule-2.mol").target.read_text(encoding="utf-8")
        self.assertIn("M  END", back_mol)
        self.assertNotIn("$$$$", back_mol)
        csv_text = convert(mol, self.work / "molecule.csv").target.read_text(encoding="utf-8")
        self.assertIn("kind", csv_text)
        self.assertIn("atom,C", csv_text)

        pdbqt_text = (
            "ROOT\n"
            "ATOM      1  C1  LIG     1      -1.234   1.234   0.000  1.00  0.00     0.000 C \n"
            "ATOM      2  O1  LIG     1       0.500  -0.500   1.000  1.00  0.00    -0.250 OA\n"
            "ENDROOT\n"
            "TORSDOF 0\n"
        )
        pdbqt = self.write("ligand.pdbqt", pdbqt_text)
        self.assertEqual(sniff(pdbqt), "pdbqt")
        atoms = self.load(convert(pdbqt, self.work / "ligand.json").target)
        self.assertEqual(len(atoms), 2)
        self.assertEqual(atoms[0]["x"], -1.234)
        self.assertEqual(atoms[0]["atom_type"], "C")
        self.assertEqual(atoms[1]["atom_type"], "OA")
        self.assertEqual(atoms[1]["charge"], -0.25)
        roundtrip = convert(pdbqt, self.work / "ligand-2.pdbqt").target.read_text(encoding="utf-8")
        self.assertIn("ROOT", roundtrip)
        self.assertIn("TORSDOF 0", roundtrip)

    def test_chess_fen_and_epd(self) -> None:
        start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        fen = self.write("start.fen", start + "\n")
        self.assertEqual(sniff(fen), "fen")
        position = self.load(convert(fen, self.work / "position.json").target)
        self.assertEqual(position["fen"], start)
        self.assertEqual(position["active_color"], "w")
        self.assertEqual(position["castling"], "KQkq")
        self.assertEqual(position["halfmove_clock"], 0)
        self.assertEqual(position["fullmove_number"], 1)
        csv_path = convert(fen, self.work / "position.csv").target
        self.assertIn("active_color", csv_path.read_text(encoding="utf-8"))
        back = convert(csv_path, self.work / "position-2.fen").target.read_text(encoding="utf-8")
        self.assertEqual(back.strip(), start)

        epd = self.write(
            "start.epd",
            start.rsplit(" ", 2)[0] + ' hmvc 0; fmvn 1; id "start";\n',
        )
        self.assertEqual(sniff(epd), "epd")
        records = self.load(convert(epd, self.work / "epd.json").target)
        self.assertEqual(records[0]["fen"], start)
        self.assertEqual(records[0].get("id"), "start")
        converted = convert(epd, self.work / "epd.fen").target.read_text(encoding="utf-8")
        self.assertEqual(converted.strip(), start)
        epd_out = convert(epd, self.work / "epd-2.epd").target.read_text(encoding="utf-8")
        self.assertIn("hmvc 0; fmvn 1;", epd_out)
        self.assertIn('id "start";', epd_out)

    def test_serialization_json5_hjson_ubjson(self) -> None:
        json5 = self.write(
            "config.json5",
            "{\n"
            "  // comment\n"
            "  unquoted: 'single quoted',\n"
            "  trailing: [1, 2, 3,],\n"
            "  hex: 0xFF,\n"
            "  half: .5,\n"
            "  signed: +2,\n"
            "  nested: {a: true, b: null,},\n"
            "}\n",
        )
        self.assertEqual(sniff(json5), "json5")
        parsed = self.load(convert(json5, self.work / "config.json").target)
        self.assertEqual(parsed["unquoted"], "single quoted")
        self.assertEqual(parsed["trailing"], [1, 2, 3])
        self.assertEqual(parsed["hex"], 255)
        self.assertEqual(parsed["half"], 0.5)
        self.assertEqual(parsed["signed"], 2)
        self.assertEqual(parsed["nested"], {"a": True, "b": None})
        json5_back = convert(self.work / "config.json", self.work / "config-2.json5").target
        self.assertEqual(self.load(convert(json5_back, self.work / "config-3.json").target), parsed)

        hjson = self.write(
            "settings.hjson",
            "# Hjson example\n"
            "{\n"
            "  name: convert-anything\n"
            "  version: 2\n"
            "  enabled: true\n"
            "  ratio: 1.5\n"
            "  nothing: null\n"
            '  tags: [alpha, beta, "gamma"]\n'
            "  nested: {\n"
            "    url: https://example.com/path\n"
            "    multiline: '''\n"
            "      line one\n"
            "      line two\n"
            "    '''\n"
            "  }\n"
            "}\n",
        )
        self.assertEqual(sniff(hjson), "hjson")
        settings = self.load(convert(hjson, self.work / "settings.json").target)
        self.assertEqual(settings["name"], "convert-anything")
        self.assertEqual(settings["version"], 2)
        self.assertEqual(settings["tags"], ["alpha", "beta", "gamma"])
        self.assertEqual(settings["nested"]["multiline"], "line one\nline two")
        hjson_back = convert(self.work / "settings.json", self.work / "settings-2.hjson").target
        self.assertEqual(
            self.load(convert(hjson_back, self.work / "settings-3.json").target), settings
        )

        payload = {"name": "demo", "count": 3, "items": [1, True, None, "x"], "nested": {"pi": 3.5}}
        json_path = self.write("payload.json", json.dumps(payload))
        ubjson = self.work / "payload.ubjson"
        convert(json_path, ubjson)
        self.assertEqual(sniff(ubjson), "ubjson")
        self.assertTrue(ubjson.read_bytes().startswith(b"{#"))
        self.assertEqual(self.load(convert(ubjson, self.work / "payload-2.json").target), payload)
        typed = self.write("typed.ubjson", data=b"[$i#i\x03\x01\x02\x03")
        self.assertEqual(self.load(convert(typed, self.work / "typed.json").target), [1, 2, 3])

    def test_mesh_3mf_and_gltf(self) -> None:
        obj = self.write(
            "mesh.obj",
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\n",
        )
        three_mf = self.work / "mesh.3mf"
        convert(obj, three_mf)
        self.assertEqual(sniff(three_mf), "3mf")
        mesh = self.load(convert(three_mf, self.work / "mesh.json").target)
        self.assertEqual(len(mesh["vertices"]), 4)
        self.assertEqual(len(mesh["faces"]), 2)
        self.assertEqual(mesh["faces"][0], [0, 1, 2])
        back_obj = convert(three_mf, self.work / "mesh-from-3mf.obj").target.read_text(encoding="utf-8")
        self.assertEqual(back_obj.count("\nv "), 4)
        self.assertEqual(back_obj.count("\nf "), 2)

        gltf = self.work / "mesh.gltf"
        convert(obj, gltf)
        self.assertEqual(sniff(gltf), "gltf")
        gltf_mesh = self.load(convert(gltf, self.work / "mesh-from-gltf.json").target)
        self.assertEqual(len(gltf_mesh["vertices"]), 4)
        self.assertEqual(len(gltf_mesh["faces"]), 2)
        self.assertEqual(gltf_mesh["vertices"][1], [1.0, 0.0, 0.0])
        gltf_to_3mf = self.work / "mesh-from-gltf.3mf"
        convert(gltf, gltf_to_3mf)
        self.assertEqual(sniff(gltf_to_3mf), "3mf")

    def test_smil_playlist_and_usf_subtitles(self) -> None:
        smil = self.write(
            "playlist.smil",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<smil xmlns="http://www.w3.org/ns/SMIL">\n'
            "  <body><seq>\n"
            '    <audio src="track1.mp3" title="First" dur="3:20"/>\n'
            '    <video src="clip.mp4" dur="12.5s"/>\n'
            '    <ref src="extra.ogg" dur="500ms"/>\n'
            "  </seq></body>\n"
            "</smil>\n",
        )
        self.assertEqual(sniff(smil), "smil")
        entries = self.load(convert(smil, self.work / "playlist.json").target)
        self.assertEqual([entry["duration"] for entry in entries], [200, 12.5, 0.5])
        self.assertEqual(entries[0]["title"], "First")
        self.assertEqual(entries[1]["path"], "clip.mp4")
        smil_back = convert(smil, self.work / "playlist-2.smil").target
        self.assertEqual(
            self.load(convert(smil_back, self.work / "playlist-2.json").target), entries
        )

        srt = self.write(
            "captions.srt",
            "1\n00:00:01,000 --> 00:00:02,500\nHello & <world>\nSecond line\n",
        )
        usf = self.work / "captions.usf"
        convert(srt, usf)
        self.assertEqual(sniff(usf), "usf")
        usf_text = usf.read_text(encoding="utf-8")
        self.assertIn('Start="00:00:01.000"', usf_text)
        self.assertIn("Hello &amp; &lt;world&gt;", usf_text)
        back_srt = convert(usf, self.work / "captions-2.srt").target.read_text(encoding="utf-8")
        self.assertIn("00:00:01,000 --> 00:00:02,500", back_srt)
        self.assertIn("Hello & <world>", back_srt)
        self.assertIn("Second line", back_srt)

    def test_round8_aliases_and_routes(self) -> None:
        for alias, canonical in (
            ("word97", "doc"), ("msword", "doc"), ("excel97", "xls"),
            ("powerpoint97", "ppt"), ("unixar", "ar"), ("newc", "cpio"),
            ("lzmaalone", "lzma"), ("lz", "lzip"), ("ttcollection", "ttc"),
            ("bitmapfont", "bdf"), ("molfile", "mol"), ("autodock", "pdbqt"),
            ("forsythedwards", "fen"), ("extendedposition", "epd"),
            ("json5file", "json5"), ("humanjson", "hjson"), ("ubj", "ubjson"),
            ("threemf", "3mf"), ("gltf2", "gltf"), ("smilplaylist", "smil"),
            ("universalsubtitle", "usf"), ("usfsubtitle", "usf"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)
        for source, target in (
            ("doc", "txt"), ("doc", "md"), ("doc", "json"),
            ("xls", "csv"), ("xls", "json"), ("ppt", "txt"), ("ppt", "json"),
            ("dir", "ar"), ("ar", "dir"), ("dir", "cpio"), ("cpio", "dir"),
            ("txt", "lzma"), ("lzma", "txt"), ("txt", "lzip"), ("lzip", "txt"),
            ("ttc", "ttf"), ("ttc", "otf"), ("ttc", "json"),
            ("bdf", "json"), ("bdf", "txt"), ("bdf", "md"),
            ("mol", "sdf"), ("mol", "json"), ("sdf", "mol"),
            ("pdbqt", "json"), ("pdbqt", "csv"), ("json", "pdbqt"),
            ("fen", "json"), ("json", "fen"), ("epd", "fen"), ("epd", "json"), ("fen", "epd"),
            ("json5", "json"), ("json", "json5"), ("hjson", "json"), ("json", "hjson"),
            ("ubjson", "json"), ("json", "ubjson"),
            ("3mf", "obj"), ("obj", "3mf"), ("3mf", "json"),
            ("gltf", "obj"), ("obj", "gltf"), ("gltf", "json"), ("json", "gltf"),
            ("gltf", "3mf"), ("stl", "gltf"),
            ("smil", "json"), ("json", "smil"), ("smil", "m3u"),
            ("usf", "srt"), ("srt", "usf"), ("usf", "vtt"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundNineFormatTests(unittest.TestCase):
    """XPM/PSD, MP2/AU/MPG, compress .Z/Debian packages, ODF templates/graphics, MicroDVD, TAP, COLLADA/AMF, IGC, KDL, logrotate and AFM."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round9-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_xpm_and_psd_images(self) -> None:
        from PIL import Image

        xpm = self.write(
            "pixel.xpm",
            '/* XPM */\nstatic char *dummy[]={\n"2 2 2 1",\n'
            '"a c #FF0000",\n"b c #0000FF",\n"ab",\n"ba"};\n',
        )
        self.assertEqual(sniff(xpm), "xpm")
        png = convert(xpm, self.work / "pixel.png").target
        with Image.open(png) as image:
            self.assertEqual(image.size, (2, 2))
            self.assertEqual(image.convert("RGB").getpixel((0, 0)), (255, 0, 0))
            self.assertEqual(image.convert("RGB").getpixel((1, 1)), (255, 0, 0))

        psd_bytes = b"8BPS" + struct.pack(">H", 1) + b"\x00" * 6
        psd_bytes += struct.pack(">HIIHH", 3, 1, 1, 8, 3)
        psd_bytes += struct.pack(">I", 0) * 3 + struct.pack(">H", 0) + bytes([0, 255, 0])
        psd = self.write("pixel.psd", data=psd_bytes)
        self.assertEqual(sniff(psd), "psd")
        png_from_psd = convert(psd, self.work / "psd.png").target
        with Image.open(png_from_psd) as image:
            self.assertEqual(image.size, (1, 1))
            self.assertEqual(image.convert("RGB").getpixel((0, 0)), (0, 255, 0))
        self.assertTrue(find_route("xpm", "png"))
        self.assertTrue(find_route("psd", "jpg"))

    def test_audio_mp2_au_and_video_mpg(self) -> None:
        import math
        import shutil
        import wave

        self.assertTrue(find_route("wav", "mp2"))
        self.assertTrue(find_route("mp2", "wav"))
        self.assertTrue(find_route("wav", "au"))
        self.assertTrue(find_route("au", "wav"))
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is not available")
        wav = self.work / "tone.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            frames = bytearray()
            for index in range(800):
                sample = int(8000 * math.sin(2 * math.pi * 440 * index / 8000))
                frames += struct.pack("<h", sample)
            handle.writeframes(bytes(frames))
        mp2 = convert(wav, self.work / "tone.mp2").target
        self.assertGreater(mp2.stat().st_size, 0)
        au = convert(wav, self.work / "tone.au").target
        self.assertGreater(au.stat().st_size, 0)
        self.assertEqual(sniff(au), "au")
        back = convert(au, self.work / "tone-back.wav").target
        self.assertGreater(back.stat().st_size, 0)

        self.assertTrue(find_route("mp4", "mpg"))
        self.assertTrue(find_route("mpg", "mp4"))
        if not (_ffmpeg_has_encoder("mpeg2video") and _ffmpeg_has_encoder("mp2")):
            self.skipTest("ffmpeg lacks mpeg2video/mp2 encoders")
        from PIL import Image

        frame = self.work / "frame.png"
        Image.new("RGB", (32, 32), "navy").save(frame)
        mpg = convert(frame, self.work / "clip.mpg").target
        self.assertGreater(mpg.stat().st_size, 0)
        self.assertEqual(sniff(mpg), "mpg")
        rendered = convert(mpg, self.work / "rendered.png").target
        with Image.open(rendered) as image:
            self.assertEqual(image.size, (32, 32))

    def test_compress_z_and_deb_package(self) -> None:
        import io
        import tarfile

        source = self.write("notes.txt", "compress me " * 120)
        archive = convert(source, self.work / "notes.txt.z").target
        self.assertTrue(archive.read_bytes().startswith(b"\x1f\x9d"))
        self.assertEqual(sniff(archive), "z")
        restored = convert(archive, self.work / "restored.txt").target
        self.assertEqual(restored.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))

        def ar_member(name: str, body: bytes) -> bytes:
            header = (
                f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(body):<10}`\n"
            ).encode("ascii")
            padding = b"\n" if len(body) % 2 else b""
            return header + body + padding

        def tar_gz(name: str, content: str) -> bytes:
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w:gz") as handle:
                info = tarfile.TarInfo(name)
                raw = content.encode("utf-8")
                info.size = len(raw)
                handle.addfile(info, io.BytesIO(raw))
            return buffer.getvalue()

        deb = self.write(
            "demo.deb",
            data=(
                b"!<arch>\n"
                + ar_member("debian-binary", b"2.0\n")
                + ar_member(
                    "control.tar.gz",
                    tar_gz(
                        "./control",
                        "Package: demo\nVersion: 1.0\nArchitecture: all\n"
                        "Description: Demo package\n",
                    ),
                )
                + ar_member("data.tar.gz", tar_gz("./usr/share/demo.txt", "demo\n"))
            ),
        )
        self.assertEqual(sniff(deb), "deb")
        info = self.load(convert(deb, self.work / "demo.json").target)
        self.assertEqual(info["package"]["Package"], "demo")
        self.assertEqual(info["package"]["Version"], "1.0")
        self.assertTrue(any(member["name"].endswith("demo.txt") for member in info["data_members"]))
        report = convert(deb, self.work / "demo.md").target.read_text(encoding="utf-8")
        self.assertIn("Debian package", report)
        self.assertIn("demo", report)

    def test_odf_graphics_and_templates(self) -> None:
        import zipfile

        content = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0">'
            '<office:body><office:drawing><draw:page draw:name="page1">'
            "<text:p>Drawing hello</text:p></draw:page></office:drawing></office:body>"
            "</office:document-content>"
        )
        for name, mime in (
            ("demo.odg", "application/vnd.oasis.opendocument.graphics"),
            ("demo.ott", "application/vnd.oasis.opendocument.text-template"),
            ("demo.otp", "application/vnd.oasis.opendocument.presentation-template"),
        ):
            path = self.work / name
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("mimetype", mime)
                archive.writestr("content.xml", content)
            text = convert(path, self.work / (name + ".txt")).target.read_text(encoding="utf-8")
            self.assertIn("Drawing hello", text)

        spreadsheet = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
            "<office:body><office:spreadsheet><table:table table:name=\"Sheet1\">"
            '<table:table-row><table:table-cell office:value-type="string"><text:p>Name</text:p></table:table-cell>'
            '<table:table-cell office:value-type="string"><text:p>Score</text:p></table:table-cell></table:table-row>'
            '<table:table-row><table:table-cell office:value-type="string"><text:p>Ada</text:p></table:table-cell>'
            '<table:table-cell office:value-type="float" office:value="10"><text:p>10</text:p></table:table-cell>'
            "</table:table-row></table:table></office:spreadsheet></office:body></office:document-content>"
        )
        ots = self.work / "demo.ots"
        with zipfile.ZipFile(ots, "w") as archive:
            archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet-template")
            archive.writestr("content.xml", spreadsheet)
        table = convert(ots, self.work / "demo.csv").target.read_text(encoding="utf-8")
        self.assertIn("Name,Score", table)
        self.assertIn("Ada,10", table)

        fodg = self.write(
            "flat.fodg",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'office:mimetype="application/vnd.oasis.opendocument.graphics">'
            '<office:body><office:drawing><draw:page draw:name="page1">'
            "<text:p>Flat drawing text</text:p></draw:page></office:drawing></office:body>"
            "</office:document>",
        )
        self.assertEqual(sniff(fodg), "fodg")
        self.assertIn("Flat drawing text", convert(fodg, self.work / "fodg.txt").target.read_text(encoding="utf-8"))
        for source, target in (
            ("odg", "txt"), ("odg", "md"), ("fodg", "txt"),
            ("ott", "txt"), ("ots", "csv"), ("otp", "txt"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))

    def test_microdvd_subtitles(self) -> None:
        microdvd = self.write(
            "captions.microdvd",
            "{1}{1}25.000\n{25}{50}Hello|World\n{75}{100}{Y:i}Italic line\n",
        )
        self.assertEqual(sniff(microdvd), "microdvd")
        srt = convert(microdvd, self.work / "captions.srt").target.read_text(encoding="utf-8")
        self.assertIn("00:00:01,000 --> 00:00:02,000", srt)
        self.assertIn("Hello\nWorld", srt)
        self.assertIn("Italic line", srt)
        back = convert(self.work / "captions.srt", self.work / "captions-2.microdvd").target.read_text(encoding="utf-8")
        self.assertIn("{1}{1}25.000", back)
        self.assertIn("{25}{50}Hello|World", back)
        self.assertTrue(find_route("microdvd", "srt"))
        self.assertTrue(find_route("srt", "microdvd"))

    def test_tap_results(self) -> None:
        tap = self.write(
            "results.tap",
            "TAP version 13\n1..3\nok 1 - first test\n"
            "not ok 2 - second test # TODO fix later\n"
            "  ---\n  message: expected 1\n  severity: high\n  ...\n"
            "ok 3 - skipped test # SKIP not implemented\n",
        )
        self.assertEqual(sniff(tap), "tap")
        document = self.load(convert(tap, self.work / "results.json").target)
        self.assertEqual(document["version"], 13)
        self.assertEqual(document["plan"]["end"], 3)
        self.assertEqual(len(document["tests"]), 3)
        self.assertTrue(document["tests"][0]["ok"])
        self.assertFalse(document["tests"][1]["ok"])
        self.assertTrue(document["tests"][1]["todo"])
        self.assertEqual(document["tests"][1]["diagnostics"]["message"], "expected 1")
        self.assertTrue(document["tests"][2]["skip"])
        markdown = convert(tap, self.work / "results.md").target.read_text(encoding="utf-8")
        self.assertIn("not ok", markdown)
        self.assertIn("TODO: fix later", markdown)
        csv_path = convert(tap, self.work / "results.csv").target
        rebuilt = convert(csv_path, self.work / "rebuilt.tap").target.read_text(encoding="utf-8")
        self.assertIn("not ok 2 - second test # TODO fix later", rebuilt)
        self.assertIn("ok 3 - skipped test # SKIP not implemented", rebuilt)
        self.assertTrue(find_route("tap", "json"))
        self.assertTrue(find_route("json", "tap"))

    def test_collada_and_amf_meshes(self) -> None:
        dae = self.write(
            "triangle.dae",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">'
            "<library_geometries><geometry id=\"tri\" name=\"tri\"><mesh>"
            '<source id="positions">'
            '<float_array id="positions-array" count="9">0 0 0 1 0 0 0 1 0</float_array>'
            '<technique_common><accessor source="#positions-array" count="3" stride="3">'
            '<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>'
            "</accessor></technique_common></source>"
            '<vertices id="verts"><input semantic="POSITION" source="#positions"/></vertices>'
            '<triangles count="1"><input semantic="VERTEX" source="#verts" offset="0"/>'
            "<p>0 1 2</p></triangles>"
            "</mesh></geometry></library_geometries></COLLADA>",
        )
        self.assertEqual(sniff(dae), "dae")
        mesh = self.load(convert(dae, self.work / "dae.json").target)
        self.assertEqual(len(mesh["vertices"]), 3)
        self.assertEqual(mesh["faces"], [[0, 1, 2]])
        obj_text = convert(dae, self.work / "dae.obj").target.read_text(encoding="utf-8")
        self.assertIn("v 0 0 0", obj_text)
        self.assertIn("f 1 2 3", obj_text)
        obj = self.write("square.obj", "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        dae_back = convert(obj, self.work / "square.dae").target
        self.assertIn("<COLLADA", dae_back.read_text(encoding="utf-8"))

        amf = self.write(
            "triangle.amf",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<amf unit="millimeter" version="1.1"><object id="0"><mesh><vertices>'
            "<vertex><coordinates><x>0</x><y>0</y><z>0</z></coordinates></vertex>"
            "<vertex><coordinates><x>1</x><y>0</y><z>0</z></coordinates></vertex>"
            "<vertex><coordinates><x>0</x><y>1</y><z>0</z></coordinates></vertex>"
            "</vertices><volume><triangle><v1>0</v1><v2>1</v2><v3>2</v3></triangle>"
            "</volume></mesh></object></amf>",
        )
        self.assertEqual(sniff(amf), "amf")
        stl = convert(amf, self.work / "amf.stl").target.read_text(encoding="utf-8")
        self.assertIn("facet normal", stl)
        amf_back = convert(obj, self.work / "square.amf").target.read_text(encoding="utf-8")
        self.assertIn("<triangle>", amf_back)
        self.assertTrue(find_route("dae", "obj"))
        self.assertTrue(find_route("obj", "dae"))
        self.assertTrue(find_route("amf", "stl"))
        self.assertTrue(find_route("obj", "amf"))

    def test_igc_flight_log(self) -> None:
        igc = self.write(
            "flight.igc",
            "AXXX123\nHFDTE010524\nHFPLTPILOTINCHARGE:Jane Doe\n"
            "HFGTYGLIDERTYPE:ASK 21\nHFGIDGLIDERID:D-1234\nHFTZNTIMEZONE:+0200\n"
            "B1200005207123N01322123EA0100001200\n"
            "B1200055207133N01322223EA0101001250\n"
            "C0105241200001205005207123N01322123E\n",
        )
        self.assertEqual(sniff(igc), "igc")
        document = self.load(convert(igc, self.work / "flight.json").target)
        self.assertEqual(document["manufacturer"], "XXX")
        self.assertEqual(document["serial"], "123")
        self.assertEqual(document["headers"]["pilot"], "Jane Doe")
        self.assertEqual(document["headers"]["date"], "2024-05-01")
        self.assertEqual(document["headers"]["timezone"], "+0200")
        self.assertEqual(len(document["fixes"]), 2)
        self.assertAlmostEqual(document["fixes"][0]["lat"], 52.1187167, places=4)
        self.assertEqual(document["fixes"][0]["gps_altitude"], 1200)
        self.assertTrue(document["fixes"][0]["valid"])
        gpx = convert(igc, self.work / "flight.gpx").target.read_text(encoding="utf-8")
        self.assertIn('<trkpt lat="52.1187167" lon="13.3687167">', gpx)
        self.assertIn("<time>2024-05-01T12:00:00+02:00</time>", gpx)
        kml = convert(igc, self.work / "flight.kml").target.read_text(encoding="utf-8")
        self.assertIn("<coordinates>", kml)
        self.assertIn("Jane Doe", kml)
        rebuilt = convert(self.work / "flight.json", self.work / "flight-2.igc").target.read_text(encoding="utf-8")
        self.assertIn("B1200005207123N01322123EA0100001200", rebuilt)
        self.assertIn("HFPLTPILOTINCHARGE:Jane Doe", rebuilt)
        self.assertTrue(find_route("igc", "gpx"))
        self.assertTrue(find_route("igc", "kml"))
        self.assertTrue(find_route("json", "igc"))

    def test_kdl_document(self) -> None:
        kdl = self.write(
            "config.kdl",
            "// configuration\n"
            "/* block comment */\n"
            'package name="app" version="1.2" {\n'
            '    /- ignored "commented out"\n'
            "    dependencies {\n"
            '        "foo" ">=1.0"\n'
            "    }\n"
            "    enabled true\n"
            "    retries 3\n"
            "    ratio 1.5\n"
            '    raw r#"C:\\path\\to\\file"#\n'
            '    note """\n'
            "        line one\n"
            "        line two\n"
            '    """\n'
            "}\n",
        )
        self.assertEqual(sniff(kdl), "kdl")
        document = self.load(convert(kdl, self.work / "config.json").target)
        node = document["nodes"][0]
        self.assertEqual(node["name"], "package")
        self.assertEqual(node["properties"], {"name": "app", "version": "1.2"})
        child_names = [child["name"] for child in node["children"]]
        self.assertNotIn("ignored", child_names)
        self.assertIn("dependencies", child_names)
        self.assertIn("enabled", child_names)
        by_name = {child["name"]: child for child in node["children"]}
        self.assertEqual(by_name["enabled"]["args"], [True])
        self.assertEqual(by_name["retries"]["args"], [3])
        self.assertEqual(by_name["ratio"]["args"], [1.5])
        self.assertEqual(by_name["raw"]["args"], ["C:\\path\\to\\file"])
        self.assertIn("line one", by_name["note"]["args"][0])
        rebuilt = convert(self.work / "config.json", self.work / "config-2.kdl").target
        self.assertIn("package name=\"app\" version=\"1.2\" {", rebuilt.read_text(encoding="utf-8"))
        self.assertEqual(self.load(convert(rebuilt, self.work / "config-3.json").target), document)
        self.assertTrue(find_route("kdl", "json"))
        self.assertTrue(find_route("json", "kdl"))

    def test_logrotate_config(self) -> None:
        config = self.write(
            "logrotate.conf",
            "weekly\nrotate 4\ncreate 0640 root adm\ninclude /etc/logrotate.d\n\n"
            "/var/log/syslog\n/var/log/mail.log {\n"
            "    rotate 7\n    daily\n    missingok\n    notifempty\n"
            "    delaycompress\n    compress\n"
            "    postrotate\n        /usr/lib/rsyslog/rsyslog-rotate\n    endscript\n}\n",
        )
        self.assertEqual(sniff(config), "logrotate")
        document = self.load(convert(config, self.work / "logrotate.json").target)
        self.assertTrue(document["global"]["weekly"])
        self.assertEqual(document["global"]["rotate"], 4)
        self.assertEqual(document["global"]["create"], "0640 root adm")
        self.assertEqual(len(document["blocks"]), 1)
        block = document["blocks"][0]
        self.assertEqual(block["paths"], ["/var/log/syslog", "/var/log/mail.log"])
        self.assertEqual(block["directives"]["rotate"], 7)
        self.assertTrue(block["directives"]["compress"])
        self.assertIn("rsyslog-rotate", block["scripts"]["postrotate"])
        rebuilt = convert(self.work / "logrotate.json", self.work / "logrotate-2.logrotate").target
        text = rebuilt.read_text(encoding="utf-8")
        self.assertIn("/var/log/syslog /var/log/mail.log {", text)
        self.assertIn("    postrotate", text)
        self.assertIn("        /usr/lib/rsyslog/rsyslog-rotate", text)
        csv_path = convert(config, self.work / "logrotate.csv").target
        csv_back = convert(csv_path, self.work / "logrotate-3.logrotate").target.read_text(encoding="utf-8")
        self.assertIn("postrotate", csv_back)
        self.assertIn("rotate 7", csv_back)
        self.assertTrue(find_route("logrotate", "json"))
        self.assertTrue(find_route("json", "logrotate"))

    def test_afm_font_metrics(self) -> None:
        afm = self.write(
            "font.afm",
            "StartFontMetrics 4.1\nFontName Helvetica\nFullName Helvetica\n"
            "FamilyName Helvetica\nWeight Regular\nItalicAngle 0\n"
            "FontBBox -166 -225 1000 931\nVersion 1.0\n"
            "EncodingScheme AdobeStandardEncoding\nCapHeight 718\nXHeight 523\n"
            "Ascender 718\nDescender -207\nStartCharMetrics 2\n"
            "C 65 ; WX 667 ; N A ; B 14 0 654 718 ;\n"
            "C 86 ; WX 667 ; N V ; B 14 0 654 718 ;\n"
            "EndCharMetrics\nStartKernPairs 1\nKPX A V -80\nEndKernPairs\nEndFontMetrics\n",
        )
        self.assertEqual(sniff(afm), "afm")
        document = self.load(convert(afm, self.work / "font.json").target)
        self.assertEqual(document["font_name"], "Helvetica")
        self.assertEqual(document["cap_height"], 718)
        self.assertEqual(document["char_count"], 2)
        self.assertEqual(document["chars"][0], {"code": 65, "name": "A", "width": 667, "bbox": [14.0, 0.0, 654.0, 718.0]})
        self.assertEqual(document["kern_pairs"], [{"left": "A", "right": "V", "x": -80.0}])
        text = convert(afm, self.work / "font.txt").target.read_text(encoding="utf-8")
        self.assertIn("Font name: Helvetica", text)
        self.assertIn("Glyph metrics: 2", text)
        markdown = convert(afm, self.work / "font.md").target.read_text(encoding="utf-8")
        self.assertIn("| 65 | A | 667 |", markdown)
        self.assertTrue(find_route("afm", "json"))

    def test_round9_aliases_and_routes(self) -> None:
        import shutil

        for alias, canonical in (
            ("mvd", "microdvd"), ("microdvdsub", "microdvd"),
            ("collada", "dae"), ("colladaxml", "dae"),
            ("amfxml", "amf"), ("snd", "au"), ("sunaudio", "au"),
            ("mpegps", "mpg"), ("mpegvideo", "mpg"),
            ("photoshop", "psd"), ("xpixmap", "xpm"),
            ("debian", "deb"), ("unixcompress", "z"),
            ("opendocumentgraphics", "odg"), ("flatodg", "fodg"),
            ("odttemplate", "ott"), ("odstemplate", "ots"), ("odptemplate", "otp"),
            ("testanything", "tap"), ("kdlfile", "kdl"),
            ("flightlog", "igc"), ("logrotateconf", "logrotate"),
            ("adobefontmetrics", "afm"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize(alias), canonical)
        for source, target in (
            ("xpm", "png"), ("psd", "png"), ("psd", "jpg"),
            ("wav", "mp2"), ("mp2", "wav"), ("wav", "au"), ("au", "wav"),
            ("txt", "z"), ("z", "txt"), ("deb", "json"), ("deb", "md"), ("deb", "txt"),
            ("odg", "txt"), ("odg", "md"), ("fodg", "txt"),
            ("ott", "txt"), ("ots", "csv"), ("otp", "txt"),
            ("microdvd", "srt"), ("srt", "microdvd"),
            ("tap", "json"), ("json", "tap"), ("tap", "csv"), ("tap", "md"),
            ("dae", "obj"), ("obj", "dae"), ("dae", "json"), ("amf", "stl"), ("obj", "amf"),
            ("igc", "json"), ("igc", "gpx"), ("igc", "kml"), ("json", "igc"),
            ("kdl", "json"), ("json", "kdl"),
            ("logrotate", "json"), ("json", "logrotate"), ("logrotate", "csv"),
            ("afm", "json"), ("afm", "md"), ("afm", "txt"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))
        if shutil.which("ffmpeg"):
            for source, target in (("mp4", "mpg"), ("mpg", "mp4")):
                with self.subTest(source=source, target=target):
                    self.assertTrue(find_route(source, target))


class RoundTenFormatTests(unittest.TestCase):
    """CUR/FLI, GSM/Voc, raw MPEG video, ZIP packages, DocBook/PostScript, SARIF/Gherkin, GRO/PQR, HAProxy/dnsmasq, RON, UCI and NPZ."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round10-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_cursor_and_fli_images(self) -> None:
        from PIL import Image

        dib = bytearray(40)
        struct.pack_into("<IiiHHIIiiII", dib, 0, 40, 1, 2, 1, 32, 0, 0, 0, 0, 0, 0)
        dib += bytes([0, 0, 255, 255]) + bytes(4)
        cursor = self.write(
            "icon.cur",
            data=struct.pack("<HHH", 0, 2, 1)
            + struct.pack("<BBBBHHII", 1, 1, 0, 0, 1, 32, len(dib), 22)
            + bytes(dib),
        )
        self.assertEqual(sniff(cursor), "cur")
        png = convert(cursor, self.work / "cursor.png").target
        with Image.open(png) as image:
            self.assertEqual(image.size, (1, 1))
            self.assertEqual(image.convert("RGB").getpixel((0, 0)), (255, 0, 0))

        fli = self.write(
            "clip.fli",
            data=struct.pack("<I", 1000) + b"\xaf\x12"
            + struct.pack("<HHHHHH", 1, 16, 16, 8, 0, 10) + bytes(100),
        )
        self.assertEqual(sniff(fli), "fli")
        self.assertTrue(find_route("fli", "png"))
        self.assertTrue(find_route("cur", "jpg"))

    def test_gsm_voc_and_raw_mpeg_video(self) -> None:
        import shutil
        import wave

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is not available")
        wav = self.work / "tone.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(b"\x00\x00" * 800)

        voc = convert(wav, self.work / "tone.voc").target
        self.assertEqual(voc.stat().st_size > 0, True)
        self.assertEqual(sniff(voc), "voc")
        back = convert(voc, self.work / "back.wav").target
        with wave.open(str(back), "rb") as handle:
            self.assertEqual(handle.getframerate(), 8000)

        if _ffmpeg_has_encoder("libgsm"):
            gsm = convert(wav, self.work / "tone.gsm").target
            self.assertGreater(gsm.stat().st_size, 0)
            self.assertTrue(find_route("gsm", "wav"))
        else:
            self.assertTrue(find_route("wav", "gsm"))

        if not (_ffmpeg_has_encoder("mpeg1video") and _ffmpeg_has_encoder("mpeg2video")):
            self.skipTest("raw MPEG video encoders are not available")
        source = subprocess.run(
            [
                shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-y", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=25:duration=0.4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.work / "clip.mp4"),
            ],
            capture_output=True,
        )
        self.assertEqual(source.returncode, 0, source.stderr.decode("utf-8", "replace"))
        mp4 = self.work / "clip.mp4"
        for ext in ("m1v", "m2v"):
            with self.subTest(ext=ext):
                elementary = convert(mp4, self.work / f"clip.{ext}").target
                self.assertGreater(elementary.stat().st_size, 0)
                self.assertIn(sniff(elementary), {"m1v", "m2v"})
                decoded = convert(elementary, self.work / f"back_{ext}.mp4").target
                self.assertGreater(decoded.stat().st_size, 0)

    def test_zip_based_package_metadata(self) -> None:
        import zipfile

        packages = {
            "jar": {
                "META-INF/MANIFEST.MF": "Manifest-Version: 1.0\nMain-Class: Main\n",
                "Main.class": b"cafe",
            },
            "apk": {
                "AndroidManifest.xml": b'<manifest package="demo"/>',
                "classes.dex": b"dex\n035\x00",
            },
            "whl": {
                "demo-1.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: test\n",
                "demo-1.0.dist-info/METADATA": "Name: demo\nVersion: 1.0\n",
                "demo/__init__.py": b"",
            },
        }
        for fmt, members in packages.items():
            with self.subTest(fmt=fmt):
                path = self.work / f"app.{fmt}"
                with zipfile.ZipFile(path, "w") as archive:
                    for name, value in members.items():
                        archive.writestr(name, value)
                self.assertEqual(sniff(path), fmt)
                report = self.load(convert(path, self.work / f"app_{fmt}.json").target)
                self.assertEqual(report["format"], fmt)
                self.assertEqual(report["entry_count"], len(members))
                text = convert(path, self.work / f"app_{fmt}.txt").target
                self.assertIn("Entries:", text.read_text(encoding="utf-8"))

    def test_docbook_and_postscript(self) -> None:
        book = self.write(
            "guide.docbook",
            '<?xml version="1.0"?><!DOCTYPE article PUBLIC "-//OASIS//DTD DocBook XML V4.5//EN" '
            '"http://www.oasis-open.org/docbook/xml/4.5/docbookx.dtd">'
            "<article><title>Guide</title><section><title>Intro</title>"
            "<para>Hello &amp; welcome.</para></section></article>",
        )
        self.assertEqual(sniff(book), "docbook")
        document = self.load(convert(book, self.work / "guide.json").target)
        self.assertEqual(document["title"], "Guide")
        self.assertEqual(document["sections"][0]["title"], "Intro")
        md = convert(book, self.work / "guide.md").target
        self.assertIn("# Guide", md.read_text(encoding="utf-8"))

        ps = self.write(
            "sheet.ps",
            "%!PS-Adobe-3.0\n%%Title: Sample\n"
            "/Times-Roman findfont 12 scalefont setfont\n72 720 moveto (Hello world) show\nshowpage\n",
        )
        self.assertEqual(sniff(ps), "ps")
        document = self.load(convert(ps, self.work / "sheet.json").target)
        self.assertEqual(document["title"], "Sample")
        self.assertIn("Hello world", document["lines"])
        rebuilt = convert(self.work / "sheet.json", self.work / "rebuilt.ps").target
        self.assertTrue(rebuilt.read_text(encoding="utf-8").startswith("%!PS-Adobe-3.0"))

    def test_sarif_results(self) -> None:
        report = self.write(
            "report.sarif",
            json.dumps(
                {
                    "version": "2.1.0",
                    "tool": "semgrep",
                    "results": [
                        {
                            "ruleId": "r1", "level": "error",
                            "message": {"text": "bad call"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "a.py"},
                                        "region": {"startLine": 7},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ),
        )
        self.assertEqual(sniff(report), "sarif")
        rows = self.load(convert(report, self.work / "report.json").target)
        self.assertEqual(rows[0]["rule_id"], "r1")
        self.assertEqual(rows[0]["file"], "a.py")
        csv = convert(report, self.work / "report.csv").target
        self.assertIn("rule_id,level,message", csv.read_text(encoding="utf-8"))
        full = self.write(
            "full.json",
            json.dumps(
                {
                    "version": "2.1.0", "tool": "semgrep",
                    "results": [{"ruleId": "r2", "level": "warning", "message": {"text": "note"}}],
                }
            ),
        )
        rebuilt = convert(full, self.work / "rebuilt.sarif").target
        document = self.load(rebuilt)
        self.assertEqual(document["results"][0]["ruleId"], "r2")

    def test_gherkin_features(self) -> None:
        feature = self.write(
            "login.feature",
            "Feature: Login\n  As a user\n  Scenario: Success\n"
            "    Given a valid user\n    When I sign in\n    Then I see the dashboard\n",
        )
        self.assertEqual(sniff(feature), "cucumber")
        document = self.load(convert(feature, self.work / "login.json").target)
        self.assertEqual(document["feature"], "Login")
        scenario = document["scenarios"][0]
        self.assertEqual(scenario["name"], "Success")
        self.assertEqual([step["keyword"] for step in scenario["steps"]], ["Given", "When", "Then"])
        rows = convert(feature, self.work / "login_rows.csv").target
        self.assertIn("a valid user", rows.read_text(encoding="utf-8"))
        md = convert(feature, self.work / "login.md").target
        self.assertIn("## Success", md.read_text(encoding="utf-8"))
        rebuilt = convert(self.work / "login.json", self.work / "rebuilt.feature").target
        self.assertIn("Given a valid user", rebuilt.read_text(encoding="utf-8"))

    def test_gromacs_and_pqr_structures(self) -> None:
        gro = self.write(
            "sys.gro",
            "Water box\n    2\n"
            "    1MET    O  1   1   0.000   0.000   0.000\n"
            "    2MET    C  2   2   0.100   0.100   0.100\nEND\n",
        )
        self.assertEqual(sniff(gro), "gro")
        document = self.load(convert(gro, self.work / "sys.json").target)
        self.assertEqual(len(document["atoms"]), 2)
        self.assertEqual(document["atoms"][0]["residue"], "MET")
        rebuilt = convert(self.work / "sys.json", self.work / "rebuilt.gro").target
        self.assertIn("Water box", rebuilt.read_text(encoding="utf-8"))

        pqr = self.write(
            "mol.pqr",
            "ATOM      1  O   MET A   1      11.104  13.207  16.255 -0.3000 1.4000\n"
            "ATOM      2  C   MET A   1      11.500  13.500  16.500  0.1000 1.7000\nEND\n",
        )
        self.assertEqual(sniff(pqr), "pqr")
        document = self.load(convert(pqr, self.work / "mol.json").target)
        self.assertEqual(document["atoms"][0]["charge"], -0.3)
        rows = convert(pqr, self.work / "mol.csv").target
        self.assertIn("charge,radius", rows.read_text(encoding="utf-8"))
        rebuilt = convert(self.work / "mol.json", self.work / "rebuilt.pqr").target
        self.assertIn("-0.3000", rebuilt.read_text(encoding="utf-8"))

    def test_haproxy_and_dnsmasq_configs(self) -> None:
        config = self.write(
            "haproxy.cfg",
            "global\n    maxconn 4096\n    daemon\ndefaults\n    mode http\n"
            "frontend web\n    bind *:80\n    default_backend app\n"
            "backend app\n    server s1 127.0.0.1:8080 check\n",
        )
        self.assertEqual(sniff(config), "haproxy")
        document = self.load(convert(config, self.work / "haproxy.json").target)
        sections = [section["name"] for section in document["sections"]]
        self.assertEqual(sections[:3], ["global", "defaults", "frontend"])
        rows = convert(config, self.work / "haproxy.csv").target
        self.assertIn("section,section_value,key,value", rows.read_text(encoding="utf-8"))
        rebuilt = convert(self.work / "haproxy.json", self.work / "rebuilt.haproxy").target
        self.assertIn("maxconn 4096", rebuilt.read_text(encoding="utf-8"))

        dns = self.write(
            "dnsmasq.conf",
            "interface=lo\naddress=/example.test/127.0.0.1\nserver=1.1.1.1\n"
            "dhcp-range=192.168.1.10,192.168.1.100,12h\n",
        )
        self.assertEqual(sniff(dns), "dnsmasq")
        document = self.load(convert(dns, self.work / "dnsmasq.json").target)
        self.assertEqual(document["settings"][0], {"key": "interface", "value": "lo"})
        rebuilt = convert(self.work / "dnsmasq.json", self.work / "rebuilt.dnsmasq").target
        self.assertIn("address=/example.test/127.0.0.1", rebuilt.read_text(encoding="utf-8"))

    def test_ron_documents(self) -> None:
        ron = self.write(
            "config.ron",
            'Config(\n    name: "demo",\n    enabled: true,\n'
            "    values: [1, 2, 3],\n    nested: (alpha: 1.5, beta: None),\n)\n",
        )
        self.assertEqual(sniff(ron), "ron")
        document = self.load(convert(ron, self.work / "config.json").target)
        fields = document["fields"]
        self.assertEqual(fields["name"], "demo")
        self.assertEqual(fields["values"], [1, 2, 3])
        self.assertIsNone(fields["nested"]["beta"])
        rebuilt = convert(self.work / "config.json", self.work / "rebuilt.ron").target
        self.assertIn("Config(", rebuilt.read_text(encoding="utf-8"))

    def test_uci_move_lists(self) -> None:
        uci = self.write("game.uci", "position startpos moves e2e4 e7e5 g1f3 b8c6\n")
        self.assertEqual(sniff(uci), "uci")
        document = self.load(convert(uci, self.work / "game.json").target)
        self.assertEqual(document["moves"], ["e2e4", "e7e5", "g1f3", "b8c6"])
        rows = convert(uci, self.work / "game.csv").target
        self.assertIn("ply,move,startpos,fen", rows.read_text(encoding="utf-8"))
        md = convert(uci, self.work / "game.md").target
        self.assertIn("| 4 | b8c6 |", md.read_text(encoding="utf-8"))
        rebuilt = convert(self.work / "game.json", self.work / "rebuilt.uci").target
        self.assertEqual(
            rebuilt.read_text(encoding="utf-8").strip(),
            "position startpos moves e2e4 e7e5 g1f3 b8c6",
        )

    def test_npz_archives(self) -> None:
        source = self.write(
            "arrays.json",
            json.dumps(
                {
                    "format": "npz",
                    "arrays": {
                        "x": {
                            "dtype": "<i4", "shape": [2, 2],
                            "fortran_order": False, "data": [[1, 2], [3, 4]],
                        }
                    },
                }
            ),
        )
        archive = convert(source, self.work / "arrays.npz").target
        self.assertEqual(sniff(archive), "npz")
        document = self.load(convert(archive, self.work / "back.json").target)
        self.assertEqual(document["arrays"]["x"]["data"], [[1, 2], [3, 4]])
        csv = convert(archive, self.work / "arrays.csv").target
        self.assertIn("array,index,value", csv.read_text(encoding="utf-8"))

    def test_round10_aliases_and_routes(self) -> None:
        expected = {
            "cur": "cur", "fli": "flic", "gsm": "gsm610", "voc": "creativevoice",
            "m1v": "rawmpeg1", "m2v": "mpeg2video", "jar": "javaarchive",
            "apk": "androidpackage", "whl": "pythonwheel", "docbook": "dbk",
            "ps": "postscript", "sarif": "sarifjson", "cucumber": "gherkin",
            "gro": "gromacs", "pqr": "pqr", "haproxy": "haproxyconf",
            "dnsmasq": "dnsmasqconf", "ron": "rustyobjectnotation",
            "uci": "ucimoves", "npz": "numpyarchive",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("cur", "png"), ("fli", "png"), ("gsm", "wav"), ("voc", "wav"),
            ("m1v", "mp4"), ("m2v", "mp4"), ("jar", "json"), ("apk", "md"),
            ("whl", "json"), ("docbook", "md"), ("ps", "txt"),
            ("sarif", "csv"), ("cucumber", "md"), ("gro", "tsv"),
            ("pqr", "json"), ("haproxy", "csv"), ("dnsmasq", "json"),
            ("ron", "json"), ("uci", "md"), ("npz", "csv"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundElevenFormatTests(unittest.TestCase):
    """IM/MSP, ALAC/G722, H.261/H.263, ISO/Egg, ODF chart/master, TestNG/NUnit, bedGraph/MAF, GJF, sudoers/squid, journal, ARC and JWK."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round11-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_im_and_msp_images(self) -> None:
        from PIL import Image

        png = self.work / "src.png"
        Image.new("RGB", (8, 8), (255, 0, 0)).save(str(png))
        im = convert(png, self.work / "out.im").target
        self.assertGreater(im.stat().st_size, 0)
        self.assertEqual(detect(im), "im")
        back = convert(im, self.work / "back_im.png").target
        with Image.open(back) as image:
            self.assertEqual(image.size, (8, 8))
            self.assertEqual(image.convert("RGB").getpixel((0, 0)), (255, 0, 0))

        mono = self.work / "mono.png"
        Image.new("1", (8, 8), 1).save(str(mono))
        msp = convert(mono, self.work / "out.msp").target
        self.assertGreater(msp.stat().st_size, 0)
        self.assertEqual(detect(msp), "msp")
        self.assertTrue(find_route("msp", "png"))

    def test_alac_and_g722_audio(self) -> None:
        import shutil
        import wave

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is not available")
        wav = self.work / "tone.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000)
        for ext in ("alac", "g722"):
            with self.subTest(ext=ext):
                out = convert(wav, self.work / f"out.{ext}").target
                self.assertGreater(out.stat().st_size, 0)
                self.assertEqual(detect(out), ext)
                back = convert(out, self.work / f"back_{ext}.wav").target
                with wave.open(str(back), "rb") as handle:
                    self.assertEqual(handle.getframerate(), 16000)
                    self.assertEqual(handle.getnchannels(), 1)

    def test_h261_and_h263_video(self) -> None:
        import shutil
        import subprocess

        binary = shutil.which("ffmpeg")
        if not binary:
            self.skipTest("ffmpeg is not available")
        source = subprocess.run(
            [binary, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
             "-i", "testsrc=size=176x144:rate=25:duration=0.4",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.work / "clip.mp4")],
            capture_output=True,
        )
        self.assertEqual(source.returncode, 0, source.stderr.decode("utf-8", "replace"))
        mp4 = self.work / "clip.mp4"
        for ext in ("h261", "h263"):
            with self.subTest(ext=ext):
                elementary = convert(mp4, self.work / f"clip.{ext}").target
                self.assertGreater(elementary.stat().st_size, 0)
                self.assertEqual(detect(elementary), ext)
                decoded = convert(elementary, self.work / f"back_{ext}.mp4").target
                self.assertGreater(decoded.stat().st_size, 0)

    def test_iso_and_egg_packages(self) -> None:
        import struct
        import zipfile

        pvd = bytearray(2048)
        pvd[0] = 1
        pvd[1:6] = b"CD001"
        pvd[6] = 1
        pvd[8:13] = b"LINUX"
        pvd[40:48] = b"DEMO_VOL"
        pvd[80:84] = struct.pack("<I", 100)
        pvd[84:88] = struct.pack(">I", 100)
        pvd[128:130] = struct.pack("<H", 2048)
        iso = self.write("disk.iso", data=bytes(32768) + bytes(pvd) + bytes(2048))
        self.assertEqual(sniff(iso), "iso")
        document = self.load(convert(iso, self.work / "iso.json").target)
        self.assertEqual(document["volume_identifier"], "DEMO_VOL")
        self.assertEqual(document["logical_block_size"], 2048)

        egg = self.write("demo.egg", data=b"")
        with zipfile.ZipFile(egg, "w") as archive:
            archive.writestr("EGG-INFO/PKG-INFO", "Name: demo\nVersion: 1.0\nSummary: A demo\n")
            archive.writestr("EGG-INFO/requires.txt", "requests\n")
            archive.writestr("demo/__init__.py", "")
        self.assertEqual(sniff(egg), "egg")
        document = self.load(convert(egg, self.work / "egg.json").target)
        self.assertEqual(document["metadata"]["Name"], "demo")
        self.assertIn("requests", document["requires"])

    def test_odf_chart_and_master(self) -> None:
        import zipfile

        content = (
            '<?xml version="1.0"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
            ' xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
            ' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:spreadsheet><table:table table:name="Chart1">'
            '<table:table-row><table:table-cell office:value-type="string"><text:p>Category</text:p></table:table-cell>'
            '</table:table-row></table:table></office:spreadsheet></office:body></office:document-content>'
        )
        odc = self.write("chart.odc", data=b"")
        with zipfile.ZipFile(odc, "w") as archive:
            archive.writestr("mimetype", "application/vnd.oasis.opendocument.chart")
            archive.writestr("content.xml", content)
        self.assertEqual(sniff(odc), "odc")
        document = self.load(convert(odc, self.work / "odc.json").target)
        self.assertEqual(len(document["charts"]), 1)
        csv = convert(odc, self.work / "odc.csv").target
        self.assertIn("Category", csv.read_text(encoding="utf-8"))

        odm = self.write("master.odm", data=b"")
        master = (
            '<?xml version="1.0"?><office:document-content'
            ' xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
            ' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:text><text:p>Master content</text:p>'
            '</office:text></office:body></office:document-content>'
        )
        with zipfile.ZipFile(odm, "w") as archive:
            archive.writestr("mimetype", "application/vnd.oasis.opendocument.text-master")
            archive.writestr("content.xml", master)
        self.assertEqual(sniff(odm), "odm")
        text = convert(odm, self.work / "odm.txt").target
        self.assertIn("Master content", text.read_text(encoding="utf-8"))

    def test_testng_and_nunit_reports(self) -> None:
        testng = self.write(
            "results.testng",
            text='<?xml version="1.0"?><testng-results><suite name="S">'
                 '<test-method name="t1" status="PASS" duration-ms="12"/></suite></testng-results>',
        )
        self.assertEqual(sniff(testng), "testng")
        document = self.load(convert(testng, self.work / "testng.json").target)
        self.assertEqual(document["counts"], {"pass": 1})
        self.assertEqual(document["total"], 1)

        nunit = self.write(
            "results.nunit",
            text='<?xml version="1.0"?><test-run><test-case name="t1" result="Passed"'
                 ' duration="0.5" classname="Demo"/></test-run>',
        )
        self.assertEqual(sniff(nunit), "nunit")
        document = self.load(convert(nunit, self.work / "nunit.json").target)
        self.assertEqual(document["counts"], {"passed": 1})
        csv = convert(nunit, self.work / "nunit.csv").target
        self.assertIn("t1", csv.read_text(encoding="utf-8"))

    def test_bedgraph_and_maf(self) -> None:
        bg = self.write(
            "track.bedgraph",
            text="track type=bedGraph\nchr1 0 100 1.5\nchr1 100 200 2.0\n",
        )
        self.assertEqual(sniff(bg), "bedgraph")
        rows = self.load(convert(bg, self.work / "bg.json").target)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["value"], 1.5)
        back = convert(self.work / "bg.json", self.work / "bg_back.bedgraph").target
        self.assertIn("track type=bedGraph", back.read_text(encoding="utf-8"))

        maf = self.write(
            "align.maf",
            text="##maf version=1\na score=1\ns human 0 10 + 10 ACGT\n"
                 "s mouse 0 10 + 10 ACGT\n",
        )
        self.assertEqual(sniff(maf), "maf")
        document = self.load(convert(maf, self.work / "maf.json").target)
        self.assertEqual(len(document["blocks"]), 1)
        self.assertEqual(len(document["blocks"][0]["sequences"]), 2)
        roundtrip = convert(self.work / "maf.json", self.work / "back.maf").target
        self.assertIn("##maf version=1", roundtrip.read_text(encoding="utf-8"))

    def test_gjf_gaussian_input(self) -> None:
        gjf = self.write(
            "mol.gjf",
            text="# B3LYP/6-31G\n\nwater\n0 1\n"
                 "O 0.0 0.0 0.0\nH 0.0 0.0 0.96\nH 0.9 0.0 -0.24\n",
        )
        self.assertEqual(sniff(gjf), "gjf")
        document = self.load(convert(gjf, self.work / "gjf.json").target)
        self.assertEqual(document["title"], "water")
        self.assertEqual(len(document["atoms"]), 3)
        self.assertEqual(document["charge"], 0)
        xyz = convert(gjf, self.work / "mol.xyz").target
        self.assertIn("O", xyz.read_text(encoding="utf-8"))
        roundtrip = convert(self.work / "gjf.json", self.work / "back.gjf").target
        self.assertIn("B3LYP", roundtrip.read_text(encoding="utf-8"))

    def test_sudoers_and_squid_configs(self) -> None:
        sudo = self.write("sudoers", text="root ALL=(ALL) ALL\nDefaults env_reset\n")
        self.assertEqual(sniff(sudo), "sudoers")
        document = self.load(convert(sudo, self.work / "sudo.json").target)
        self.assertEqual(len(document["entries"]), 2)
        self.assertEqual(document["entries"][0]["user"], "root")
        back = convert(self.work / "sudo.json", self.work / "sudo_back.sudoers").target
        self.assertIn("root ALL", back.read_text(encoding="utf-8"))

        squid = self.write(
            "squid.conf",
            text="http_port 3128\nacl localnet src 10.0.0.0/8\nhttp_access allow localnet\n",
        )
        self.assertEqual(sniff(squid), "squid")
        document = self.load(convert(squid, self.work / "squid.json").target)
        self.assertEqual(len(document["entries"]), 3)
        back = convert(squid, self.work / "squid_back.squid").target
        self.assertIn("http_port 3128", back.read_text(encoding="utf-8"))

    def test_journal_export(self) -> None:
        journal = self.write(
            "export.journal",
            text="__CURSOR=s=1;i=2\nMESSAGE=hello\n_PID=123\nPRIORITY=6\n\n"
                 "__CURSOR=s=1;i=3\nMESSAGE=world\n_PID=124\nPRIORITY=5\n",
        )
        self.assertEqual(sniff(journal), "journal")
        entries = self.load(convert(journal, self.work / "journal.json").target)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["MESSAGE"], "hello")
        back = convert(self.work / "journal.json", self.work / "back.journal").target
        self.assertIn("MESSAGE=hello", back.read_text(encoding="utf-8"))

    def test_arc_and_jwk(self) -> None:
        body = b"HTTP/1.0 200 OK\r\nContent-Type: text/html\r\n\r\n<h1>hi</h1>"
        arc = self.write(
            "data.arc",
            data=b"http://example.com 127.0.0.1 20200101000000 text/html "
                 + str(len(body)).encode() + b"\n" + body + b"\n",
        )
        self.assertEqual(sniff(arc), "arc")
        records = self.load(convert(arc, self.work / "arc.json").target)
        self.assertEqual(records[0]["url"], "http://example.com")
        roundtrip = convert(self.work / "arc.json", self.work / "back.arc").target
        self.assertIn(b"http://example.com", roundtrip.read_bytes())

        jwk = self.write(
            "key.jwk",
            text='{"keys":[{"kty":"RSA","n":"abc","e":"AQAB","kid":"k1"}]}',
        )
        self.assertEqual(sniff(jwk), "jwk")
        document = self.load(convert(jwk, self.work / "jwk.json").target)
        self.assertEqual(len(document["keys"]), 1)
        md = convert(jwk, self.work / "jwk.md").target
        self.assertIn("kty: RSA", md.read_text(encoding="utf-8"))

    def test_round11_aliases_and_routes(self) -> None:
        expected = {
            "im": "imimage", "msp": "mspaint", "alac": "applelossless",
            "g722": "g722audio", "h261": "h261video", "h263": "h263video",
            "iso": "iso9660", "egg": "pythonegg", "odc": "opendocumentchart",
            "odm": "opendocumentmaster", "testng": "testngresults",
            "nunit": "nunitresults", "bedgraph": "bedgraphtrack",
            "maf": "multiplealignment", "gjf": "gaussianinput",
            "sudoers": "sudoersfile", "squid": "squidconf",
            "journal": "systemdjournal", "arc": "internetarchivearc",
            "jwk": "jsonwebkey",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("im", "png"), ("msp", "png"), ("wav", "alac"), ("wav", "g722"),
            ("mp4", "h261"), ("mp4", "h263"), ("iso", "json"), ("egg", "json"),
            ("odc", "csv"), ("odm", "txt"), ("testng", "json"), ("nunit", "csv"),
            ("bedgraph", "json"), ("maf", "json"), ("gjf", "xyz"),
            ("sudoers", "json"), ("squid", "json"), ("journal", "json"),
            ("arc", "json"), ("jwk", "md"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))

class RoundTwelveFormatTests(unittest.TestCase):
    """Speex/H.264/HEVC, RPM, code-quality reports, GFF3/BEDPE, ignore/npm/CMake/K8s configs, OpenTelemetry/GELF and PlantUML."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round12-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_speex_audio(self) -> None:
        import shutil
        import wave

        from convert_anything.converters import ffmpeg_media

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is not available")
        has_speex = _ffmpeg_has_encoder("libspeex")
        audio = ffmpeg_media.AudioToAudio()
        self.assertEqual(("wav", "spx") in audio.capability_pairs(), has_speex)
        if not has_speex:
            self.skipTest("ffmpeg lacks the libspeex encoder")
        wav = self.work / "tone.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000)
        out = convert(wav, self.work / "out.spx").target
        self.assertGreater(out.stat().st_size, 0)
        self.assertEqual(detect(out), "spx")
        back = convert(out, self.work / "back.wav").target
        with wave.open(str(back), "rb") as handle:
            self.assertEqual(handle.getframerate(), 8000)
            self.assertEqual(handle.getnchannels(), 1)

    def test_h264_and_hevc_video(self) -> None:
        import shutil
        import subprocess

        binary = shutil.which("ffmpeg")
        if not binary:
            self.skipTest("ffmpeg is not available")
        source = subprocess.run(
            [binary, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
             "-i", "testsrc=size=176x144:rate=25:duration=0.4",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.work / "clip.mp4")],
            capture_output=True,
        )
        self.assertEqual(source.returncode, 0, source.stderr.decode("utf-8", "replace"))
        mp4 = self.work / "clip.mp4"
        for ext in ("h264", "hevc"):
            with self.subTest(ext=ext):
                elementary = convert(mp4, self.work / f"clip.{ext}").target
                self.assertGreater(elementary.stat().st_size, 0)
                self.assertEqual(detect(elementary), ext)
                self.assertIn(sniff(elementary), {"h264", "hevc"})
                decoded = convert(elementary, self.work / f"back_{ext}.mp4").target
                self.assertGreater(decoded.stat().st_size, 0)

    def test_rpm_metadata(self) -> None:
        import struct

        def header(tags: list[tuple[int, int, bytes, int]]) -> bytes:
            index = b""
            store = b""
            for tag, kind, value, count in tags:
                index += struct.pack(">IIII", tag, kind, len(store), count)
                store += value + (b"\x00" if kind == 6 else b"")
            return b"\x8e\xad\xe8\x01\x00\x00\x00\x00" + struct.pack(">II", len(tags), len(store)) + index + store

        def string_tag(tag: int, value: str) -> tuple[int, int, bytes, int]:
            return (tag, 6, value.encode("utf-8"), 1)

        lead = bytearray(96)
        lead[:4] = b"\xed\xab\xee\xdb"
        lead[6] = 3
        lead[7] = 0
        main = header([
            string_tag(1000, "demo"), string_tag(1001, "1.2"),
            string_tag(1002, "3"), string_tag(1014, "MIT"),
        ])
        rpm = self.write("demo.rpm", data=bytes(lead) + header([]) + main)
        self.assertEqual(sniff(rpm), "rpm")
        document = self.load(convert(rpm, self.work / "rpm.json").target)
        self.assertEqual(document["metadata"]["name"], "demo")
        self.assertEqual(document["metadata"]["version"], "1.2")
        self.assertEqual(document["metadata"]["license"], "MIT")

    def test_cobertura_and_clover_reports(self) -> None:
        cobertura = self.write(
            "coverage.xml",
            text='<?xml version="1.0"?><coverage line-rate="0.8"><packages><package name="p">'
                 '<classes><class name="C" filename="c.py" line-rate="0.8"/></classes>'
                 '</package></packages></coverage>',
        )
        self.assertEqual(sniff(cobertura), "cobertura")
        document = self.load(convert(cobertura, self.work / "cobertura.json").target)
        self.assertGreaterEqual(document["total"], 1)
        csv = convert(cobertura, self.work / "cobertura.csv").target
        self.assertIn("class", csv.read_text(encoding="utf-8"))

        clover = self.write(
            "clover.xml",
            text='<?xml version="1.0"?><coverage generated="1" clover="3.2">'
                 '<project name="P"><file name="a.py"><line num="1" count="2"/></file></project></coverage>',
        )
        self.assertEqual(sniff(clover), "clover")
        document = self.load(convert(clover, self.work / "clover.json").target)
        self.assertGreaterEqual(document["total"], 1)

    def test_trx_and_xunit_reports(self) -> None:
        trx = self.write(
            "results.trx",
            text='<?xml version="1.0"?><TestRun id="1"><Results>'
                 '<UnitTestResult testName="Test1" outcome="Passed"/>'
                 '<UnitTestResult testName="Test2" outcome="Failed"/>'
                 '</Results></TestRun>',
        )
        self.assertEqual(sniff(trx), "trx")
        document = self.load(convert(trx, self.work / "trx.json").target)
        self.assertEqual(document["total"], 2)
        md = convert(trx, self.work / "trx.md").target
        self.assertIn("Test1", md.read_text(encoding="utf-8"))

        xunit = self.write(
            "results.xunit",
            text='<?xml version="1.0"?><assemblies><assembly name="A">'
                 '<collection name="C"><test name="T1" result="Pass"/></collection>'
                 '</assembly></assemblies>',
        )
        self.assertEqual(sniff(xunit), "xunit")
        document = self.load(convert(xunit, self.work / "xunit.json").target)
        self.assertGreaterEqual(document["total"], 1)

    def test_checkstyle_pmd_and_lcov_reports(self) -> None:
        checkstyle = self.write(
            "checkstyle.xml",
            text='<?xml version="1.0"?><checkstyle version="8.0">'
                 '<file name="a.py"><error line="3" severity="error" message="bad" source="Style"/></file>'
                 '</checkstyle>',
        )
        self.assertEqual(sniff(checkstyle), "checkstyle")
        document = self.load(convert(checkstyle, self.work / "checkstyle.json").target)
        self.assertGreaterEqual(document["total"], 1)

        pmd = self.write(
            "pmd.xml",
            text='<?xml version="1.0"?><pmd version="6.0">'
                 '<file name="a.java"><violation beginline="5" priority="2" rule="Rule1">msg</violation></file>'
                 '</pmd>',
        )
        self.assertEqual(sniff(pmd), "pmd")
        document = self.load(convert(pmd, self.work / "pmd.json").target)
        self.assertGreaterEqual(document["total"], 1)

        lcov = self.write(
            "coverage.lcov",
            text="TN:\nSF:src/a.py\nDA:1,2\nDA:2,0\nLF:2\nLH:1\nend_of_record\n",
        )
        self.assertEqual(sniff(lcov), "lcov")
        document = self.load(convert(lcov, self.work / "lcov.json").target)
        self.assertEqual(document["cases"][0]["source"], "src/a.py")

    def test_gff3_and_bedpe(self) -> None:
        gff3 = self.write(
            "a.gff3",
            text="##gff-version 3\nchr1\tsrc\tgene\t1\t100\t.\t+\t.\tID=g1;Name=test\n",
        )
        self.assertEqual(sniff(gff3), "gff3")
        document = self.load(convert(gff3, self.work / "gff3.json").target)
        self.assertEqual(document[0]["attributes"], {"ID": "g1", "Name": "test"})
        roundtrip = convert(self.work / "gff3.json", self.work / "back.gff3").target
        self.assertIn("##gff-version 3", roundtrip.read_text(encoding="utf-8"))

        bedpe = self.write("a.bedpe", text="chr1\t100\t200\tchr2\t300\t400\tpair1\t30\t+\t-\n")
        self.assertEqual(sniff(bedpe), "bedpe")
        document = self.load(convert(bedpe, self.work / "bedpe.json").target)
        self.assertEqual(document[0]["chrom1"], "chr1")
        self.assertEqual(document[0]["chrom2"], "chr2")

    def test_gitignore_npmrc_and_cmake(self) -> None:
        gitignore = self.write(
            "rules.gitignore",
            text="# comment\n*.pyc\nbuild/\n!important.pyc\n",
        )
        document = self.load(convert(gitignore, self.work / "gitignore.json").target)
        self.assertEqual(len(document["rules"]), 4)
        self.assertEqual(document["rules"][1]["action"], "ignore")
        self.assertEqual(document["rules"][3]["action"], "include")

        npmrc = self.write("config.npmrc", text="registry=https://registry.npmjs.org/\nprefix=/usr/local\n")
        document = self.load(convert(npmrc, self.work / "npmrc.json").target)
        self.assertEqual(len(document["settings"]), 2)
        roundtrip = convert(self.work / "npmrc.json", self.work / "back.npmrc").target
        self.assertIn("registry=https://registry.npmjs.org/", roundtrip.read_text(encoding="utf-8"))

        cmake = self.write(
            "CMakeLists.txt",
            text="cmake_minimum_required(VERSION 3.10)\nproject(demo)\nadd_executable(app main.cpp)\n",
        )
        self.assertEqual(sniff(cmake), "cmake")
        document = self.load(convert(cmake, self.work / "cmake.json").target)
        self.assertEqual(len(document["commands"]), 3)
        self.assertEqual(document["commands"][0]["command"], "cmake_minimum_required")

    def test_k8s_manifest(self) -> None:
        manifest = self.write(
            "deploy.yaml",
            text="apiVersion: v1\nkind: Pod\nmetadata:\n  name: demo\nspec:\n  containers:\n  - name: app\n",
        )
        self.assertEqual(sniff(manifest), "k8s")
        document = self.load(convert(manifest, self.work / "k8s.json").target)
        self.assertEqual(document["kind"], "Pod")
        self.assertEqual(document["apiVersion"], "v1")
        roundtrip = convert(self.work / "k8s.json", self.work / "back.k8s").target
        self.assertIn("kind:", roundtrip.read_text(encoding="utf-8"))
        self.assertIn("Pod", roundtrip.read_text(encoding="utf-8"))

    def test_gelf_and_otel(self) -> None:
        gelf = self.write(
            "app.log",
            text='{"version":"1.1","host":"h1","short_message":"hello","timestamp":123.4}\n'
                 '{"version":"1.1","host":"h2","short_message":"world"}\n',
        )
        self.assertEqual(sniff(gelf), "gelf")
        entries = self.load(convert(gelf, self.work / "gelf.json").target)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["short_message"], "hello")

        otel = self.write(
            "trace.json",
            text='{"resourceSpans":[{"scopeSpans":[{"spans":['
                 '{"name":"op1","traceId":"abc","spanId":"s1","kind":1,'
                 '"startTimeUnixNano":"1","endTimeUnixNano":"2","status":{"code":1}}'
                 ']}]}]}',
        )
        self.assertEqual(sniff(otel), "otel")
        rows = self.load(convert(otel, self.work / "otel.json").target)
        self.assertEqual(rows[0]["name"], "op1")
        csv = convert(otel, self.work / "otel.csv").target
        self.assertIn("op1", csv.read_text(encoding="utf-8"))

    def test_plantuml_diagram(self) -> None:
        diagram = self.write(
            "flow.puml",
            text="@startuml\nclass A\nclass B\nA --> B : uses\n@enduml\n",
        )
        self.assertEqual(sniff(diagram), "plantuml")
        document = self.load(convert(diagram, self.work / "plantuml.json").target)
        self.assertEqual(document["diagram"], "class")
        self.assertEqual(len(document["edges"]), 1)
        self.assertEqual(document["edges"][0]["label"], "uses")
        roundtrip = convert(self.work / "plantuml.json", self.work / "back.puml").target
        self.assertIn("A --> B", roundtrip.read_text(encoding="utf-8"))

    def test_round12_aliases_and_routes(self) -> None:
        expected = {
            "spx": "speex", "h264": "avc", "hevc": "h265", "rpm": "rpmpackage",
            "cobertura": "coberturaxml", "trx": "mstestresults", "xunit": "xunitresults",
            "checkstyle": "checkstylexml", "pmd": "pmdreport", "lcov": "lcovinfo",
            "clover": "clovercoverage", "gff3": "gffversion3", "bedpe": "pairedendbed",
            "gitignore": "gitignore", "npmrc": "npmconfig", "cmake": "cmakelists",
            "k8s": "kubernetes", "otel": "opentelemetry", "gelf": "graylog",
            "plantuml": "plantumldiagram",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("mp4", "h264"), ("mp4", "hevc"), ("rpm", "json"),
            ("cobertura", "json"), ("trx", "csv"), ("xunit", "md"),
            ("checkstyle", "json"), ("pmd", "csv"), ("lcov", "json"),
            ("clover", "json"), ("gff3", "json"), ("bedpe", "json"),
            ("gitignore", "json"), ("npmrc", "json"), ("cmake", "json"),
            ("k8s", "json"), ("otel", "json"), ("gelf", "json"),
            ("plantuml", "json"),
        ]
        if _ffmpeg_has_encoder("libspeex"):
            pairs.insert(0, ("wav", "spx"))
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))

class RoundThirteenFormatTests(unittest.TestCase):
    """Text encodings, developer configs, HTTP/API specs, CFF, OBO/phyloXML, InChI, PBN, audit/Loki, PHP serialize/netstring and B4S."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round13-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_text_encodings(self) -> None:
        source = self.write("hello.txt", "Hello 世界!\n")
        for fmt in ("uu", "a85", "qp"):
            with self.subTest(fmt=fmt):
                encoded = convert(source, self.work / f"encoded.{fmt}").target
                self.assertEqual(sniff(encoded), fmt)
                back = convert(encoded, self.work / f"back_{fmt}.txt").target
                self.assertEqual(back.read_text(encoding="utf-8"), "Hello 世界!\n")
        route = find_route("json", "png")
        self.assertFalse(
            {step.target_format for step in route[:-1]} & {"uu", "a85", "qp"}
        )

    def test_editorconfig_and_gitattributes(self) -> None:
        ec = self.write(
            ".editorconfig",
            "root = true\n\n[*]\nindent_style = space\nindent_size = 2\nend_of_line = lf\ncharset = utf-8\n",
        )
        self.assertEqual(sniff(ec), "editorconfig")
        document = self.load(convert(ec, self.work / "ec.json").target)
        assert isinstance(document, dict)
        self.assertTrue(document["root"])
        self.assertEqual(len(document["sections"]), 1)
        rt = convert(self.work / "ec.json", self.work / "rt.editorconfig").target
        self.assertIn("indent_style = space", rt.read_text(encoding="utf-8"))
        ga = self.write(
            ".gitattributes",
            "* text=auto\n*.png binary\n*.sh text eol=lf\n",
        )
        self.assertEqual(sniff(ga), "gitattributes")
        rules = self.load(convert(ga, self.work / "ga.json").target)
        assert isinstance(rules, dict)
        self.assertEqual(len(rules["rules"]), 3)

    def test_gitmodules_and_interfaces(self) -> None:
        gm = self.write(
            ".gitmodules",
            '[submodule "lib/core"]\n\tpath = lib/core\n\turl = https://example.com/core.git\n',
        )
        self.assertEqual(sniff(gm), "gitmodules")
        gj = convert(gm, self.work / "gm.json").target
        document = self.load(gj)
        assert isinstance(document, dict)
        self.assertEqual(document["submodules"][0]["name"], "lib/core")
        rt = convert(gj, self.work / "rt.gitmodules").target
        self.assertIn('[submodule "lib/core"]', rt.read_text(encoding="utf-8"))
        iface = self.write(
            "interfaces",
            "auto lo\niface lo inet loopback\n\nauto eth0\niface eth0 inet static\n    address 192.0.2.10\n",
        )
        self.assertEqual(sniff(iface), "interfaces")
        ij = convert(iface, self.work / "iface.json").target
        idoc = self.load(ij)
        assert isinstance(idoc, dict)
        self.assertEqual(len(idoc["stanzas"]), 4)
        self.assertIn("192.0.2.10", convert(ij, self.work / "rt.interfaces").target.read_text(encoding="utf-8"))

    def test_http_message(self) -> None:
        raw_request = b"GET /index.html HTTP/1.1\r\nHost: example.com\r\nAccept: text/html\r\n\r\n"
        request = self.write("req.http", data=raw_request)
        self.assertEqual(sniff(request), "http")
        j = convert(request, self.work / "req.json").target
        document = self.load(j)
        assert isinstance(document, dict)
        self.assertEqual(document["method"], "GET")
        self.assertEqual(document["headers"]["Host"], "example.com")
        self.assertEqual(convert(j, self.work / "rt.http").target.read_bytes(), raw_request)
        response = self.write(
            "resp.http",
            data=b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nhi",
        )
        self.assertEqual(sniff(response), "http")
        rdoc = self.load(convert(response, self.work / "resp.json").target)
        assert isinstance(rdoc, dict)
        self.assertEqual(rdoc["status"], 200)
        self.assertEqual(rdoc["body"], "hi")

    def test_openapi_spec(self) -> None:
        spec = self.write(
            "api.openapi",
            "openapi: 3.0.3\ninfo:\n  title: Demo\n  version: 1.0.0\npaths:\n  /items:\n    get:\n      operationId: listItems\n      summary: List items\n      responses:\n        '200':\n          description: OK\n",
        )
        self.assertEqual(sniff(spec), "openapi")
        j = convert(spec, self.work / "api.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(len(doc["endpoints"]), 1)
        self.assertEqual(doc["endpoints"][0]["method"], "GET")
        self.assertIn("/items", convert(spec, self.work / "api.csv").target.read_text(encoding="utf-8"))
        self.assertIn("listItems", convert(j, self.work / "rt.openapi").target.read_text(encoding="utf-8"))

    def test_graphql_sdl(self) -> None:
        sdl = self.write(
            "schema.graphql",
            "scalar Date\ntype Query {\n  items(limit: Int): [Item!]!\n}\ntype Item {\n  id: ID!\n  name: String\n}\nenum Status {\n  OPEN\n  CLOSED\n}\n",
        )
        self.assertEqual(sniff(sdl), "graphql")
        j = convert(sdl, self.work / "schema.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(len(doc["types"]), 2)
        self.assertEqual(len(doc["enums"]), 1)
        rt = convert(j, self.work / "rt.graphql").target.read_text(encoding="utf-8")
        self.assertIn("scalar Date", rt)
        self.assertIn("enum Status", rt)

    def test_cff_citation(self) -> None:
        cff = self.write(
            "CITATION.cff",
            "cff-version: 1.2.0\nmessage: Please cite.\ntitle: Demo Tool\nauthors:\n  - family-names: Zhang\n    given-names: San\nlicense: MIT\n",
        )
        self.assertEqual(sniff(cff), "cff")
        j = convert(cff, self.work / "cff.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["title"], "Demo Tool")
        rt = convert(j, self.work / "rt.cff").target
        self.assertTrue(rt.read_text(encoding="utf-8").startswith("cff-version:"))
        self.assertEqual(sniff(rt), "cff")

    def test_obo_and_phyloxml(self) -> None:
        obo = self.write(
            "go.obo",
            "format-version: 1.2\nontology: go\n\n[Term]\nid: GO:0005634\nname: nucleus\nis_a: GO:0043226\n",
        )
        self.assertEqual(sniff(obo), "obo")
        odoc = self.load(convert(obo, self.work / "go.json").target)
        assert isinstance(odoc, dict)
        self.assertEqual(len(odoc["stanzas"]), 1)
        phy = self.write(
            "tree.phyloxml",
            '<phyloxml><phylogeny rooted="true"><clade branch_length="0.1"><name>root</name><clade branch_length="0.2"><name>leafA</name></clade><clade><name>leafB</name></clade></clade></phylogeny></phyloxml>',
        )
        self.assertEqual(sniff(phy), "phyloxml")
        pj = convert(phy, self.work / "tree.json").target
        pdoc = self.load(pj)
        assert isinstance(pdoc, dict)
        self.assertEqual(len(pdoc["clades"]), 3)
        self.assertIn("<name>leafA</name>", convert(pj, self.work / "rt.phyloxml").target.read_text(encoding="utf-8"))

    def test_inchi_identifier(self) -> None:
        inchi = self.write("benzene.inchi", "InChI=1S/C6H6/c1-2-4-6-5-3-1/h1-6H")
        self.assertEqual(sniff(inchi), "inchi")
        j = convert(inchi, self.work / "inchi.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["formula"], "C6H6")
        self.assertEqual(doc["layers"][0]["prefix"], "c")
        self.assertIn("C6H6", convert(inchi, self.work / "inchi.md").target.read_text(encoding="utf-8"))

    def test_pbn_bridge(self) -> None:
        pbn = self.write(
            "board.pbn",
            '[Event "Club Game"]\n[Board "1"]\n[Deal "N:KQ32.A42.AJ6.987 QJT94.KQ83.75.AT 86.JT9.KQT9842.53 A75.65.T3.KQJ642"]\n[Auction "N"]\n1NT Pass 3NT Pass\nPass Pass Pass\n[Contract "3NT"]\n[Declarer "S"]\n[Result "=400"]\n',
        )
        self.assertEqual(sniff(pbn), "pbn")
        j = convert(pbn, self.work / "board.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(len(doc["rows"]), 1)
        self.assertIn("KQ32", doc["rows"][0]["deal"])
        rt = convert(j, self.work / "rt.pbn").target.read_text(encoding="utf-8")
        self.assertIn('[Event "Club Game"]', rt)
        self.assertIn("1NT Pass 3NT Pass", rt)

    def test_audit_and_loki(self) -> None:
        audit = self.write(
            "audit.log",
            "type=SYSCALL msg=audit(1700000000.123:456): arch=c000003e syscall=59 success=yes exe=\"/bin/ls\"\n",
        )
        self.assertEqual(sniff(audit), "audit")
        aj = convert(audit, self.work / "audit.json").target
        adoc = self.load(aj)
        assert isinstance(adoc, dict)
        self.assertEqual(adoc["events"][0]["fields"]["syscall"], "59")
        self.assertIn("syscall=59", convert(aj, self.work / "rt.audit").target.read_text(encoding="utf-8"))
        loki = self.write(
            "streams.loki",
            json.dumps(
                {
                    "streams": [
                        {
                            "stream": {"job": "api"},
                            "values": [["1700000000000000000", "hello"], ["1700000001000000000", "world"]],
                        }
                    ]
                }
            ),
        )
        self.assertEqual(sniff(loki), "loki")
        lj = convert(loki, self.work / "loki.json").target
        ldoc = self.load(lj)
        assert isinstance(ldoc, dict)
        self.assertEqual(len(ldoc["rows"]), 2)
        self.assertIn('"job": "api"', convert(lj, self.work / "rt.loki").target.read_text(encoding="utf-8"))

    def test_phpserialize_and_netstring(self) -> None:
        php_data = b'a:2:{s:4:"name";s:5:"Alice";s:3:"age";i:30;}'
        php = self.write("data.phpser", data=php_data)
        self.assertEqual(sniff(php), "phpserialize")
        j = convert(php, self.work / "php.json").target
        self.assertEqual(self.load(j), {"name": "Alice", "age": 30})
        self.assertEqual(convert(j, self.work / "rt.phpser").target.read_bytes(), php_data)
        ns_data = b"5:hello,6:\xe4\xb8\x96\xe7\x95\x8c,"
        ns = self.write("msg.netstring", data=ns_data)
        self.assertEqual(sniff(ns), "netstring")
        nj = convert(ns, self.work / "ns.json").target
        ndoc = self.load(nj)
        assert isinstance(ndoc, dict)
        self.assertEqual(ndoc["strings"], ["hello", "世界"])
        self.assertEqual(convert(nj, self.work / "rt.netstring").target.read_bytes(), ns_data)

    def test_round13_aliases_and_routes(self) -> None:
        expected = {
            "uu": "uuencode", "a85": "ascii85", "qp": "quotedprintable",
            "editorconfig": "editorconfigini", "gitattributes": "gitattrs",
            "gitmodules": "gitsubmodules", "interfaces": "networkinterfaces",
            "http": "httpmessage", "openapi": "swagger", "graphql": "gql",
            "cff": "citationfile", "obo": "obofile", "phyloxml": "phyloxmlfile",
            "inchi": "inchi1s", "pbn": "portablebridgenotebook",
            "audit": "auditd", "loki": "grafanaloki",
            "phpserialize": "phpser", "netstring": "netstrings",
            "b4s": "winampb4s",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("uu", "txt"), ("a85", "txt"), ("qp", "txt"),
            ("editorconfig", "json"), ("gitattributes", "json"),
            ("gitmodules", "json"), ("interfaces", "json"),
            ("http", "json"), ("openapi", "json"), ("graphql", "json"),
            ("cff", "json"), ("obo", "json"), ("phyloxml", "json"),
            ("inchi", "json"), ("pbn", "json"), ("audit", "json"),
            ("loki", "json"), ("phpserialize", "json"),
            ("netstring", "json"), ("b4s", "json"),
            ("json", "b4s"), ("m3u", "b4s"), ("b4s", "m3u"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))

class RoundFourteenFormatTests(unittest.TestCase):
    """yEnc/XXencode, Git/Docker/Caddy/Netplan configs, JSON Schema/WSDL, PLINK, InChIKey, perft, ECS/Sysmon, SQL dumps, SFD, JWE, SXW and GeoJSONL."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round14-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_yenc_and_xxencode(self) -> None:
        source = self.write("hello.txt", "Hello 世界!\nLine2 = test\n")
        for fmt in ("yenc", "xxencode"):
            with self.subTest(fmt=fmt):
                encoded = convert(source, self.work / f"encoded.{fmt}").target
                self.assertEqual(sniff(encoded), fmt)
                back = convert(encoded, self.work / f"back_{fmt}.txt").target
                self.assertEqual(back.read_text(encoding="utf-8"), "Hello 世界!\nLine2 = test\n")
        route = find_route("json", "png")
        self.assertFalse(
            {step.target_format for step in route[:-1]} & {"yenc", "xxencode"}
        )

    def test_mailmap_and_codeowners(self) -> None:
        mailmap = self.write(
            "mailmap",
            "Alice <alice@example.com> <alice@old.example.com>\n",
        )
        self.assertEqual(sniff(mailmap), "mailmap")
        j = convert(mailmap, self.work / "mailmap.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["mappings"][0]["proper_email"], "alice@example.com")
        rt = convert(j, self.work / "rt.mailmap").target
        self.assertIn("<alice@example.com> <alice@old.example.com>", rt.read_text(encoding="utf-8"))
        owners = self.write(
            "CODEOWNERS",
            "* @alice\n/docs/ @org/docs-team\n",
        )
        self.assertEqual(sniff(owners), "codeowners")
        oj = convert(owners, self.work / "owners.json").target
        odoc = self.load(oj)
        assert isinstance(odoc, dict)
        self.assertEqual(odoc["rules"][0]["owners"], ["@alice"])
        self.assertIn("/docs/ @org/docs-team", convert(oj, self.work / "rt.codeowners").target.read_text(encoding="utf-8"))

    def test_dockerignore_and_caddy(self) -> None:
        ignore = self.write(
            ".dockerignore",
            "node_modules\nDockerfile\n!README.md\n",
        )
        self.assertEqual(sniff(ignore), "dockerignore")
        ij = convert(ignore, self.work / "ignore.json").target
        idoc = self.load(ij)
        assert isinstance(idoc, dict)
        self.assertEqual(len(idoc["rules"]), 3)
        self.assertIn("!README.md", convert(ij, self.work / "rt.dockerignore").target.read_text(encoding="utf-8"))
        caddy = self.write(
            "Caddyfile",
            "example.com {\n  reverse_proxy localhost:8080\n  log {\n    output file app.log\n  }\n}\n",
        )
        self.assertEqual(sniff(caddy), "caddy")
        cj = convert(caddy, self.work / "caddy.json").target
        cdoc = self.load(cj)
        assert isinstance(cdoc, dict)
        self.assertEqual(cdoc["sites"][0]["address"], "example.com")
        self.assertTrue(any(row["directive"] == "reverse_proxy" for row in cdoc["rows"]))
        rt = convert(cj, self.work / "rt.caddy").target.read_text(encoding="utf-8")
        self.assertIn("reverse_proxy localhost:8080", rt)
        self.assertIn("output file app.log", rt)

    def test_netplan(self) -> None:
        netplan = self.write(
            "netplan.netplan",
            "network:\n  version: 2\n  ethernets:\n    eth0:\n      dhcp4: true\n",
        )
        self.assertEqual(sniff(netplan), "netplan")
        j = convert(netplan, self.work / "netplan.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["interfaces"][0]["name"], "eth0")
        rt = convert(j, self.work / "rt.netplan").target
        self.assertIn("dhcp4: true", rt.read_text(encoding="utf-8"))
        self.assertEqual(sniff(rt), "netplan")

    def test_jsonschema_and_wsdl(self) -> None:
        schema = self.write(
            "schema.jsonschema",
            json.dumps(
                {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string", "description": "Name"},
                        "age": {"type": "integer"},
                    },
                }
            ),
        )
        self.assertEqual(sniff(schema), "jsonschema")
        j = convert(schema, self.work / "schema.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(len(doc["properties"]), 2)
        self.assertTrue(doc["properties"][0]["required"])
        rt = convert(j, self.work / "rt.jsonschema").target
        self.assertIn("$schema", rt.read_text(encoding="utf-8"))
        wsdl = self.write(
            "service.wsdl",
            '<definitions xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/" targetNamespace="urn:demo"><message name="AddRequest"><part name="a" element="tns:a"/></message><portType name="Calc"><operation name="Add"><input message="tns:AddRequest"/><output message="tns:AddResponse"/></operation></portType><service name="CalcService"><port name="CalcPort" binding="tns:CalcBinding"/></service></definitions>',
        )
        self.assertEqual(sniff(wsdl), "wsdl")
        wj = convert(wsdl, self.work / "wsdl.json").target
        wdoc = self.load(wj)
        assert isinstance(wdoc, dict)
        self.assertEqual(wdoc["operations"][0]["operation"], "Add")
        self.assertEqual(wdoc["services"][0]["name"], "CalcService")
        self.assertIn("Add", convert(wsdl, self.work / "wsdl.csv").target.read_text(encoding="utf-8"))

    def test_plink_ped_and_bim(self) -> None:
        ped = self.write("family.ped", "FAM1 IND1 0 0 1 2\nFAM1 IND2 0 0 2 1\n")
        self.assertEqual(sniff(ped), "ped")
        pj = convert(ped, self.work / "ped.json").target
        pdoc = self.load(pj)
        assert isinstance(pdoc, dict)
        self.assertEqual(pdoc["records"][0]["fid"], "FAM1")
        self.assertIn("FAM1 IND1 0 0 1 2", convert(pj, self.work / "rt.ped").target.read_text(encoding="utf-8"))
        bim = self.write("markers.bim", "1\trs1\t0\t100\tA\tG\n1\trs2\t0\t200\tC\tT\n")
        self.assertEqual(sniff(bim), "bim")
        bj = convert(bim, self.work / "bim.json").target
        bdoc = self.load(bj)
        assert isinstance(bdoc, dict)
        self.assertEqual(bdoc["markers"][0]["snp"], "rs1")
        self.assertIn("rs2\t0\t200\tC\tT", convert(bj, self.work / "rt.bim").target.read_text(encoding="utf-8"))

    def test_inchikey_and_perft(self) -> None:
        key = self.write("benzene.inchikey", "UHOVQNZJYSORNB-UHFFFAOYSA-N")
        self.assertEqual(sniff(key), "inchikey")
        kj = convert(key, self.work / "key.json").target
        kdoc = self.load(kj)
        assert isinstance(kdoc, dict)
        self.assertEqual(kdoc["connectivity"], "UHOVQNZJYSORNB")
        self.assertEqual(kdoc["flag"], "N")
        perft = self.write("perft.txt", "perft\ndepth 1: 20\ndepth 2: 400\n")
        self.assertEqual(sniff(perft), "perft")
        pj = convert(perft, self.work / "perft.json").target
        pdoc = self.load(pj)
        assert isinstance(pdoc, dict)
        self.assertEqual(len(pdoc["rows"]), 2)
        self.assertEqual(pdoc["total"], 420)
        self.assertIn("depth 2: 400", convert(pj, self.work / "rt.perft").target.read_text(encoding="utf-8"))

    def test_ecs_and_sysmon(self) -> None:
        ecs = self.write(
            "event.ecs",
            json.dumps(
                {
                    "@timestamp": "2026-01-01T00:00:00Z",
                    "ecs.version": "8.11.0",
                    "event": {"dataset": "app", "action": "login"},
                    "log": {"level": "info"},
                    "message": "ok",
                }
            ),
        )
        self.assertEqual(sniff(ecs), "ecs")
        ej = convert(ecs, self.work / "ecs.json").target
        edoc = self.load(ej)
        assert isinstance(edoc, dict)
        self.assertEqual(edoc["events"][0]["dataset"], "app")
        self.assertIn('"ecs.version"', convert(ej, self.work / "rt.ecs").target.read_text(encoding="utf-8"))
        sysmon = self.write(
            "event.sysmon",
            '<Events><Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event"><System><Provider Name="Microsoft-Windows-Sysmon"/><EventID>1</EventID><Computer>host1</Computer><TimeCreated SystemTime="2026-01-01T00:00:00Z"/></System><EventData><Data Name="Image">C:\\Windows\\cmd.exe</Data></EventData></Event></Events>',
        )
        self.assertEqual(sniff(sysmon), "sysmon")
        sj = convert(sysmon, self.work / "sysmon.json").target
        sdoc = self.load(sj)
        assert isinstance(sdoc, dict)
        self.assertEqual(sdoc["events"][0]["event_id"], "1")
        self.assertEqual(sdoc["events"][0]["Image"], "C:\\Windows\\cmd.exe")

    def test_sqldump(self) -> None:
        dump = self.write(
            "dump.sql",
            "-- sample\nINSERT INTO users (id, name, active) VALUES (1, 'Alice', TRUE), (2, 'Bob', FALSE);\n",
        )
        self.assertEqual(sniff(dump), "sqldump")
        j = convert(dump, self.work / "dump.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["tables"][0]["table"], "users")
        self.assertEqual(doc["tables"][0]["rows"][0], {"id": 1, "name": "Alice", "active": True})
        self.assertEqual(len(doc["tables"][0]["rows"]), 2)
        rt = convert(j, self.work / "rt.sqldump").target.read_text(encoding="utf-8")
        self.assertIn("INSERT INTO users", rt)
        self.assertIn("'Alice'", rt)

    def test_sfd_fontforge(self) -> None:
        sfd = self.write(
            "font.sfd",
            "SplineFontDB: 3.2\nFontName: Demo-Regular\nFamilyName: Demo\nBeginChars: 2 2\nStartChar: A\nEncoding: 65\nWidth: 600\nEndChar\nStartChar: B\nEncoding: 66\nWidth: 620\nEndChar\nEndChars\n",
        )
        self.assertEqual(sniff(sfd), "sfd")
        j = convert(sfd, self.work / "font.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["font_name"], "Demo-Regular")
        self.assertEqual(doc["glyph_count"], 2)
        self.assertEqual(doc["rows"][0]["encoding"], "65")
        self.assertIn("A", convert(sfd, self.work / "font.md").target.read_text(encoding="utf-8"))

    def test_jwe(self) -> None:
        import base64

        header = base64.urlsafe_b64encode(
            json.dumps({"alg": "dir", "enc": "A256GCM"}).encode()
        ).decode().rstrip("=")
        token = self.write("token.jwe", header + ".abc.def.ghi.jkl")
        self.assertEqual(sniff(token), "jwe")
        j = convert(token, self.work / "jwe.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["alg"], "dir")
        self.assertEqual(doc["enc"], "A256GCM")
        self.assertEqual(len(doc["rows"]), 5)
        self.assertIn("ciphertext", convert(token, self.work / "jwe.csv").target.read_text(encoding="utf-8"))

    def test_sxw_starwriter(self) -> None:
        import zipfile

        sxw = self.write("doc.sxw", data=b"")
        with zipfile.ZipFile(sxw, "w") as archive:
            archive.writestr("mimetype", "application/vnd.sun.xml.writer")
            archive.writestr(
                "content.xml",
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text><text:p>Hello SXW</text:p><text:p>Second paragraph</text:p></office:text></office:body></office:document-content>',
            )
            archive.writestr(
                "meta.xml",
                '<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta><dc:title>Demo</dc:title><dc:creator>Alice</dc:creator></office:meta></office:document-meta>',
            )
        self.assertEqual(sniff(sxw), "sxw")
        j = convert(sxw, self.work / "sxw.json").target
        doc = self.load(j)
        assert isinstance(doc, dict)
        self.assertEqual(doc["title"], "Demo")
        self.assertEqual(doc["paragraphs"], ["Hello SXW", "Second paragraph"])
        md = convert(sxw, self.work / "sxw.md").target.read_text(encoding="utf-8")
        self.assertIn("# Demo", md)
        self.assertIn("Hello SXW", md)

    def test_geojsonl(self) -> None:
        geo = self.write(
            "points.geojsonl",
            '{"type":"Feature","geometry":{"type":"Point","coordinates":[1,2]},"properties":{"name":"A"}}\n{"type":"Feature","geometry":{"type":"Point","coordinates":[3,4]},"properties":{"name":"B"}}\n',
        )
        self.assertEqual(sniff(geo), "geojsonl")
        j = convert(geo, self.work / "points.json").target
        doc = self.load(j)
        assert isinstance(doc, list)
        self.assertEqual(len(doc), 2)
        collection = self.load(convert(geo, self.work / "points.geojson").target)
        assert isinstance(collection, dict)
        self.assertEqual(collection["type"], "FeatureCollection")
        self.assertEqual(len(collection["features"]), 2)
        rt = convert(geo, self.work / "rt.geojsonl").target.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rt), 2)
        self.assertIn('"Feature"', rt[0])

    def test_round14_aliases_and_routes(self) -> None:
        expected = {
            "yenc": "yencode", "xxencode": "xxenc", "mailmap": "gitmailmap",
            "codeowners": "githubcodeowners", "dockerignore": "dockerignorefile",
            "netplan": "netplanconf", "jsonschema": "jsonschemafile",
            "wsdl": "webservicesdescription", "ped": "plinkped",
            "bim": "plinkbim", "inchikey": "inchikeyhash",
            "perft": "perftresults", "ecs": "elasticcommonschema",
            "sysmon": "sysmonxml", "sqldump": "sqlinsert",
            "sfd": "fontforge", "jwe": "jsonwebencryption",
            "sxw": "starwriter", "geojsonl": "ndgeojson",
            "caddy": "caddyfile",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("yenc", "txt"), ("xxencode", "txt"),
            ("mailmap", "json"), ("codeowners", "json"),
            ("dockerignore", "json"), ("netplan", "json"),
            ("jsonschema", "json"), ("wsdl", "json"),
            ("ped", "json"), ("bim", "json"), ("inchikey", "json"),
            ("perft", "json"), ("ecs", "json"), ("sysmon", "json"),
            ("sqldump", "json"), ("sfd", "json"), ("jwe", "json"),
            ("sxw", "json"), ("geojsonl", "json"), ("caddy", "json"),
            ("json", "netplan"), ("json", "caddy"), ("json", "ped"),
            ("json", "bim"), ("json", "perft"), ("json", "ecs"),
            ("json", "sqldump"), ("json", "geojsonl"),
            ("json", "jsonschema"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))

class RoundFifteenFormatTests(unittest.TestCase):
    """Base32/Base85, IDL and Web wire formats, HOCON/Sieve, WKB/GeoHash, GLB, pickle, CSR/PGP, MPD, PCF, WOFF2 and JATS."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round15-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_base32_and_base85(self) -> None:
        source = self.write("hello.txt", "Hello from round 15! 世界\n")
        for fmt in ("base32", "base85"):
            with self.subTest(fmt=fmt):
                encoded = convert(source, self.work / f"encoded.{fmt}").target
                self.assertEqual(sniff(encoded), fmt)
                back = convert(encoded, self.work / f"back_{fmt}.txt").target
                self.assertEqual(back.read_text(encoding="utf-8"), "Hello from round 15! 世界\n")
        route = find_route("json", "png")
        self.assertFalse({step.target_format for step in route[:-1]} & {"base32", "base85"})

    def test_proto_schema(self) -> None:
        source = self.write(
            "demo.proto",
            'syntax = "proto3";\npackage demo;\n'
            "message User {\n  string name = 1;\n  int32 age = 2;\n}\n"
            "enum Role { ADMIN = 0; MEMBER = 1; }\n"
            "service Api { rpc Get(User) returns (User); }\n",
        )
        self.assertEqual(sniff(source), "proto")
        doc = self.load(convert(source, self.work / "proto.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["syntax"], "proto3")
        self.assertEqual(doc["package"], "demo")
        self.assertIn("demo.User", doc["messages"])
        fields = [row for row in doc["rows"] if row["kind"] == "field"]
        self.assertEqual([(row["name"], row["number"]) for row in fields], [("name", 1), ("age", 2)])
        self.assertIn("Get", {row["name"] for row in doc["rows"] if row["kind"] == "rpc"})
        csv_text = convert(source, self.work / "proto.csv").target.read_text(encoding="utf-8")
        self.assertIn("name", csv_text)

    def test_thrift_idl(self) -> None:
        source = self.write(
            "demo.thrift",
            'namespace py demo\ninclude "common.thrift"\n'
            "struct User { 1: string name, 2: i32 age }\n"
            "enum Role { ADMIN = 0, MEMBER = 1 }\n"
            "service Api { string ping(1: string msg) }\n",
        )
        self.assertEqual(sniff(source), "thrift")
        doc = self.load(convert(source, self.work / "thrift.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["namespaces"], ["py demo"])
        self.assertEqual(doc["includes"], ["common.thrift"])
        self.assertEqual([row["name"] for row in doc["rows"] if row["kind"] == "field"], ["name", "age"])
        self.assertIn("ping", {row["name"] for row in doc["rows"] if row["kind"] == "method"})

    def test_hocon_config(self) -> None:
        source = self.write(
            "demo.hocon",
            'include "base.conf"\napp = {\n  name = "demo"\n  port = 8080\n  debug = true\n}\n',
        )
        self.assertEqual(sniff(source), "hocon")
        doc = self.load(convert(source, self.work / "hocon.json").target)
        assert isinstance(doc, dict)
        cfg = doc["document"]
        self.assertEqual(cfg["app"]["name"], "demo")
        self.assertEqual(cfg["app"]["port"], 8080)
        self.assertIs(cfg["app"]["debug"], True)
        self.assertEqual(cfg["include"], ["base.conf"])
        rt = convert(source, self.work / "rt.hocon").target
        self.assertEqual(sniff(rt), "hocon")
        self.assertIn('name = "demo"', rt.read_text(encoding="utf-8"))
        y = convert(source, self.work / "hocon.yaml").target
        self.assertIn("demo", y.read_text(encoding="utf-8"))

    def test_sieve_filter(self) -> None:
        source = self.write(
            "filter.sieve",
            'require ["fileinto", "reject"];\n'
            'if header :contains "Subject" ["spam"] {\n  fileinto "Junk";\n  stop;\n}\n'
            'keep;\n',
        )
        self.assertEqual(sniff(source), "sieve")
        doc = self.load(convert(source, self.work / "sieve.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["requires"], ["fileinto", "reject"])
        self.assertEqual(len(doc["rules"]), 2)
        self.assertIn("fileinto", doc["rules"][0]["actions"][0])
        csv_text = convert(source, self.work / "sieve.csv").target.read_text(encoding="utf-8")
        self.assertIn("fileinto", csv_text)

    def test_jsonrpc_messages(self) -> None:
        source = self.write(
            "rpc.jsonrpc",
            '{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": 2}}\n',
        )
        self.assertEqual(sniff(source), "jsonrpc")
        doc = self.load(convert(source, self.work / "rpc.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rows"][0]["method"], "ping")
        rt = convert(source, self.work / "rt.jsonrpc").target
        self.assertEqual(sniff(rt), "jsonrpc")
        generic = self.write("payload.json", '{"value": 42}\n')
        emitted = convert(generic, self.work / "from.jsonrpc").target
        self.assertEqual(sniff(emitted), "jsonrpc")

    def test_xmlrpc_payload(self) -> None:
        source = self.write(
            "call.xmlrpc",
            '<?xml version="1.0"?><methodCall><methodName>echo</methodName>'
            "<params><param><value><string>hi</string></value></param>"
            "<param><value><int>7</int></value></param></params></methodCall>\n",
        )
        self.assertEqual(sniff(source), "xmlrpc")
        doc = self.load(convert(source, self.work / "xmlrpc.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["method"], "echo")
        self.assertEqual(doc["params"], ["hi", 7])
        self.assertEqual([row["type"] for row in doc["rows"]], ["string", "int"])

    def test_sse_stream(self) -> None:
        source = self.write(
            "stream.sse",
            ': connected\nevent: update\nid: 7\ndata: {"ok": true}\n\n'
            'event: done\ndata: bye\n\n',
        )
        self.assertEqual(sniff(source), "sse")
        doc = self.load(convert(source, self.work / "sse.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(len(doc["events"]), 2)
        self.assertEqual(doc["events"][0]["id"], "7")
        self.assertEqual(doc["events"][1]["data"], "bye")
        csv_text = convert(source, self.work / "sse.csv").target.read_text(encoding="utf-8")
        self.assertIn("update", csv_text)

    def test_jsonld_graph(self) -> None:
        source = self.write(
            "graph.jsonld",
            '{"@context": {"ex": "https://example.org/"}, "@id": "ex:alice", "ex:name": "Alice"}\n',
        )
        self.assertEqual(sniff(source), "jsonld")
        doc = self.load(convert(source, self.work / "jsonld.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["triples"][0]["predicate"], "https://example.org/name")
        self.assertEqual(doc["triples"][0]["object"], "Alice")
        rt = convert(source, self.work / "rt.jsonld").target
        self.assertEqual(sniff(rt), "jsonld")

    def test_wkb_geometry(self) -> None:
        data = b"\x01" + struct.pack("<I", 1) + struct.pack("<dd", 12.5, 41.9)
        source = self.write("point.wkb", data=data)
        self.assertEqual(sniff(source), "wkb")
        geojson = self.load(convert(source, self.work / "point.geojson").target)
        assert isinstance(geojson, dict)
        self.assertEqual(geojson["type"], "Point")
        self.assertEqual(geojson["coordinates"], [12.5, 41.9])
        wkt = convert(source, self.work / "point.wkt").target.read_text(encoding="utf-8")
        self.assertEqual(wkt.strip(), "POINT(12.5 41.9)")
        back = convert(self.work / "point.geojson", self.work / "back.wkb").target
        self.assertEqual(back.read_bytes(), data)

    def test_geohash_codec(self) -> None:
        source = self.write("place.geohash", "u4pruydqqvj\n")
        self.assertEqual(sniff(source), "geohash")
        doc = self.load(convert(source, self.work / "place.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rows"][0]["geohash"], "u4pruydqqvj")
        self.assertAlmostEqual(doc["rows"][0]["lat"], 57.64911, places=3)
        self.assertAlmostEqual(doc["rows"][0]["lon"], 10.40744, places=3)
        rt = convert(source, self.work / "rt.geojson").target
        back = convert(rt, self.work / "back.geohash").target
        self.assertEqual(back.read_text(encoding="utf-8").strip(), "u4pruydqqvj")

    def test_glb_binary(self) -> None:
        payload = json.dumps({"asset": {"version": "2.0"}, "nodes": [{"name": "Root"}]}).encode()
        payload += b" " * (-len(payload) % 4)
        data = b"glTF" + struct.pack("<II", 2, 20 + len(payload))
        data += struct.pack("<II", len(payload), 0x4E4F534A) + payload
        source = self.write("scene.glb", data=data)
        self.assertEqual(sniff(source), "glb")
        doc = self.load(convert(source, self.work / "glb.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 2)
        self.assertEqual(doc["asset"]["version"], "2.0")
        self.assertEqual(doc["rows"][0]["name"], "Root")

    def test_pickle_disassembly(self) -> None:
        source = self.write("obj.pickle", data=pickle.dumps({"a": 1}, protocol=4))
        self.assertEqual(sniff(source), "pickle")
        doc = self.load(convert(source, self.work / "pickle.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["protocol"], 4)
        self.assertTrue(any(row["opcode"] == "STOP" for row in doc["opcodes"]))
        csv_text = convert(source, self.work / "pickle.csv").target.read_text(encoding="utf-8")
        self.assertIn("STOP", csv_text)

    @staticmethod
    def _der_tlv(tag: int, value: bytes) -> bytes:
        length = len(value)
        head = bytes([tag])
        if length < 128:
            head += bytes([length])
        else:
            raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
            head += bytes([0x80 | len(raw)]) + raw
        return head + value

    def test_csr_and_pgp(self) -> None:
        der_tlv = self._der_tlv
        oid_cn = der_tlv(0x06, bytes([0x55, 0x04, 0x03]))
        attr = der_tlv(0x30, oid_cn + der_tlv(0x0C, b"demo.example"))
        subject = der_tlv(0x30, der_tlv(0x31, attr))
        version = der_tlv(0x02, b"\x00")
        alg = der_tlv(0x30, der_tlv(0x06, bytes([0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x01, 0x01])) + der_tlv(0x05, b""))
        spki = der_tlv(0x30, alg + der_tlv(0x03, b"\x00" + b"\x01" * 32))
        cri = der_tlv(0x30, version + subject + spki)
        sig_alg = der_tlv(0x30, der_tlv(0x06, bytes([0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x01, 0x0B])))
        outer = der_tlv(0x30, cri + sig_alg + der_tlv(0x03, b"\x00" + b"\x02" * 16))
        body = base64.b64encode(outer).decode()
        csr_text = "-----BEGIN CERTIFICATE REQUEST-----\n" + "\n".join(
            body[i : i + 64] for i in range(0, len(body), 64)
        ) + "\n-----END CERTIFICATE REQUEST-----\n"
        csr = self.write("request.csr", csr_text)
        self.assertEqual(sniff(csr), "csr")
        doc = self.load(convert(csr, self.work / "csr.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["subject"][0]["value"], "demo.example")
        self.assertEqual(doc["publicKeyAlgorithm"], "rsaEncryption")

        pgp_payload = base64.b64encode(b"\xcb" + bytes([3]) + b"abc").decode()
        pgp_text = (
            "-----BEGIN PGP MESSAGE-----\nVersion: Test\n\n"
            f"{pgp_payload}\n=abcd\n-----END PGP MESSAGE-----\n"
        )
        pgp = self.write("message.pgp", pgp_text)
        self.assertEqual(sniff(pgp), "pgp")
        pdoc = self.load(convert(pgp, self.work / "pgp.json").target)
        assert isinstance(pdoc, dict)
        self.assertEqual(pdoc["headers"]["Version"], "Test")
        self.assertEqual(pdoc["packets"][0]["name"], "Literal Data")

    def test_mpd_pcf_woff2_and_jats(self) -> None:
        mpd = self.write("list.mpd", "#MPD playlist\nfile: songs/a.mp3\ndirectory: albums\n")
        self.assertEqual(sniff(mpd), "mpd")
        m3u = convert(mpd, self.work / "list.m3u").target
        self.assertIn("songs/a.mp3", m3u.read_text(encoding="utf-8"))
        back = convert(m3u, self.work / "back.mpd", source_format="m3u", target_format="mpd").target
        self.assertEqual(sniff(back), "mpd")

        strings = b"FAMILY_NAME\x00Demo\x00PIXEL_SIZE\x0012\x00"
        props = struct.pack("<II", 1, 2)
        props += struct.pack("<iiB", 0, len(b"FAMILY_NAME\x00"), 1)
        off2 = len(b"FAMILY_NAME\x00Demo\x00")
        props += struct.pack("<iiB", off2, off2 + len(b"PIXEL_SIZE\x00"), 1)
        props += struct.pack("<I", len(strings)) + strings
        pcf_data = b"pcf\x01" + struct.pack("<IIII", 20, 16, 20, 0)
        pcf_data += struct.pack("<IIII", 1, 1, len(props), 36) + props
        pcf = self.write("font.pcf", data=pcf_data)
        self.assertEqual(sniff(pcf), "pcf")
        pdoc = self.load(convert(pcf, self.work / "pcf.json").target)
        assert isinstance(pdoc, dict)
        self.assertEqual(pdoc["properties"]["FAMILY_NAME"], "Demo")

        woff2_data = b"wOF2" + struct.pack(
            ">IIHHIIHHIIIII", 0x00010000, 512, 1, 0, 1024, 300, 1, 0, 0, 0, 0, 0, 0
        )
        woff2 = self.write("font.woff2", data=woff2_data)
        self.assertEqual(sniff(woff2), "woff2")
        wdoc = self.load(convert(woff2, self.work / "woff2.json").target)
        assert isinstance(wdoc, dict)
        self.assertEqual(wdoc["header"]["totalCompressedSize"], 300)

        jats = self.write(
            "article.jats",
            '<article><front><article-meta><article-title>Study</article-title>'
            "<contrib><name><surname>Doe</surname><given-names>Jane</given-names></name></contrib>"
            "<pub-date><year>2026</year></pub-date></article-meta></front>"
            "<body><sec><title>Intro</title><p>Hello JATS</p></sec></body>"
            '<back><ref-list><ref id="r1"><article-title>Paper</article-title></ref></ref-list></back></article>\n',
        )
        self.assertEqual(sniff(jats), "jats")
        jdoc = self.load(convert(jats, self.work / "jats.json").target)
        assert isinstance(jdoc, dict)
        self.assertEqual(jdoc["metadata"]["title"], "Study")
        self.assertEqual(jdoc["metadata"]["authors"], ["Jane Doe"])
        self.assertEqual(jdoc["sections"][0]["title"], "Intro")
        self.assertEqual(jdoc["references"][0]["title"], "Paper")

    def test_round15_aliases_and_routes(self) -> None:
        expected = {
            "base32": "b32", "base85": "b85", "proto": "protobuf",
            "thrift": "thriftidl", "hocon": "typesafeconfig", "sieve": "sievefilter",
            "jsonrpc": "jsonrpc2", "xmlrpc": "xmlrpcrequest",
            "sse": "serversentevents", "jsonld": "ldjson",
            "wkb": "wellknownbinary", "geohash": "geohashcode",
            "glb": "binarygltf", "pickle": "pickletools",
            "csr": "pkcs10", "pgp": "openpgp", "mpd": "mpdplaylist",
            "pcf": "x11pcf", "woff2": "woff2font", "jats": "jatsxml",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("base32", "txt"), ("base85", "txt"),
            ("proto", "json"), ("thrift", "json"),
            ("hocon", "json"), ("json", "hocon"),
            ("sieve", "csv"), ("jsonrpc", "json"), ("json", "jsonrpc"),
            ("xmlrpc", "json"), ("sse", "csv"),
            ("jsonld", "csv"), ("json", "jsonld"),
            ("wkb", "geojson"), ("geojson", "wkb"),
            ("geohash", "geojson"), ("geojson", "geohash"),
            ("glb", "json"), ("pickle", "csv"),
            ("csr", "json"), ("pgp", "json"),
            ("mpd", "m3u"), ("m3u", "mpd"),
            ("pcf", "json"), ("woff2", "json"), ("jats", "json"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundSixteenFormatTests(unittest.TestCase):
    """End-to-end coverage for the 16th format expansion."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round16-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_agp_and_psl(self) -> None:
        agp = self.write(
            "asm.agp",
            "AGP VERSION 2.0\nchr1\t1\t10000\t1\tW\tcontig1\t1\t10000\t+\n"
            "chr1\t10001\t10100\t2\tN\t100\tclone\tyes\n",
        )
        self.assertEqual(sniff(agp), "agp")
        doc = self.load(convert(agp, self.work / "agp.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(len(doc["rows"]), 2)
        self.assertEqual(doc["rows"][0]["component"], "contig1")

        psl = self.write(
            "aln.psl",
            "psLayout version 3\n"
            "match  misMatch  repMatch  N-count  qNumInsert  qBaseInsert  tNumInsert  tBaseInsert  strand  "
            "qName  qSize  qStart  qEnd  tName  tSize  tStart  tEnd  blockCount  blockSizes  qStarts  tStarts\n"
            "10\t0\t0\t0\t0\t0\t0\t0\t+\tq1\t10\t0\t10\tt1\t100\t20\t30\t1\t10,\t0,\t20,\n",
        )
        self.assertEqual(sniff(psl), "psl")
        pdoc = self.load(convert(psl, self.work / "psl.json").target)
        assert isinstance(pdoc, dict)
        self.assertEqual(pdoc["rows"][0]["qName"], "q1")
        self.assertEqual(pdoc["rows"][0]["tStart"], 20)

    def test_ab1_chromatogram(self) -> None:
        tags = [
            (b"PBAS", 2, 2, 1, 8, b"ACGTACGT"),
            (b"PCON", 2, 1, 1, 8, bytes([20, 30, 40, 50, 20, 30, 40, 50])),
            (b"FWO_", 1, 2, 4, 4, b"ACGT"),
        ]
        data = bytearray()
        entries = []
        for name, number, elem_type, elem_size, count, payload in tags:
            offset = (
                int.from_bytes(payload.ljust(4, b"\x00"), "big")
                if len(payload) <= 4 else 128 + len(data)
            )
            if len(payload) > 4:
                data.extend(payload)
            entries.append(
                struct.pack(">4sihhiiiI", name, number, elem_type, elem_size,
                            count, len(payload), offset, 0)
            )
        header = bytearray(128)
        header[0:4] = b"ABIF"
        header[4:6] = (101).to_bytes(2, "big")
        header[6:34] = struct.pack(
            ">4sihhiiiI", b"tdir", 1, 1023, 28, len(entries), len(entries) * 28,
            128 + len(data), 0,
        )
        ab1 = self.write("seq.ab1", data=bytes(header) + bytes(data) + b"".join(entries))
        self.assertEqual(sniff(ab1), "ab1")
        fasta = convert(ab1, self.work / "ab1.fasta").target
        self.assertIn(">seq", fasta.read_text(encoding="utf-8"))
        self.assertIn("ACGTACGT", fasta.read_text(encoding="utf-8"))
        fastq = convert(ab1, self.work / "ab1.fastq").target.read_text(encoding="utf-8")
        self.assertIn("@seq", fastq)
        doc = self.load(convert(ab1, self.work / "ab1.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["sequence"], "ACGTACGT")

    def test_bai2_and_nacha(self) -> None:
        bai2 = self.write(
            "stmt.bai2",
            "01,COAC,12345,1,80,2,1,\n02,GROUP1,COAC,12345,1,80,2,\n"
            "03,123456789,USD,ACCT1,BALANCE,\n16,100,2500,,D,150,\n"
            "49,123456789,1,2500,0,\n98,GROUP1,1,4,\n99,1,5,1,\n",
        )
        self.assertEqual(sniff(bai2), "bai2")
        doc = self.load(convert(bai2, self.work / "bai2.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["records"][0]["type"], "file_header")

        fh = "101" + "1234567890" + "1234567890" + "260101" + "1200" + "A094101" + "DEST".ljust(20) + "ORIGIN".ljust(20) + " " * 64
        bh = "5" + "200" + "MY COMPANY".ljust(16) + "1234567890" + "PPD" + "PAYROLL".ljust(30) + "  " + "260101" + " " * 19
        ed = "6" + "27" + "123456780" + "12345678901234567" + "0000001000" + "JOHN DOE".ljust(15) + " " * 6 + "0" + "1234567"
        bc = "8" + "200" + "000001" + "0000001000" + "0000000000" + "123456789012" + " " * 39
        fc = "9" + "000001" + "000001" + "000001" + "0000001000" + "0000000000" + " " * 39
        nacha = self.write(
            "pay.ach",
            "\n".join(item[:94].ljust(94) for item in (fh, bh, ed, bc, fc)) + "\n",
        )
        self.assertEqual(sniff(nacha), "nacha")
        ndoc = self.load(convert(nacha, self.work / "nacha.json").target)
        assert isinstance(ndoc, dict)
        self.assertEqual(ndoc["records"][2]["amount"], "00000010.00")

    def test_pkcs7_and_crl(self) -> None:
        pkcs7 = self.write(
            "signed.pkcs7",
            "-----BEGIN PKCS7-----\n"
            + base64.b64encode(bytes.fromhex("301206092a864886f70d010702a0043002020101")).decode()
            + "\n-----END PKCS7-----\n",
        )
        self.assertEqual(sniff(pkcs7), "pkcs7")
        doc = self.load(convert(pkcs7, self.work / "pkcs7.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["content_type"], "signedData")

        crl = self.write(
            "revoke.crl",
            "-----BEGIN X509 CRL-----\n"
            + base64.b64encode(bytes.fromhex("300b06092a864886f70d010701")).decode()
            + "\n-----END X509 CRL-----\n",
        )
        self.assertEqual(sniff(crl), "crl")
        cdoc = self.load(convert(crl, self.work / "crl.json").target)
        assert isinstance(cdoc, dict)
        self.assertEqual(cdoc["der_bytes"], 13)

    def test_jspf_playlist(self) -> None:
        payload = {
            "playlist": {
                "title": "Mix",
                "track": [{"location": "file:///a.mp3", "title": "A", "duration": 120}],
            }
        }
        jspf = self.write("list.jspf", json.dumps(payload))
        self.assertEqual(sniff(jspf), "jspf")
        self.assertIn("#EXTM3U", convert(jspf, self.work / "list.m3u").target.read_text(encoding="utf-8"))
        self.assertEqual(self.load(convert(jspf, self.work / "list.json").target), payload)
        m3u = self.write("old.m3u", "#EXTM3U\n#EXTINF:120,A\nfile:///a.mp3\n")
        back = self.load(convert(m3u, self.work / "back.jspf").target)
        assert isinstance(back, dict)
        self.assertEqual(back["playlist"]["track"][0]["location"], "file:///a.mp3")

    def test_psf_and_pfb_fonts(self) -> None:
        psf = self.write("font.psf", data=b"\x36\x04\x01\x10" + bytes(8 * 16 * 96))
        self.assertEqual(sniff(psf), "psf")
        doc = self.load(convert(psf, self.work / "psf.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["glyph_count"], 96)
        png = convert(psf, self.work / "psf.png").target
        self.assertEqual(sniff(png), "png")

        ascii_part = b"/FontName /TestFont def\n/FontBBox [0 0 1000 1000] def\n"[:40].ljust(40, b" ")
        pfb = self.write(
            "type1.pfb",
            data=(
                b"\x80\x01" + struct.pack("<I", 40) + struct.pack("<H", 1) + ascii_part
                + b"\x80\x01" + struct.pack("<I", 0) + struct.pack("<H", 3)
            ),
        )
        self.assertEqual(sniff(pfb), "pfb")
        fdoc = self.load(convert(pfb, self.work / "pfb.json").target)
        assert isinstance(fdoc, dict)
        self.assertEqual(fdoc["fields"]["FontName"], "/TestFont")

    def test_fits_dcx_blp_gbr_images(self) -> None:
        from PIL import Image

        rgb = Image.new("RGB", (8, 8), "red")
        fits_header = (
            b"SIMPLE  =                    T".ljust(80)
            + b"BITPIX  =                    8".ljust(80)
            + b"NAXIS   =                    3".ljust(80)
            + b"NAXIS1  =                    3".ljust(80)
            + b"NAXIS2  =                    8".ljust(80)
            + b"NAXIS3  =                    8".ljust(80)
            + b"END".ljust(80)
        )
        fits = self.write(
            "astro.fits",
            data=fits_header.ljust(2880, b" ") + bytes([255, 0, 0] * 64).ljust(2880, b"\x00"),
        )
        self.assertEqual(sniff(fits), "fits")
        self.assertEqual(sniff(convert(fits, self.work / "fits.png").target), "png")

        pcx = self.work / "page.pcx"
        rgb.save(pcx, format="PCX")
        dcx = self.write(
            "multi.dcx",
            data=(
                struct.pack("<I", 0x3ADE68B1)
                + struct.pack("<I", 4 + 1024 * 4)
                + b"\x00" * (1023 * 4)
                + pcx.read_bytes()
            ),
        )
        self.assertEqual(sniff(dcx), "dcx")
        self.assertEqual(sniff(convert(dcx, self.work / "dcx.png").target), "png")

        blp = self.work / "raw.blp"
        rgb.convert("P").save(blp, format="BLP")
        self.assertEqual(sniff(blp), "blp")
        self.assertEqual(sniff(convert(blp, self.work / "blp.png").target), "png")
        self.assertEqual(sniff(convert(self.work / "blp.png", self.work / "back.blp").target), "blp")

        gbr = self.write(
            "brush.gbr",
            data=struct.pack(">IIIII", 28, 2, 4, 4, 1) + b"GIMP" + b"    "
            + b"Brush\x00" + bytes([255, 0, 0] * 16),
        )
        self.assertEqual(sniff(gbr), "gbr")
        self.assertEqual(sniff(convert(gbr, self.work / "gbr.png").target), "png")

    def test_passwd_osrelease_procfile(self) -> None:
        passwd = self.write(
            "etc.passwd",
            "root:x:0:0:root:/root:/bin/bash\ndaemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin\n",
        )
        self.assertEqual(sniff(passwd), "passwd")
        rows = self.load(convert(passwd, self.work / "passwd.json").target)
        assert isinstance(rows, list)
        self.assertEqual(rows[0]["uid"], "0")

        osrelease = self.write(
            "os-release",
            'NAME="Ubuntu"\nID=ubuntu\nVERSION_ID="24.04"\nPRETTY_NAME="Ubuntu 24.04 LTS"\n',
        )
        self.assertEqual(sniff(osrelease), "osrelease")
        odoc = self.load(convert(osrelease, self.work / "osrelease.json").target)
        assert isinstance(odoc, dict)
        self.assertEqual(odoc["ID"], "ubuntu")
        back = convert(self.work / "osrelease.json", self.work / "back.osrelease").target
        self.assertIn('ID="ubuntu"', back.read_text(encoding="utf-8"))

        procfile = self.write("Procfile", "web: python app.py\nworker: celery -A app worker\n")
        self.assertEqual(sniff(procfile), "procfile")
        prows = self.load(convert(procfile, self.work / "procfile.json").target)
        assert isinstance(prows, list)
        self.assertEqual(prows[0]["process"], "web")
        pback = convert(self.work / "procfile.json", self.work / "back.Procfile").target
        self.assertIn("web: python app.py", pback.read_text(encoding="utf-8"))

    def test_cyclonedx_sbom(self) -> None:
        cdx = self.write(
            "sbom.cdx.json",
            json.dumps({
                "bomFormat": "CycloneDX",
                "specVersion": "1.5",
                "version": 1,
                "components": [{"type": "library", "name": "requests", "version": "2.31.0"}],
            }),
        )
        self.assertEqual(sniff(cdx), "cyclonedx")
        doc = self.load(convert(cdx, self.work / "cdx.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["components"][0]["name"], "requests")
        self.assertIn("requests", convert(cdx, self.work / "cdx.csv").target.read_text(encoding="utf-8"))

        xml = self.write(
            "sbom.xml",
            '<bom xmlns="http://cyclonedx.org/schema/bom/1.5" version="1">'
            '<components><component type="library"><name>flask</name><version>3.0</version>'
            '</component></components></bom>',
        )
        self.assertEqual(sniff(xml), "cyclonedx")
        xdoc = self.load(convert(xml, self.work / "cdx-xml.json").target)
        assert isinstance(xdoc, dict)
        self.assertEqual(xdoc["components"][0]["name"], "flask")

    def test_djot_and_winlog(self) -> None:
        djot = self.write(
            "doc.djot",
            "# Hello\n\nSome _emphasis_ and *strong*.\n\n::: {#note}\nA div.\n:::\n",
        )
        self.assertEqual(sniff(djot), "djot")
        html = convert(djot, self.work / "doc.html").target.read_text(encoding="utf-8")
        self.assertIn("<h1>Hello</h1>", html)
        self.assertIn("<em>emphasis</em>", html)
        self.assertIn("<strong>strong</strong>", html)
        self.assertIn("<div>", html)

        winlog = self.write(
            "events.evtx",
            '<Events><Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event">'
            '<System><Provider Name="Service Control Manager"/><EventID>7036</EventID>'
            '<Level>4</Level><TimeCreated SystemTime="2026-01-01T00:00:00Z"/>'
            '<Channel>System</Channel><Computer>host1</Computer></System>'
            '<EventData><Data Name="param1">Spooler</Data></EventData></Event></Events>',
        )
        self.assertEqual(sniff(winlog), "winlog")
        doc = self.load(convert(winlog, self.work / "winlog.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rows"][0]["EventID"], "7036")
        self.assertEqual(doc["rows"][0]["param1"], "Spooler")

    def test_round16_aliases_and_routes(self) -> None:
        expected = {
            "agp": "ncbiagp", "psl": "blatpsl", "ab1": "abif",
            "bai2": "bankadministration", "nacha": "achfile",
            "pkcs7": "cms", "crl": "pemcrl", "jspf": "jsonplaylist",
            "psf": "pcscreenfont", "pfb": "type1font",
            "fits": "fitsimage", "dcx": "inteldcx", "blp": "blizzardblp",
            "gbr": "gimpbrush", "passwd": "etcpasswd", "osrelease": "lsbrelease",
            "procfile": "herokuprocfile", "cyclonedx": "cyclonedxsbom",
            "djot": "djotmarkup", "winlog": "wineventlog",
        }
        for canonical, alias in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(normalize(canonical), canonical)
                self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("agp", "json"), ("psl", "csv"), ("ab1", "fasta"), ("ab1", "fastq"),
            ("bai2", "json"), ("nacha", "csv"), ("pkcs7", "json"), ("crl", "csv"),
            ("jspf", "m3u"), ("m3u", "jspf"), ("psf", "png"), ("pfb", "json"),
            ("fits", "png"), ("dcx", "png"), ("blp", "png"), ("png", "blp"),
            ("gbr", "png"), ("passwd", "csv"), ("osrelease", "json"),
            ("json", "osrelease"), ("procfile", "json"), ("json", "procfile"),
            ("cyclonedx", "csv"), ("csv", "cyclonedx"), ("djot", "html"),
            ("md", "djot"), ("winlog", "csv"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundSeventeenFormatTests(unittest.TestCase):
    """End-to-end coverage for the 17th format expansion."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round17-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_x12_and_edifact(self) -> None:
        isa = "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       *230101*1200*U*00401*000000001*0*P*:"
        x12 = self.write(
            "order.x12",
            isa + "~"
            "GS*PO*SENDER*RECEIVER*20230101*1200*1*X*004010~"
            "ST*850*0001~"
            "BEG*00*SA*PO123**20230101~"
            "SE*2*0001~GE*1*1~IEA*1*000000001~\n",
        )
        self.assertEqual(sniff(x12), "x12")
        doc = self.load(convert(x12, self.work / "x12.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["control_number"], "000000001")
        self.assertEqual(doc["groups"][0]["functional_id"], "PO")
        self.assertEqual(doc["groups"][0]["transactions"][0]["segments"][0], "BEG*00*SA*PO123**20230101")
        csv = (convert(x12, self.work / "x12.csv").target).read_text(encoding="utf-8")
        self.assertIn("BEG", csv)

        edifact = self.write(
            "order.edi",
            "UNB+UNOC:3+SENDER:ZZ+RECV:ZZ+230101:1200+1'"
            "UNH+1+ORDERS:D:96A:UN'"
            "BGM+220+PO1'"
            "UNT+3+1'"
            "UNZ+1+1'\n",
        )
        self.assertEqual(sniff(edifact), "edifact")
        doc = self.load(convert(edifact, self.work / "edi.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["sender"], "SENDER")
        self.assertEqual(doc["messages"][0]["type"], "ORDERS")
        self.assertIn("BGM+220+PO1", doc["messages"][0]["segments"])

    def test_hl7_and_xbrl(self) -> None:
        hl7 = self.write(
            "msg.hl7",
            "MSH|^~\\&|SENDING_APP|SEND_FAC|RECV_APP|RECV_FAC|202301011200||ADT^A01|MSG00001|P|2.3\n"
            "EVN|A01|20230101\n"
            "PID|1||12345^^^HOSP^MR||DOE^JOHN||19800101|M\n",
        )
        self.assertEqual(sniff(hl7), "hl7")
        doc = self.load(convert(hl7, self.work / "hl7.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["message_type"], "ADT^A01")
        self.assertEqual(len(doc["segments"]), 3)

        xbrl = self.write(
            "report.xbrl",
            '<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance">'
            '<xbrli:context id="c1"><xbrli:entity><xbrli:identifier scheme="http://x">ACME</xbrli:identifier></xbrli:entity>'
            "<xbrli:period><xbrli:startDate>2022-01-01</xbrli:startDate><xbrli:endDate>2022-12-31</xbrli:endDate></xbrli:period></xbrli:context>"
            '<my:Assets xmlns:my="http://acme.com/xbrl" contextRef="c1" decimals="2">1234.56</my:Assets>'
            '<my:Liabilities xmlns:my="http://acme.com/xbrl" contextRef="c1">100</my:Liabilities>'
            "</xbrli:xbrl>",
        )
        self.assertEqual(sniff(xbrl), "xbrl")
        doc = self.load(convert(xbrl, self.work / "xbrl.json").target)
        assert isinstance(doc, dict)
        names = [fact["name"] for fact in doc["facts"]]
        self.assertIn("Assets", names)
        self.assertIn("Liabilities", names)
        self.assertEqual(doc["contexts"][0]["entity"], "ACME")

    def test_taskpaper_and_gemtext(self) -> None:
        taskpaper = self.write(
            "todo.taskpaper",
            "Home:\n"
            "\t- Call the dentist @phone @due(2027-01-05)\n"
            "- Buy milk @errand\n",
        )
        self.assertEqual(sniff(taskpaper), "taskpaper")
        doc = self.load(convert(taskpaper, self.work / "todo.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["projects"][0]["project"], "Home")
        tasks = doc["projects"][0]["tasks"]
        self.assertEqual(tasks[0]["tags"][1]["name"], "due")
        md = (convert(taskpaper, self.work / "todo.md").target).read_text(encoding="utf-8")
        self.assertIn("Buy milk", md)

        gemtext = self.write(
            "index.gmi",
            "# My capsule\n"
            "=> gemini://example.com/ Home page\n"
            "=> gemini://example.com/about\n"
            "## Notes\n"
            "* First item\n"
            "> A quote line\n"
            "```\n"
            "plain pre text\n"
            "```\n",
        )
        self.assertEqual(sniff(gemtext), "gemtext")
        md = (convert(gemtext, self.work / "index.md").target).read_text(encoding="utf-8")
        self.assertIn("# My capsule", md)
        self.assertIn("[Home page](gemini://example.com/)", md)
        self.assertIn("- First item", md)
        html = (convert(gemtext, self.work / "index.html").target).read_text(encoding="utf-8")
        self.assertIn('<a href="gemini://example.com/about">gemini://example.com/about</a>', html)
        self.assertIn("<pre><code>plain pre text</code></pre>", html)
        md_source = self.write("page.md", "# Title\n[link](gemini://x)\n- item\n")
        back = (convert(md_source, self.work / "page.gmi").target).read_text(encoding="utf-8")
        self.assertIn("# Title", back)
        self.assertIn("=> gemini://x link", back)
        self.assertIn("* item", back)

    def test_htpasswd_and_group(self) -> None:
        htpasswd = self.write(
            "htpasswd",
            "alice:$apr1$xyz$abcdef1234567890\nbob:{SHA}W6ph5Mm5Pz8GgiULbPgzG37mj9g=\ncarol:$2y$10$abcdefghijklmnopqrstuv\n",
        )
        self.assertEqual(sniff(htpasswd), "htpasswd")
        doc = self.load(convert(htpasswd, self.work / "htpasswd.json").target)
        assert isinstance(doc, list)
        algorithms = {row["user"]: row["algorithm"] for row in doc}
        self.assertEqual(algorithms["alice"], "apr1")
        self.assertEqual(algorithms["bob"], "sha1")
        self.assertEqual(algorithms["carol"], "bcrypt")

        group = self.write("group", "root:x:0:root\nadm:x:4:root,adm,daemon\nusers:x:100:\n")
        self.assertEqual(sniff(group), "group")
        rows = self.load(convert(group, self.work / "group.json").target)
        assert isinstance(rows, list)
        by_name = {row["group"]: row for row in rows}
        self.assertEqual(by_name["adm"]["members"], ["root", "adm", "daemon"])
        self.assertEqual(by_name["users"]["gid"], 100)

    def test_sourceslist_roundtrip(self) -> None:
        sources = self.write(
            "sources.list",
            "# Ubuntu repos\n"
            "deb http://archive.ubuntu.com/ubuntu noble main restricted\n"
            "deb-src [arch=amd64] http://archive.ubuntu.com/ubuntu noble universe\n",
        )
        self.assertEqual(sniff(sources), "sourceslist")
        doc = self.load(convert(sources, self.work / "sources.json").target)
        assert isinstance(doc, list)
        self.assertEqual(doc[1]["type"], "deb-src")
        self.assertEqual(doc[1]["options"], {"arch": "amd64"})
        back = (convert(self.work / "sources.json", self.work / "back.sourceslist").target).read_text(encoding="utf-8")
        self.assertIn("deb-src [arch=amd64] http://archive.ubuntu.com/ubuntu noble universe", back)

    def test_requirements_roundtrip(self) -> None:
        requirements = self.write(
            "requirements.txt",
            "# pinned deps\nrequests==2.31.0\nflask>=2.0 ; python_version >= '3.8'\npytest~=7.4\n",
        )
        self.assertEqual(sniff(requirements), "requirements")
        doc = self.load(convert(requirements, self.work / "req.json").target)
        assert isinstance(doc, list)
        by_name = {row["name"]: row for row in doc}
        self.assertEqual(by_name["requests"]["version"], "==2.31.0")
        self.assertIn("python_version", by_name["flask"]["marker"])
        back = (convert(self.work / "req.json", self.work / "back.requirements").target).read_text(encoding="utf-8")
        self.assertIn("requests==2.31.0", back)
        self.assertIn("pytest~=7.4", back)

    def test_exports_roundtrip(self) -> None:
        exports = self.write(
            "exports",
            "# NFS exports\n/srv/nfs4 *(rw,sync,no_subtree_check)\n/home 10.0.0.0/24(rw) 192.168.1.10(ro)\n",
        )
        self.assertEqual(sniff(exports), "exports")
        doc = self.load(convert(exports, self.work / "exports.json").target)
        assert isinstance(doc, list)
        home = doc[1]
        self.assertEqual(home["path"], "/home")
        self.assertEqual(home["clients"][1], {"host": "192.168.1.10", "options": "ro"})
        back = (convert(self.work / "exports.json", self.work / "back.exports").target).read_text(encoding="utf-8")
        self.assertIn("/home 10.0.0.0/24(rw) 192.168.1.10(ro)", back)

    def test_iptables_and_dmesg(self) -> None:
        iptables = self.write(
            "rules.iptables",
            "# Generated by iptables-save\n"
            "*filter\n"
            ":INPUT ACCEPT [0:0]\n"
            "-A INPUT -m state --state RELATED,ESTABLISHED -j ACCEPT\n"
            "-A INPUT -p tcp -m tcp --dport 22 -j ACCEPT\n"
            "COMMIT\n"
            "*nat\n"
            "-A POSTROUTING -s 10.0.0.0/8 -j MASQUERADE\n"
            "COMMIT\n",
        )
        self.assertEqual(sniff(iptables), "iptables")
        doc = self.load(convert(iptables, self.work / "rules.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rule_count"], 3)
        tables = {table["table"]: table for table in doc["tables"]}
        self.assertEqual(tables["nat"]["rules"], ["-A POSTROUTING -s 10.0.0.0/8 -j MASQUERADE"])

        dmesg = self.write(
            "dmesg.log",
            "[    0.000000] Linux version 6.1.0 (gcc 12)\n"
            "[    0.123456] usb 1-1: new high-speed USB device\n"
            "[   12.345678] systemd[1]: Started Session 1.\n",
        )
        self.assertEqual(sniff(dmesg), "dmesg")
        rows = self.load(convert(dmesg, self.work / "dmesg.json").target)
        assert isinstance(rows, list)
        self.assertEqual(rows[1]["subsystem"], "usb 1-1")
        self.assertEqual(rows[1]["timestamp"], 0.123456)
        self.assertEqual(rows[2]["subsystem"], "systemd[1]")

    def test_strace_and_vw(self) -> None:
        strace = self.write(
            "trace.strace",
            'openat(AT_FDCWD, "/etc/passwd", O_RDONLY) = 3\n'
            "close(3) = 0\n"
            "--- SIGCHLD {si_signo=SIGCHLD} ---\n"
            "exit_group(0) = ?\n",
        )
        self.assertEqual(sniff(strace), "strace")
        rows = self.load(convert(strace, self.work / "trace.json").target)
        assert isinstance(rows, list)
        calls = [row["call"] for row in rows]
        self.assertEqual(calls, ["openat", "close", "exit_group"])

        vw = self.write(
            "train.vw",
            "1 1.0 tag1 |f price:0.53 sqft:0.15 age:0.21\n"
            "0 2.0 tag2 |f price:0.23 sqft:0.34 age:0.54 |h neighborhood:1\n",
        )
        self.assertEqual(sniff(vw), "vw")
        rows = self.load(convert(vw, self.work / "train.json").target)
        assert isinstance(rows, list)
        self.assertEqual(rows[0]["label"], 1.0)
        self.assertEqual(rows[0]["namespaces"][0]["features"]["price"], 0.53)
        self.assertEqual(len(rows[1]["namespaces"]), 2)

    def test_axt_and_chain(self) -> None:
        axt = self.write(
            "aln.axt",
            "chr1 4706 9532 chr1 12117 16944 + 1 9\n"
            "AAA-GGGA\n"
            "AAAAGGGA\n"
            "\n"
            "chr2 100 140 chr2 200 240 - 2 5\n"
            "ACGTACGTA\n"
            "ACGT-CGTA\n",
        )
        self.assertEqual(sniff(axt), "axt")
        doc = self.load(convert(axt, self.work / "aln.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rows"][0]["tName"], "chr1")
        self.assertEqual(doc["rows"][0]["tSeq"], "AAA-GGGA")
        self.assertEqual(len(doc["rows"]), 2)

        chain = self.write(
            "lift.chain",
            "chain 9 chr1 25000000 + 1000000 1001200 chr2 25000000 - 1000000 1001200 2\n"
            "16\n"
            "4 0 4\n"
            "79\n"
            "\n"
            "chain 5 chr3 5000000 + 100 500 chr3 5000000 + 100 500 3\n"
            "400\n",
        )
        self.assertEqual(sniff(chain), "chain")
        doc = self.load(convert(chain, self.work / "lift.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rows"][0]["ungapped_size"], 99)
        self.assertEqual(doc["rows"][1]["ungapped_size"], 400)

    def test_pfa_and_poscar(self) -> None:
        pfa = self.write(
            "font.pfa",
            "%!PS-AdobeFont-1.0: TestFont 001.001\n"
            "/FontName /TestFont def\n"
            "/FullName (Test Font) readonly def\n"
            "/FamilyName (Test) readonly def\n"
            "/Weight (Regular) readonly def\n"
            "/ItalicAngle 0 def\n"
            "/FontType 1 def\n"
            "/FontMatrix [0.001 0 0 0.001 0 0] readonly def\n"
            "/Encoding StandardEncoding def\n"
            "currentfile eexec\n"
            "0000000000000000000000000000000000000000\n",
        )
        self.assertEqual(sniff(pfa), "pfa")
        doc = self.load(convert(pfa, self.work / "font.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["fields"]["FontName"], "/TestFont")
        self.assertEqual(doc["fields"]["FontType"], "1")
        self.assertTrue(doc["metrics"]["has_eexec"])

        poscar = self.write(
            "POSCAR",
            "Cubic BN\n"
            "   1.0\n"
            "     0.0    2.767    2.767\n"
            "     2.767  0.0      2.767\n"
            "     2.767  2.767    0.0\n"
            "  B N\n"
            "  1 1\n"
            "Selective dynamics\n"
            "Direct\n"
            "  0.00  0.00  0.00   T T T\n"
            "  0.50  0.50  0.50   T T T\n",
        )
        self.assertEqual(sniff(poscar), "poscar")
        doc = self.load(convert(poscar, self.work / "poscar.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["species"], ["B", "N"])
        self.assertEqual(doc["coordinates"], "direct")
        self.assertTrue(doc["selective_dynamics"])
        self.assertEqual(len(doc["atoms"]), 2)

    def test_gpkg_geopackage(self) -> None:
        path = self.work / "sample.gpkg"
        import sqlite3

        connection = sqlite3.connect(path)
        cursor = connection.cursor()
        cursor.execute("PRAGMA application_id = 1196444487")  # 0x47504B47 "GPKG"
        cursor.execute(
            "CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT, srs_id INTEGER, organization TEXT, organization_coordsys_id INTEGER)"
        )
        cursor.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, identifier TEXT, srs_id INTEGER)")
        cursor.execute(
            "CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, geometry_type_name TEXT, srs_id INTEGER)"
        )
        cursor.execute("CREATE TABLE cities (id INTEGER PRIMARY KEY, name TEXT)")
        cursor.execute("INSERT INTO gpkg_spatial_ref_sys VALUES ('WGS 84 geodetic', 4326, 'EPSG', 4326)")
        cursor.execute("INSERT INTO gpkg_contents VALUES ('cities', 'features', 'Cities', 4326)")
        cursor.execute("INSERT INTO gpkg_geometry_columns VALUES ('cities', 'geom', 'POINT', 4326)")
        cursor.execute("INSERT INTO cities VALUES (1, 'Berlin')")
        connection.commit()
        connection.close()

        self.assertEqual(sniff(path), "gpkg")
        doc = self.load(convert(path, self.work / "gpkg.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["tables"][0]["table"], "cities")
        self.assertEqual(doc["tables"][0]["data_type"], "features")
        self.assertEqual(doc["geometry_columns"][0]["geometry_type"], "POINT")
        self.assertEqual(doc["srs"][0]["srs_id"], 4326)
        self.assertEqual(doc["row_counts"]["cities"], 1)

    def test_round17_aliases_and_routes(self) -> None:
        aliases = {
            "x12": ("x12", "ansix12", "edix12"),
            "edifact": ("edifact", "unedifact", "edi"),
            "hl7": ("hl7", "hl7v2"),
            "xbrl": ("xbrl", "ixbrl"),
            "taskpaper": ("taskpaper", "tasklist"),
            "gemtext": ("gemtext", "gmi"),
            "htpasswd": ("htpasswd", "apachehtpasswd"),
            "group": ("group", "unixgroup"),
            "sourceslist": ("sourceslist", "aptsources"),
            "requirements": ("requirements", "piprequirements"),
            "exports": ("exports", "nfsexports"),
            "iptables": ("iptables", "iptablessave"),
            "dmesg": ("dmesg", "kernellog"),
            "strace": ("strace", "syscalltrace"),
            "vw": ("vw", "vowpalwabbit"),
            "axt": ("axt", "ucscaxt"),
            "chain": ("chain", "ucscchain"),
            "pfa": ("pfa", "type1ascii"),
            "poscar": ("poscar", "vaspposcar"),
            "gpkg": ("gpkg", "geopackage"),
        }
        for canonical, names in aliases.items():
            for alias in names:
                with self.subTest(alias=alias):
                    self.assertEqual(normalize(canonical), canonical)
                    self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("x12", "json"), ("edifact", "csv"), ("hl7", "tsv"), ("xbrl", "csv"),
            ("taskpaper", "md"), ("gemtext", "html"), ("md", "gemtext"),
            ("htpasswd", "json"), ("group", "csv"), ("sourceslist", "json"),
            ("json", "sourceslist"), ("requirements", "json"),
            ("json", "requirements"), ("exports", "json"), ("json", "exports"),
            ("iptables", "json"), ("dmesg", "csv"), ("strace", "json"),
            ("vw", "csv"), ("axt", "json"), ("chain", "csv"), ("pfa", "json"),
            ("poscar", "json"), ("gpkg", "json"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundEighteenFormatTests(unittest.TestCase):
    """End-to-end coverage for the 18th format expansion."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round18-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_exe_and_elf(self) -> None:
        data = bytearray(64 + 24 + 240 + 80)
        data[0:2] = b"MZ"
        struct.pack_into("<I", data, 0x3C, 64)
        data[64:68] = b"PE\x00\x00"
        struct.pack_into("<HHIIIHH", data, 68, 0x8664, 2, 0, 0, 0, 240, 0x0022)
        opt = 64 + 24
        struct.pack_into("<H", data, opt, 0x20B)
        struct.pack_into("<I", data, opt + 16, 0x1000)
        struct.pack_into("<Q", data, opt + 24, 0x140000000)
        struct.pack_into("<H", data, opt + 68, 3)
        for i, name in enumerate((b".text\x00\x00\x00", b".rdata\x00\x00")):
            off = opt + 240 + i * 40
            data[off:off + 8] = name
            struct.pack_into("<I", data, off + 36, 0x60000020)
        exe = self.write("demo.exe", data=bytes(data))
        self.assertEqual(sniff(exe), "exe")
        doc = self.load(convert(exe, self.work / "exe.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["machine"], "x86-64")
        self.assertEqual(doc["optional_header"]["format"], "pe32+")
        self.assertEqual(doc["optional_header"]["subsystem"], "windows-console")
        self.assertEqual(doc["sections_count"], 2)
        csv = (convert(exe, self.work / "exe.csv").target).read_text(encoding="utf-8")
        self.assertIn(".text", csv)

        elf_data = bytearray(128 + 128 + 8)
        elf_data[:4] = b"\x7fELF"
        elf_data[4] = 2
        elf_data[5] = 1
        struct.pack_into("<HHI", elf_data, 16, 3, 62, 1)
        struct.pack_into("<QQQ", elf_data, 24, 0x1000, 64, 128)
        struct.pack_into("<IHHHHHH", elf_data, 48, 0, 64, 56, 1, 64, 2, 1)
        struct.pack_into("<IIQQQQQQ", elf_data, 64, 1, 5, 0, 0, 0, 256, 256, 4096)
        stroff = 256
        elf_data[stroff:stroff + 8] = b"\x00.text\x00"
        struct.pack_into("<IIQQQQIIQQ", elf_data, 128 + 64, 1, 3, 0, 0, stroff, 7, 0, 0, 0, 0)
        elf = self.write("demo.elf", data=bytes(elf_data))
        self.assertEqual(sniff(elf), "elf")
        doc = self.load(convert(elf, self.work / "elf.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["type"], "shared")
        self.assertEqual(doc["machine"], "x86-64")
        self.assertEqual(doc["sections"][1]["name"], ".text")
        self.assertEqual(doc["program_headers"][0]["type"], "load")

    def test_macho_wasm_and_class(self) -> None:
        fat = bytearray(8 + 20 + 12)
        fat[:4] = b"\xca\xfe\xba\xbe"
        struct.pack_into(">I", fat, 4, 1)
        struct.pack_into(">IIIII", fat, 8, 0x01000007, 3, 28, 12, 12)
        fat[28:32] = b"\xcf\xfa\xed\xfe"
        fatmac = self.write("demo.fat", data=bytes(fat))
        self.assertEqual(sniff(fatmac), "macho")
        doc = self.load(convert(fatmac, self.work / "fat.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["format"], "mach-o-fat")
        self.assertEqual(doc["slices"][0]["cpu"], "x86-64")

        le = bytearray(56 + 24)
        le[:4] = b"\xcf\xfa\xed\xfe"
        struct.pack_into("<IIIII", le, 4, 0x01000007, 3, 2, 1, 24)
        struct.pack_into("<II", le, 32, 0x1B, 24)
        le[40:56] = bytes(range(16))
        macho = self.write("demo.dylib", data=bytes(le))
        self.assertEqual(sniff(macho), "macho")
        doc = self.load(convert(macho, self.work / "macho.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["bits"], 64)
        self.assertEqual(doc["load_command_list"][0]["uuid"], bytes(range(16)).hex())

        body = bytes([4]) + b"test"
        wasm = self.write(
            "demo.wasm",
            data=b"\x00asm" + struct.pack("<I", 1) + bytes([0, len(body)]) + body,
        )
        self.assertEqual(sniff(wasm), "wasm")
        doc = self.load(convert(wasm, self.work / "wasm.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["sections"][0]["name"], "test")

        utf8 = bytes([1]) + struct.pack(">H", 7) + b"Example"
        cls = bytes([7]) + struct.pack(">H", 1)
        class_data = (
            b"\xca\xfe\xba\xbe" + struct.pack(">HH", 0, 52)
            + struct.pack(">H", 3) + utf8 + cls
            + struct.pack(">HHHHHH", 0x0021, 2, 0, 0, 2, 3)
            + struct.pack(">H", 1)
        )
        klass = self.write("Example.class", data=class_data)
        self.assertEqual(sniff(klass), "class")
        doc = self.load(convert(klass, self.work / "class.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["class_file_version"], "52.0")
        self.assertEqual(doc["this_class"], "Example")
        self.assertEqual(doc["methods_count"], 3)

    def test_lnk_dcm_and_swf(self) -> None:
        lnk_data = bytearray(76 + 2 + 20)
        lnk_data[0:4] = b"\x4c\x00\x00\x00"
        lnk_data[4:20] = bytes.fromhex("0114020000000000c000000000000046")
        struct.pack_into("<I", lnk_data, 20, 0x0088)
        struct.pack_into("<I", lnk_data, 24, 0x20)
        struct.pack_into("<Q", lnk_data, 52, 1024)
        struct.pack_into("<H", lnk_data, 76, 10)
        lnk_data[78:98] = "target.lnk".encode("utf-16-le")
        lnk = self.write("shortcut.lnk", data=bytes(lnk_data))
        self.assertEqual(sniff(lnk), "lnk")
        doc = self.load(convert(lnk, self.work / "lnk.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["strings"]["relative_path"], "target.lnk")
        self.assertEqual(doc["file_size"], 1024)

        element = (
            struct.pack("<HH", 0x0002, 0x0010) + b"UI" + struct.pack("<H", 20)
            + b"1.2.840.10008.1.2.1\x00"
        )
        dcm = self.write("scan.dcm", data=b"\x00" * 128 + b"DICM" + element)
        self.assertEqual(sniff(dcm), "dcm")
        doc = self.load(convert(dcm, self.work / "dcm.json").target)
        assert isinstance(doc, dict)
        self.assertIn("explicit VR little endian", doc["transfer_syntax"])
        self.assertEqual(doc["meta_elements"][0]["tag"], "TransferSyntaxUID")

        nbits = 15
        total_bits = 5 + 4 * nbits
        size = (total_bits + 7) // 8
        accumulator = nbits << (total_bits - 5)
        shift = total_bits - 5 - nbits
        for value in (0, 5500, 0, 4000):
            accumulator |= value << shift
            shift -= nbits
        accumulator <<= 8 * size - total_bits
        body = accumulator.to_bytes(size, "big") + struct.pack("<HH", 24 << 8, 1)
        body += struct.pack("<H", 0)
        swf = self.write(
            "anim.swf",
            data=b"CWS" + bytes([6]) + struct.pack("<I", 8 + len(body))
            + zlib.compress(body),
        )
        self.assertEqual(sniff(swf), "swf")
        doc = self.load(convert(swf, self.work / "swf.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 6)
        self.assertEqual(doc["compression"], "zlib")
        self.assertEqual(doc["frame_count"], 1)
        self.assertEqual(doc["stage_rect_twips"]["xmax"], 5500)

    def test_jxl_xcf_and_dta(self) -> None:
        container = b"\x00\x00\x00\x0cJXL \r\n\x87\n"
        ftyp = struct.pack(">I", 16) + b"ftyp" + b"jxl " + struct.pack(">I", 0)
        jxl = self.write("cover.jxl", data=container + ftyp)
        self.assertEqual(sniff(jxl), "jxl")
        doc = self.load(convert(jxl, self.work / "jxl.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["boxes"][0]["brand"], "jxl ")
        raw = self.write("raw.jxl", data=b"\xff\x0a" + b"\x08" * 32)
        self.assertEqual(sniff(raw), "jxl")
        doc = self.load(convert(raw, self.work / "raw.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["container"], "naked codestream")

        xcf = self.write(
            "paint.xcf",
            data=b"gimp xcf file" + struct.pack(">III", 640, 480, 0)
            + struct.pack(">II", 0, 0) + struct.pack(">I", 0) * 2,
        )
        self.assertEqual(sniff(xcf), "xcf")
        doc = self.load(convert(xcf, self.work / "xcf.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["width"], 640)
        self.assertEqual(doc["base_type"], "RGB")

        dta = self.write(
            "data.dta",
            text=(
                "<stata_dta><header><release>118</release><byteorder>LSF</byteorder>"
                "<K>3</K><N>100</N><label>demo</label><timestamp>01 Jan 2026</timestamp>"
                "</header><map>0100000000000000</map>"
            ),
        )
        self.assertEqual(sniff(dta), "dta")
        doc = self.load(convert(dta, self.work / "dta.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["release"], "118")
        self.assertEqual(doc["observations"], 100)

    def test_dmg_and_cab(self) -> None:
        trailer = bytearray(512)
        trailer[0:4] = b"koly"
        struct.pack_into(">I", trailer, 4, 4)
        struct.pack_into(">Q", trailer, 8, 512)
        struct.pack_into(">I", trailer, 16, 0)
        struct.pack_into(">Q", trailer, 32, 1024)
        struct.pack_into(">I", trailer, 60, 1)
        trailer[64:80] = bytes(range(16))
        struct.pack_into(">I", trailer, 80, 2)
        struct.pack_into(">I", trailer, 84, 128)
        trailer[88:216] = b"\x01" * 128
        plist = (
            b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict>"
            b"<key>blkx</key><string>blkx-data</string></dict></plist>"
        )
        trailer[216:216 + len(plist)] = plist
        dmg = self.write("disk.dmg", data=b"\x00" * 512 + bytes(trailer))
        self.assertEqual(sniff(dmg), "dmg")
        doc = self.load(convert(dmg, self.work / "dmg.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["data_fork_length"], 1024)
        self.assertEqual(doc["segment_id"], bytes(range(16)).hex())
        self.assertIn("blkx", json.dumps(doc.get("resource_fork_properties", {})))

        cab_data = bytearray(36 + 8 + 16 + 10 + 1)
        cab_data[0:4] = b"MSCF"
        struct.pack_into("<I", cab_data, 8, len(cab_data))
        struct.pack_into("<I", cab_data, 16, 44)
        cab_data[24] = 3
        cab_data[25] = 1
        struct.pack_into("<H", cab_data, 26, 1)
        struct.pack_into("<H", cab_data, 28, 1)
        struct.pack_into("<H", cab_data, 32, 0xABCD)
        struct.pack_into("<I", cab_data, 36, 44)
        struct.pack_into("<H", cab_data, 40, 1)
        struct.pack_into("<H", cab_data, 42, 1)  # MSZIP
        struct.pack_into("<I", cab_data, 44, 10)
        struct.pack_into("<H", cab_data, 58, 0x20)
        cab_data[60:70] = b"readme.txt"
        cab_data[70] = 0
        cab = self.write("pack.cab", data=bytes(cab_data))
        self.assertEqual(sniff(cab), "cab")
        doc = self.load(convert(cab, self.work / "cab.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], "1.3")
        self.assertEqual(doc["folders"][0]["compression"], "MSZIP")
        self.assertEqual(doc["files"][0]["name"], "readme.txt")

    def test_dxf_pom_and_topojson(self) -> None:
        dxf = self.write(
            "draw.dxf",
            text=(
                "999\nAutoCAD DXF\n0\nSECTION\n2\nHEADER\n"
                "9\n$ACADVER\n1\nAC1032\n0\nENDSEC\n"
                "0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLAYER\n"
                "0\nLAYER\n2\nWalls\n0\nENDTAB\n0\nENDSEC\n"
                "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\nWalls\n"
                "0\nLINE\n8\nWalls\n0\nCIRCLE\n8\nFixtures\n0\nENDSEC\n0\nEOF\n"
            ),
        )
        self.assertEqual(sniff(dxf), "dxf")
        doc = self.load(convert(dxf, self.work / "dxf.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["entity_count"], 3)
        self.assertEqual(doc["header_variables"]["$ACADVER"], "AC1032")
        self.assertIn("Walls", [layer["name"] for layer in doc["layers"]])
        csv = (convert(dxf, self.work / "dxf.csv").target).read_text(encoding="utf-8")
        self.assertIn("LINE", csv)

        pom = self.write(
            "pom.pom",
            text=(
                '<?xml version="1.0"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
                "  <modelVersion>4.0.0</modelVersion>\n  <groupId>com.example</groupId>\n"
                "  <artifactId>demo</artifactId>\n  <version>1.0.0</version>\n"
                "  <dependencies>\n    <dependency>\n      <groupId>junit</groupId>\n"
                "      <artifactId>junit</artifactId>\n      <version>4.13</version>\n"
                "      <scope>test</scope>\n    </dependency>\n  </dependencies>\n</project>\n"
            ),
        )
        self.assertEqual(sniff(pom), "pom")
        doc = self.load(convert(pom, self.work / "pom.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["artifact_id"], "demo")
        self.assertEqual(doc["dependency_count"], 1)
        self.assertEqual(doc["dependencies"][0]["scope"], "test")

        topo = self.write(
            "map.topojson",
            text=json.dumps({
                "type": "Topology",
                "transform": {"scale": [0.5, 0.5], "translate": [0.0, 0.0]},
                "arcs": [[[10, 20], [2, 0], [0, 2]], [[1, 1], [-1, -1]]],
                "objects": {
                    "area": {
                        "type": "Polygon", "arcs": [[0, -2]],
                        "id": "z1", "properties": {"name": "Zone"},
                    },
                },
            }),
        )
        self.assertEqual(sniff(topo), "topojson")
        geojson = (convert(topo, self.work / "map.geojson").target).read_text(encoding="utf-8")
        geo = json.loads(geojson)
        self.assertEqual(geo["type"], "FeatureCollection")
        ring = geo["features"][0]["geometry"]["coordinates"][0]
        self.assertEqual(ring[0], [5.0, 10.0])
        self.assertEqual(len(ring), 5)
        self.assertEqual(ring[3], [0.0, 0.0])  # negative arc index -> reversed
        doc = self.load(convert(topo, self.work / "topo.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["arc_count"], 2)
        self.assertTrue(doc["quantized"])

    def test_urlfile_strings_webloc_and_htaccess(self) -> None:
        urlfile = self.write(
            "link.url", text="[InternetShortcut]\nURL=https://example.com/docs\nIconIndex=0\n",
        )
        self.assertEqual(sniff(urlfile), "urlfile")
        doc = self.load(convert(
            urlfile, self.work / "url.json",
            source_format="urlfile", target_format="json", overwrite=True,
        ).target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["url"], "https://example.com/docs")
        webloc_out = (convert(
            urlfile, self.work / "link.back.webloc",
            source_format="urlfile", target_format="webloc", overwrite=True,
        ).target).read_text(encoding="utf-8")
        self.assertIn("https://example.com/docs", webloc_out)
        url_out = (convert(
            self.work / "link.back.webloc", self.work / "link.back2.url",
            source_format="webloc", target_format="url", overwrite=True,
        ).target).read_text(encoding="utf-8")
        self.assertEqual(url_out.strip(), "https://example.com/docs")

        webloc = self.write(
            "page.webloc",
            text=(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0">\n<dict>\n\t<key>URL</key>\n'
                "\t<string>https://example.org</string>\n</dict>\n</plist>\n"
            ),
        )
        self.assertEqual(sniff(webloc), "webloc")
        doc = self.load(convert(webloc, self.work / "webloc.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["url"], "https://example.org")

        strings = self.write(
            "Localizable.strings",
            text='/* demo */\n"app.name" = "My App";\n"welcome" = "Hello, \\"world\\"!";\n',
        )
        self.assertEqual(sniff(strings), "strings")
        doc = self.load(convert(strings, self.work / "strings.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["count"], 2)
        self.assertEqual(doc["entries"][1]["value"], 'Hello, "world"!')

        htaccess = self.write(
            ".htaccess",
            text=(
                "# demo\nRewriteEngine On\nRewriteRule ^old/(.*)$ new/$1 [R=301,L]\n"
                "DirectoryIndex index.html\nAuthType Basic\n"
            ),
        )
        self.assertEqual(sniff(htaccess), "htaccess")
        doc = self.load(convert(htaccess, self.work / "ht.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["directive_count"], 4)
        self.assertEqual(doc["counts"]["rewriterule"], 1)
        md = (convert(htaccess, self.work / "ht.md").target).read_text(encoding="utf-8")
        self.assertIn("rewriteengine", md.lower())

    def test_round18_aliases_and_routes(self) -> None:
        aliases = {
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
        for canonical, names in aliases.items():
            for alias in names:
                with self.subTest(alias=alias):
                    self.assertEqual(normalize(canonical), canonical)
                    self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("exe", "json"), ("elf", "csv"), ("macho", "json"), ("wasm", "md"),
            ("class", "json"), ("lnk", "json"), ("dcm", "json"), ("swf", "json"),
            ("jxl", "json"), ("xcf", "json"), ("dta", "json"), ("dmg", "json"),
            ("cab", "json"), ("dxf", "json"), ("pom", "json"), ("topojson", "geojson"),
            ("urlfile", "url"), ("webloc", "urlfile"), ("strings", "json"),
            ("htaccess", "json"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundNineteenFormatTests(unittest.TestCase):
    """End-to-end coverage for the 19th format expansion."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round19-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_midi_hdr_ktx2_and_ase(self) -> None:
        track = (
            b"\x00\xff\x51\x03\x07\xa1\x20\x00\xff\x03\x04Test"
            b"\x00\x90\x3c\x64\x83\x60\x80\x3c\x00\x00\xff\x2f\x00"
        )
        mid = self.write(
            "song.mid",
            data=b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
            + b"MTrk" + struct.pack(">I", len(track)) + track,
        )
        self.assertEqual(sniff(mid), "mid")
        doc = self.load(convert(mid, self.work / "mid.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["note_on_events"], 1)
        self.assertEqual(doc["tempo_bpm"], [120.0])
        self.assertEqual(doc["tracks"][0]["name"], "Test")

        hdr = self.write(
            "scene.hdr",
            text="#?RADIANCE\nFORMAT=32-bit_rle_rgbe\nEXPOSURE=1.0\n\n-Y 480 +X 640\n",
        )
        self.assertEqual(sniff(hdr), "hdr")
        doc = self.load(convert(hdr, self.work / "hdr.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["width"], 640)
        self.assertEqual(doc["height"], 480)
        self.assertEqual(doc["exposure"], "1.0")

        kvd = b"author\x00demo\x00\x00"
        level_offset = 80 + 24
        ktx2 = self.write(
            "tex.ktx2",
            data=b"\xabKTX 20\xbb\r\n\x1a\n"
            + struct.pack("<13I2Q", 37, 1, 64, 32, 0, 0, 1, 1, 0, 0, 0, level_offset, len(kvd), 0, 0)
            + struct.pack("<QQQ", level_offset + len(kvd), 16, 16)
            + kvd + b"\x00" * 16,
        )
        self.assertEqual(sniff(ktx2), "ktx2")
        doc = self.load(convert(ktx2, self.work / "ktx2.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["vk_format"], 37)
        self.assertEqual(doc["key_value_data"]["author"], "demo")

        ase = bytearray(138 + 16)
        ase[0:4] = b"ASEF"
        struct.pack_into("<I", ase, 4, len(ase))
        struct.pack_into("<H", ase, 8, 0xA5E0)
        struct.pack_into("<HHHH", ase, 10, 1, 32, 24, 32)
        struct.pack_into("<I", ase, 138, 16)
        struct.pack_into("<H", ase, 142, 0xF1FA)
        sprite = self.write("sprite.ase", data=bytes(ase))
        self.assertEqual(sniff(sprite), "ase")
        doc = self.load(convert(sprite, self.work / "ase.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["width"], 32)
        self.assertEqual(doc["frame_count"], 1)

    def test_lz4_chm_and_dex(self) -> None:
        lz4 = self.write(
            "frame.lz4",
            data=b"\x04\x22\x4d\x18" + bytes([0x60, 0x40, 0])
            + struct.pack("<I", 5) + b"hello" + struct.pack("<I", 0),
        )
        self.assertEqual(sniff(lz4), "lz4")
        doc = self.load(convert(lz4, self.work / "lz4.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["block_max_size"], 65536)
        self.assertEqual(doc["block_count"], 1)

        chm = bytearray(0x60)
        chm[0:4] = b"ITSF"
        struct.pack_into("<III", chm, 4, 3, 0x60, 1)
        struct.pack_into("<II", chm, 16, 1700000000, 1033)
        helpfile = self.write("help.chm", data=bytes(chm) + b"ITSP" + b"\x00" * 12)
        self.assertEqual(sniff(helpfile), "chm")
        doc = self.load(convert(helpfile, self.work / "chm.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 3)
        self.assertIn("ITSP", doc["chunk_tags"])

        dex = bytearray(112)
        dex[0:8] = b"dex\n035\x00"
        struct.pack_into("<III", dex, 8, 0x12345678, 112, 112)
        struct.pack_into("<I", dex, 40, 0x12345678)
        struct.pack_into("<II", dex, 56, 3, 112)
        classes = self.write("classes.dex", data=bytes(dex))
        self.assertEqual(sniff(classes), "dex")
        doc = self.load(convert(classes, self.work / "dex.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], "035")
        self.assertEqual(doc["endianness"], "little")
        self.assertEqual(doc["string_ids"], 3)

    def test_avro_and_parquet(self) -> None:
        def avro_long(value: int) -> bytes:
            zigzag = value << 1
            out = bytearray()
            while zigzag >= 0x80:
                out.append((zigzag & 0x7F) | 0x80)
                zigzag >>= 7
            out.append(zigzag)
            return bytes(out)

        schema = b'{"type":"record","name":"Event","fields":[{"name":"id","type":"int"}]}'
        meta = (
            avro_long(2) + avro_long(len(b"avro.schema")) + b"avro.schema"
            + avro_long(len(schema)) + schema
            + avro_long(len(b"avro.codec")) + b"avro.codec"
            + avro_long(4) + b"null" + avro_long(0)
        )
        avro = self.write(
            "events.avro",
            data=b"Obj\x01" + meta + b"\x11" * 16 + avro_long(1) + avro_long(4) + b"\x04\x00\x00\x00",
        )
        self.assertEqual(sniff(avro), "avro")
        doc = self.load(convert(avro, self.work / "avro.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["codec"], "null")
        self.assertEqual(doc["field_count"], 1)
        self.assertEqual(doc["record_count"], 1)

        footer = bytearray()
        footer += bytes([0x15, 0x04])  # version = 2
        footer += bytes([0x19, 0x1C, 0x48, 0x02]) + b"id" + b"\x00"  # schema
        footer += bytes([0x16, 0xC8, 0x01])  # num_rows = 100
        footer += bytes([0x19, 0x1C, 0x36, 0xC8, 0x01, 0x00])  # row groups
        footer += bytes([0x28, 4]) + b"test" + b"\x00"  # created_by + STOP
        parquet = self.write(
            "table.parquet",
            data=b"PAR1" + b"\x00" * 8 + bytes(footer)
            + struct.pack("<I", len(footer)) + b"PAR1",
        )
        self.assertEqual(sniff(parquet), "parquet")
        doc = self.load(convert(parquet, self.work / "parquet.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 2)
        self.assertEqual(doc["num_rows"], 100)
        self.assertEqual(doc["schema"][0]["name"], "id")
        self.assertEqual(doc["row_group_count"], 1)

    def test_sas7bdat_and_sav(self) -> None:
        magic = bytes.fromhex("000000000000000000000000c2ea8160b31411cfbd92080009c7318c180f")
        sas = bytearray(1024)
        sas[0:32] = magic
        struct.pack_into("<Q", sas, 36, 1024)
        struct.pack_into("<I", sas, 44, 4096)
        struct.pack_into("<I", sas, 48, 3)
        sas[128:140] = b"9.4 SAS/STAT"
        dataset = self.write("study.sas7bdat", data=bytes(sas))
        self.assertEqual(sniff(dataset), "sas7bdat")
        doc = self.load(convert(dataset, self.work / "sas.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["page_length"], 4096)
        self.assertIn("9.4 SAS/STAT", json.dumps(doc["header_strings"]))

        sav = bytearray(512)
        sav[0:4] = b"$FL2"
        sav[8:32] = b" @(#)SPSS DATA FILE     "
        sav[92:101] = b"01 JAN 27"
        sav[101:109] = b"12:00:00"
        for offset, name in ((160, b"AGE     "), (220, b"SCORE   ")):
            sav[offset] = 2
            sav[offset + 5:offset + 13] = name
            struct.pack_into("<I", sav, offset + 13, 0)
        survey = self.write("survey.sav", data=bytes(sav))
        self.assertEqual(sniff(survey), "sav")
        doc = self.load(convert(survey, self.work / "sav.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["variable_count"], 2)
        self.assertIn("AGE", doc["variables"])
        self.assertEqual(doc["creation_date"], "01 JAN 27")

    def test_shp_and_kmz(self) -> None:
        point_body = struct.pack("<I", 1) + struct.pack("<2d", 10.0, 20.0)
        polygon_body = (
            struct.pack("<I", 5) + struct.pack("<4d", 0.0, 0.0, 10.0, 10.0)
            + struct.pack("<III", 1, 5, 0)
            + b"".join(struct.pack("<2d", *pt) for pt in
                      [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)])
        )
        records = b""
        for number, body in ((1, point_body), (2, polygon_body)):
            records += struct.pack(">II", number, len(body) // 2) + body
        header = bytearray(100)
        struct.pack_into(">I", header, 0, 9994)
        struct.pack_into(">I", header, 24, (100 + len(records)) // 2)
        struct.pack_into("<II", header, 28, 1000, 1)
        struct.pack_into("<4d", header, 36, 0.0, 0.0, 10.0, 20.0)
        shp = self.write("roads.shp", data=bytes(header) + records)
        self.assertEqual(sniff(shp), "shp")
        geojson = (convert(shp, self.work / "roads.geojson").target).read_text(encoding="utf-8")
        geo = json.loads(geojson)
        self.assertEqual(len(geo["features"]), 2)
        self.assertEqual(geo["features"][0]["geometry"]["coordinates"], [10.0, 20.0])
        self.assertEqual(geo["features"][1]["geometry"]["type"], "Polygon")
        doc = self.load(convert(shp, self.work / "shp.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["record_count"], 2)

        kml = (
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
            '<Placemark><name>Test</name><Point><coordinates>10,20,0</coordinates></Point>'
            "</Placemark></Document></kml>\n"
        ).encode("utf-8")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("doc.kml", kml)
        kmz = self.write("places.kmz", data=buffer.getvalue())
        self.assertEqual(sniff(kmz), "kmz")
        out_kml = (convert(kmz, self.work / "places.kml").target).read_text(encoding="utf-8")
        self.assertIn("<coordinates>10,20,0</coordinates>", out_kml)
        out_geo = (convert(kmz, self.work / "places.geojson").target).read_text(encoding="utf-8")
        self.assertIn("Test", out_geo)

    def test_las_and_pcd(self) -> None:
        las = bytearray(227)
        las[0:4] = b"LASF"
        las[24], las[25] = 1, 2
        struct.pack_into("<HII", las, 94, 227, 227, 0)
        struct.pack_into("<BHIB", las, 104, 1, 28, 3, 0)
        struct.pack_into("<5I", las, 111, 3, 0, 0, 0, 0)
        struct.pack_into("<3d", las, 131, 0.01, 0.01, 0.01)
        cloud = self.write("cloud.las", data=bytes(las))
        self.assertEqual(sniff(cloud), "las")
        doc = self.load(convert(cloud, self.work / "las.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], "1.2")
        self.assertEqual(doc["point_count"], 3)
        self.assertEqual(doc["scale"], [0.01, 0.01, 0.01])

        pcd = self.write(
            "cloud.pcd",
            text=(
                "# .PCD v0.7\nVERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\n"
                "COUNT 1 1 1\nWIDTH 3\nHEIGHT 1\nPOINTS 3\nDATA ascii\n"
                "0.0 0.0 0.0\n1.5 2.5 3.5\n-1.0 4.0 0.5\n"
            ),
        )
        self.assertEqual(sniff(pcd), "pcd")
        doc = self.load(convert(pcd, self.work / "pcd.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["point_count"], 3)
        self.assertEqual(doc["coordinate_bounds"]["max"]["z"], 3.5)

    def test_bam_ipfix_and_sflow(self) -> None:
        sam = b"@HD\tVN:1.6\n@SQ\tSN:chr1\tLN:1000\n"
        payload = b"BAM\x01" + struct.pack("<I", len(sam)) + sam
        payload += struct.pack("<II", 1, 5) + b"chr1\x00" + struct.pack("<I", 1000)
        alignment = (
            struct.pack("<iiBBHHH", 0, 10, 1, 60, 0, 0, 0)
            + struct.pack("<Iiii", 0, -1, -1, 0) + b"r"
        )
        payload += struct.pack("<I", len(alignment)) + alignment
        bam = self.write("reads.bam", data=gzip.compress(payload))
        self.assertEqual(sniff(bam), "bam")
        doc = self.load(convert(bam, self.work / "bam.json").target)
        assert isinstance(doc, dict)
        self.assertIn("SN:chr1", doc["sam_header"])
        self.assertEqual(doc["references"][0]["length"], 1000)
        self.assertEqual(doc["alignment_records_scanned"], 1)

        ipfix = self.write(
            "flow.ipfix",
            data=struct.pack(">HHIII", 10, 28, 1700000000, 1, 42)
            + struct.pack(">HHHHHH", 2, 12, 256, 1, 8, 4),
        )
        self.assertEqual(sniff(ipfix), "ipfix")
        doc = self.load(convert(ipfix, self.work / "ipfix.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["observation_domain_id"], 42)
        self.assertEqual(doc["templates"][0]["template_id"], 256)

        sflow = self.write(
            "sample.sflow",
            data=struct.pack(">IIIIIII", 5, 1, 0x0A000001, 1, 7, 1000, 1)
            + struct.pack(">II", 1, 16) + b"\x00" * 8,
        )
        self.assertEqual(sniff(sflow), "sflow")
        doc = self.load(convert(sflow, self.work / "sflow.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["agent_address"], "10.0.0.1")
        self.assertEqual(doc["sample_summary"]["flow-sample"], 1)

    def test_nftables_and_djvu(self) -> None:
        nft = self.write(
            "rules.nft",
            text=(
                "flush ruleset\ntable inet filter {\n  chain input {\n"
                "    type filter hook input priority 0; policy accept;\n"
                "    add rule ip protocol tcp dport 22 accept\n  }\n}\n"
            ),
        )
        self.assertEqual(sniff(nft), "nftables")
        doc = self.load(convert(nft, self.work / "nft.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["table_count"], 1)
        self.assertEqual(doc["rule_count"], 1)
        self.assertEqual(doc["tables"][0]["chains"][0]["policy"], "accept")

        dirm = b"\x01" + struct.pack(">I", 2)
        chunks = b"DIRM" + struct.pack(">I", len(dirm)) + dirm + b"DIR0" + struct.pack(">I", 0)
        body = b"DJVM" + chunks
        djvu = self.write("book.djvu", data=b"AT&TFORM" + struct.pack(">I", len(body)) + body)
        self.assertEqual(sniff(djvu), "djvu")
        doc = self.load(convert(djvu, self.work / "djvu.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["form_type"], "DJVM")
        self.assertEqual(doc["page_count"], 2)

    def test_round19_aliases_and_routes(self) -> None:
        aliases = {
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
        for canonical, names in aliases.items():
            for alias in names:
                with self.subTest(alias=alias):
                    self.assertEqual(normalize(canonical), canonical)
                    self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("mid", "json"), ("hdr", "csv"), ("ktx2", "json"), ("ase", "json"),
            ("lz4", "json"), ("chm", "json"), ("avro", "json"), ("parquet", "csv"),
            ("sas7bdat", "json"), ("sav", "json"), ("shp", "geojson"), ("kmz", "kml"),
            ("las", "json"), ("pcd", "json"), ("bam", "json"), ("ipfix", "json"),
            ("sflow", "json"), ("nftables", "json"), ("dex", "json"), ("djvu", "json"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


class RoundTwentyFormatTests(unittest.TestCase):
    """End-to-end coverage for the 20th format expansion."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="ca-round20-test-")
        self.work = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, text: str | None = None, data: bytes | None = None) -> Path:
        path = self.work / name
        if data is not None:
            path.write_bytes(data)
        else:
            path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    def load(self, path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    def test_hdf5_mat_and_rdata(self) -> None:
        hdf5 = self.write(
            "data.hdf5",
            data=b"\x89HDF\r\n\x1a\n" + b"\x00\x00\x00\x02"
            + bytes([8, 8, 0]) + struct.pack("<4Q", 0, 0, 512, 96)
            + b"\x00" * 4 + b"dataset1\x00",
        )
        self.assertEqual(sniff(hdf5), "hdf5")
        doc = self.load(convert(hdf5, self.work / "hdf5.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["superblock_version"], 2)
        self.assertEqual(doc["end_of_file_address"], 512)

        desc = b"MATLAB 5.0 MAT-file, Platform: PCWIN64".ljust(116, b" ")
        mat = self.write(
            "values.mat",
            data=desc + b"\x00" * 8 + struct.pack("<H", 0x0100) + b"IM"
            + struct.pack("<I", 5) + b"speed\x00\x00\x00"
            + struct.pack("<II", 9, 8) + struct.pack("<d", 12.5),
        )
        self.assertEqual(sniff(mat), "mat")
        doc = self.load(convert(mat, self.work / "mat.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["variables"], ["speed"])
        self.assertEqual(doc["endianness"], "little")

        rdata = self.write("stream.rdata", data=b"RDX2\n" + b"\x00" * 16)
        self.assertEqual(sniff(rdata), "rdata")
        doc = self.load(convert(rdata, self.work / "rdata.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["serialization_version"], 2)
        self.assertEqual(doc["kind"], "single-object")

    def test_netcdf_duckdb_arrow_and_orc(self) -> None:
        def name(value: bytes) -> bytes:
            return struct.pack(">I", len(value)) + value.ljust(((len(value) + 3) // 4) * 4, b"\x00")

        nc = b"CDF\x01" + struct.pack(">I", 10) + b"DIM" + bytes([0]) + struct.pack(">I", 2)
        nc += name(b"time") + struct.pack(">I", 100) + name(b"lat") + struct.pack(">I", 5)
        nc += b"GATT" + struct.pack(">I", 0) + b"VAR" + bytes([0]) + struct.pack(">I", 1)
        nc += name(b"temp") + struct.pack(">III", 2, 0, 1) + struct.pack(">I", 0)
        nc += struct.pack(">III", 5, 4, 0)
        netcdf = self.write("climate.nc", data=nc)
        self.assertEqual(sniff(netcdf), "netcdf")
        doc = self.load(convert(netcdf, self.work / "nc.json").target)
        assert isinstance(doc, dict)
        self.assertEqual([d["name"] for d in doc["dimensions"]], ["time", "lat"])
        self.assertEqual(doc["variables"], ["temp"])

        duckdb = self.write(
            "db.duckdb", data=b"\x00" * 4 + b"DUCK" + struct.pack("<Q", 64) + b"\x00" * 32,
        )
        self.assertEqual(sniff(duckdb), "duckdb")
        doc = self.load(convert(duckdb, self.work / "duckdb.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["storage_version"], 64)

        arrow = self.write(
            "batch.arrow",
            data=b"ARROW1" + struct.pack("<I", 40) + b"\x00" * 40 + b"\xff" * 16
            + b"schema\x00" * 4 + struct.pack("<I", 24) + b"ARROW1",
        )
        self.assertEqual(sniff(arrow), "arrow")
        doc = self.load(convert(arrow, self.work / "arrow.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["footer_length"], 24)

        footer = bytes([0x18, 0xFA, 0x01]) + b"\x00" * 13
        ps = bytes([0x08, len(footer), 0x10, 0x01])
        orc = self.write("dataset.orc", data=b"ORC" + b"\x00" * 8 + footer + ps + bytes([len(ps)]) + b"ORC")
        self.assertEqual(sniff(orc), "orc")
        doc = self.load(convert(orc, self.work / "orc.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["number_of_rows"], 250)

    def test_pyc_rar_and_sz(self) -> None:
        pyc = self.write(
            "module.pyc",
            data=struct.pack("<I", 3531 | (0x0A0D << 16))
            + struct.pack("<III", 0, 1700000000, 1234) + b"\x00" * 8,
        )
        self.assertEqual(sniff(pyc), "pyc")
        doc = self.load(convert(pyc, self.work / "pyc.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["python_version"], "3.12")
        self.assertEqual(doc["source_size"], 1234)

        def header(htype: int, body: bytes) -> bytes:
            return struct.pack("<HBHH", 0, htype, 0, 7 + len(body)) + body

        rar = self.write(
            "pack.rar",
            data=b"Rar!\x1a\x07\x00" + header(0x73, b"\x00" * 6)
            + header(0x74, b"\x00" * 25) + header(0x7B, b""),
        )
        self.assertEqual(sniff(rar), "rar")
        doc = self.load(convert(rar, self.work / "rar.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 4)
        self.assertEqual(doc["header_count"], 3)

        sz = self.write(
            "frame.sz", data=b"\xff\x06\x00\x00sNaPpY" + b"\x00\x07\x00\x00" + b"\x01" * 7,
        )
        self.assertEqual(sniff(sz), "sz")
        doc = self.load(convert(sz, self.work / "sz.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["compressed_chunks"], 1)

    def test_vhd_and_qcow2(self) -> None:
        footer = bytearray(512)
        footer[0:8] = b"conectix"
        struct.pack_into(">I", footer, 8, 2)
        struct.pack_into(">I", footer, 12, 0x00010000)
        struct.pack_into(">Q", footer, 16, 0xFFFFFFFFFFFFFFFF)
        struct.pack_into(">I", footer, 24, 852_000)
        footer[36:40] = b"Wi2k"
        struct.pack_into(">QQ", footer, 40, 1048576, 1048576)
        struct.pack_into(">I", footer, 60, 3)
        footer[68:84] = bytes(range(16))
        vhd = self.write("disk.vhd", data=bytes(footer))
        self.assertEqual(sniff(vhd), "vhd")
        doc = self.load(convert(vhd, self.work / "vhd.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["disk_type"], "dynamic")
        self.assertEqual(doc["current_size"], 1048576)

        qcow = bytearray(104)
        qcow[0:4] = b"QFI\xfb"
        struct.pack_into(">I", qcow, 4, 3)
        struct.pack_into(">I", qcow, 20, 16)
        struct.pack_into(">Q", qcow, 24, 1073741824)
        struct.pack_into("<III", qcow, 72, 0, 0, 0)
        struct.pack_into(">II", qcow, 96, 4, 104)
        qcow2 = self.write("image.qcow2", data=bytes(qcow))
        self.assertEqual(sniff(qcow2), "qcow2")
        doc = self.load(convert(qcow2, self.work / "qcow2.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], 3)
        self.assertEqual(doc["virtual_size"], 1073741824)

    def test_p12(self) -> None:
        pfx_oid = bytes.fromhex("2a864886f70d010c0a01")
        inner = b"\x06\x0a" + pfx_oid + b"\x05\x00"
        p12 = self.write("store.p12", data=b"\x30" + bytes([len(inner)]) + inner)
        self.assertEqual(sniff(p12), "p12")
        doc = self.load(convert(p12, self.work / "p12.json").target)
        assert isinstance(doc, dict)
        self.assertTrue(any(item["oid"] == "1.2.840.113549.1.12.10.1" for item in doc["oids"]))
        csv = (convert(p12, self.work / "p12.csv").target).read_text(encoding="utf-8")
        self.assertIn("pkcs12-pfxData", csv)

    def test_step_iges_and_blend(self) -> None:
        step = self.write(
            "model.step",
            text=(
                "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('test'),'2;1');\n"
                "FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;\nDATA;\n"
                "#1=POINT('',(0.,0.,0.));\n#2=LINE('',#1,#1);\n#3=LINE('',#1,#1);\n"
                "ENDSEC;\nEND-ISO-10303-21;\n"
            ),
        )
        self.assertEqual(sniff(step), "step")
        doc = self.load(convert(step, self.work / "step.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["entity_count"], 3)
        self.assertIn("AUTOMOTIVE_DESIGN", doc["header"]["FILE_SCHEMA"])

        iges = self.write(
            "drawing.iges",
            text=" " * 72 + "S      1"
            + "APPLICATION PROTOCOL,round20 product,author".ljust(72) + "G      1"
            + "110      " + "0" * 63 + "D      1"
            + "110      " + "0" * 63 + "D      2"
            + "        " + "0" * 64 + "P      1"
            + "        " + "0" * 64 + "T      1",
        )
        self.assertEqual(sniff(iges), "iges")
        doc = self.load(convert(iges, self.work / "iges.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["section_counts"].get("D"), 2)
        self.assertEqual(doc["entity_count"], 2)

        blend = self.write(
            "scene.blend",
            data=b"BLENDER_v420" + b"DNA1" + struct.pack("<I", 4)
            + b"\x00" * 8 + struct.pack("<II", 0, 1) + b"\x00" * 4
            + b"ENDB" + struct.pack("<I", 0) + b"\x00" * 16,
        )
        self.assertEqual(sniff(blend), "blend")
        doc = self.load(convert(blend, self.work / "blend.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["version"], "420")
        self.assertTrue(doc["has_sdna"])

    def test_exr_and_mzml(self) -> None:
        exr = self.write(
            "sample.exr",
            data=b"\x76\x2f\x31\x01" + struct.pack("<I", 2)
            + b"compression\x00compression\x00" + struct.pack("<I", 1) + b"\x03"
            + b"displayWindow\x00box2i\x00" + struct.pack("<I", 16) + struct.pack("<4i", 0, 0, 639, 479)
            + b"creator\x00string\x00" + struct.pack("<I", 5) + b"test\x00" + b"\x00",
        )
        self.assertEqual(sniff(exr), "exr")
        doc = self.load(convert(exr, self.work / "exr.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["decoded"]["compression"], 3)
        self.assertEqual(doc["decoded"]["displayWindow"], [0, 0, 639, 479])

        mzml = self.write(
            "spec.mzml",
            text=(
                '<?xml version="1.0"?><mzML xmlns="http://psi.hupo.org/ms/mzml">'
                '<softwareList><software id="sw1"/></softwareList><run>'
                '<spectrumList count="2"><spectrum id="s1"/><spectrum id="s2"/></spectrumList>'
                '<chromatogramList count="1"><chromatogram id="c1"/></chromatogramList>'
                '</run><cvParam name="ms level"/></mzML>\n'
            ),
        )
        self.assertEqual(sniff(mzml), "mzml")
        doc = self.load(convert(mzml, self.work / "mzml.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["spectrum_count"], 2)
        self.assertEqual(doc["chromatogram_count"], 1)

    def test_rego_and_ninja(self) -> None:
        rego = self.write(
            "auth.rego",
            text="package demo.auth\nimport data.users\nallow {\n  users[u]\n}\ndefault deny = false\n",
        )
        self.assertEqual(sniff(rego), "rego")
        doc = self.load(convert(rego, self.work / "rego.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["package"], "demo.auth")
        self.assertEqual(doc["rule_count"], 2)

        ninja = self.write(
            "build.ninja",
            text=(
                "ninja_required_version = 1.11\nrule cc\n  command = gcc -c $in -o $out\n"
                "build out.o: cc in.c\ndefault out.o\n"
            ),
        )
        self.assertEqual(sniff(ninja), "ninja")
        doc = self.load(convert(ninja, self.work / "ninja.json").target)
        assert isinstance(doc, dict)
        self.assertEqual(doc["rules"], ["cc"])
        self.assertEqual(doc["build_count"], 1)

    def test_round20_aliases_and_routes(self) -> None:
        aliases = {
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
        for canonical, names in aliases.items():
            for alias in names:
                with self.subTest(alias=alias):
                    self.assertEqual(normalize(canonical), canonical)
                    self.assertEqual(normalize(alias), canonical)
        pairs = [
            ("hdf5", "json"), ("mat", "csv"), ("rdata", "json"), ("netcdf", "json"),
            ("duckdb", "json"), ("arrow", "json"), ("orc", "json"), ("pyc", "json"),
            ("rar", "json"), ("sz", "json"), ("vhd", "json"), ("qcow2", "json"),
            ("p12", "json"), ("step", "json"), ("iges", "json"), ("blend", "json"),
            ("exr", "json"), ("mzml", "json"), ("rego", "json"), ("ninja", "json"),
        ]
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertTrue(find_route(source, target))


if __name__ == "__main__":
    unittest.main()
