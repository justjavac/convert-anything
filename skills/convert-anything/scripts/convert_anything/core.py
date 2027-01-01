"""Routing and public API for convert-anything."""

from __future__ import annotations

import heapq
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import deps
from .converters.base import (
    ConvertContext,
    Converter,
    all_converters,
    cached_available,
    clear_availability_cache,
    direct_converters,
    ensure_loaded,
    registry_epoch,
)
from .errors import ConvertError, MissingDependency, UnsupportedConversion
from .formats import (
    ALIASES,
    ALL_FORMATS,
    ENGINE_BY_GROUP,
    GROUPS,
    detect,
    group_of,
    normalize,
    suffix_of,
)


@dataclass
class ConversionResult:
    """Description of a completed conversion."""

    source: Path
    target: Path
    source_format: str
    target_format: str
    chain: list[str] = field(default_factory=list)
    converters: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # Machine-readable quality flags, e.g. "rasterized-pdf" or
    # "silent-audio-dropped". Agents can branch on these without parsing prose.
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": str(self.source),
            "target": str(self.target),
            "source_format": self.source_format,
            "target_format": self.target_format,
            "chain": self.chain,
            "converters": self.converters,
            "notes": self.notes,
            "warnings": self.warnings,
        }


@dataclass
class BatchFailure:
    """One file that failed inside a batch run."""

    source: Path
    error: str

    def to_dict(self) -> dict[str, str]:
        return {"source": str(self.source), "error": self.error}


@dataclass
class BatchReport:
    """Collected outcome of a batch run: successes and per-file failures."""

    results: list[ConversionResult] = field(default_factory=list)
    failures: list[BatchFailure] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "converted": len(self.results),
            "failed": len(self.failures),
            "results": [result.to_dict() for result in self.results],
            "failures": [failure.to_dict() for failure in self.failures],
        }


@dataclass(frozen=True)
class RouteStep:
    source_format: str
    target_format: str
    converter: Converter

    def label(self) -> str:
        return f"{self.source_format} -> {self.converter.name} -> {self.target_format}"


def _usable_converters(include_unavailable: bool) -> list[Converter]:
    ensure_loaded()
    if include_unavailable:
        return list(all_converters())
    return [converter for converter in all_converters() if cached_available(converter)]


def _edges(converters: list[Converter]) -> dict[str, list[tuple[str, int, Converter]]]:
    graph: dict[str, list[tuple[str, int, Converter]]] = {fmt: [] for fmt in ALL_FORMATS}
    graph.setdefault("dir", [])
    def ordered(formats: set[str]) -> list[str]:
        # Prefer png as an image intermediate and txt as a text intermediate.
        # Without the txt preference an equal-cost tie picks `json` first,
        # which would render a document's JSON envelope instead of its text.
        return sorted(formats, key=lambda item: (item != "png", item != "txt", item))

    for converter in converters:
        # A converter may narrow its declared selectors to the pairs it can
        # actually perform (see Converter.pairs). Never emit an edge it cannot
        # honour: a fallback that copies bytes under a new suffix is exactly
        # the "valid-looking but invalid" output this project forbids.
        allowed = converter.capability_pairs()
        for source in ordered(converter.source_formats()):
            for target in ordered(converter.target_formats()):
                if source == target or (source, target) not in allowed:
                    continue
                graph.setdefault(source, []).append((target, converter.cost, converter))
                graph.setdefault(target, [])
    return graph


_COMPRESSORS = frozenset({"gzip-file", "compress-file", "compress-modern", "compress-z"})
_DECOMPRESSORS = frozenset({"gunzip-file", "decompress-file", "decompress-modern", "uncompress-z"})
# Encoding wrappers can only be the final output. Decoding one mid-route is a
# no-op detour like compress-then-decompress, and was used to smuggle invalid
# text pairs past the converter's declared capability bounds.
_TEXT_ENCODINGS = frozenset({
    "base64", "hex", "url", "uu", "a85", "qp", "yenc", "xxencode", "base32", "base85",
})

# Graph construction walks every converter × format pair and availability
# probing can spawn subprocesses (e.g. ffmpeg -demuxers). Cache per registry
# epoch so a batch run builds the graph once, while register/unregister and
# dependency changes invalidate it.
_GRAPH_CACHE: dict[tuple[bool, int], dict[str, list[tuple[str, int, Converter]]]] = {}


def clear_route_cache() -> None:
    """Drop cached routing graphs and availability (call after changing deps)."""
    _GRAPH_CACHE.clear()
    clear_availability_cache()


def _cached_edges(include_unavailable: bool) -> dict[str, list[tuple[str, int, Converter]]]:
    ensure_loaded()
    key = (include_unavailable, registry_epoch())
    graph = _GRAPH_CACHE.get(key)
    if graph is None:
        graph = _edges(_usable_converters(include_unavailable))
        _GRAPH_CACHE[key] = graph
    return graph


def find_route(
    source_format: str,
    target_format: str,
    *,
    include_unavailable: bool = False,
    _diagnose: bool = True,
) -> list[RouteStep]:
    """Find the cheapest chain of converters between two formats.

    Uses Dijkstra over format-level edges derived from the converter registry.
    Returns an empty list when source and target are identical, and raises
    :class:`UnsupportedConversion` when no chain exists.
    """
    source_format = normalize(source_format)
    target_format = normalize(target_format)
    if source_format == target_format:
        return []
    graph = _cached_edges(include_unavailable)
    if source_format not in graph or target_format not in graph:
        raise UnsupportedConversion(source_format, target_format)

    from itertools import count

    distances: dict[str, float] = {source_format: 0.0}
    previous: dict[str, tuple[str, Converter]] = {}
    tie_breaker = count()
    queue: list[tuple[float, int, str]] = [(0.0, next(tie_breaker), source_format)]
    while queue:
        cost, _, current = heapq.heappop(queue)
        if cost > distances.get(current, float("inf")):
            continue
        if current == target_format:
            break
        for neighbor, weight, converter in graph.get(current, []):
            candidate = cost + weight
            if candidate < distances.get(neighbor, float("inf")):
                distances[neighbor] = candidate
                previous[neighbor] = (current, converter)
                heapq.heappush(queue, (candidate, next(tie_breaker), neighbor))

    if target_format not in previous:
        blocked = _blocked_dependency(source_format, target_format) if _diagnose else None
        if blocked:
            raise MissingDependency(
                blocked,
                deps.install_hint(blocked),
                detail=f"{source_format} -> {target_format}",
            )
        reachable = sorted({step[0] for step in graph[source_format]})
        raise UnsupportedConversion(source_format, target_format, reachable[:18])

    path: list[RouteStep] = []
    cursor = target_format
    while cursor != source_format:
        parent, converter = previous[cursor]
        path.append(RouteStep(parent, cursor, converter))
        cursor = parent
    path.reverse()
    reachable = sorted({item[0] for item in graph[source_format]})
    if any(step.target_format in _TEXT_ENCODINGS for step in path[:-1]):
        raise UnsupportedConversion(
            source_format,
            target_format,
            reachable[:18],
            reason=(
                "Encoding formats (base64, hex, url, uu, a85, qp, yenc, xxencode, base32, base85) can only be the final "
                "output: decoding one mid-route cannot change the underlying "
                "format. Decode the file first, then convert its contents."
            ),
        )
    names = {step.converter.name for step in path}
    if names & _COMPRESSORS and names & _DECOMPRESSORS:
        # gzip/bzip2/xz wrappers accept every format, so without this guard any
        # pair of formats becomes "reachable" through compress-then-decompress,
        # which silently writes the original bytes under a new extension.
        blocked = _blocked_dependency(source_format, target_format) if _diagnose else None
        if blocked:
            raise MissingDependency(
                blocked,
                deps.install_hint(blocked),
                detail=f"{source_format} -> {target_format}",
            )
        reachable = sorted({item[0] for item in graph[source_format]})
        raise UnsupportedConversion(
            source_format,
            target_format,
            reachable[:18],
            reason=(
                "The only chain would compress and then decompress the same bytes, "
                "which cannot change the format. Decompress the file first, then "
                "convert its contents."
            ),
        )
    if group_of(target_format) == "audio" and any(
        step.converter.name == "ffmpeg-image-to-video" for step in path
    ):
        # An image or text source can only reach audio through a silent clip.
        reachable = sorted({item[0] for item in graph[source_format]})
        raise UnsupportedConversion(
            source_format,
            target_format,
            reachable[:18],
            reason=(
                "Audio cannot be produced from an image or text source: the only "
                "chain renders a silent video clip. Provide an audio or video input."
            ),
        )
    return path


def _blocked_dependency(source_format: str, target_format: str) -> str | None:
    """Name the dependency that blocks a route that would otherwise exist.

    Without this, a machine missing pypdfium2 reports "no route from pdf to png"
    even though the route exists and only the optional dependency is absent.
    """
    try:
        # _diagnose=False prevents this probe from re-entering _blocked_dependency
        # when the unavailable graph itself trips a route guard.
        steps = find_route(
            source_format, target_format, include_unavailable=True, _diagnose=False
        )
    except (UnsupportedConversion, MissingDependency):
        return None
    for step in steps:
        if step.converter.available():
            continue
        for dependency in step.converter.requires:
            try:
                deps.require(dependency)
            except MissingDependency:
                return dependency
        return None
    return None


def _copy(source: Path, target: Path) -> None:
    if source.is_dir():
        if target.exists():
            _rmtree(target)
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)


def _rmtree(path: Path) -> None:
    """Remove a tree, clearing the read-only bit that blocks deletion on Windows."""

    def _on_error(function, target, _info):
        try:
            os.chmod(target, stat.S_IWRITE)
            function(target)
        except OSError:
            raise

    shutil.rmtree(path, **({"onexc": _on_error} if sys.version_info >= (3, 12) else {"onerror": _on_error}))


def convert(
    source: str | Path,
    target: str | Path,
    *,
    source_format: str | None = None,
    target_format: str | None = None,
    options: dict[str, str] | None = None,
    overwrite: bool = False,
    verbose: bool = False,
) -> ConversionResult:
    """Convert *source* into *target*, routing through intermediate formats."""
    source_path = Path(source)
    target_path = Path(target)
    if not source_path.exists():
        raise ConvertError(f"Input does not exist: {source_path}")
    if target_path.exists() and not overwrite:
        raise ConvertError(f"Output already exists: {target_path} (use --overwrite to replace)")

    src_fmt = detect(source_path, source_format)
    if target_format:
        dst_fmt = normalize(target_format)
    else:
        dst_fmt = detect(target_path) if target_path.suffix else suffix_of(target_path) or ""
    if not dst_fmt:
        # A path without an extension defaults to extracting an archive, or to
        # packing a directory as zip; other cases require an explicit format.
        if src_fmt in GROUPS["archive"] and src_fmt != "dir":
            dst_fmt = "dir"
        elif src_fmt == "dir":
            dst_fmt = "zip"
        else:
            raise ConvertError("Specify --to when the output path has no extension")

    if target_path.exists() and target_path.is_dir() and dst_fmt != "dir":
        target_path = target_path / f"{source_path.stem}.{dst_fmt}"

    if dst_fmt != "dir" and target_path.suffix:
        actual = suffix_of(target_path)
        if actual != dst_fmt:
            raise ConvertError(
                f"Output extension '.{actual}' does not match target format '{dst_fmt}'. "
                f"Use an output path ending in '.{dst_fmt}' or pass a matching --to value."
            )
    elif dst_fmt != "dir":
        target_path = target_path.with_suffix("." + dst_fmt)

    target_path.parent.mkdir(parents=True, exist_ok=True)
    route = find_route(src_fmt, dst_fmt)
    result = ConversionResult(source_path, target_path, src_fmt, dst_fmt)

    if not route:
        _copy(source_path, target_path)
        result.notes.append("Same format: file copied without re-encoding")
        return result

    result.chain = [src_fmt] + [step.target_format for step in route]
    result.converters = [step.converter.name for step in route]
    if src_fmt == "pdf" and any(
        step.converter.name == "text-to-image" for step in route
    ):
        result.notes.append(
            "Rendered the extracted PDF text instead of the page layout; install "
            "pypdfium2 for true page rendering (pdf-render)."
        )
        result.warnings.append("rasterized-pdf-text")
    ctx = ConvertContext(options=dict(options or {}), verbose=verbose)
    with tempfile.TemporaryDirectory(prefix="convert-anything-") as temp_name:
        ctx.temp_dir = Path(temp_name)
        current = source_path
        for index, step in enumerate(route):
            last = index == len(route) - 1
            staging: Path | None = None
            if last and dst_fmt == "dir":
                # Directory outputs are built in place; staging a tree inside
                # itself would recurse. Converters only create files there.
                output = target_path
            elif last:
                # Stage beside the destination so os.replace is atomic (same
                # filesystem) and a failed step never leaves a valid-looking
                # file at the requested output path.
                # Keep the real extension so converters that still inspect the
                # suffix (per the context contract, most use ctx.target_ext)
                # continue to pick the correct codec/format.
                staging = target_path.with_name(
                    f".{target_path.stem}.{uuid.uuid4().hex}{target_path.suffix}"
                )
                output = staging
            else:
                output = ctx.temp_dir / f"step-{index + 1}.{step.target_format}"
            ctx.source_format = step.source_format
            ctx.target_format = step.target_format
            if verbose:
                print(f"[{index + 1}/{len(route)}] {step.label()} -> {output}")
            step.converter.prepare()
            try:
                step.converter.run(current, output, ctx)
                if staging is not None:
                    os.replace(staging, target_path)
                    staging = None
            except MissingDependency:
                raise
            except Exception as exc:  # normalize third-party failures
                from .errors import ConversionFailed

                raise ConversionFailed(
                    f"{step.converter.name} failed on {step.source_format} -> "
                    f"{step.target_format}: {exc}"
                ) from exc
            finally:
                if staging is not None:
                    try:
                        if staging.is_dir():
                            _rmtree(staging)
                        elif staging.exists():
                            staging.unlink()
                    except OSError:
                        pass
            current = target_path if last else output
        result.notes.extend(ctx.notes)
        result.warnings.extend(ctx.warnings)
    return result


def probe(path: str | Path, source_format: str | None = None) -> dict[str, Any]:
    """Inspect a file or directory and report useful conversion metadata."""
    item = Path(path)
    if not item.exists():
        raise ConvertError(f"Input does not exist: {item}")
    fmt = "dir" if item.is_dir() else detect(item, source_format)
    info: dict[str, Any] = {
        "path": str(item.resolve()),
        "format": fmt,
        "group": group_of(fmt),
        "engine": ENGINE_BY_GROUP.get(group_of(fmt), "built-in"),
    }
    if item.is_dir():
        info["entries"] = sum(1 for _ in item.rglob("*"))
        return info
    info["size_bytes"] = item.stat().st_size

    ffprobe = deps.ffprobe_bin()
    if ffprobe and group_of(fmt) in {"audio", "video", "image"}:
        command = [
            ffprobe, "-v", "error", "-of", "json",
            "-show_entries", "format=duration,size:stream=codec_name,codec_type,width,height",
            str(item),
        ]
        try:
            process = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except (subprocess.SubprocessError, OSError):
            process = None
        if process is not None and process.returncode == 0:
            try:
                info["media"] = json.loads(process.stdout)
            except json.JSONDecodeError:
                pass
    if group_of(fmt) == "image" and fmt != "svg":
        try:
            from PIL import Image

            with Image.open(item) as image:
                info["image"] = {"width": image.width, "height": image.height, "mode": image.mode}
        except Exception:
            pass
    if group_of(fmt) == "text":
        text = item.read_text(encoding="utf-8", errors="replace")
        info["text"] = {"lines": len(text.splitlines()), "characters": len(text)}
    return info


def formats() -> dict[str, list[dict[str, Any]]]:
    """List every supported format, grouped by media type."""
    ensure_loaded()
    result: dict[str, list[dict[str, Any]]] = {}
    converters = all_converters()
    available = _available_formats(converters)
    for group, values in GROUPS.items():
        rows = []
        for fmt in sorted(values):
            engines = sorted(
                {
                    converter.name
                    for converter in converters
                    if fmt in converter.source_formats() | converter.target_formats()
                }
            )
            rows.append(
                {
                    "format": fmt,
                    "group": group,
                    "converters": ", ".join(engines),
                    "available": fmt in available,
                }
            )
        result[group] = rows
    return result


def _available_formats(converters: list[Converter] | tuple[Converter, ...]) -> set[str]:
    """Formats reachable with the dependencies installed on this machine."""
    reachable: set[str] = set()
    for converter in converters:
        if cached_available(converter):
            reachable |= converter.source_formats() | converter.target_formats()
    return reachable & set(ALL_FORMATS)


def doctor() -> dict[str, Any]:
    """Report runtime readiness and actionable installation hints."""
    states = deps.status()
    ensure_loaded()
    converters = all_converters()
    report: dict[str, Any] = {
        "python": "ok",
        "dependencies": states,
        "converters": len(converters),
        "formats": len(ALL_FORMATS),
        "formats_available": len(_available_formats(converters)),
        "aliases": len(ALIASES),
        "versions": {},
        "hints": [],
    }
    for name in deps.MIN_VERSIONS:
        report["versions"][name] = deps.module_version(name)
        minimum = ".".join(str(part) for part in deps.MIN_VERSIONS[name])
        if states.get(name) and not deps.meets_min_version(name):
            report["hints"].append(
                f"{name} {report['versions'][name]} is below the required {minimum}; "
                f"run: python -m pip install -U '{name}>={minimum}'"
            )
    if not states["ffmpeg"]:
        report["hints"].append("ffmpeg unlocks all audio, video and frame conversions.")
    if not states["pillow"]:
        report["hints"].append("Pillow unlocks raster image conversions; run: python -m pip install Pillow")
    if not states["resvg_py"] and not states["cairosvg"]:
        report["hints"].append("resvg-py is optional and enables SVG rasterization.")
    if not states["pypdf"]:
        report["hints"].append("pypdf is optional and enables real PDF-to-text extraction.")
    if not states["pypdfium2"]:
        report["hints"].append(
            "pypdfium2 is optional and enables PDF page rendering to PNG/JPEG/WebP."
        )
    if not states["pillow_heif"]:
        report["hints"].append("pillow-heif is optional and adds HEIC/HEIF (iPhone photo) support.")
    if not states["py7zr"]:
        report["hints"].append("py7zr is optional and enables 7z packing and extraction.")
    if not states["zstandard"]:
        report["hints"].append("zstandard is optional and enables .zst compression.")
    if not states["brotli"]:
        report["hints"].append("brotli is optional and enables .br compression.")
    if not states["tesseract"]:
        report["hints"].append("Tesseract is optional and enables image-to-text OCR.")
    from .fonts import describe as describe_fonts

    fonts = describe_fonts()
    report["fonts"] = fonts
    if not fonts["files"]:
        report["hints"].append(
            "No TrueType font was found; text rendering falls back to a small bitmap font. "
            "Install a system font (e.g. Noto Sans) for readable output."
        )
    elif not fonts["cjk_capable"]:
        report["hints"].append(
            "No CJK-capable font detected; Chinese/Japanese/Korean text renders as boxes. "
            "Install Noto Sans CJK or a system CJK font."
        )
    return report


def batch_convert(
    input_dir: str | Path,
    output_dir: str | Path,
    target_format: str,
    *,
    source_format: str | None = None,
    options: dict[str, str] | None = None,
    recursive: bool = False,
    overwrite: bool = False,
    fail_fast: bool = False,
) -> BatchReport:
    """Convert every input file in a directory to one target format.

    Failures are collected per file so one bad input does not discard the work
    already done. Set ``fail_fast`` to stop at the first error instead.
    """
    root = Path(input_dir)
    out_root = Path(output_dir)
    if not root.is_dir():
        raise ConvertError(f"Input is not a directory: {root}")
    out_root.mkdir(parents=True, exist_ok=True)
    pattern = "**/*" if recursive else "*"
    report = BatchReport()
    for item in sorted(root.glob(pattern)):
        if not item.is_file():
            continue
        relative = item.relative_to(root).with_suffix("." + normalize(target_format))
        destination = out_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            report.results.append(
                convert(
                    item,
                    destination,
                    source_format=source_format,
                    target_format=target_format,
                    options=options,
                    overwrite=overwrite,
                )
            )
        except (ConvertError, OSError) as exc:
            report.failures.append(BatchFailure(item, str(exc)))
            if fail_fast:
                break
    return report
