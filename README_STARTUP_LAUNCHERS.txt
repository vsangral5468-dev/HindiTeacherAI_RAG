HindiTeacherAI_RAG - Startup launchers
=======================================

These are NEW launcher files. They do not replace or edit existing scripts.

Copy the three .bat files into:
F:\AI_Workspace\Projects\HindiTeacherAI_RAG\

1. START_01_OLLAMA_MODELS.bat
   Starts Ollama's local API server if it is not already responding.
   Gemma3:4b is the RAG generation model; bge-m3 is the embedding model.
   Ollama loads models on demand. This launcher does not force both to stay
   loaded at once, avoiding unnecessary RAM pressure.

2. START_02_QWEN_VISION.bat
   Calls the existing scripts\02_START_QWEN_VISION_SERVER.ps1.
   That script must use the confirmed F:\ paths. This BAT does not edit it.

3. START_03_BODHAN_OCR.bat
   Calls the existing scripts\03A_RUN_RECOMMENDED_VISUAL_OCR.ps1,
   preserving the project's current OCR workflow.

Suggested use:
- Start Ollama for text RAG and embeddings.
- Start Qwen Vision only when visual inference is needed.
- Run the Bodhan OCR launcher when processing OCR.

Configured for the F:\ project and environment paths confirmed in chat.
