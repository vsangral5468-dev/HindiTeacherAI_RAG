from __future__ import annotations

import ast
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports" / "runtime_config_audit"
REPORT_PATH = REPORT_DIR / "rag_runtime_config_source_audit.json"

SCAN_ROOTS = (
    ROOT / "src",
    ROOT / "config",
    ROOT / "scripts",
)

EXCLUDED_PARTS = {
    ".venv", "venv", "__pycache__", "backups", "backup",
    "archive", "archives", "node_modules", "dist", "build",
    "migration_backup", "patch_backup",
}

KEY_PATTERN = re.compile(
    r"temperature|top_p|top_k|min_p|repeat_penalty|num_ctx|num_predict|"
    r"num_batch|seed|stop|mirostat|keep_alive|timeout|retry|"
    r"chunk_size|chunk_overlap|max_chunk|max_chars|overlap|"
    r"batch_size|embed_model|embedding_model|vector_size|"
    r"generation_model|gen_model|top_k|top_k|top_k|"
    r"dense_limit|lexical_limit|rrf_k|retrieval_limit|"
    r"score_threshold|min_score|rerank|context_window|max_context|"
    r"evidence_threshold|confidence_threshold|citation|"
    r"language|qdrant|collection|distance|ollama",
    re.IGNORECASE,
)

SENSITIVE_PATTERN = re.compile(
    r"password|passwd|secret|token|api[_-]?key|dsn|connection[_-]?string",
    re.IGNORECASE,
)

def safe_value(node: ast.AST) -> Any:
    try:
        value = ast.literal_eval(node)
        if isinstance(value, (str, int, float, bool, type(None), list, tuple, dict)):
            return value
        return repr(value)[:300]
    except Exception:
        try:
            return ast.unparse(node)[:300]
        except Exception:
            return "<dynamic expression>"

def included(path: Path) -> bool:
    try:
        relative = path.relative_to(ROOT)
    except ValueError:
        return False
    if any(part.lower() in EXCLUDED_PARTS for part in relative.parts):
        return False
    if SENSITIVE_PATTERN.search(path.name):
        return False
    return path.suffix.lower() in {".py", ".yaml", ".yml", ".toml", ".ini", ".json"}

def scan_python(path: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return findings

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        findings.append({
            "file": str(path.relative_to(ROOT)),
            "line": exc.lineno,
            "kind": "parse_error",
            "name": "python_syntax",
            "value": exc.msg,
        })
        return findings

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue

        names: list[str] = []
        for target in targets:
            if isinstance(target, ast.Name):
                names.append(target.id)
            elif isinstance(target, ast.Attribute):
                names.append(target.attr)

        for name in names:
            if KEY_PATTERN.search(name) and not SENSITIVE_PATTERN.search(name):
                value_node = node.value
                findings.append({
                    "file": str(path.relative_to(ROOT)),
                    "line": getattr(node, "lineno", None),
                    "kind": "assignment",
                    "name": name,
                    "value": safe_value(value_node),
                })

    # Capture inline Ollama option dictionaries and literal keyword arguments.
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key_node, value_node in zip(node.keys, node.values):
                if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                    key = key_node.value
                    if KEY_PATTERN.search(key) and not SENSITIVE_PATTERN.search(key):
                        findings.append({
                            "file": str(path.relative_to(ROOT)),
                            "line": getattr(key_node, "lineno", None),
                            "kind": "dictionary_key",
                            "name": key,
                            "value": safe_value(value_node),
                        })

    return findings

def scan_config_text(path: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return findings

    for line_no, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if SENSITIVE_PATTERN.search(stripped):
            # Never emit values from sensitive-looking lines.
            key = stripped.split(":", 1)[0].split("=", 1)[0].strip()
            findings.append({
                "file": str(path.relative_to(ROOT)),
                "line": line_no,
                "kind": "sensitive_setting_present",
                "name": key,
                "value": "<redacted; value not read>",
            })
            continue
        if KEY_PATTERN.search(stripped):
            findings.append({
                "file": str(path.relative_to(ROOT)),
                "line": line_no,
                "kind": "config_line",
                "name": stripped[:160],
                "value": "<source line; inspect manually>",
            })
    return findings

def main() -> None:
    files: list[Path] = []
    for root in SCAN_ROOTS:
        if root.exists():
            files.extend(path for path in root.rglob("*") if path.is_file() and included(path))

    files = sorted(set(files))
    findings: list[dict[str, Any]] = []
    for path in files:
        if path.suffix.lower() == ".py":
            findings.extend(scan_python(path))
        else:
            findings.extend(scan_config_text(path))

    findings.sort(key=lambda item: (
        item.get("file", ""),
        item.get("line") or 0,
        item.get("name", ""),
    ))

    report = {
        "schema_version": "rag-runtime-config-source-audit-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "project_root": str(ROOT),
        "status": "SOURCE_SCAN_COMPLETE",
        "scope": [str(path.relative_to(ROOT)) for path in SCAN_ROOTS if path.exists()],
        "files_scanned": len(files),
        "findings_count": len(findings),
        "secrets_read": False,
        "environment_files_read": False,
        "database_accessed": False,
        "qdrant_accessed": False,
        "models_invoked": False,
        "source_files_modified": False,
        "findings": findings,
        "limitations": [
            "This is a static source scan, not proof of effective runtime values.",
            "Environment variables, command-line overrides, imported aliases, "
            "and dynamically constructed options require manual reconciliation.",
            "Backups and archive folders are excluded from the primary findings.",
            "No .env files or credentials are read.",
        ],
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = REPORT_PATH.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(REPORT_PATH)

    print("========== RAG RUNTIME CONFIG SOURCE AUDIT ==========")
    print(json.dumps({
        "status": report["status"],
        "files_scanned": report["files_scanned"],
        "findings_count": report["findings_count"],
        "report": str(REPORT_PATH),
        "secrets_read": False,
        "environment_files_read": False,
        "database_accessed": False,
        "qdrant_accessed": False,
        "models_invoked": False,
        "source_files_modified": False,
    }, ensure_ascii=False, indent=2))
    print("\n========== FINDINGS ==========")
    for item in findings:
        print(
            f"{item.get('file')}:{item.get('line')} | "
            f"{item.get('kind')} | {item.get('name')} = {item.get('value')}"
        )

if __name__ == "__main__":
    main()
