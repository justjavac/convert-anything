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
from ..formats import expand, matches


@dataclass
class ConvertContext:
    """Runtime context shared by every step of one conversion."""

    options: dict[str, str] = field(default_factory=dict)
    temp_dir: Path | None = None
    verbose: bool = False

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

    def supports(self, source: str, target: str) -> bool:
        return any(matches(token, source) for token in self.sources) and any(
            matches(token, target) for token in self.targets
        )

    def available(self) -> bool:
        from ..deps import status

        states = status()
        return all(states.get(dep, True) for dep in self.requires)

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


def register(converter: Converter) -> Converter:
    """Register a converter instance."""
    _REGISTRY.append(converter)
    return converter


def all_converters() -> tuple[Converter, ...]:
    return tuple(_REGISTRY)


def ensure_loaded() -> None:
    """Import converter modules once, which registers their instances."""
    if _REGISTRY:
        return
    from . import archive, document, ffmpeg_media, image, special, subtitle, text  # noqa: F401


def direct_converters(source: str, target: str) -> list[Converter]:
    ensure_loaded()
    return [c for c in _REGISTRY if c.supports(source, target)]


def fail(message: str) -> None:
    raise ConvertError(message)
