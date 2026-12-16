import sys
import json
import time
from pathlib import Path
from PIL import Image

MODEL_DIR = Path(r"E:\AI_Workspace\Models\BodhanIndicOCR")
OUTPUT_DIR = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\ocr_test\bodhan_resolution_comparison"
)

IMAGES = [
    Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\ocr_test\page_020_150dpi.png"),
    Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\ocr_test\page_020.png"),
]

sys.path.insert(0, str(MODEL_DIR))

from indic_ocr import IndicOCR

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

for image in IMAGES:
    if not image.is_file():
        raise FileNotFoundError(f"Image not found: {image}")

print("Loading Bodhan IndicOCR on CPU...")
parser = IndicOCR.from_pretrained(
    str(MODEL_DIR),
    device="cpu"
)

for image in IMAGES:
    width, height = Image.open(image).size

    print("\n" + "=" * 60)
    print(f"Processing: {image.name}")
    print(f"Resolution: {width} x {height}")

    start = time.perf_counter()

    result = parser.parse(str(image))

    elapsed = time.perf_counter() - start

    prefix = image.stem

    markdown_file = OUTPUT_DIR / f"{prefix}.md"
    json_file = OUTPUT_DIR / f"{prefix}.json"

    markdown_file.write_text(
        result["markdown"],
        encoding="utf-8"
    )

    json_file.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(f"Time: {elapsed:.2f} seconds")
    print(f"Blocks: {len(result.get('blocks', []))}")
    print(f"Markdown: {markdown_file}")
    print(f"JSON: {json_file}")
    print("\nOCR PREVIEW:")
    print(result["markdown"][:2000])

print("\nBODHAN RESOLUTION TEST COMPLETED")
