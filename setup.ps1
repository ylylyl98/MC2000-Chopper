$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "Creating .venv..."
    python -m venv (Join-Path $projectRoot ".venv")
}

Write-Host "Installing dependencies..."
& $venvPython -m pip install -r (Join-Path $projectRoot "requirements.txt")

Write-Host ""
Write-Host "Environment ready. Start the controller with:"
Write-Host "  .\run.ps1"

