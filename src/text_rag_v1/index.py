from __future__ import annotations
import json, time, urllib.request, urllib.error, sqlite3, os
from collections import Counter
from datetime import datetime, timezone
from qdrant_client import QdrantClient, models
from . import config
from .common import read_jsonl, stable_uuid, write_json


def embed_batch(texts):
    body = json.dumps({"model": config.EMBED_MODEL, "input": texts, "keep_alive": "30s"}).encode("utf-8")
    req = urllib.request.Request(config.EMBED_URL, data=body, headers={"Content-Type":"application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Ollama embedding HTTP {e.code}: {e.read().decode('utf-8',errors='replace')[:1000]}") from e
    vectors = data.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise RuntimeError("Ollama returned a different number of embeddings than requested.")
    for i, v in enumerate(vectors):
        if not isinstance(v, list) or len(v) != config.VECTOR_SIZE:
            raise RuntimeError(f"Vector {i} dimension mismatch; expected {config.VECTOR_SIZE}, got {len(v) if isinstance(v,list) else type(v).__name__}.")
    return vectors


def build_fts(rows):
    tmp = config.FTS_DB.with_suffix(".building.sqlite3")
    if tmp.exists(): tmp.unlink()
    con = sqlite3.connect(tmp)
    try:
        con.execute("PRAGMA journal_mode=DELETE")
        con.execute("CREATE TABLE evidence (record_id TEXT PRIMARY KEY, content TEXT NOT NULL, document_id TEXT, document_filename TEXT, language TEXT, pdf_page_number INTEGER, evidence_type TEXT, chunk_index INTEGER)")
        con.execute("CREATE VIRTUAL TABLE evidence_fts USING fts5(record_id UNINDEXED, content, document_filename, tokenize='unicode61 remove_diacritics 2')")
        for r in rows:
            md = r.get("metadata") or {}
            vals = (r["record_id"],r["content"],md.get("document_id"),md.get("document_filename"),md.get("language"),md.get("pdf_page_number"),r.get("evidence_type"),md.get("chunk_index"))
            con.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)", vals)
            con.execute("INSERT INTO evidence_fts(record_id,content,document_filename) VALUES (?,?,?)", (r["record_id"],r["content"],md.get("document_filename") or ""))
        con.commit()
    finally:
        con.close()
    if config.FTS_DB.exists(): config.FTS_DB.unlink()
    os.replace(tmp, config.FTS_DB)


def main():
    config.ensure_dirs()
    if not config.INDEX_CORPUS.exists():
        raise FileNotFoundError("Text index corpus missing. Run 01_VALIDATE_EXISTING_TEXT.ps1 first.")
    rows = read_jsonl(config.INDEX_CORPUS)
    if not rows: raise RuntimeError("Text index corpus is empty.")
    # Hard stop if a visual record slips into the text-only corpus.
    if any(r.get("evidence_type") not in {"native_text","ocr_text"} for r in rows):
        raise RuntimeError("Refusing to index: non-text evidence found in text-only corpus.")
    build_fts(rows)
    client = QdrantClient(path=str(config.QDRANT_DIR))
    start = time.perf_counter()
    try:
        if not client.collection_exists(config.COLLECTION):
            client.create_collection(collection_name=config.COLLECTION, vectors_config=models.VectorParams(size=config.VECTOR_SIZE, distance=models.Distance.COSINE))
        else:
            info = client.get_collection(config.COLLECTION)
            size = info.config.params.vectors.size
            if size != config.VECTOR_SIZE:
                raise RuntimeError(f"Existing text collection dimension {size} does not match {config.VECTOR_SIZE}.")
        # Idempotent upserts: deterministic point IDs prevent duplicate points on retries.
        indexed = 0
        for start_i in range(0, len(rows), config.EMBED_BATCH_SIZE):
            batch = rows[start_i:start_i + config.EMBED_BATCH_SIZE]
            vectors = embed_batch([r["embedding_text"] for r in batch])
            points = []
            for r, vector in zip(batch, vectors):
                md = dict(r.get("metadata") or {})
                payload = {
                    "record_id": r["record_id"], "evidence_type": r["evidence_type"],
                    "content": r["content"], "corpus_version": "text-rag-v1.0",
                    **md,
                }
                points.append(models.PointStruct(id=stable_uuid(r["record_id"]), vector=vector, payload=payload))
            client.upsert(collection_name=config.COLLECTION, points=points, wait=True)
            indexed += len(points)
            print(f"Embedded and indexed {indexed}/{len(rows)}")
        info = client.get_collection(config.COLLECTION)
        report = {
            "schema_version":"text-rag-v1-index-1.0", "collection":config.COLLECTION,
            "qdrant_path":str(config.QDRANT_DIR), "fts_database":str(config.FTS_DB),
            "embedding_model":config.EMBED_MODEL, "vector_size":config.VECTOR_SIZE,
            "corpus_records":len(rows), "upserted_this_run":indexed,
            "collection_points":info.points_count,
            "documents":dict(Counter((r.get("metadata") or {}).get("document_id") for r in rows)),
            "languages":dict(Counter((r.get("metadata") or {}).get("language") for r in rows)),
            "evidence_types":dict(Counter(r["evidence_type"] for r in rows)),
            "elapsed_seconds":round(time.perf_counter()-start,2),
            "visual_evidence_included":False, "old_qdrant_prototypes_touched":False,
            "created_at":datetime.now(timezone.utc).isoformat(),
        }
        write_json(config.REPORT_DIR / "text_index_report.json", report)
        print("========== TEXT-ONLY INDEX COMPLETE ==========")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        client.close()

if __name__ == "__main__": main()
