"""Converter protocol and registry.

A converter declares which source/target formats it accepts using selector
tokens: a plain token is a single format (``"mp3"``), a token starting with
``@`` is a whole group (``"@image"``). The router expands these tokens into
format-level edges, so any converter can participate in multi-hop routes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..deps import require
from ..errors import ConvertError
from ..formats import expand, normalize, suffix_of


@dataclass
class ConvertContext:
    """Runtime context shared by every step of one conversion."""

    options: dict[str, str] = field(default_factory=dict)
    temp_dir: Path | None = None
    verbose: bool = False
    # Non-fatal observations surfaced in ConversionResult.notes.
    notes: list[str] = field(default_factory=list)
    # Stable machine-readable flags surfaced in ConversionResult.warnings.
    warnings: list[str] = field(default_factory=list)
    # Canonical formats of the current routing step. Converters must prefer
    # these over the file suffix: an explicit --from/--to wins, and intermediate
    # files are named after the canonical format, not the user's extension.
    source_format: str = ""
    target_format: str = ""

    def source_ext(self, path: Path) -> str:
        """Canonical source format for this step, falling back to the suffix."""
        return self.source_format or suffix_of(path)

    def target_ext(self, path: Path) -> str:
        """Canonical target format for this step, falling back to the suffix."""
        return self.target_format or suffix_of(path)

    def flag(self, name: str) -> bool:
        return self.options.get(name, "").lower() in {"1", "true", "yes", "on"}

    def number(self, name: str, default: float) -> float:
        try:
            return float(self.options[name])
        except (KeyError, ValueError):
            return default


class Converter:
    """Base class for a single conversion capability."""

    name: str = "unnamed"
    sources: frozenset[str] = frozenset()
    targets: frozenset[str] = frozenset()
    cost: int = 10
    requires: tuple[str, ...] = ()
    note: str = ""
    # Optional explicit (source, target) pairs. When set, this narrows the
    # Cartesian product of ``sources`` x ``targets`` to pairs the converter can
    # genuinely execute. Converters with a lossy fallback for unimplemented
    # pairs must declare this, otherwise the router advertises routes that
    # write a valid-looking file with invalid content.
    pairs: frozenset[tuple[str, str]] | None = None

    def capability_pairs(self) -> set[tuple[str, str]]:
        """Return the concrete format pairs this converter supports."""
        if self.pairs is not None:
            return {
                (normalize(source), normalize(target))
                for source, target in self.pairs
            }
        sources = self.source_formats()
        targets = self.target_formats()
        return {
            (source, target)
            for source in sources
            for target in targets
            if source != target
        }

    def supports(self, source: str, target: str) -> bool:
        return (normalize(source), normalize(target)) in self.capability_pairs()

    def available(self) -> bool:
        from ..deps import MissingDependency, require

        for dependency in self.requires:
            try:
                require(dependency)
            except MissingDependency:
                return False
        return True

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        raise NotImplementedError

    # -- helpers ---------------------------------------------------------
    def prepare(self) -> None:
        for dep in self.requires:
            require(dep)

    def source_formats(self) -> set[str]:
        return set().union(*(expand(token) for token in self.sources)) if self.sources else set()

    def target_formats(self) -> set[str]:
        return set().union(*(expand(token) for token in self.targets)) if self.targets else set()


_REGISTRY: list[Converter] = []
# Track module loading separately from registry contents: importing a single
# converter module registers some converters but must not stop ensure_loaded()
# from importing the remaining modules.
_MODULES_LOADED = False
# Bumped whenever the registry changes so cached routing graphs become stale.
_REGISTRY_EPOCH = 0
# Availability is cached per converter name because probing can be expensive
# (PdfToImage spawns ffmpeg once). Tests that patch deps must clear this.
_AVAILABILITY_CACHE: dict[str, bool] = {}


def registry_epoch() -> int:
    """Return a counter that changes on every registry mutation."""
    return _REGISTRY_EPOCH


def clear_availability_cache() -> None:
    """Drop cached converter availability results."""
    _AVAILABILITY_CACHE.clear()


def cached_available(converter: Converter) -> bool:
    """Return availability, probing each converter at most once per epoch."""
    key = converter.name
    if key in _AVAILABILITY_CACHE:
        return _AVAILABILITY_CACHE[key]
    value = converter.available()
    _AVAILABILITY_CACHE[key] = value
    return value


def register(converter: Converter) -> Converter:
    """Register a converter instance."""
    global _REGISTRY_EPOCH
    _REGISTRY.append(converter)
    _REGISTRY_EPOCH += 1
    _AVAILABILITY_CACHE.clear()
    return converter


def unregister(converter: Converter) -> None:
    """Remove a converter from the registry (used by tests and plugins)."""
    global _REGISTRY_EPOCH
    try:
        _REGISTRY.remove(converter)
    except ValueError:
        return
    _REGISTRY_EPOCH += 1
    _AVAILABILITY_CACHE.clear()


def all_converters() -> tuple[Converter, ...]:
    return tuple(_REGISTRY)


def ensure_loaded() -> None:
    """Import all converter modules once, which registers their instances."""
    global _MODULES_LOADED
    if _MODULES_LOADED:
        return
    from . import (  # noqa: F401
        analytics, api, archive, binary, binmeta, binary_containers, bio,
        chemistry, citation, crypto, devconfig, document, ebook, edi,
        ffmpeg_media, finance, font, games, geoweb, idl, image, markup,
        media_containers, mesh3d, mlformats, office, ops, playlist, scenario,
        scidata, serialization, software, special, subtitle, sysconf,
        telemetry, text, vcs, webarchive, wire,
    )

    _MODULES_LOADED = True


def direct_converters(source: str, target: str) -> list[Converter]:
    ensure_loaded()
    return [c for c in _REGISTRY if c.supports(source, target)]


def fail(message: str) -> None:
    raise ConvertError(message)
