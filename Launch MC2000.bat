@echo off
setlocal
cd /d "%~dp0" || exit /b 1

if not exist ".venv\Scripts\pythonw.exe" (
    echo Creating the MC2000 environment...
    python -m venv ".venv"
    if errorlevel 1 (
        echo.
        echo Setup failed. Review the error above, then try again.
        pause
        exit /b 1
    )
)

start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0launcher.py"

