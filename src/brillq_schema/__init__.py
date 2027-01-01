"""brillQ Schema: one JSON Schema for every model provider."""

from __future__ import annotations

__version__ = "0.1.0"

from .adapt import PROVIDERS, Adapted, Change, adapt, as_tool, load_schema
from .trial import Loss, Trial, trial
from .validate import Error, Validator, validate

__all__ = [
    "PROVIDERS",
    "Adapted",
    "Change",
    "Error",
    "Loss",
    "Trial",
    "Validator",
    "__version__",
    "adapt",
    "as_tool",
    "load_schema",
    "trial",
    "validate",
]
