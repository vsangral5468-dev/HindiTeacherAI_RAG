# HindiTeacherAI_RAG - OCR Pipeline Baseline

## 1. Selected OCR Engine

Engine: Bodhan IndicOCR
Architecture:
- IndicDocLayout / PP-DocLayoutV3
- IndicBlockOCR / Qwen3.5 0.8B
Execution device: CPU
Python environment:
E:\AI_Workspace\Environments\BodhanIndicOCR

Model directory:
E:\AI_Workspace\Models\BodhanIndicOCR

## 2. Selected Working Configuration

Rendering resolution: 150 DPI
Input: PDF textbook
Recognition language: Hindi and supported Indic languages
Output formats:
- Markdown (.md)
- JSON (.json)

## 3. Test Document

E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\Hindi_Textbook.pdf

Total PDF pages: 180

## 4. Multi-page Test

Test pages:
1, 20, 50, 100, 150, 180

Test script:
src\ocr\test_bodhan_multipage.py

Test output:
data\ocr_test\bodhan_multipage_150dpi

## 5. Confirmed Partial Test Results

Page 1:
Time: 81.24 seconds
Blocks: 6
Characters: 167

Page 20:
Time: 149.00 seconds
Blocks: 7
Characters: 492

Page 50:
Time: 849.98 seconds
Blocks: 14
Characters: 1873

Note:
These are partial execution results. Remaining page results must
be recorded after confirming the test completed.

## 6. Observations

- Bodhan successfully produced Hindi OCR output.
- 150 DPI output has normal Hindi word spacing.
- 250 DPI output showed tokenizer spacing markers in Markdown.
- CPU execution works.
- Processing speed needs optimization.
- Intel Arc XPU execution previously encountered runtime errors.

## 7. Pipeline Decisions

- Keep 150 DPI as the current working baseline.
- Keep CPU as the reliable execution device.
- Do not replace the OCR model without testing.
- Preserve original PDF files.
- Save OCR Markdown and JSON separately.
- Maintain page-level processing records.
- Do not start full-book processing until resumable batch
  processing and error logging are implemented.

## 8. Next Development Stage

Build a production-ready OCR batch processor with:
- Page-by-page processing
- Resume after interruption
- Failed-page tracking
- Processing time measurement
- Progress reporting
- Markdown and JSON output
- No duplicate processing of completed pages
- Final processing manifest

## 9. RAG Architecture

PDF
  -> Bodhan IndicOCR
  -> OCR validation
  -> Structure-aware chunking
  -> BGE-M3 embeddings
  -> Qdrant vector database
  -> Retrieval
  -> Gemma answer generation
  -> Hindi answer with source citations

Important:
Gemma is the selected RAG generation model.
Qwen3.5 0.8B is used within Bodhan for OCR recognition.

## 10. Batch Processor Verification - 23 November 2026

Script:
src\ocr\ocr_batch_processor.py

Test command:
python ocr_batch_processor.py --pages 1 20

Results:
- Page 1: SUCCESS, 84.66 seconds
- Page 20: SUCCESS, 147.34 seconds
- Failed pages: 0
- Markdown files: 2
- JSON files: 2
- Manifest: Created successfully

Resume verification:
Repeated the same command after successful processing.

Observed:
- Already completed: 2
- Pending pages: 0
- Bodhan model was not loaded again.
- Previously completed pages were skipped.

Conclusion:
Page-level output saving, manifest tracking and completed-page
skipping have been verified for pages 1 and 20.

Full-document processing has not yet been authorized.
