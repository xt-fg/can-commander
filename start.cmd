@echo off
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Project Python environment is missing. See README.md for setup.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py" --data-dir "%~dp0data"
if errorlevel 1 pause
