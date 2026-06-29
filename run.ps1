$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "The virtual environment is missing. Run .\setup.ps1 first."
}

Push-Location $projectRoot
try {
    & $venvPython -m mc2000
}
finally {
    Pop-Location
}

