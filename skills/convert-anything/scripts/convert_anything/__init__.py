"""convert-anything: a pluggable, local-first converter for media and data formats."""

from .core import (
    BatchFailure,
    BatchReport,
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
    "BatchFailure",
    "BatchReport",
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
