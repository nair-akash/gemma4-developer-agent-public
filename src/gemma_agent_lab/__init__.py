"""Baseline research tooling; this package is not a competition harness."""

from .validation import ValidationError, validate_experiment_specs, validate_run_records
from .summary import summarize
from .provenance import manifest_files

__all__ = [
    "ValidationError", "validate_experiment_specs", "validate_run_records",
    "summarize", "manifest_files",
]
