import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DB_PATH = PROJECT / "data/database/document_registry.sqlite3"
OCR_DIR = PROJECT / "data/processed/bodhan_ocr"
NATIVE_DIR = PROJECT / "data/processed_documents/native_extraction"
OUTPUT_DIR = PROJECT / "data/processed_documents/canonical_pages"

SCHEMA_VERSION = "1.0"

NATIVE_DOCUMENTS = {
    "DOC_ENGLISH_001",
    "DOC_CHEMISTRY_001",
    "DOC_BIOLOGY_001",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def relative(path):
    try:
        return str(path.relative_to(PROJECT))
    except ValueError:
        return str(path)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_database_column(connection):
    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(document_pages)"
        )
    }

    if "canonical_path" not in columns:
        connection.execute(
            "ALTER TABLE document_pages ADD COLUMN canonical_path TEXT"
        )
        connection.commit()


def normalize_bodhan_block(block):
    label = block.get("label")
    text = block.get("text") or ""

    return {
        "block_id": f"bodhan_{block.get('order', 0)}",
        "order": block.get("order"),
        "source_label": label,
        "semantic_type": block.get("type"),
        "text": text,
        "confidence": block.get("conf"),
        "bbox": block.get("bbox_xyxy"),
        "coordinate_system": "ocr_page_pixels",
        "spans": [],
        "source_metadata": {
            "original_label": label,
            "original_type": block.get("type"),
        },
        "raw_source": block,
    }


def bodhan_visuals(blocks):
    visuals = []

    for block in blocks:
        label = str(block.get("label", "")).lower()

        if label in ("image", "picture", "figure", "chart"):
            visuals.append({
                "visual_id": f"bodhan_visual_{block.get('order', 0)}",
                "visual_type": label,
                "source": "bodhan_layout_detection",
                "bbox": block.get("bbox_xyxy"),
                "coordinate_system": "ocr_page_pixels",
                "confidence": block.get("conf"),
                "asset_path": None,
                "note": "Detected visual region; not an independently extracted image asset.",
            })

    return visuals


def convert_bodhan(document, page_number, source_path):
    source = load_json(source_path)

    blocks = [
        normalize_bodhan_block(block)
        for block in source.get("blocks", [])
    ]

    output = {
        "schema_version": SCHEMA_VERSION,
        "document": {
            "document_id": document["id"],
            "knowledge_base_id": document["knowledge_base_id"],
            "filename": document["filename"],
            "sha256": document["sha256"],
        },
        "source": {
            "pdf_page_number": page_number,
            "printed_page_label": None,
            "source_pdf_path": document["relative_path"],
            "source_extraction_file": relative(source_path),
            "source_markdown_file": relative(
                OCR_DIR / f"page_{page_number:04d}.md"
            ),
        },
        "page": {
            "width": source.get("width"),
            "height": source.get("height"),
            "coordinate_system": "ocr_page_pixels",
        },
        "extraction": {
            "method": "bodhan_indic_ocr_cpu",
            "status": "completed",
            "converted_at": now(),
        },
        "content": {
            "text": "\n\n".join(
                block["text"] for block in blocks
                if block["text"].strip()
            ),
            "markdown": source.get("markdown", ""),
            "blocks": blocks,
            "block_count": len(blocks),
        },
        "visuals": bodhan_visuals(source.get("blocks", [])),
        "source_page_image": source.get("image"),
        "provenance": {
            "adapter": "BodhanAdapter",
            "source_format": "bodhan_page_json",
            "confidence_preserved": True,
            "reading_order_preserved": True,
            "raw_block_data_preserved": True,
        },
    }

    return output


def normalize_native_block(block):
    lines = []
    text_parts = []

    for line_index, line in enumerate(block.get("lines", [])):
        spans = []

        for span_index, span in enumerate(line.get("spans", [])):
            spans.append({
                "span_index": span_index,
                "text": span.get("text", ""),
                "font": span.get("font"),
                "font_size": span.get("font_size"),
                "flags": span.get("flags"),
                "bbox": span.get("bbox"),
            })

            if span.get("text"):
                text_parts.append(span["text"])

        lines.append({
            "line_index": line_index,
            "spans": spans,
        })

    return {
        "block_id": f"pymupdf_{block.get('block_index', 0)}",
        "order": block.get("block_index"),
        "source_label": None,
        "semantic_type": "Text",
        "text": "".join(text_parts),
        "confidence": None,
        "bbox": block.get("bbox"),
        "coordinate_system": "pdf_points",
        "spans": [
            span
            for line in lines
            for span in line["spans"]
        ],
        "lines": lines,
        "source_metadata": {
            "font_information_available": True,
        },
        "raw_source": block,
    }


def convert_native(document, page_number, source_path):
    source = load_json(source_path)

    blocks = [
        normalize_native_block(block)
        for block in source.get("text_blocks", [])
    ]

    visuals = []

    for index, image in enumerate(source.get("images", [])):
        visuals.append({
            "visual_id": f"pymupdf_image_{index}",
            "visual_type": "embedded_image",
            "source": "pymupdf",
            "bbox": None,
            "coordinate_system": "pdf_points",
            "confidence": None,
            "asset_path": image.get("asset_path"),
            "xref": image.get("xref"),
            "placements": image.get("rectangles", []),
            "status": image.get("status"),
        })

    output = {
        "schema_version": SCHEMA_VERSION,
        "document": {
            "document_id": document["id"],
            "knowledge_base_id": document["knowledge_base_id"],
            "filename": document["filename"],
            "sha256": document["sha256"],
        },
        "source": {
            "pdf_page_number": page_number,
            "printed_page_label": None,
            "source_pdf_path": document["relative_path"],
            "source_extraction_file": relative(source_path),
            "source_markdown_file": relative(
                source_path.with_suffix(".md")
            ),
        },
        "page": {
            "width": source.get("page_width"),
            "height": source.get("page_height"),
            "coordinate_system": "pdf_points",
        },
        "extraction": {
            "method": "pymupdf_native",
            "status": "completed",
            "extracted_at": source.get("extracted_at"),
            "converted_at": now(),
        },
        "content": {
            "text": source.get("text", ""),
            "markdown": None,
            "blocks": blocks,
            "block_count": len(blocks),
        },
        "visuals": visuals,
        "visual_metadata": {
            "image_count": source.get("image_count", 0),
            "drawing_count": source.get("drawing_count", 0),
        },
        "provenance": {
            "adapter": "PyMuPDFAdapter",
            "source_format": "pymupdf_page_json",
            "font_information_preserved": True,
            "span_information_preserved": True,
            "image_references_preserved": True,
        },
    }

    return output


def main():
    if not DB_PATH.exists():
        raise FileNotFoundError(DB_PATH)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    converted = 0
    failed = 0
    skipped = 0

    try:
        ensure_database_column(connection)

        documents = connection.execute("""
            SELECT *
            FROM documents
            WHERE id = 'DOC_HINDI_001'
               OR id IN (
                    'DOC_ENGLISH_001',
                    'DOC_CHEMISTRY_001',
                    'DOC_BIOLOGY_001'
               )
            ORDER BY id
        """).fetchall()

        for document in documents:
            document_id = document["id"]

            pages = connection.execute("""
                SELECT *
                FROM document_pages
                WHERE document_id = ?
                  AND page_status = 'completed'
                ORDER BY pdf_page_number
            """, (document_id,)).fetchall()

            print(f"\n========== {document_id} ==========")

            document_output = OUTPUT_DIR / document_id
            document_output.mkdir(parents=True, exist_ok=True)

            for page in pages:
                page_number = page["pdf_page_number"]
                output_path = (
                    document_output / f"page_{page_number:04d}.json"
                )

                if document_id == "DOC_HINDI_001":
                    source_path = (
                        OCR_DIR / f"page_{page_number:04d}.json"
                    )
                    if not source_path.exists():
                        print(
                            f"MISSING Hindi source page {page_number}"
                        )
                        failed += 1
                        continue

                    canonical = convert_bodhan(
                        document, page_number, source_path
                    )

                else:
                    source_path = (
                        NATIVE_DIR
                        / document_id
                        / f"page_{page_number:04d}.json"
                    )

                    if not source_path.exists():
                        print(
                            f"MISSING native source page {page_number}"
                        )
                        failed += 1
                        continue

                    canonical = convert_native(
                        document, page_number, source_path
                    )

                try:
                    output_path.write_text(
                        json.dumps(
                            canonical,
                            ensure_ascii=False,
                            indent=2
                        ),
                        encoding="utf-8"
                    )

                    connection.execute("""
                        UPDATE document_pages
                        SET canonical_path = ?, updated_at = ?
                        WHERE document_id = ?
                          AND pdf_page_number = ?
                    """, (
                        relative(output_path),
                        now(),
                        document_id,
                        page_number
                    ))
                    connection.commit()

                    converted += 1
                    print(
                        f"Converted page {page_number}: "
                        f"{len(canonical['content']['blocks'])} blocks"
                    )

                except Exception as exc:
                    connection.rollback()
                    failed += 1
                    print(f"FAILED page {page_number}: {exc}")

        print("\n========== CANONICAL CONVERSION SUMMARY ==========")
        print("Converted:", converted)
        print("Skipped:", skipped)
        print("Failed:", failed)
        print("Output:", OUTPUT_DIR)

        if failed:
            raise SystemExit("Canonical conversion had failures.")

        print("CANONICAL CONVERSION FINISHED")

    finally:
        connection.close()


if __name__ == "__main__":
    main()
