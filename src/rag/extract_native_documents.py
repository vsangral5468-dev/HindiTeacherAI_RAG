import argparse
import json
import sqlite3
import traceback
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DB_PATH = PROJECT / "data" / "database" / "document_registry.sqlite3"
OUTPUT_ROOT = PROJECT / "data" / "processed_documents" / "native_extraction"

TARGET_DOCUMENTS = {
    "DOC_ENGLISH_001",
    "DOC_CHEMISTRY_001",
    "DOC_BIOLOGY_001",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def import_pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz
        return fitz


def extract_text_blocks(page):
    data = page.get_text("dict")
    result = []

    for block_index, block in enumerate(data.get("blocks", [])):
        if block.get("type") != 0:
            continue

        lines = []
        for line in block.get("lines", []):
            spans = []
            for span in line.get("spans", []):
                text = span.get("text", "")
                if text:
                    spans.append({
                        "text": text,
                        "font": span.get("font"),
                        "font_size": span.get("size"),
                        "flags": span.get("flags"),
                        "bbox": span.get("bbox"),
                    })

            if spans:
                lines.append({"spans": spans})

        if lines:
            result.append({
                "block_index": block_index,
                "bbox": block.get("bbox"),
                "lines": lines,
            })

    return result


def extract_page_images(doc, page, document_asset_dir, page_number):
    references = []
    seen = set()

    for image_info in page.get_images(full=True):
        xref = image_info[0]

        if not xref or xref in seen:
            continue

        seen.add(xref)

        asset_name = f"image_xref_{xref}.png"
        asset_path = document_asset_dir / asset_name

        if not asset_path.exists():
            try:
                extracted = doc.extract_image(xref)
                extension = extracted.get("ext", "bin")
                asset_name = f"image_xref_{xref}.{extension}"
                asset_path = document_asset_dir / asset_name

                asset_path.write_bytes(extracted["image"])
            except Exception as exc:
                references.append({
                    "xref": xref,
                    "status": "extraction_failed",
                    "error": str(exc),
                })
                continue

        try:
            rectangles = [
                list(rect)
                for rect in page.get_image_rects(xref)
            ]
        except Exception:
            rectangles = []

        references.append({
            "xref": xref,
            "asset_path": str(asset_path.relative_to(PROJECT)),
            "page_number": page_number,
            "rectangles": rectangles,
            "status": "extracted",
        })

    return references


def extract_document(connection, pymupdf, document):
    document_id = document["id"]
    pdf_path = PROJECT / document["relative_path"]

    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    output_dir = OUTPUT_ROOT / document_id
    asset_dir = output_dir / "assets"

    output_dir.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)

    pdf = pymupdf.open(pdf_path)

    try:
        if len(pdf) != document["page_count"]:
            raise ValueError(
                f"Page count mismatch: registry={document['page_count']}, "
                f"actual={len(pdf)}"
            )

        total = len(pdf)
        completed = 0
        skipped = 0
        failed = 0

        connection.execute("""
            UPDATE documents
            SET status = 'processing', updated_at = ?
            WHERE id = ?
        """, (now(), document_id))
        connection.commit()

        print(f"\n========== {document_id} ==========")
        print(f"PDF: {pdf_path.name}")
        print(f"Pages: {total}")

        for page_index in range(total):
            page_number = page_index + 1

            json_path = output_dir / f"page_{page_number:04d}.json"
            md_path = output_dir / f"page_{page_number:04d}.md"

            existing = connection.execute("""
                SELECT page_status
                FROM document_pages
                WHERE document_id = ?
                  AND pdf_page_number = ?
            """, (document_id, page_number)).fetchone()

            if (
                existing
                and existing["page_status"] == "completed"
                and json_path.exists()
                and md_path.exists()
            ):
                skipped += 1
                continue

            try:
                page = pdf[page_index]

                text = page.get_text("text", sort=True)
                blocks = extract_text_blocks(page)
                images = extract_page_images(
                    pdf, page, asset_dir, page_number
                )

                try:
                    drawing_count = len(page.get_drawings())
                except Exception:
                    drawing_count = None

                page_data = {
                    "document_id": document_id,
                    "filename": document["filename"],
                    "knowledge_base_id": document["knowledge_base_id"],
                    "pdf_page_number": page_number,
                    "page_width": page.rect.width,
                    "page_height": page.rect.height,
                    "extraction_method": "pymupdf_native",
                    "extracted_at": now(),
                    "text": text,
                    "character_count": len(text),
                    "text_blocks": blocks,
                    "block_count": len(blocks),
                    "images": images,
                    "image_count": len(images),
                    "drawing_count": drawing_count,
                }

                json_path.write_text(
                    json.dumps(
                        page_data,
                        ensure_ascii=False,
                        indent=2
                    ),
                    encoding="utf-8"
                )

                md_content = (
                    f"# {document['filename']}\n\n"
                    f"**Document ID:** {document_id}\n\n"
                    f"**Knowledge Base:** "
                    f"{document['knowledge_base_id']}\n\n"
                    f"**Original PDF Page:** {page_number}\n\n"
                    f"---\n\n{text}\n"
                )

                md_path.write_text(md_content, encoding="utf-8")

                connection.execute("""
                    UPDATE document_pages
                    SET page_status = 'completed',
                        extraction_method = 'pymupdf_native',
                        text_path = ?,
                        json_path = ?,
                        markdown_path = ?,
                        block_count = ?,
                        character_count = ?,
                        last_error = NULL,
                        updated_at = ?
                    WHERE document_id = ?
                      AND pdf_page_number = ?
                """, (
                    str(md_path.relative_to(PROJECT)),
                    str(json_path.relative_to(PROJECT)),
                    str(md_path.relative_to(PROJECT)),
                    len(blocks),
                    len(text),
                    now(),
                    document_id,
                    page_number
                ))

                connection.commit()
                completed += 1

                print(
                    f"Page {page_number:03d}/{total}: "
                    f"{len(text):5d} characters | "
                    f"{len(blocks):2d} text blocks | "
                    f"{len(images):2d} images"
                )

            except Exception as exc:
                connection.rollback()
                failed += 1

                connection.execute("""
                    UPDATE document_pages
                    SET page_status = 'failed',
                        last_error = ?,
                        updated_at = ?
                    WHERE document_id = ?
                      AND pdf_page_number = ?
                """, (
                    str(exc)[:2000],
                    now(),
                    document_id,
                    page_number
                ))
                connection.commit()

                print(
                    f"FAILED page {page_number}: {exc}"
                )

        remaining = connection.execute("""
            SELECT COUNT(*)
            FROM document_pages
            WHERE document_id = ?
              AND page_status != 'completed'
        """, (document_id,)).fetchone()[0]

        document_status = (
            "completed" if remaining == 0 else "partial"
        )

        connection.execute("""
            UPDATE documents
            SET status = ?, updated_at = ?
            WHERE id = ?
        """, (document_status, now(), document_id))
        connection.commit()

        print(f"\nDocument: {document_status}")
        print(f"Newly completed: {completed}")
        print(f"Already completed/skipped: {skipped}")
        print(f"Failed this run: {failed}")
        print(f"Still incomplete: {remaining}")

        return {
            "document_id": document_id,
            "completed": completed,
            "skipped": skipped,
            "failed": failed,
            "remaining": remaining,
        }

    finally:
        pdf.close()


def main():
    parser = argparse.ArgumentParser(
        description="Extract native PDF content page by page."
    )
    parser.add_argument(
        "--documents",
        nargs="*",
        choices=sorted(TARGET_DOCUMENTS),
        help="Optional document IDs. Default: all three native PDFs."
    )
    args = parser.parse_args()

    selected = set(args.documents or TARGET_DOCUMENTS)

    if not DB_PATH.exists():
        raise FileNotFoundError(DB_PATH)

    pymupdf = import_pymupdf()
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    results = []

    try:
        for document_id in sorted(selected):
            document = connection.execute("""
                SELECT id, knowledge_base_id, filename,
                       relative_path, page_count, extraction_method
                FROM documents
                WHERE id = ?
            """, (document_id,)).fetchone()

            if not document:
                raise ValueError(
                    f"Document not found in registry: {document_id}"
                )

            if document["extraction_method"] != "pymupdf_native":
                raise ValueError(
                    f"Unexpected extraction method for {document_id}"
                )

            result = extract_document(
                connection, pymupdf, document
            )
            results.append(result)

        print("\n========== INGESTION SUMMARY ==========")

        for result in results:
            print(
                f"{result['document_id']}: "
                f"new={result['completed']}, "
                f"skipped={result['skipped']}, "
                f"failed={result['failed']}, "
                f"remaining={result['remaining']}"
            )

        print("\nEXTRACTION RUN FINISHED")

    finally:
        connection.close()


if __name__ == "__main__":
    main()
