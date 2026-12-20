@echo off
setlocal
set "PROJECT=F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
set "PYTHON=F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
set "SCRIPT=%PROJECT%\audit_visual_evidence_coverage.py"
if not exist "%PROJECT%" (
  echo ERROR: Project folder not found: %PROJECT%
  pause
  exit /b 1
)
if not exist "%PYTHON%" (
  echo ERROR: Python not found: %PYTHON%
  pause
  exit /b 1
)
if not exist "%SCRIPT%" (
  echo ERROR: Audit script not found: %SCRIPT%
  pause
  exit /b 1
)
cd /d "%PROJECT%"
"%PYTHON%" "%SCRIPT%"
echo.
pause
endlocal
