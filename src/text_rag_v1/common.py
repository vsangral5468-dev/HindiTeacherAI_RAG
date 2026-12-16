from __future__ import annotations
import json, hashlib, re, unicodedata
from pathlib import Path


def read_jsonl(path: Path):
    rows = []
    with path.open("r", encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise ValueError(f"Invalid JSONL at {path}:{n}: {e}") from e
    return rows


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")


def stable_uuid(record_id: str) -> str:
    # UUID5 stable across retries and re-runs.
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "hindi-teacher-text-v1:" + record_id))


def validate_text_rows(rows):
    errors, seen = [], set()
    allowed = {"native_text", "ocr_text"}
    for i, r in enumerate(rows, 1):
        rid = r.get("record_id")
        md = r.get("metadata") or {}
        if not rid:
            errors.append(f"row {i}: missing record_id")
        elif rid in seen:
            errors.append(f"row {i}: duplicate record_id {rid}")
        else:
            seen.add(rid)
        if r.get("evidence_type") not in allowed:
            errors.append(f"row {i}: non-text evidence_type {r.get('evidence_type')!r}")
        if not (r.get("content") or "").strip():
            errors.append(f"row {i}: empty content")
        if not (r.get("embedding_text") or r.get("content") or "").strip():
            errors.append(f"row {i}: empty embedding_text/content")
        for key in ("document_id", "document_filename", "pdf_page_number", "language"):
            if md.get(key) in (None, ""):
                errors.append(f"row {i}: missing metadata.{key}")
    return errors


def fts_query(text: str) -> str:
    # Python's standard \w class omits some combining marks used by Devanagari.
    # Keep letters, numbers and Unicode combining marks together as one token.
    tokens, current = [], []
    for ch in text:
        category = unicodedata.category(ch)
        if ch.isalnum() or category.startswith("M"):
            current.append(ch)
        else:
            if current:
                token = "".join(current)
                if len(token) > 1:
                    tokens.append(token)
                current = []
    if current:
        token = "".join(current)
        if len(token) > 1:
            tokens.append(token)
    tokens = list(dict.fromkeys(tokens))[:16]
    if not tokens:
        return ""
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens)
