from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
    return count


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8-sig") as f:
        for line_no, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSONL at {path}:{line_no}: {exc}") from exc
    return rows


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def stable_id(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def resolve_project_path(project_root: Path, raw_path: str | None) -> Path | None:
    if not raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = project_root / Path(raw_path.replace("\\", "/"))
    try:
        resolved = candidate.resolve()
        resolved.relative_to(project_root.resolve())
        return resolved
    except (OSError, ValueError):
        return None


def detect_language(document_id: str, text: str) -> str:
    key = document_id.upper()
    if "HINDI" in key:
        return "hi"
    if "ENGLISH" in key:
        return "en"
    if "CHEMISTRY" in key or "BIOLOGY" in key:
        return "en"
    devanagari = sum(1 for ch in text if "\u0900" <= ch <= "\u097f")
    letters = sum(1 for ch in text if ch.isalpha())
    if letters and devanagari / letters >= 0.15:
        return "hi"
    return "und"


def split_long_text(text: str, max_chars: int) -> list[str]:
    """Split a long block without silently dropping any non-whitespace text."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    # Prefer paragraph/sentence boundaries; fall back to a whitespace boundary.
    atoms = [x.strip() for x in re.split(r"(?<=[.!?।॥])\s+|\n+", text) if x.strip()]
    if len(atoms) <= 1:
        atoms = []
        remaining = text
        while len(remaining) > max_chars:
            cut = remaining.rfind(" ", 0, max_chars + 1)
            if cut < int(max_chars * 0.55):
                cut = max_chars
            atoms.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
        if remaining:
            atoms.append(remaining)
        return atoms

    out: list[str] = []
    buf = ""
    for atom in atoms:
        if len(atom) > max_chars:
            if buf:
                out.append(buf)
                buf = ""
            out.extend(split_long_text(atom, max_chars))
        elif not buf:
            buf = atom
        elif len(buf) + 1 + len(atom) <= max_chars:
            buf += " " + atom
        else:
            out.append(buf)
            buf = atom
    if buf:
        out.append(buf)
    return out
