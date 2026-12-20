@echo off
setlocal

title Gemma 3 4B - Ollama

set "OLLAMA_EXE=C:\Users\Admin\AppData\Local\Programs\Ollama\ollama.exe"
set "OLLAMA_MODELS=F:\AI_Workspace\Models\Ollama"
set "OLLAMA_HOST=127.0.0.1:11434"

echo ==========================================
echo         GEMMA 3:4B - OLLAMA
echo ==========================================
echo.

if not exist "%OLLAMA_EXE%" (
    echo ERROR: Ollama executable not found:
    echo "%OLLAMA_EXE%"
    echo.
    pause
    exit /b 1
)

echo Starting Gemma 3:4B...
echo If Ollama server is not running, start it first.
echo.

"%OLLAMA_EXE%" run gemma3:4b

echo.
echo Gemma session ended.
pause
endlocal
