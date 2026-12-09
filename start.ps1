# ATTI - Windows launcher (PowerShell equivalent of start.sh)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot "backend\venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "Creating Python virtual environment..."
    python -m venv backend\venv
    & $venvPython -m pip install -r backend\requirements.txt
}

if (-not (Test-Path "frontend\node_modules")) {
    Write-Host "Installing frontend dependencies..."
    Push-Location frontend; npm install; Pop-Location
}

Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 ..."
$backend = Start-Process -FilePath $venvPython -ArgumentList "backend\run.py" -PassThru -NoNewWindow

Write-Host "Starting frontend on http://127.0.0.1:5173 ..."
try {
    Push-Location frontend
    npm run dev
} finally {
    Pop-Location
    if ($backend -and -not $backend.HasExited) { Stop-Process -Id $backend.Id -Force }
}
