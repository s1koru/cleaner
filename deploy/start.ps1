$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Сначала создай .venv по инструкции из README.md.' }
    if (-not (Test-Path -LiteralPath 'frontend/dist/sw.js')) { throw 'Сначала собери PWA по инструкции из README.md.' }
    & $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8765 --workers 1 --no-access-log
    if ($LASTEXITCODE -ne 0) { throw "Uvicorn завершился с кодом $LASTEXITCODE." }
} finally {
    Pop-Location
}
