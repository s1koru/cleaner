param([string]$Destination)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
if (-not $Destination) {
    $timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $Destination = Join-Path $root ".cleaner-data\backups\cleaner-$timestamp.sqlite3"
}
Push-Location $root
try {
    & .\.venv\Scripts\python.exe -m backend.manage backup $Destination
    if ($LASTEXITCODE -ne 0) { throw "Резервное копирование завершилось с кодом $LASTEXITCODE." }
    Get-FileHash -LiteralPath $Destination -Algorithm SHA256 |
        ForEach-Object { $_.Hash } |
        Set-Content -LiteralPath "$Destination.sha256"
} finally {
    Pop-Location
}
