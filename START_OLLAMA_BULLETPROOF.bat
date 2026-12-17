@echo off
setlocal EnableExtensions

title Ollama Local Server Launcher

REM ============================================================
REM Ollama launcher for this PC
REM Uses the verified installation and existing model directory.
REM Does not reinstall, delete, move, or modify model files.
REM ============================================================

set "OLLAMA_EXE=C:\Users\Admin\AppData\Local\Programs\Ollama\ollama.exe"
set "OLLAMA_MODELS=F:\AI_Workspace\Models\Ollama"
set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_API=http://127.0.0.1:11434"
set "OLLAMA_APP=C:\Users\Admin\AppData\Local\Programs\Ollama\ollama app.exe"
set "LOG_DIR=%LOCALAPPDATA%\Ollama"
set "LOG_FILE=%LOG_DIR%\launcher.log"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%" >nul 2>&1

echo.
echo ============================================================
echo                 OLLAMA LOCAL SERVER
echo ============================================================
echo Executable : "%OLLAMA_EXE%"
echo Models     : "%OLLAMA_MODELS%"
echo API        : %OLLAMA_API%
echo.

REM --- Validate exact executable path ---
if not exist "%OLLAMA_EXE%" (
    echo ERROR: Ollama CLI was not found at the verified path.
    echo        "%OLLAMA_EXE%"
    echo.
    echo Check whether Ollama was moved or updated.
    echo No files or models have been changed.
    pause
    exit /b 2
)

REM --- Validate model directory ---
if not exist "%OLLAMA_MODELS%\" (
    echo ERROR: Model directory does not exist:
    echo        "%OLLAMA_MODELS%"
    echo.
    echo Check the F: drive and the model folder.
    echo No files or models have been changed.
    pause
    exit /b 3
)

REM --- Set environment for the server launched by this script ---
set "OLLAMA_MODELS=%OLLAMA_MODELS%"
set "OLLAMA_HOST=%OLLAMA_HOST%"

REM --- If API already responds, do not start a duplicate server ---
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-RestMethod -Uri '%OLLAMA_API%/api/tags' -TimeoutSec 3 | Out-Null; exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo Ollama API is already responding.
    goto :VERIFY_MODELS
)

REM --- Check whether something else occupies the API port ---
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$c = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue; if ($c) { exit 0 } else { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo ERROR: Port 11434 is listening, but the Ollama API did not respond.
    echo Another process or a stalled Ollama backend may be using the port.
    echo.
    echo Inspect it with:
    echo   Get-NetTCPConnection -LocalPort 11434 -State Listen
    echo.
    echo This launcher will not kill an unknown process.
    pause
    exit /b 4
)

REM --- Launch backend in a separate minimized console ---
echo Starting Ollama backend...
echo [%date% %time%] Starting Ollama backend with models=%OLLAMA_MODELS%>>"%LOG_FILE%"

start "Ollama Server" /min "%OLLAMA_EXE%" serve

REM --- Wait up to 45 seconds for the API ---
set /a WAIT_COUNT=0

:WAIT_API
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-RestMethod -Uri '%OLLAMA_API%/api/tags' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 goto :API_READY

set /a WAIT_COUNT+=1
if %WAIT_COUNT% GEQ 45 goto :API_TIMEOUT
timeout /t 1 /nobreak >nul
goto :WAIT_API

:API_READY
echo.
echo SUCCESS: Ollama API is responding at %OLLAMA_API%
echo [%date% %time%] Ollama API ready>>"%LOG_FILE%"
goto :VERIFY_MODELS

:VERIFY_MODELS
echo.
echo Checking available models...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$r = Invoke-RestMethod -Uri '%OLLAMA_API%/api/tags' -TimeoutSec 5; if ($r.models) { $r.models | ForEach-Object { Write-Host ('  - ' + $_.name) } } else { Write-Host '  API is online; no models are listed yet.' }"
if errorlevel 1 (
    echo WARNING: API is online, but model listing could not be read.
    echo.
)

echo.
echo Ollama is ready. Keep this launcher window open or close it;
echo the backend runs in its own minimized window.
echo.
echo API endpoint: %OLLAMA_API%
echo Log file    : "%LOG_FILE%"
echo.
pause
exit /b 0

:API_TIMEOUT
echo.
echo ERROR: Ollama did not become ready within 45 seconds.
echo.
echo Check the minimized "Ollama Server" window for the startup error.
echo Also check the Ollama logs under:
echo   "%LOCALAPPDATA%\Ollama"
echo.
echo Your model directory was not changed:
echo   "%OLLAMA_MODELS%"
echo [%date% %time%] ERROR: API startup timed out>>"%LOG_FILE%"
pause
exit /b 5
