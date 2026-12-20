@echo off
setlocal
title HindiTeacherAI - Visual Region Bodhan OCR

set "PROJECT=F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
set "PYTHON=F:\AI_Workspace\Environments\BodhanIndicOCR\Scripts\python.exe"
set "MODEL=F:\AI_Workspace\Models\BodhanIndicOCR"
set "LAUNCHER=%PROJECT%\run_ocr_visual_regions.ps1"

echo ==========================================
echo    VISUAL-REGION OCR - BODHAN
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

if not exist "%LAUNCHER%" (
    echo ERROR: Visual-region launcher not found:
    echo "%LAUNCHER%"
    pause
    exit /b 1
)

cd /d "%PROJECT%"
echo Project: %PROJECT%
echo Environment: BodhanIndicOCR
echo Model: %MODEL%
echo.
echo Starting visual-region OCR in Pilot mode.
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%LAUNCHER%" -Pilot

echo.
echo Visual-region OCR process finished. Check the script output for status.
pause
endlocal
