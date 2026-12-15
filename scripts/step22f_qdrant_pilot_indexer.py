from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models


ROOT = Path(__file__).resolve().parents[1]
INPUT_CORPUS = (
    ROOT / "data" / "processed" / "rag_v2" / "pg_bridge_dry_run"
    / "step22_pg_index_corpus.jsonl"
)
MANIFEST_PATH = (
    ROOT / "data" / "processed" / "rag_v2" / "pg_bridge_dry_run"
    / "step22_pg_chunk_manifest.json"
)
QDRANT_DIR = ROOT / "data" / "database" / "qdrant_pg_pilot"
COLLECTION = "hindi_teacher_pg_pilot_v1"
REPORT_PATH = (
    ROOT / "data" / "processed" / "rag_v2" / "pg_bridge_dry_run"
    / "step22f_qdrant_pilot_report.json"
)

EMBED_URL = "http://127.0.0.1:11434/api/embed"
EMBED_MODEL = "bge-m3:latest"
VECTOR_SIZE = 1024
DEFAULT_BATCH_SIZE = 12
EXPECTED_RECORDS = 19
EXPECTED_SOURCE_SHA256 = (
    "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Input corpus not found: {path}")

    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"Invalid JSON on line {line_number}: {exc}"
                ) from exc
            if not isinstance(row, dict):
                raise RuntimeError(f"Line {line_number} is not a JSON object.")
            rows.append(row)
    return rows


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_corpus(rows: list[dict[str, Any]], manifest: dict[str, Any]) -> None:
    if len(rows) != EXPECTED_RECORDS:
        raise RuntimeError(
            f"Expected {EXPECTED_RECORDS} pilot records; found {len(rows)}."
        )

    manifest_chunks = manifest.get("chunks")
    if not isinstance(manifest_chunks, list) or len(manifest_chunks) != EXPECTED_RECORDS:
        raise RuntimeError("Manifest must contain exactly 19 chunk records.")

    ids: set[str] = set()
    stable_keys: set[str] = set()
    evidence_ids: set[str] = set()
    page_counts: Counter[str] = Counter()

    manifest_by_id = {
        str(item.get("record_id")): item
        for item in manifest_chunks
        if isinstance(item, dict) and item.get("record_id")
    }
    if len(manifest_by_id) != EXPECTED_RECORDS:
        raise RuntimeError("Manifest record IDs are missing or duplicated.")

    for index, row in enumerate(rows, start=1):
        for field in ("record_id", "embedding_text", "evidence_type", "content", "metadata"):
            if field not in row:
                raise RuntimeError(f"Record {index} is missing field: {field}")

        record_id = str(row["record_id"])
        if not record_id or record_id in ids:
            raise RuntimeError(f"Empty or duplicate record_id: {record_id!r}")
        ids.add(record_id)

        embedding_text = row["embedding_text"]
        content = row["content"]
        metadata = row["metadata"]
        if not isinstance(embedding_text, str) or not embedding_text.strip():
            raise RuntimeError(f"Empty embedding_text in record {record_id}.")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError(f"Empty content in record {record_id}.")
        if embedding_text != content:
            raise RuntimeError(f"embedding_text/content mismatch in {record_id}.")
        if not isinstance(metadata, dict):
            raise RuntimeError(f"Metadata is not an object in {record_id}.")

        required_metadata = (
            "document_id", "source_sha256", "evidence_id", "page_id",
            "page_number", "stable_chunk_key", "verification_status",
            "corpus_version",
        )
        missing = [key for key in required_metadata if metadata.get(key) is None]
        if missing:
            raise RuntimeError(
                f"Record {record_id} missing metadata: {', '.join(missing)}"
            )

        if metadata["source_sha256"] != EXPECTED_SOURCE_SHA256:
            raise RuntimeError(f"Unexpected source SHA256 in {record_id}.")
        if metadata["verification_status"] != "unverified":
            raise RuntimeError(
                f"Pilot evidence must remain unverified: {record_id}"
            )

        stable_key = str(metadata["stable_chunk_key"])
        if stable_key in stable_keys:
            raise RuntimeError(f"Duplicate stable_chunk_key: {stable_key}")
        stable_keys.add(stable_key)

        evidence_ids.add(str(metadata["evidence_id"]))
        page_counts[str(metadata["page_number"])] += 1

        manifest_item = manifest_by_id.get(record_id)
        if manifest_item is None:
            raise RuntimeError(f"Record {record_id} absent from manifest.")
        if manifest_item.get("stable_chunk_key") != stable_key:
            raise RuntimeError(f"Manifest stable key mismatch for {record_id}.")
        if manifest_item.get("page_number") != metadata["page_number"]:
            raise RuntimeError(f"Manifest page mismatch for {record_id}.")

    if len(evidence_ids) != EXPECTED_RECORDS:
        raise RuntimeError(
            f"Expected 19 distinct evidence IDs; found {len(evidence_ids)}."
        )

    expected_pages = {"1": 8, "2": 8, "3": 3}
    if dict(page_counts) != expected_pages:
        raise RuntimeError(
            f"Unexpected page distribution: {dict(page_counts)}"
        )

    if manifest.get("source_sha256") != EXPECTED_SOURCE_SHA256:
        raise RuntimeError("Manifest source SHA256 does not match the pilot PDF.")


def embed_batch(
    texts: list[str],
    *,
    model: str,
    endpoint: str,
    timeout: int,
) -> list[list[float]]:
    body = json.dumps({"model": model, "input": texts}).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(
            f"Ollama embedding HTTP {exc.code}: {details}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Cannot reach Ollama embedding endpoint {endpoint}: {exc}"
        ) from exc

    vectors = result.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise RuntimeError("Embedding response count does not match input batch.")

    for index, vector in enumerate(vectors):
        if not isinstance(vector, list) or len(vector) != VECTOR_SIZE:
            actual = len(vector) if isinstance(vector, list) else type(vector).__name__
            raise RuntimeError(
                f"Embedding {index} dimension mismatch: "
                f"expected {VECTOR_SIZE}, got {actual}."
            )
        if any(not isinstance(value, (int, float)) for value in vector):
            raise RuntimeError(f"Non-numeric embedding value in vector {index}.")
    return vectors


def qdrant_point_id(record_id: str) -> str:
    # Preserves the existing RAG V2 deterministic point-ID convention.
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            "hindi-teacher-rag-v2:" + record_id,
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Isolated Step 22F PostgreSQL pilot indexer. "
            "Default mode embeds and validates only; --execute writes to "
            "a new, dedicated local Qdrant directory and collection."
        )
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Create the isolated pilot collection and upsert its 19 points.",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--model", default=EMBED_MODEL)
    parser.add_argument("--endpoint", default=EMBED_URL)
    args = parser.parse_args()

    if not 1 <= args.batch_size <= 64:
        raise ValueError("--batch-size must be between 1 and 64.")
    if args.timeout < 1:
        raise ValueError("--timeout must be positive.")

    rows = read_jsonl(INPUT_CORPUS)
    if not MANIFEST_PATH.is_file():
        raise FileNotFoundError(f"Chunk manifest not found: {MANIFEST_PATH}")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    validate_corpus(rows, manifest)

    corpus_sha256 = sha256_file(INPUT_CORPUS)
    print("STEP 22F — ISOLATED QDRANT PILOT INDEXER")
    print(f"Mode: {'EXECUTE' if args.execute else 'DRY RUN'}")
    print(f"Input records: {len(rows)}")
    print(f"Embedding model: {args.model}")
    print(f"Vector size: {VECTOR_SIZE}")
    print(f"Batch size: {args.batch_size}")
    print(f"Qdrant directory: {QDRANT_DIR}")
    print(f"Collection: {COLLECTION}")

    # Embed and validate every vector before creating any Qdrant files.
    vectors_by_record_id: dict[str, list[float]] = {}
    started = time.perf_counter()

    for start in range(0, len(rows), args.batch_size):
        batch = rows[start:start + args.batch_size]
        vectors = embed_batch(
            [row["embedding_text"] for row in batch],
            model=args.model,
            endpoint=args.endpoint,
            timeout=args.timeout,
        )
        for row, vector in zip(batch, vectors):
            vectors_by_record_id[str(row["record_id"])] = vector
        print(
            f"Embeddings validated: "
            f"{len(vectors_by_record_id)}/{len(rows)}"
        )

    if len(vectors_by_record_id) != len(rows):
        raise RuntimeError("Not all pilot records received embeddings.")

    if not args.execute:
        report = {
            "schema_version": "step22f-qdrant-pilot-v1",
            "status": "DRY_RUN_READY",
            "mode": "dry_run",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "input_corpus": str(INPUT_CORPUS),
            "input_corpus_sha256": corpus_sha256,
            "source_sha256": EXPECTED_SOURCE_SHA256,
            "records_validated": len(rows),
            "distinct_evidence": len({
                str(row["metadata"]["evidence_id"]) for row in rows
            }),
            "page_distribution": {"1": 8, "2": 8, "3": 3},
            "embedding_model": args.model,
            "vector_size": VECTOR_SIZE,
            "batch_size": args.batch_size,
            "validated_vectors": len(vectors_by_record_id),
            "qdrant_directory": str(QDRANT_DIR),
            "collection": COLLECTION,
            "qdrant_created": False,
            "qdrant_writes": False,
            "postgresql_writes": False,
            "outbox_modified": False,
            "point_id_scheme": "uuid5:url:hindi-teacher-rag-v2:<record_id>",
            "elapsed_seconds": round(time.perf_counter() - started, 2),
        }
        write_json(REPORT_PATH, report)
        print("\nDRY_RUN_READY — no Qdrant or PostgreSQL writes performed.")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    # Never reuse, overwrite, delete, or recreate an existing pilot path.
    if QDRANT_DIR.exists():
        raise RuntimeError(
            f"Refusing to use existing Qdrant directory: {QDRANT_DIR}. "
            "No files were deleted or modified. Inspect it before proceeding."
        )

    QDRANT_DIR.parent.mkdir(parents=True, exist_ok=True)
    client: QdrantClient | None = None
    inserted = 0

    try:
        client = QdrantClient(path=str(QDRANT_DIR))

        if client.collection_exists(COLLECTION):
            raise RuntimeError(
                f"Collection already exists: {COLLECTION}. "
                "Refusing to overwrite it."
            )

        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=models.VectorParams(
                size=VECTOR_SIZE,
                distance=models.Distance.COSINE,
            ),
        )

        for start in range(0, len(rows), args.batch_size):
            batch = rows[start:start + args.batch_size]
            points = []

            for row in batch:
                record_id = str(row["record_id"])
                metadata = row["metadata"]
                point_id = qdrant_point_id(record_id)

                payload = {
                    "record_id": record_id,
                    "evidence_type": row["evidence_type"],
                    "content": row["content"],
                    "corpus_version": metadata["corpus_version"],
                    "qdrant_point_id": point_id,
                    **metadata,
                }

                points.append(
                    models.PointStruct(
                        id=point_id,
                        vector=vectors_by_record_id[record_id],
                        payload=payload,
                    )
                )

            client.upsert(
                collection_name=COLLECTION,
                points=points,
                wait=True,
            )
            inserted += len(points)
            print(f"Qdrant points written: {inserted}/{len(rows)}")

        info = client.get_collection(COLLECTION)
        stored_points = info.points_count

        if stored_points != EXPECTED_RECORDS:
            raise RuntimeError(
                f"Qdrant point-count verification failed: "
                f"expected {EXPECTED_RECORDS}, found {stored_points}."
            )

        report = {
            "schema_version": "step22f-qdrant-pilot-v1",
            "status": "INDEXED_AND_VERIFIED",
            "mode": "execute",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "input_corpus": str(INPUT_CORPUS),
            "input_corpus_sha256": corpus_sha256,
            "source_sha256": EXPECTED_SOURCE_SHA256,
            "records_in_corpus": len(rows),
            "upserted_this_run": inserted,
            "stored_points": stored_points,
            "evidence_types": dict(Counter(
                row["evidence_type"] for row in rows
            )),
            "page_distribution": {"1": 8, "2": 8, "3": 3},
            "embedding_model": args.model,
            "vector_size": VECTOR_SIZE,
            "batch_size": args.batch_size,
            "qdrant_directory": str(QDRANT_DIR),
            "collection": COLLECTION,
            "distance": "COSINE",
            "point_id_scheme": "uuid5:url:hindi-teacher-rag-v2:<record_id>",
            "qdrant_writes": True,
            "postgresql_writes": False,
            "outbox_modified": False,
            "elapsed_seconds": round(time.perf_counter() - started, 2),
        }
        write_json(REPORT_PATH, report)
        print("\n========== STEP 22F INDEX COMPLETE ==========")
        print(json.dumps(report, ensure_ascii=False, indent=2))

    except Exception as exc:
        failure_report = {
            "schema_version": "step22f-qdrant-pilot-v1",
            "status": "INDEXING_FAILED",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "error": f"{type(exc).__name__}: {exc}",
            "records_in_corpus": len(rows),
            "upserted_before_failure": inserted,
            "qdrant_directory": str(QDRANT_DIR),
            "collection": COLLECTION,
            "qdrant_writes_may_have_occurred": bool(inserted),
            "postgresql_writes": False,
            "outbox_modified": False,
        }
        write_json(REPORT_PATH, failure_report)
        raise
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    main()
