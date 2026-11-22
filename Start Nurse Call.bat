@echo off
rem Double-click to start the sign language nurse call system.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" start.py %*
) else if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" start.py %*
) else (
    python start.py %*
)
pause
