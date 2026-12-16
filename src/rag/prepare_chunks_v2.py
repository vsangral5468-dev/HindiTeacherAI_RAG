import json
from pathlib import Path

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
SOURCE = ROOT / "data/processed/rag_prototype/chunks.jsonl"
OUTPUT = ROOT / "data/processed/rag_prototype/chunks_v2.jsonl"

chunks = [
    json.loads(line)
    for line in SOURCE.read_text(encoding="utf-8").splitlines()
    if line.strip()
]

# Preserve every original chunk.
improved = list(chunks)

# Find the page 1 chapter title and its following description.
title = next(
    (c for c in chunks
     if c["metadata"]["page_number"] == 1
     and c["metadata"]["label"] == "Chapter-title"),
    None
)

description = next(
    (c for c in chunks
     if c["metadata"]["page_number"] == 1
     and c["metadata"]["label"] == "Paragraph"
     and title is not None
     and c["metadata"]["block_order"] == title["metadata"]["block_order"] + 1),
    None
)

if title is None or description is None:
    raise RuntimeError(
        "Expected title and following description were not found."
    )

combined = {
    "chunk_id": "page_0001_context_001",
    "text": title["text"] + "\n" + description["text"],
    "metadata": {
        "source_file": "Hindi_Textbook.pdf",
        "page_number": 1,
        "block_order": title["metadata"]["block_order"],
        "source_block_orders": [
            title["metadata"]["block_order"],
            description["metadata"]["block_order"]
        ],
        "label": "Chapter-context",
        "block_type": "Combined",
        "ocr_confidence": min(
            title["metadata"]["ocr_confidence"],
            description["metadata"]["ocr_confidence"]
        ),
        "chunking_method": "adjacent_title_and_description"
    }
}

improved.append(combined)

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

with OUTPUT.open("w", encoding="utf-8") as f:
    for chunk in improved:
        f.write(json.dumps(chunk, ensure_ascii=False) + "\n")

print("========== CHUNKING V2 COMPLETE ==========")
print("Original chunks:", len(chunks))
print("Added contextual chunks: 1")
print("Total chunks:", len(improved))
print("\nNew contextual chunk:")
print(combined["text"])
print("\nSaved:", OUTPUT)
