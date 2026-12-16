from pathlib import Path
from PIL import Image, ImageDraw
import math

folder = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\processed_documents\visual_intelligence\page_context"
)

files = sorted(folder.glob("*.png"))

thumb_width = 700
thumb_height = 950
label_height = 45
columns = 2
rows = math.ceil(len(files) / columns)

sheet = Image.new(
    "RGB",
    (columns * thumb_width, rows * (thumb_height + label_height)),
    "white"
)

draw = ImageDraw.Draw(sheet)

for i, file in enumerate(files):
    with Image.open(file) as img:
        img = img.convert("RGB")
        img.thumbnail((thumb_width - 20, thumb_height - 20))

    x = (i % columns) * thumb_width
    y = (i // columns) * (thumb_height + label_height)

    sheet.paste(img, (x + 10, y + 10))
    draw.text((x + 10, y + thumb_height), file.name, fill="black")

output = folder / "five_page_contact_sheet.jpg"
sheet.save(output, quality=92)

print("Created:", output)
print("Pages included:", len(files))
