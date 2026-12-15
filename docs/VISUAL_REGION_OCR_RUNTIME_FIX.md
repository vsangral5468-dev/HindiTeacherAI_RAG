# Visual Region OCR V1 — Runtime Environment Fix

The original launcher accidentally used the `HindiTeacherAI_RAG` Python environment to import Bodhan IndicOCR. The model's PyTorch dependencies belong to the dedicated `BodhanIndicOCR` environment.

This patch replaces only `run_ocr_visual_regions.ps1`.

- Plan-only mode continues to use `E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe`.
- Actual OCR execution uses `E:\AI_Workspace\Environments\BodhanIndicOCR\Scripts\python.exe`.
- Before OCR, the launcher checks `torch`, `torchvision`, `transformers`, and imports `IndicOCR` in the Bodhan environment.
- Verification continues to use the RAG environment.
- No dependency installation is performed automatically.
- No existing OCR data is deleted or overwritten by this patch. Normal resume behavior remains in the Python runner.

Extract the ZIP into the project root, merging folders and replacing the existing launcher when prompted. All other project scripts and data remain unchanged.
