"""Input validation for the risk engine.

Centralises range checks so every calculation rejects invalid input instead
of silently producing misleading numbers. Raises ``RiskInputError`` with a
human-readable message.
"""
from __future__ import annotations


class RiskInputError(ValueError):
    """Raised when a risk calculation receives invalid or missing input."""


def _require_number(value, name: str) -> float:
    if value is None:
        raise RiskInputError(f"'{name}' is required but was not provided")
    if isinstance(value, bool):  # bool is an int subclass; reject it explicitly
        raise RiskInputError(f"'{name}' must be a number, not a boolean")
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise RiskInputError(f"'{name}' must be a number, got {value!r}")
    if num != num or num in (float("inf"), float("-inf")):
        raise RiskInputError(f"'{name}' must be a finite number, got {value!r}")
    return num


def likelihood(value, name: str = "likelihood") -> int:
    num = _require_number(value, name)
    if num != int(num):
        raise RiskInputError(f"'{name}' must be a whole number 1-5, got {value!r}")
    n = int(num)
    if not 1 <= n <= 5:
        raise RiskInputError(f"'{name}' must be between 1 and 5, got {n}")
    return n


def impact(value, name: str = "impact") -> int:
    num = _require_number(value, name)
    if num != int(num):
        raise RiskInputError(f"'{name}' must be a whole number 1-5, got {value!r}")
    n = int(num)
    if not 1 <= n <= 5:
        raise RiskInputError(f"'{name}' must be between 1 and 5, got {n}")
    return n


def non_negative(value, name: str) -> float:
    num = _require_number(value, name)
    if num < 0:
        raise RiskInputError(f"'{name}' must be zero or greater, got {num}")
    return num


def positive(value, name: str) -> float:
    num = _require_number(value, name)
    if num <= 0:
        raise RiskInputError(f"'{name}' must be greater than zero, got {num}")
    return num


def probability(value, name: str = "probability") -> float:
    num = _require_number(value, name)
    if not 0.0 <= num <= 1.0:
        raise RiskInputError(f"'{name}' must be between 0 and 1, got {num}")
    return num


def exposure_factor(value, name: str = "exposure_factor") -> float:
    num = _require_number(value, name)
    if not 0.0 <= num <= 1.0:
        raise RiskInputError(f"'{name}' (exposure factor) must be between 0 and 1, got {num}")
    return num


def iterations(value, name: str = "iterations") -> int:
    num = _require_number(value, name)
    n = int(num)
    if n != num:
        raise RiskInputError(f"'{name}' must be a whole number, got {value!r}")
    if not 1 <= n <= 1_000_000:
        raise RiskInputError(f"'{name}' must be between 1 and 1,000,000, got {n}")
    return n


def triple(values, name: str):
    """Validate a (min, likely, max) triple, ensuring min <= likely <= max."""
    if values is None:
        raise RiskInputError(f"'{name}' triple is required")
    if len(values) != 3:
        raise RiskInputError(f"'{name}' must have exactly three values (min, likely, max)")
    lo, mode, hi = (_require_number(values[0], f"{name}.min"),
                   _require_number(values[1], f"{name}.likely"),
                   _require_number(values[2], f"{name}.max"))
    if lo < 0:
        raise RiskInputError(f"'{name}.min' must be >= 0")
    if not (lo <= mode <= hi):
        raise RiskInputError(f"'{name}' requires min <= likely <= max, got ({lo}, {mode}, {hi})")
    return lo, mode, hi