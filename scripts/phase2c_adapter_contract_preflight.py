from __future__ import annotations
import ast, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "src" / "rag_v2" / "postgres_store.py"
CANONICAL = ROOT / "data" / "processed_documents" / "canonical_pages"
RAG = ROOT / "data" / "processed" / "rag_v2"
EXPECTED = {"upsert_document","upsert_page","upsert_evidence","upsert_chunk",
"upsert_contact","upsert_date","upsert_identifier","upsert_party",
"upsert_relationship","upsert_organization","upsert_jurisdiction","enqueue_indexing"}

def inventory_adapter(path):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    classes, functions = [], []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [{"name": x.name, "parameters": [a.arg for a in x.args.args], "line": x.lineno}
                       for x in node.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))]
            classes.append({"name": node.name, "methods": methods})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append({"name": node.name, "parameters": [a.arg for a in node.args.args], "line": node.lineno})
    return {"classes": classes, "module_functions": functions}

def jsonl_info(path):
    result = {"exists": path.is_file(), "records": 0, "errors": [], "samples": []}
    if not path.is_file(): return result
    with path.open("r", encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            if not line.strip(): continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict): raise TypeError("row is not an object")
                result["records"] += 1
                if len(result["samples"]) < 2:
                    result["samples"].append({"keys": sorted(row), "record_id": row.get("record_id"),
                        "evidence_type": row.get("evidence_type"),
                        "metadata_keys": sorted((row.get("metadata") or {}).keys())})
            except Exception as e:
                result["errors"].append({"line": n, "error": str(e)})
    result["errors"] = result["errors"][:20]
    return result

def main():
    report = {"phase":"2C adapter contract preflight", "mode":"STATIC_READ_ONLY",
              "database_accessed":False, "qdrant_accessed":False, "project_files_modified":False}
    if not ADAPTER.is_file():
        report["fatal_error"] = f"Adapter not found: {ADAPTER}"
        print(json.dumps(report, ensure_ascii=False, indent=2)); return 2
    inv = inventory_adapter(ADAPTER)
    found = {m["name"] for c in inv["classes"] for m in c["methods"]} | {f["name"] for f in inv["module_functions"]}
    missing = sorted(EXPECTED - found)
    report["adapter"] = inv
    report["adapter_contract"] = {"expected":sorted(EXPECTED), "missing":missing, "pass":not missing}
    pages = sorted(CANONICAL.glob("DOC_*/page_*.json")) if CANONICAL.exists() else []
    samples, page_errors = [], []
    for p in pages[:5]:
        try:
            x = json.loads(p.read_text(encoding="utf-8-sig"))
            d, s, c, e = x.get("document") or {}, x.get("source") or {}, x.get("content") or {}, x.get("extraction") or {}
            samples.append({"path":str(p.relative_to(ROOT)), "document_id":d.get("document_id") or p.parent.name,
                "filename":d.get("filename"), "sha256":d.get("sha256"), "title":d.get("title"),
                "page_number":s.get("pdf_page_number"), "printed_page_label":s.get("printed_page_label"),
                "extraction_method":e.get("method"), "language":x.get("language") or d.get("language"),
                "block_count":len(c.get("blocks") or []), "text_present":bool(str(c.get("text") or "").strip()),
                "top_level_keys":sorted(x), "document_keys":sorted(d), "source_keys":sorted(s),
                "extraction_keys":sorted(e)})
        except Exception as ex: page_errors.append({"path":str(p),"error":str(ex)})
    report["canonical_pages"] = {"files":len(pages),"samples":samples,"errors":page_errors}
    report["text_chunks"] = jsonl_info(RAG / "text_chunks.jsonl")
    report["index_corpus"] = jsonl_info(RAG / "index_corpus.jsonl")
    errors = page_errors + report["text_chunks"]["errors"] + report["index_corpus"]["errors"]
    report["overall"] = "PASS" if not missing and not errors else "REVIEW_REQUIRED"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["overall"] == "PASS" else 2

if __name__ == "__main__": raise SystemExit(main())
