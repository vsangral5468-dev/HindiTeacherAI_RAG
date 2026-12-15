from __future__ import annotations
import argparse, collections, json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError("top-level JSON value is not an object")
    return value

def read_jsonl(path: Path):
    rows, errors = [], []
    if not path.exists():
        return rows, errors
    with path.open("r", encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                if not isinstance(item, dict):
                    raise ValueError("row is not a JSON object")
                rows.append(item)
            except Exception as exc:
                errors.append({"line": n, "error": str(exc)})
    return rows, errors

def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 2C audit of canonical pages, text chunks, visual evidence and index corpus.")
    parser.add_argument("--sample", type=int, default=3)
    args = parser.parse_args()

    data = ROOT / "data"
    canonical = data / "processed_documents" / "canonical_pages"
    rag = data / "processed" / "rag_v2"
    text_path, index_path = rag / "text_chunks.jsonl", rag / "index_corpus.jsonl"
    visual_root = rag / "visual_evidence"

    report = {
        "audit": "HindiTeacherAI_RAG Phase 2C pipeline audit",
        "project_root": str(ROOT),
        "mode": "READ_ONLY",
        "database_accessed": False,
        "qdrant_accessed": False,
        "source_files_modified": False,
    }

    page_files = sorted(canonical.glob("DOC_*/page_*.json")) if canonical.exists() else []
    page_docs, page_keys = set(), set()
    methods, page_errors, page_samples = collections.Counter(), [], []
    missing_doc_id = missing_sha = pages_without_text = 0

    for path in page_files:
        try:
            page = read_json(path)
            doc, source = page.get("document") or {}, page.get("source") or {}
            extraction, content = page.get("extraction") or {}, page.get("content") or {}
            doc_id = str(doc.get("document_id") or path.parent.name)
            page_no = int(source.get("pdf_page_number") or path.stem.split("_")[-1])
            page_docs.add(doc_id)
            page_keys.add((doc_id, page_no))
            missing_doc_id += not bool(doc.get("document_id"))
            missing_sha += not bool(doc.get("sha256"))
            blocks = content.get("blocks") or []
            text = str(content.get("text") or "")
            pages_without_text += not bool(text.strip()) and not any(str(b.get("text") or "").strip() for b in blocks)
            methods[str(extraction.get("method") or "unknown")] += 1
            if len(page_samples) < args.sample:
                page_samples.append({
                    "file": str(path.relative_to(ROOT)), "document_id": doc_id,
                    "pdf_page_number": page_no, "document_keys": sorted(doc),
                    "source_keys": sorted(source), "extraction_keys": sorted(extraction),
                    "content_keys": sorted(content), "block_count": len(blocks),
                    "text_characters": len(text), "document_sha256_present": bool(doc.get("sha256"))
                })
        except Exception as exc:
            page_errors.append({"file": str(path), "error": str(exc)})

    report["canonical_pages"] = {
        "files": len(page_files), "documents": len(page_docs), "document_pages": len(page_keys),
        "document_ids": sorted(page_docs), "extraction_methods": dict(methods),
        "missing_document_id": int(missing_doc_id), "missing_document_sha256": int(missing_sha),
        "pages_without_text": int(pages_without_text), "parse_errors": page_errors[:20]
    }
    report["samples_canonical_pages"] = page_samples

    text_rows, text_errors = read_jsonl(text_path)
    text_ids = [str(x.get("record_id") or "") for x in text_rows]
    text_docs = collections.Counter(str((x.get("metadata") or {}).get("document_id") or "") for x in text_rows)
    text_types = collections.Counter(str(x.get("evidence_type") or "missing") for x in text_rows)
    text_bad = []
    for n, row in enumerate(text_rows, 1):
        meta, missing = row.get("metadata") or {}, []
        for key in ("record_id", "content", "embedding_text"):
            if not str(row.get(key) or "").strip(): missing.append(key)
        for key in ("document_id", "pdf_page_number", "content_sha256"):
            if meta.get(key) in (None, ""): missing.append("metadata." + key)
        if missing: text_bad.append({"row": n, "missing": missing})
    text_dupes = [k for k, v in collections.Counter(text_ids).items() if k and v > 1]
    report["text_chunks"] = {
        "file_exists": text_path.is_file(), "records": len(text_rows),
        "by_evidence_type": dict(text_types), "by_document": dict(text_docs),
        "unique_record_ids": len(set(x for x in text_ids if x)),
        "duplicate_record_ids": text_dupes[:20], "rows_missing_required_fields": len(text_bad),
        "required_field_examples": text_bad[:20], "jsonl_errors": text_errors[:20]
    }
    report["samples_text_chunks"] = [{
        "record_id": x.get("record_id"), "evidence_type": x.get("evidence_type"),
        "document_id": (x.get("metadata") or {}).get("document_id"),
        "pdf_page_number": (x.get("metadata") or {}).get("pdf_page_number"),
        "chunk_index": (x.get("metadata") or {}).get("chunk_index"),
        "metadata_keys": sorted((x.get("metadata") or {}).keys())
    } for x in text_rows[:max(0, args.sample)]]

    visual_files = sorted(visual_root.rglob("*.json")) if visual_root.exists() else []
    visual_status, visual_errors, visual_samples = collections.Counter(), [], []
    for path in visual_files:
        try:
            rec = read_json(path)
            visual_status[str(rec.get("status") or "missing")] += 1
            if len(visual_samples) < args.sample:
                visual_samples.append({
                    "file": str(path.relative_to(ROOT)), "status": rec.get("status"),
                    "document_id": rec.get("document_id"), "pdf_page_number": rec.get("pdf_page_number"),
                    "region_id": rec.get("region_id"),
                    "has_visual_summary": bool(((rec.get("visual") or {}).get("visual_summary") or "").strip()),
                    "keys": sorted(rec)
                })
        except Exception as exc:
            visual_errors.append({"file": str(path), "error": str(exc)})
    report["visual_evidence"] = {
        "json_files": len(visual_files), "statuses": dict(visual_status),
        "parse_errors": visual_errors[:20]
    }
    report["samples_visual_evidence"] = visual_samples

    index_rows, index_errors = read_jsonl(index_path)
    index_ids = [str(x.get("record_id") or "") for x in index_rows]
    index_docs = collections.Counter(str((x.get("metadata") or {}).get("document_id") or "") for x in index_rows)
    index_types = collections.Counter(str(x.get("evidence_type") or "missing") for x in index_rows)
    index_bad = []
    for n, row in enumerate(index_rows, 1):
        meta, missing = row.get("metadata") or {}, []
        for key in ("record_id", "evidence_type", "content", "embedding_text"):
            if not str(row.get(key) or "").strip(): missing.append(key)
        for key in ("document_id", "pdf_page_number"):
            if meta.get(key) in (None, ""): missing.append("metadata." + key)
        if missing: index_bad.append({"row": n, "missing": missing})
    index_dupes = [k for k, v in collections.Counter(index_ids).items() if k and v > 1]
    report["index_corpus"] = {
        "file_exists": index_path.is_file(), "records": len(index_rows),
        "by_evidence_type": dict(index_types), "by_document": dict(index_docs),
        "unique_record_ids": len(set(x for x in index_ids if x)),
        "duplicate_record_ids": index_dupes[:20], "rows_missing_required_fields": len(index_bad),
        "required_field_examples": index_bad[:20], "jsonl_errors": index_errors[:20]
    }
    report["samples_index_corpus"] = [{
        "record_id": x.get("record_id"), "evidence_type": x.get("evidence_type"),
        "document_id": (x.get("metadata") or {}).get("document_id"),
        "pdf_page_number": (x.get("metadata") or {}).get("pdf_page_number"),
        "chunk_index": (x.get("metadata") or {}).get("chunk_index"),
        "metadata_keys": sorted((x.get("metadata") or {}).keys())
    } for x in index_rows[:max(0, args.sample)]]

    text_id_set, index_id_set = set(x for x in text_ids if x), set(x for x in index_ids if x)
    text_doc_set, index_doc_set = set(k for k in text_docs if k), set(k for k in index_docs if k)
    report["cross_stage_checks"] = [
        {"check": "text_document_ids_exist_in_canonical", "pass": text_doc_set.issubset(page_docs),
         "unexpected_ids": sorted(text_doc_set - page_docs)[:20]},
        {"check": "index_contains_all_text_chunk_ids", "pass": text_id_set.issubset(index_id_set),
         "missing_count": len(text_id_set - index_id_set)},
        {"check": "index_document_ids_exist_in_canonical", "pass": index_doc_set.issubset(page_docs),
         "unexpected_ids": sorted(index_doc_set - page_docs)[:20]},
        {"check": "text_record_ids_unique", "pass": not text_dupes, "duplicates": len(text_dupes)},
        {"check": "index_record_ids_unique", "pass": not index_dupes, "duplicates": len(index_dupes)}
    ]

    print(json.dumps(report, ensure_ascii=False, indent=2))
    failed = bool(page_errors or text_errors or index_errors or visual_errors or text_bad or index_bad or text_dupes or index_dupes)
    return 2 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
