"""Lightweight file extraction for the cleaning stage.

Turns raw uploaded files (JSON / CSV / XLSX / TXT / YAML / PDF / DOCX) into a
uniform list of records: [{"source": filename, "row": n, "data": {...}}].
Preserves every field so the cleaner never silently discards data.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

SUPPORTED_EXTENSIONS = {
    ".json", ".csv", ".xlsx", ".xls", ".txt", ".yaml", ".yml", ".pdf", ".docx",
}


def detect_file_type(filename: str, raw: bytes | None = None) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in (".yaml", ".yml"):
        return "yaml"
    if suffix:
        return suffix.lstrip(".")
    if raw:
        head = raw[:8]
        if head.startswith(b"%PDF"):
            return "pdf"
        if head.startswith(b"PK"):
            return "xlsx-or-docx"
        if head[:1] in (b"{", b"["):
            return "json"
    return "unknown"


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _csv(raw: bytes) -> list[dict]:
    reader = csv.DictReader(io.StringIO(_decode(raw)), restkey="extra")
    out = []
    for i, row in enumerate(reader):
        data = {("" if k is None else str(k)): v for k, v in row.items()}
        out.append({"row": i + 2, "data": data})
    return out


def _json(raw: bytes) -> list[dict]:
    data = json.loads(_decode(raw))
    out = []

    def walk(obj, prefix=""):
        if isinstance(obj, dict):
            if obj and all(not isinstance(v, (dict, list)) for v in obj.values()):
                out.append({"row": len(out) + 1, "data": dict(obj)})
            else:
                for k, v in obj.items():
                    walk(v, f"{prefix}.{k}" if prefix else str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                if isinstance(v, dict):
                    out.append({"row": len(out) + 1, "data": dict(v)})
                else:
                    walk(v, f"{prefix}[{i}]")
        else:
            out.append({"row": len(out) + 1, "data": {prefix or "value": obj}})

    walk(data)
    return out


def _yaml(raw: bytes) -> list[dict]:
    import yaml
    data = yaml.safe_load(_decode(raw))
    out = []

    def walk(obj, prefix=""):
        if isinstance(obj, dict):
            if obj and all(not isinstance(v, (dict, list)) for v in obj.values()):
                out.append({"row": len(out) + 1, "data": dict(obj)})
            else:
                for k, v in obj.items():
                    walk(v, f"{prefix}.{k}" if prefix else str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{prefix}[{i}]")
        else:
            out.append({"row": len(out) + 1, "data": {prefix or "value": obj}})

    walk(data)
    return out


def _txt(raw: bytes) -> list[dict]:
    text = _decode(raw)
    out = []
    for i, line in enumerate(ln for ln in text.splitlines() if ln.strip()):
        # "key: value" or "key = value" -> structured; otherwise text line.
        data = {"text": line}
        for sep in (":", "="):
            if sep in line:
                k, _, v = line.partition(sep)
                if k.strip() and v.strip():
                    data = {k.strip(): v.strip()}
                break
        out.append({"row": i + 1, "data": data})
    return out


def _xlsx(raw: bytes) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        headers = None
        for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            values = ["" if v is None else v for v in row]
            if headers is None:
                headers = [str(v).strip() if v != "" else f"col_{i}"
                           for i, v in enumerate(values)]
                continue
            record = {h: v for h, v in zip(headers, values) if h}
            if any(str(v).strip() for v in values):
                out.append({"row": r_idx, "data": record})
    wb.close()
    return out


def _docx(raw: bytes) -> list[dict]:
    import docx
    document = docx.Document(io.BytesIO(raw))
    out = []
    for i, para in enumerate(p.text for p in document.paragraphs if p.text.strip()):
        out.append({"row": i + 1, "data": {"text": para.strip()}})
    for t_idx, table in enumerate(document.tables):
        headers = [c.text.strip() for c in table.rows[0].cells] if table.rows else []
        for r_idx, row in enumerate(table.rows[1:], start=2):
            record = {h: c.text.strip() for h, c in zip(headers, row.cells) if h}
            if any(v.strip() for v in record.values()):
                out.append({"row": r_idx, "data": record})
    return out


def _pdf(raw: bytes) -> list[dict]:
    import pymupdf
    doc = pymupdf.open(stream=raw, filetype="pdf")
    out = []
    for page_num in range(len(doc)):
        text = doc[page_num].get_text("text")
        if text and text.strip():
            out.append({"row": page_num + 1, "data": {"text": text}})
    doc.close()
    return out


def extract_bytes(filename: str, raw: bytes) -> dict:
    """Extract records from one file. Returns {file, type, records, error}."""
    ftype = detect_file_type(filename, raw)
    try:
        if ftype == "csv":
            records = _csv(raw)
        elif ftype == "json":
            records = _json(raw)
        elif ftype in ("yaml", "yml"):
            records = _yaml(raw)
        elif ftype == "txt":
            records = _txt(raw)
        elif ftype in ("xlsx", "xls"):
            records = _xlsx(raw)
        elif ftype == "docx":
            records = _docx(raw)
        elif ftype == "pdf":
            records = _pdf(raw)
        else:
            return {"file": filename, "type": ftype, "records": [],
                    "error": f"Unsupported file type: {ftype}"}
        return {"file": filename, "type": ftype, "records": records, "error": None}
    except Exception as exc:  # surface extraction errors, never crash the pipeline
        return {"file": filename, "type": ftype, "records": [],
                "error": f"{type(exc).__name__}: {exc}"}


def extract_files(uploads: list[tuple[str, bytes]]) -> list[dict]:
    return [extract_bytes(name, raw) for name, raw in uploads]