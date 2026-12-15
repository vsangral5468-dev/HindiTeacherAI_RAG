import json
import re
import sqlite3
from pathlib import Path

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DB = PROJECT / "data" / "database" / "document_registry.sqlite3"
ROOT = PROJECT / "data" / "processed_documents" / "native_extraction"

DOCS = [
    ("DOC_ENGLISH_001", "English"),
    ("DOC_CHEMISTRY_001", "Chemistry"),
    ("DOC_BIOLOGY_001", "Biology"),
]

FORMULA_PATTERN = re.compile(
    r"[=+\-×÷±√∑∫∞→←↔≤≥≠≈°µμα-ωΑ-Ω₀-₉⁰-⁹]"
)

def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

    try:
        print("========== EXTRACTION QUALITY AUDIT ==========")

        for doc_id, subject in DOCS:
            row = con.execute("""
                SELECT page_count, filename
                FROM documents WHERE id = ?
            """, (doc_id,)).fetchone()

            if not row:
                print(f"\nMISSING REGISTRY DOCUMENT: {doc_id}")
                continue

            total = row["page_count"]
            samples = sorted(set([1, 2, (total + 1) // 2, total]))

            print(f"\n{'=' * 55}")
            print(f"SUBJECT: {subject}")
            print(f"DOCUMENT: {row['filename']}")
            print(f"SAMPLE PAGES: {samples}")

            directory = ROOT / doc_id

            for page_no in samples:
                json_path = directory / f"page_{page_no:04d}.json"
                md_path = directory / f"page_{page_no:04d}.md"

                print(f"\n--- PDF PAGE {page_no} ---")

                if not json_path.exists() or not md_path.exists():
                    print("OUTPUT MISSING")
                    continue

                data = json.loads(
                    json_path.read_text(encoding="utf-8")
                )

                text = data.get("text", "")
                blocks = data.get("text_blocks", [])
                images = data.get("images", [])

                print("JSON: PRESENT")
                print("Markdown: PRESENT")
                print("Document ID correct:",
                      data.get("document_id") == doc_id)
                print("PDF page number correct:",
                      data.get("pdf_page_number") == page_no)
                print("Characters:", len(text))
                print("Text blocks:", len(blocks))
                print("Images:", len(images))
                print("Drawings:", data.get("drawing_count"))
                print("Replacement characters:", text.count("\uFFFD"))
                print("Formula/symbol characters:",
                      len(FORMULA_PATTERN.findall(text)))

                print("TEXT PREVIEW:")
                preview = text[:700].replace("\n", " ")
                print(preview if preview.strip() else "[NO TEXT]")

                missing_assets = [
                    image.get("asset_path")
                    for image in images
                    if image.get("status") == "extracted"
                    and not (PROJECT / image["asset_path"]).exists()
                ]
                print("Missing image assets:", len(missing_assets))

        print("\n========== REGISTRY EXTRACTION STATUS ==========")

        for row in con.execute("""
            SELECT d.id, d.filename,
                   COUNT(p.id) AS total_pages,
                   SUM(CASE WHEN p.page_status = 'completed'
                            THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN p.page_status != 'completed'
                            THEN 1 ELSE 0 END) AS incomplete
            FROM documents d
            LEFT JOIN document_pages p ON p.document_id = d.id
            WHERE d.id IN (
                'DOC_ENGLISH_001',
                'DOC_CHEMISTRY_001',
                'DOC_BIOLOGY_001'
            )
            GROUP BY d.id, d.filename
        """):
            print(
                f"{row['id']}: {row['completed']}/{row['total_pages']} "
                f"completed; incomplete={row['incomplete']}"
            )

        print("\nAUDIT FINISHED — REVIEW THE SAMPLE CONTENT")

    finally:
        con.close()


if __name__ == "__main__":
    main()
