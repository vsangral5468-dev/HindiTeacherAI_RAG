from pathlib import Path
from huggingface_hub import snapshot_download

MODEL_ID = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"

MODEL_DIR = Path(
    r"E:\AI_Workspace\Models\mdeberta-v3-base-mnli-xnli"
)

MODEL_DIR.mkdir(parents=True, exist_ok=True)

print("Starting NLI model download...")
print(f"Model: {MODEL_ID}")
print(f"Destination: {MODEL_DIR}")

snapshot_download(
    repo_id=MODEL_ID,
    repo_type="model",
    local_dir=str(MODEL_DIR),
)

print("\nMODEL DOWNLOAD COMPLETE")
print(f"Model location: {MODEL_DIR}")
