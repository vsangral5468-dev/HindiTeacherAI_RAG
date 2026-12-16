import json
from pathlib import Path

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
OCR_DIR = ROOT / "data" / "processed" / "bodhan_ocr"
OUT_DIR = ROOT / "data" / "processed" / "rag_prototype"

PAGES = [1, 20]

chunks = []

for page_number in PAGES:
    json_path = OCR_DIR / f"page_{page_number:04d}.json"

    if not json_path.exists():
        raise FileNotFoundError(f"OCR file missing: {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    blocks = data.get("blocks", [])

    page_chunks = 0

    for block in blocks:
        text = (block.get("text") or "").strip()

        # Ignore empty layout blocks, such as blank headers.
        if not text:
            continue

        order = block.get("order", 0)

        chunk = {
            "chunk_id": f"page_{page_number:04d}_block_{order:03d}",
            "text": text,
            "metadata": {
                "source_file": "Hindi_Textbook.pdf",
                "page_number": page_number,
                "block_order": order,
                "label": block.get("label"),
                "block_type": block.get("type"),
                "ocr_confidence": block.get("conf"),
                "bbox_xyxy": block.get("bbox_xyxy"),
                "chunking_method": "one_ocr_block_per_chunk"
            }
        }

        chunks.append(chunk)
        page_chunks += 1

    print(
        f"Page {page_number}: "
        f"{len(blocks)} OCR blocks -> {page_chunks} text chunks"
    )

if not chunks:
    raise RuntimeError("No usable text chunks were generated.")

jsonl_path = OUT_DIR / "chunks.jsonl"
with jsonl_path.open("w", encoding="utf-8") as f:
    for chunk in chunks:
        f.write(json.dumps(chunk, ensure_ascii=False) + "\n")

report = {
    "source_file": "Hindi_Textbook.pdf",
    "pages_processed": PAGES,
    "total_chunks": len(chunks),
    "chunking_method": "one_ocr_block_per_chunk",
    "chunks": [
        {
            "chunk_id": c["chunk_id"],
            "page_number": c["metadata"]["page_number"],
            "label": c["metadata"]["label"],
            "characters": len(c["text"]),
            "confidence": c["metadata"]["ocr_confidence"]
        }
        for c in chunks
    ]
}

report_path = OUT_DIR / "chunk_report.json"
report_path.write_text(
    json.dumps(report, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print("\n========== CHUNKING COMPLETE ==========")
print("Total chunks:", len(chunks))
print("Dataset:", jsonl_path)
print("Report:", report_path)

print("\n========== TEXT PREVIEW ==========")
for c in chunks:
    print(
        f"\n[{c['chunk_id']}] "
        f"Page {c['metadata']['page_number']} | "
        f"{c['metadata']['label']}"
    )
    print(c["text"][:300])
