import sys
import json
import time
from pathlib import Path

from PIL import Image

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
MODEL = Path(r"E:\AI_Workspace\Models\BodhanIndicOCR")
sys.path.insert(0, str(MODEL))
from indic_ocr import IndicOCR
IMAGE = ROOT / "data" / "ocr_test" / "page_020_150dpi.png"
OUTPUT = ROOT / "data" / "ocr_test" / "bodhan_stage_profile"

OUTPUT.mkdir(parents=True, exist_ok=True)

parser = None
report = {}

try:
    print("========= BODHAN STAGE PROFILER ==========")

    start = time.perf_counter()
    parser = IndicOCR.from_pretrained(str(MODEL), device="cpu")
    report["parser_construction_seconds"] = round(
        time.perf_counter() - start, 2
    )
    print(f"Parser construction: {report['parser_construction_seconds']} seconds")

    if not IMAGE.exists():
        raise FileNotFoundError(f"Image not found: {IMAGE}")

    with Image.open(IMAGE) as image:
        report["image_width"] = image.width
        report["image_height"] = image.height

    print("\n[1/2] Running layout detection...")
    start = time.perf_counter()
    layout = parser.layout.detect(str(IMAGE))
    report["layout_seconds"] = round(time.perf_counter() - start, 2)
    report["layout_blocks"] = len(layout.blocks)
    print(f"Layout time: {report['layout_seconds']} seconds")
    print(f"Detected blocks: {report['layout_blocks']}")

    print("\n[2/2] Running text recognition...")
    start = time.perf_counter()
    result = parser.recognizer.run(str(IMAGE), layout)
    report["recognition_seconds"] = round(time.perf_counter() - start, 2)

    report["recognized_blocks"] = len(result.blocks)
    report["characters"] = len(result.markdown)

    print(f"Recognition time: {report['recognition_seconds']} seconds")
    print(f"Recognized blocks: {report['recognized_blocks']}")
    print(f"Characters: {report['characters']}")

    report["total_seconds"] = round(
        report["parser_construction_seconds"]
        + report["layout_seconds"]
        + report["recognition_seconds"], 2
    )

    print(f"\nTotal measured time: {report['total_seconds']} seconds")

    output_file = OUTPUT / "page020_stage_profile.json"
    output_file.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    print(f"Report saved: {output_file}")

finally:
    if parser is not None:
        if parser._ocr is not None:
            parser._ocr.close()
        if parser._layout is not None:
            parser._layout.close()

    print("\nProfiler finished.")
