# Step 15 schema-aware correction

This replaces the generic Step 15 parser with one that reads the six actual Step 14 collections:
document_type_candidates, jurisdiction_candidates, issuing_authority_candidates,
identifier_candidates, date_candidates, subject_candidates.

It accounts for every array entry, preserves original candidate JSON and source fields,
and leaves every candidate REVIEW_REQUIRED. Missing collections cause REVIEW_PACKAGE_INCOMPLETE
and a non-zero exit code. No database, Qdrant, OCR, or source-document writes.

Install from extracted folder:
```powershell
$Root = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
.\INSTALL_STEP15_FIX.ps1 -ProjectRoot $Root
```
Test:
```powershell
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
Set-Location $Root
& $Python -m unittest discover -s tests -p "test_step15_metadata_review.py" -v
```
Run:
```powershell
& $Python scripts\phase2e_step15_metadata_review.py
```
Expected candidate count is 29 for the current Step 14 report. Send only compact console JSON.
