"""convert-anything: a pluggable, local-first converter for media and data formats."""

from .core import (
    ConversionResult,
    UnsupportedConversion,
    batch_convert,
    convert,
    doctor,
    find_route,
    formats,
    probe,
)

__version__ = "0.1.0"

__all__ = [
    "ConversionResult",
    "UnsupportedConversion",
    "batch_convert",
    "convert",
    "doctor",
    "find_route",
    "formats",
    "probe",
    "__version__",
]
