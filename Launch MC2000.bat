@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo First-time setup: creating the virtual environment...
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\setup.ps1"
    if errorlevel 1 (
        echo.
        echo Setup failed. Review the error above, then try again.
        pause
        exit /b 1
    )
)

start "" ".venv\Scripts\pythonw.exe" -m mc2000

