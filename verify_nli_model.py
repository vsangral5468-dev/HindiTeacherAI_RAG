from pathlib import Path
import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

MODEL_DIR = Path(
    r"E:\AI_Workspace\Models\mdeberta-v3-base-mnli-xnli"
)

print("Checking local NLI model...")
print("Model directory:", MODEL_DIR)

if not MODEL_DIR.exists():
    raise FileNotFoundError(MODEL_DIR)

print("Loading tokenizer from local files...")
tokenizer = AutoTokenizer.from_pretrained(
    str(MODEL_DIR),
    local_files_only=True
)

print("Loading model from local files...")
model = AutoModelForSequenceClassification.from_pretrained(
    str(MODEL_DIR),
    local_files_only=True
)

model.eval()

premise = "पानी सामान्य वायुमंडलीय दबाव पर 100 डिग्री सेल्सियस पर उबलता है।"
hypothesis = "सामान्य वायुमंडलीय दबाव पर पानी 100 डिग्री सेल्सियस पर उबलता है।"

inputs = tokenizer(
    premise,
    hypothesis,
    return_tensors="pt",
    truncation=True,
    max_length=512
)

with torch.inference_mode():
    outputs = model(**inputs)

predicted_id = int(outputs.logits.argmax(dim=-1).item())
labels = model.config.id2label

print("\n========== NLI VERIFICATION ==========")
print("Model loaded: YES")
print("Offline/local loading: YES")
print("Device: CPU")
print("Label mapping:", labels)
print("Predicted class:", labels.get(predicted_id, predicted_id))
print("Raw logits:", outputs.logits.tolist())
print("\nNLI MODEL VERIFICATION COMPLETE")
