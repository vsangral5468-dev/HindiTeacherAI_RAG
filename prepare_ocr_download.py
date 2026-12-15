from pathlib import Path
import re

source = Path("requirements-ocr-lock.txt")
destination = Path("requirements-ocr-download.txt")

raw = source.read_bytes()

if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
    text = raw.decode("utf-16")
elif raw.startswith(b"\xef\xbb\xbf"):
    text = raw.decode("utf-8-sig")
else:
    text = raw.decode("utf-8")

excluded = {
    "torch",
    "torchvision",
    "torchaudio",
    "intel-extension-for-pytorch",
    "pytorch-triton-xpu",
    "triton",
    "triton-xpu",
}

filtered = []

for line in text.splitlines():
    stripped = line.strip()

    if not stripped or stripped.startswith("#"):
        continue

    match = re.match(r"^\s*([A-Za-z0-9_.-]+)", stripped)

    if not match:
        continue

    package_name = match.group(1).lower().replace("_", "-")

    if package_name in excluded:
        continue

    filtered.append(stripped)

destination.write_text(
    "\n".join(filtered) + "\n",
    encoding="utf-8"
)

print("OCR download requirements prepared.")
print("Packages retained:", len(filtered))
print("Excluded specialized XPU packages.")
print("Output:", destination)
