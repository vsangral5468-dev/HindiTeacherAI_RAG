from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

from src.rag_v2 import config
from src.rag_v2.common import load_json
from src.rag_v2.postgres_store import connect, upsert_evidence

_ID_NAMESPACE = uuid.UUID("b5a2a76b-cb36-4b5f-9f34-4dce13d84c17")


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _mean_ocr_confidence(record: dict[str, Any]) -> float | None:
    blocks = ((record.get("raw_result") or {}).get("blocks") or [])
    values = [
        float(block["conf"])
        for block in blocks
        if isinstance(block, dict)
        and isinstance(block.get("conf"), (int, float))
        and not isinstance(block.get("conf"), bool)
        and (block.get("text") or "").strip()
    ]
    if not values:
        return None
    mean = sum(values) / len(values)
    # The database confidence column is constrained to [0, 1]. Preserve
    # unknown-scale/raw values in provenance rather than guessing a scale.
    return round(mean, 4) if 0.0 <= mean <= 1.0 else None


def _stable_evidence_id(document_id: str, evidence_type: str, page: int,
                        region_id: str, crop_sha256: str) -> str:
    identity = "|".join((document_id, evidence_type, str(page), region_id, crop_sha256))
    return str(uuid.uuid5(_ID_NAMESPACE, "visual-evidence:" + identity))


def _visual_text(record: dict[str, Any]) -> str:
    visual = record.get("visual") or {}
    summary = str(visual.get("visual_summary") or "").strip()
    if not summary:
        raise ValueError("Completed visual record has no visual_summary.")
    parts = ["Visual summary: " + summary]
    for key, label in (
        ("objects", "Visible components"),
        ("observed_labels", "Observed labels"),
        ("relationships", "Relationships"),
        ("uncertainties", "Uncertainties"),
    ):
        values = _text_list(visual.get(key))
        if values:
            parts.append(label + ": " + "; ".join(values))
    explanation = str(visual.get("scientific_explanation") or "").strip()
    if explanation:
        parts.append("Scientific explanation: " + explanation)
    context = str(record.get("page_context") or "").strip()
    if context:
        parts.append("Associated page context: " + context[:1600])
    return "\n".join(parts)


def _record_to_evidence(record: dict[str, Any], evidence_type: str,
                        source_path: Path) -> dict[str, Any]:
    document_key = str(record.get("document_id") or "").strip()
    source_sha = str(record.get("source_pdf_sha256") or "").strip().lower()
    region_id = str(record.get("region_id") or "").strip()
    crop_sha = str(record.get("crop_sha256") or "").strip().lower()
    try:
        page_number = int(record.get("pdf_page_number"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid PDF page number in {source_path}") from exc
    if not document_key or not source_sha or not region_id or not crop_sha or page_number < 1:
        raise ValueError(f"Missing document/page/region/hash identity in {source_path}")
    if evidence_type == "visual_description":
        evidence_text = _visual_text(record)
        source_model = str(record.get("model") or record.get("configured_model") or "unknown")
        confidence = None
        verification_status = "unverified"
        origin = "qwen_model_interpretation"
    else:
        evidence_text = str(record.get("recognized_text") or "").strip()
        if not evidence_text:
            raise ValueError(f"Completed OCR record has empty recognized_text: {source_path}")
        source_model = str(record.get("engine") or "unknown")
        confidence = _mean_ocr_confidence(record)
        verification_status = "unverified"
        origin = "targeted_visual_region_ocr"

    evidence_id = _stable_evidence_id(
        document_key, evidence_type, page_number, region_id, crop_sha
    )
    provenance = {
        "evidence_origin": origin,
        "source_document_key": document_key,
        "source_pdf_sha256": source_sha,
        "pdf_page_number": page_number,
        "region_id": region_id,
        "crop_sha256": crop_sha,
        "crop_path": record.get("crop_path"),
        "analysis_path": record.get("analysis_path"),
        "analysis_sha256": record.get("analysis_sha256"),
        "candidate_visual_role": record.get("candidate_visual_role"),
        "classification_is_heuristic": record.get("classification_is_heuristic"),
        "vision_model": record.get("model"),
        "vision_prompt_version": record.get("prompt_version"),
        "ocr_engine": record.get("engine"),
        "ocr_model_dir": record.get("model_dir"),
        "ocr_confidence": _mean_ocr_confidence(record) if evidence_type == "visual_ocr_text" else None,
        "ocr_recommendation": record.get("ocr_may_be_needed"),
        "page_context": record.get("page_context"),
        "native_text_association": record.get("native_text_association"),
        "visual_scope": record.get("visual_scope"),
        "geometry": record.get("geometry"),
        "source_artifact": str(source_path).replace("\\", "/"),
    }
    return {
        "evidence_id": evidence_id,
        "document_key": document_key,
        "source_sha256": source_sha,
        "page_number": page_number,
        "evidence_type": evidence_type,
        "field_path": "visual_region:" + region_id,
        "evidence_text": evidence_text,
        "source_model": source_model,
        "confidence": confidence,
        "verification_status": verification_status,
        "provenance": provenance,
    }


def collect_visual_evidence(document_filter: str | None = None) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    review_decisions: dict[tuple[str, int, str], dict[str, Any]] = {}
    if config.VISUAL_REVIEW_FILE.exists():
        review_data = load_json(config.VISUAL_REVIEW_FILE)
        for decision in review_data.get("decisions", []):
            try:
                key = (
                    str(decision.get("document_id") or ""),
                    int(decision.get("pdf_page_number", -1)),
                    str(decision.get("region_id") or ""),
                )
            except (TypeError, ValueError):
                continue
            review_decisions[key] = decision

    for path in sorted(config.VISUAL_EVIDENCE_DIR.rglob("*.json")):
        record = load_json(path)
        if record.get("status") != "complete":
            continue
        if document_filter and record.get("document_id") != document_filter:
            continue
        key = (
            str(record.get("document_id") or ""),
            int(record.get("pdf_page_number", -1)),
            str(record.get("region_id") or ""),
        )
        if review_decisions.get(key, {}).get("decision") == "exclude_from_semantic_index":
            continue
        records.append(_record_to_evidence(record, "visual_description", path))

    for path in sorted(config.RENDER_FIRST_DIR.rglob("*.ocr.json")):
        if "visual_region_ocr_v1" not in path.parts or "pages" not in path.parts:
            continue
        record = load_json(path)
        if record.get("status") != "completed" or record.get("ocr_may_be_needed") is not True:
            continue
        if not str(record.get("recognized_text") or "").strip():
            continue
        if document_filter and record.get("document_id") != document_filter:
            continue
        key = (
            str(record.get("document_id") or ""),
            int(record.get("pdf_page_number", -1)),
            str(record.get("region_id") or ""),
        )
        if review_decisions.get(key, {}).get("decision") == "exclude_from_semantic_index":
            continue
        records.append(_record_to_evidence(record, "visual_ocr_text", path))

    identities = [row["evidence_id"] for row in records]
    if len(identities) != len(set(identities)):
        raise RuntimeError("Duplicate visual evidence identities found; refusing persistence.")
    return records


def persist(records: list[dict[str, Any]], *, apply: bool) -> dict[str, Any]:
    conn = connect()
    try:
        resolved: list[dict[str, Any]] = []
        returned_ids: list[str] = []

        # Resolve identities and, when approved, write evidence in one
        # transaction. Exiting this context commits before verification begins.
        with conn.transaction():
            for record in records:
                doc_row = conn.execute(
                    """SELECT document_id, stable_key, source_sha256
                       FROM htdoc.documents
                       WHERE stable_key = %s OR source_sha256 = %s""",
                    (record["document_key"], record["source_sha256"]),
                ).fetchall()
                if len(doc_row) != 1:
                    raise RuntimeError(
                        "Expected exactly one registered PostgreSQL document for "
                        f"{record['document_key']} / {record['source_sha256']}; found {len(doc_row)}."
                    )
                document_id, stable_key, registered_sha = doc_row[0]
                if str(registered_sha or "").lower() != record["source_sha256"]:
                    raise RuntimeError(f"Registered source hash mismatch for {stable_key}.")

                page_rows = conn.execute(
                    """SELECT page_id FROM htdoc.document_pages
                       WHERE document_id = %s AND page_number = %s""",
                    (document_id, record["page_number"]),
                ).fetchall()
                if len(page_rows) > 1:
                    raise RuntimeError(
                        f"Duplicate registered page rows for page {record['page_number']}."
                    )

                item = dict(record)
                item["document_id"] = document_id
                item["page_id"] = page_rows[0][0] if page_rows else None
                item.pop("document_key")
                item.pop("source_sha256")
                resolved.append(item)

            if apply:
                for item in resolved:
                    returned_id = upsert_evidence(conn, item)
                    expected_id = str(item["evidence_id"])
                    if str(returned_id) != expected_id:
                        raise RuntimeError(
                            f"Evidence upsert returned unexpected ID: expected {expected_id}, "
                            f"received {returned_id}."
                        )
                    returned_ids.append(expected_id)

        # The transaction has committed. Verify through SELECTs after commit;
        # a planned/upserted count alone is not proof of durable persistence.
        verified_ids: list[str] = []
        if apply:
            for item in resolved:
                evidence_id = str(item["evidence_id"])
                row = conn.execute(
                    """SELECT evidence_id::text, document_id::text, evidence_type
                       FROM htdoc.evidence_records
                       WHERE evidence_id = %s""",
                    (evidence_id,),
                ).fetchone()
                if row is None:
                    raise RuntimeError(
                        f"Post-commit verification failed: evidence {evidence_id} is absent."
                    )
                actual_id, actual_document_id, actual_type = row
                if (
                    actual_id != evidence_id
                    or actual_document_id != str(item["document_id"])
                    or actual_type != item["evidence_type"]
                ):
                    raise RuntimeError(
                        "Post-commit verification mismatch for evidence "
                        f"{evidence_id}: got document={actual_document_id}, "
                        f"type={actual_type}."
                    )
                verified_ids.append(evidence_id)

            if len(verified_ids) != len(resolved) or set(verified_ids) != set(returned_ids):
                raise RuntimeError(
                    "Post-commit verification count/identity mismatch: "
                    f"planned={len(resolved)}, returned={len(returned_ids)}, "
                    f"verified={len(verified_ids)}."
                )

        return {
            "status": "APPLIED" if apply else "DRY_RUN",
            "visual_description_records": sum(
                r["evidence_type"] == "visual_description" for r in resolved
            ),
            "visual_ocr_records": sum(
                r["evidence_type"] == "visual_ocr_text" for r in resolved
            ),
            "evidence_records": len(resolved),
            "upsert_returned_records": len(returned_ids),
            "persisted_records": len(verified_ids),
            "verified_records": len(verified_ids),
            "database_writes": bool(apply),
            "post_commit_verification": "passed" if apply else "not_run_dry_run",
            "qdrant_writes": False,
            "idempotent_evidence_ids": True,
            "unpaged_records": sum(r.get("page_id") is None for r in resolved),
        }
    finally:
        conn.close()

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import complete Qwen visual descriptions and targeted visual OCR into PostgreSQL."
    )
    parser.add_argument("--document-id", help="Stable document key, for example sha256:<digest>.")
    parser.add_argument("--apply", action="store_true", help="Persist records; default is read-only dry-run.")
    args = parser.parse_args()
    records = collect_visual_evidence(args.document_id)
    report = persist(records, apply=args.apply)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
