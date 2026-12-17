@echo off
setlocal
title HindiTeacherAI - Qwen Vision
set "PROJECT=F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
set "SCRIPT=%PROJECT%\scripts\02_START_QWEN_VISION_SERVER.ps1"
if not exist "%SCRIPT%" (
  echo ERROR: Missing %SCRIPT%
  pause
  exit /b 1
)
echo Calls the existing Qwen server script (does not modify it).
echo Endpoint: http://127.0.0.1:8089
powershell.exe -NoProfile -ExecutionPolicy Bypass -NoExit -File "%SCRIPT%"
