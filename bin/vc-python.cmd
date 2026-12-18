@echo off
rem Run a Voice Companion Python entry point with the best available interpreter:
rem the private environment made by `vc setup`, then the Python on PATH.
setlocal
if defined VC_HOME (set "VC_DIR=%VC_HOME%") else (set "VC_DIR=%USERPROFILE%\.voice-companion")
if exist "%VC_DIR%\venv\Scripts\python.exe" (
    "%VC_DIR%\venv\Scripts\python.exe" %*
    exit /b %ERRORLEVEL%
)
set "PY=python"
where python >nul 2>nul || (where py >nul 2>nul && set "PY=py -3")
%PY% %*
exit /b %ERRORLEVEL%
