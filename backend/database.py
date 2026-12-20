"""SQLite persistence for the policy generator pipeline.

A deliberately small store: one table holding the pipeline's working JSON
state, plus a generic key/value table for simple settings. The full pipeline
state (cleaned data, risks, controls, compliance mappings, policy pack,
access tests, etc.) is stored as a single JSON document per organization so
the UI can load/save the whole pipeline in one round-trip.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import config


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


_SCHEMA = """
CREATE TABLE IF NOT EXISTS pipeline_state (
    org_key      TEXT PRIMARY KEY,
    state_json   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS uploaded_document (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT NOT NULL,
    file_type   TEXT,
    file_size   INTEGER,
    sha256      TEXT,
    uploaded_at TEXT NOT NULL
);
"""


def init_db() -> None:
    """Create the schema if it does not exist. Idempotent."""
    conn = get_connection()
    try:
        conn.executescript(_SCHEMA)
        conn.commit()
    finally:
        conn.close()


# ---- Pipeline state ------------------------------------------------------

def load_state(org_key: str) -> dict:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT state_json FROM pipeline_state WHERE org_key = ?", (org_key,)
        ).fetchone()
        if not row:
            return {}
        try:
            value = json.loads(row["state_json"])
            return value if isinstance(value, dict) else {}
        except (TypeError, ValueError):
            # A corrupt row should not take the whole app down; treat it as empty.
            return {}
    finally:
        conn.close()


def save_state(org_key: str, state: dict) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO pipeline_state (org_key, state_json, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(org_key) DO UPDATE SET
                 state_json = excluded.state_json,
                 updated_at = excluded.updated_at""",
            (org_key, json.dumps(state), _now()),
        )
        conn.commit()
    finally:
        conn.close()


def list_orgs() -> list[str]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT org_key FROM pipeline_state ORDER BY org_key"
        ).fetchall()
        return [r["org_key"] for r in rows]
    finally:
        conn.close()


# ---- Settings ------------------------------------------------------------

def get_setting(key: str, default=None):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_setting(key: str, value) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO settings (key, value) VALUES (?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


# ---- Uploaded documents --------------------------------------------------

def record_upload(filename: str, file_type: str, file_size: int, sha256: str) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO uploaded_document
               (filename, file_type, file_size, sha256, uploaded_at)
               VALUES (?, ?, ?, ?, ?)""",
            (filename, file_type, file_size, sha256, _now()),
        )
        conn.commit()
    finally:
        conn.close()


def list_uploads() -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM uploaded_document ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()