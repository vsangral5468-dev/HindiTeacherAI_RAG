import csv
from pathlib import Path
from PIL import Image, ImageDraw
import math

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
INV = PROJECT / "data/processed_documents/visual_intelligence/inventory"

csv_path = INV / "duplicate_asset_audit.csv"
output_path = INV / "duplicate_contact_sheet.jpg"

records = {}
with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
    for row in csv.DictReader(f):
        asset_id = row["asset_id"]
        records[asset_id] = row

items = list(records.values())

thumb_w, thumb_h = 300, 240
label_h = 90
columns = 3
rows = math.ceil(len(items) / columns)

sheet = Image.new(
    "RGB",
    (columns * thumb_w, rows * (thumb_h + label_h)),
    "white"
)
draw = ImageDraw.Draw(sheet)

for index, item in enumerate(items):
    x = (index % columns) * thumb_w
    y = (index // columns) * (thumb_h + label_h)

    path = Path(item["asset_path"])

    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
            image.thumbnail((thumb_w - 20, thumb_h - 20))

        px = x + (thumb_w - image.width) // 2
        py = y + (thumb_h - image.height) // 2
        sheet.paste(image, (px, py))

        status = "OK"
    except Exception as exc:
        status = f"ERROR: {exc}"

    label = (
        f"{item['asset_id']}\n"
        f"{item['subject']} | PDF page {item['pdf_page_number']}\n"
        f"XREF: {item['xref']}\n"
        f"{item['width']} x {item['height']} | {status}"
    )

    draw.multiline_text(
        (x + 8, y + thumb_h),
        label,
        fill="black",
        spacing=4
    )

sheet.save(output_path, quality=90)

print("CONTACT SHEET CREATED")
print(f"Images included: {len(items)}")
print(f"Output: {output_path}")
