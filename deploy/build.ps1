$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$node = (Get-Command node.exe -ErrorAction SilentlyContinue).Source
if (-not $node) {
    $runtime = Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' |
        Sort-Object Version -Descending |
        Select-Object -First 1
    if ($runtime) { $node = Join-Path $runtime.InstallLocation 'dependencies\node\bin\node.exe' }
}
if (-not $node) { throw 'Не найден Node.js.' }

Push-Location (Join-Path $root 'frontend')
try {
    if (-not (Test-Path -LiteralPath 'node_modules/vite/bin/vite.js')) {
        throw 'Сначала установи зависимости фронтенда.'
    }
    & $node node_modules/vite/bin/vite.js build
    if ($LASTEXITCODE -ne 0) { throw "Ошибка сборки Vite: $LASTEXITCODE." }
    & $node scripts/build-worker.mjs
    if ($LASTEXITCODE -ne 0) { throw "Ошибка сборки сервис-воркера: $LASTEXITCODE." }
} finally {
    Pop-Location
}
