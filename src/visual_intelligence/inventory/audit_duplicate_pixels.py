import csv
import json
from pathlib import Path
from collections import Counter
from PIL import Image, ImageStat

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
INV = PROJECT / "data/processed_documents/visual_intelligence/inventory"

rows = {}
with (INV / "duplicate_asset_audit.csv").open(
    "r", encoding="utf-8-sig", newline=""
) as f:
    for row in csv.DictReader(f):
        rows[row["asset_id"]] = row

results = []

for asset_id, row in rows.items():
    path = Path(row["asset_path"])

    record = {
        "asset_id": asset_id,
        "subject": row["subject"],
        "pdf_page": row["pdf_page_number"],
        "xref": row["xref"],
        "path": str(path),
    }

    try:
        with Image.open(path) as im:
            record.update({
                "format": im.format,
                "mode": im.mode,
                "size": list(im.size),
                "bands": list(im.getbands()),
                "has_alpha": "A" in im.getbands(),
            })

            if "A" in im.getbands():
                alpha = im.getchannel("A")
                record["alpha_extrema"] = list(alpha.getextrema())
                record["alpha_unique_values"] = len(
                    set(alpha.getdata())
                )
                record["transparent_pixel_count"] = sum(
                    1 for value in alpha.getdata() if value == 0
                )
                record["partially_transparent_pixel_count"] = sum(
                    1 for value in alpha.getdata() if 0 < value < 255
                )

            rgb = im.convert("RGB")
            record["rgb_extrema"] = [
                list(channel) for channel in rgb.getextrema()
            ]
            record["unique_rgb_colors"] = len(
                set(rgb.getdata())
            )
            record["status"] = "success"

    except Exception as exc:
        record["status"] = "error"
        record["error"] = str(exc)

    results.append(record)

output = INV / "visual_duplicate_pixel_audit.json"
output.write_text(
    json.dumps(results, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print("\n========== PIXEL / TRANSPARENCY AUDIT ==========")
print("Assets inspected:", len(results))

for item in results:
    print(
        f"{item['asset_id']} | {item['subject']} | "
        f"Page {item['pdf_page']} | "
        f"Size {item.get('size')} | "
        f"Mode {item.get('mode')} | "
        f"Alpha {item.get('alpha_extrema', 'N/A')} | "
        f"Colors {item.get('unique_rgb_colors')} | "
        f"{item['status']}"
    )

print("\nReport:", output)
