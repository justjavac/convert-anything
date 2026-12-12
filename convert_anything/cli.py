"""Command-line interface for convert-anything."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__, core
from .errors import ConvertError


def _emit(payload: Any, as_json: bool, text: str) -> None:
    if as_json:
        if hasattr(payload, "to_dict"):
            payload = payload.to_dict()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(text)


def _parse_options(items: list[str] | None) -> dict[str, str]:
    options: dict[str, str] = {}
    for item in items or []:
        if "=" in item:
            key, value = item.split("=", 1)
            options[key.strip()] = value.strip()
        else:
            options[item.strip()] = "true"
    return options


def _configure_stdio() -> None:
    """Force UTF-8 output so non-ASCII paths and text survive Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover - redirected streams
            continue


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="convert-anything",
        description="Convert any audio, image, video, text or archive format into another.",
    )
    parser.add_argument("--version", action="version", version=f"convert-anything {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    convert = sub.add_parser("convert", help="Convert a file or directory")
    convert.add_argument("input")
    convert.add_argument("output")
    convert.add_argument("-f", "--from", dest="source_format", help="Override source format")
    convert.add_argument("-t", "--to", dest="target_format", help="Override target format")
    convert.add_argument("-o", "--option", action="append", help="KEY=VALUE converter option")
    convert.add_argument("--overwrite", action="store_true", help="Replace an existing output")
    convert.add_argument("--verbose", action="store_true", help="Print each routing step")
    convert.add_argument("--json", action="store_true", help="Emit machine-readable output")

    probe = sub.add_parser("probe", help="Inspect input format and metadata")
    probe.add_argument("input")
    probe.add_argument("-f", "--from", dest="source_format", help="Override the detected format")
    probe.add_argument("--json", action="store_true")

    route = sub.add_parser("route", help="Show the converter chain for two formats")
    route.add_argument("source")
    route.add_argument("target")
    route.add_argument("--include-unavailable", action="store_true")
    route.add_argument("--json", action="store_true")

    listed = sub.add_parser("formats", help="List supported formats")
    listed.add_argument(
        "--group",
        help="Limit to one group: text, image, audio, video, archive, document, subtitle",
    )
    listed.add_argument("--json", action="store_true")

    doctor = sub.add_parser("doctor", help="Check runtime dependencies")
    doctor.add_argument("--json", action="store_true")

    batch = sub.add_parser("batch", help="Convert every file in a directory")
    batch.add_argument("input_dir")
    batch.add_argument("output_dir")
    batch.add_argument("-t", "--to", dest="target_format", required=True)
    batch.add_argument("-f", "--from", dest="source_format")
    batch.add_argument("-o", "--option", action="append")
    batch.add_argument("-r", "--recursive", action="store_true")
    batch.add_argument("--overwrite", action="store_true")
    batch.add_argument("--fail-fast", action="store_true", help="Stop at the first failing file")
    batch.add_argument("--json", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "convert":
            result = core.convert(
                args.input,
                args.output,
                source_format=args.source_format,
                target_format=args.target_format,
                options=_parse_options(args.option),
                overwrite=args.overwrite,
                verbose=args.verbose,
            )
            _emit(
                result,
                args.json,
                "Converted "
                + " -> ".join(result.chain)
                + f"\nOutput: {result.target}"
                + "".join(f"\nnote: {note}" for note in result.notes),
            )
        elif args.command == "probe":
            info = core.probe(args.input, args.source_format)
            _emit(info, args.json, f"{info['format']} ({info['group']}) — {info['path']}")
        elif args.command == "route":
            steps = core.find_route(
                args.source,
                args.target,
                include_unavailable=args.include_unavailable,
            )
            if steps:
                chain = [steps[0].source_format] + [
                    f"{step.target_format} ({step.converter.name})" for step in steps
                ]
            else:
                chain = ["same format (copy)"]
            _emit(chain, args.json, " -> ".join(chain))
        elif args.command == "formats":
            data = core.formats()
            if args.group:
                if args.group not in data:
                    raise ConvertError(f"Unknown format group: {args.group}")
                data = {args.group: data[args.group]}
            if args.json:
                _emit(data, True, "")
            else:
                for group, rows in data.items():
                    names = [
                        row["format"] + ("" if row["available"] else "*") for row in rows
                    ]
                    print(f"[{group}] " + ", ".join(names))
                if any(not row["available"] for rows in data.values() for row in rows):
                    print(
                        "\n* requires an optional dependency that is not installed; "
                        "run 'doctor' for install hints."
                    )
        elif args.command == "doctor":
            report = core.doctor()
            if args.json:
                _emit(report, True, "")
            else:
                for name, ok in report["dependencies"].items():
                    print(f"{'[ok]' if ok else '[--]'} {name}")
                print(
                    f"formats: {report['formats_available']}/{report['formats']} available "
                    f"via {report['converters']} converters"
                )
                versions = report.get("versions", {})
                if versions:
                    print(
                        "versions: "
                        + ", ".join(
                            f"{name} {version or 'unknown'}"
                            for name, version in versions.items()
                        )
                    )
                fonts = report.get("fonts", {})
                if fonts:
                    print(
                        f"fonts: {fonts['files']} found, CJK-capable: "
                        f"{'yes' if fonts['cjk_capable'] else 'no'}"
                    )
                for hint in report["hints"]:
                    print("hint: " + hint)
        elif args.command == "batch":
            report = core.batch_convert(
                args.input_dir,
                args.output_dir,
                args.target_format,
                source_format=args.source_format,
                options=_parse_options(args.option),
                recursive=args.recursive,
                overwrite=args.overwrite,
                fail_fast=args.fail_fast,
            )
            if args.json:
                _emit(report.to_dict(), True, "")
            else:
                print(f"Converted {len(report.results)} file(s) to {args.target_format}")
                for failure in report.failures:
                    print(f"failed: {failure.source}: {failure.error}", file=sys.stderr)
            if report.failures:
                return 1
    except (ConvertError, RuntimeError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
