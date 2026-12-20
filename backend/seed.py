"""Demo-data seeding used by ``python run.py --reseed``.

Loads one of the bundled sample organizations through the real Stage-1 cleaner
and runs the full deterministic pipeline so the dashboard opens with a complete
worked example.
"""
from __future__ import annotations

from . import config, database as db
from .ai.cleaner import clean_files
from .pipeline import service as pipeline_service

CURRENT_ORG = "current"


def reset_and_seed(sample: str = "nilecart_ecommerce.json") -> dict:
    """Wipe the working state and seed a complete pipeline from a sample file."""
    sample_path = config.SAMPLE_DIR / sample
    if not sample_path.exists():
        available = ", ".join(p.name for p in sorted(config.SAMPLE_DIR.glob("*")) if p.is_file())
        raise FileNotFoundError(
            f"Sample '{sample}' not found in {config.SAMPLE_DIR}. Available: {available or 'none'}"
        )
    raw = sample_path.read_bytes()
    clean_result = clean_files([(sample_path.name, raw)])
    state = pipeline_service.build_full_state(clean_result)
    state["schema_reviewed"] = True
    state["clean"]["source"] = "sample"
    state["clean"]["files"] = [sample_path.name]
    db.save_state(CURRENT_ORG, state)
    return state


def clear_state() -> None:
    db.save_state(CURRENT_ORG, {})
