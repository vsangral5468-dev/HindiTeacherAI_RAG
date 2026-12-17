@echo off
setlocal
title HindiTeacherAI - Full Page Bodhan OCR

set "PROJECT=F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
set "PYTHON=F:\AI_Workspace\Environments\BodhanIndicOCR\Scripts\python.exe"
set "MODEL=F:\AI_Workspace\Models\BodhanIndicOCR"
set "SCRIPT=%PROJECT%\src\ocr\ocr_batch_processor_v2.py"

echo ==========================================
echo     FULL-PAGE / BATCH OCR - BODHAN
echo ==========================================
echo.

if not exist "%PYTHON%" (
    echo ERROR: BodhanIndicOCR Python environment not found:
    echo "%PYTHON%"
    pause
    exit /b 1
)

if not exist "%MODEL%" (
    echo ERROR: Bodhan IndicOCR model folder not found:
    echo "%MODEL%"
    pause
    exit /b 1
)

if not exist "%SCRIPT%" (
    echo ERROR: OCR batch script not found:
    echo "%SCRIPT%"
    pause
    exit /b 1
)

cd /d "%PROJECT%"
echo Project: %PROJECT%
echo Environment: BodhanIndicOCR
echo Model: %MODEL%
echo.
echo Starting full-page OCR.
echo To run a limited page batch, edit this BAT and add --pages N.
echo.

"%PYTHON%" "%SCRIPT%"

echo.
echo Full-page OCR process finished. Check the script output for status.
pause
endlocal
