# Document Processing Specification

## Common rules

1. Preserve the original file unchanged.
2. Calculate SHA-256 before processing.
3. Validate extension, MIME/type signature, file size, and parser safety.
4. Create a document record and processing-run record.
5. Record parser/OCR/model versions and configuration.
6. Preserve source locations and extraction provenance.
7. Keep original script/text separate from normalized or translated text.
8. Make ingestion idempotent: retrying the same run must not create duplicate evidence.
9. Record failures at file/page/sheet/row level; do not silently skip content.
10. Do not publish vectors until evidence records are committed and validated.

## PDF

### Born-digital PDF
- Extract text page by page, preserving page numbers and reading order.
- Capture headings, blocks, tables, links, and layout coordinates where supported.
- Detect pages with little/no usable text and flag them for OCR.
- Keep page-level extraction status.

### Scanned PDF
- Render pages at controlled DPI suitable for OCR.
- Run Bodhan IndicOCR on page images.
- Preserve page number, image dimensions, OCR text, language, confidence, and regions where available.
- Label the result as OCR, not native text.

### Mixed PDF
Use page-level orchestration. A document may contain native-text pages, scanned pages, and image-heavy pages. Select the correct path per page and prevent duplicate native/OCR indexing.

### Visual analysis
Send only selected pages or cropped regions to Qwen when visual interpretation adds value. Store the description as a separate visual evidence type, with page/region and model provenance.

## DOCX

Extract and preserve:
- document title and properties where available;
- heading hierarchy and paragraph order;
- paragraph text and styles;
- tables with row/column coordinates;
- headers and footers;
- lists and numbering;
- hyperlinks and footnotes/endnotes when supported;
- embedded images as linked assets for optional OCR/visual processing.

Do not flatten a table into an unstructured paragraph. Retain table index, row index, column index, and cell text.

## XLSX

Preserve:
- workbook/sheet names and order;
- hidden-sheet state;
- used ranges;
- cell coordinates, displayed values, formulas, and data types where available;
- merged-cell ranges;
- row/column headers;
- tables, named ranges, and relevant metadata.

Preserve formulas separately from cached/displayed values. Do not assume the first row is a header without checking. Large sheets must be streamed in bounded batches.

## CSV

- Detect or configure encoding and delimiter; record the decision.
- Detect header presence conservatively.
- Stream rows in bounded batches.
- Preserve row number, column name/index, and raw cell value.
- Retain relationships between fields so retrieval can return a complete record.
- Record malformed rows and parsing errors.

Do not embed each cell independently if doing so destroys row meaning. Use row-level evidence with optional cell-level references.

## JPG and PNG

- Validate file signature, dimensions, color mode, and file size.
- Correct orientation where metadata supports it, while preserving the original.
- Create a processing derivative and record its relationship to the original.
- Run OCR for visible text.
- Use Qwen selectively for non-text visual information or complex layout.
- Preserve bounding boxes/regions where available.

## Language handling

- Detect language per page/block/region where practical, not only once per document.
- Preserve Devanagari and other original scripts.
- Keep translated text in a separate field and mark it as machine translation.
- Evaluate Hindi OCR separately from English OCR.
- Do not silently transliterate or translate source text.

## Evidence location examples

- PDF: document_id + page_number + block/region.
- DOCX: document_id + heading path + paragraph/table/cell index.
- XLSX: document_id + sheet_name + cell/range or row index.
- CSV: document_id + row_number + column name/index.
- Image: document_id + image dimensions + bounding box/region.

## Acceptance tests

For each format, test correct file identity/hash, extraction completeness, source-location references, repeat-ingestion idempotency, malformed/corrupt input handling, Hindi and English samples, duplicate detection, persistence/vector recovery, and retrieval returning the correct source location.

A format is not production-ready until representative real files pass these tests.
