"""AI module: provider, schema, cleaner, scenario intake and policy drafter.

AI is optional and offline-capable. It is used only for cleaning/structuring
raw data, inferring assets from a scenario, and drafting policy text. Risk,
probability, financial and compliance math is always deterministic Python.
"""
from .provider import (
    get_provider,
    get_scenario_provider,
    provider_status,
    scenario_provider_status,
    BaseProvider,
    DeterministicProvider,
)
from .cleaner import clean_files, normalize_schema
from .scenario import intuit_scenario, scenario_examples
from . import schema

__all__ = [
    "get_provider",
    "get_scenario_provider",
    "provider_status",
    "scenario_provider_status",
    "BaseProvider",
    "DeterministicProvider",
    "clean_files",
    "normalize_schema",
    "intuit_scenario",
    "scenario_examples",
    "schema",
]
