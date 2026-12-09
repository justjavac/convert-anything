"""Public exception types for convert-anything."""


class ConvertError(Exception):
    """Base class for all conversion errors."""


class UnsupportedConversion(ConvertError):
    """No converter chain exists between the requested formats."""

    def __init__(
        self,
        source: str,
        target: str,
        suggestions: list[str] | None = None,
        reason: str | None = None,
    ):
        self.source = source
        self.target = target
        self.suggestions = suggestions or []
        self.reason = reason
        detail = f" {reason}" if reason else ""
        hint = ""
        if self.suggestions:
            hint = " Reachable targets from this source: " + ", ".join(self.suggestions) + "."
        super().__init__(
            f"No conversion route from '{source}' to '{target}'.{detail}{hint} "
            f"Use 'convert-anything route {source} {target}' to inspect, or "
            f"'convert-anything formats' to list supported formats."
        )


class MissingDependency(ConvertError):
    """An optional runtime (ffmpeg, Pillow, cairosvg, ...) is not installed."""

    def __init__(self, name: str, install_hint: str, detail: str | None = None):
        self.name = name
        self.install_hint = install_hint
        self.detail = detail
        message = f"Missing dependency '{name}'. Install it with: {install_hint}"
        if detail:
            message += f" (needed for {detail})"
        super().__init__(message)


class ConversionFailed(ConvertError):
    """A converter was found but failed while running."""
