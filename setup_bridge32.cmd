@echo off
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Project Python environment is missing. See README.md for setup.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0tools\setup_bridge32.py"
if errorlevel 1 (
    pause
    exit /b 1
)
echo 32-bit CAN communication runtime is ready.
pause
