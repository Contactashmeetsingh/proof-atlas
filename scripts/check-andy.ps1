$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $projectRoot ".venv\Scripts\python.exe"
$runtimeRoot = Join-Path $projectRoot "runtime"

if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw "Andy environment is missing. Run .\scripts\setup-andy.ps1 first."
}

& $pythonExe -c "import andy; print('Andy package:', andy.__file__)"
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

& $pythonExe -c "import fastapi, pypdf, uvicorn; print('Andy Web dependencies: OK')"
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

& $pythonExe -m andy --home $runtimeRoot init --check-deps
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

& $pythonExe -m andy --home $runtimeRoot provider --show
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$frontendIndex = Join-Path $projectRoot "frontend\\dist\\client\\index.html"
if (-not (Test-Path -LiteralPath $frontendIndex)) {
    throw "Andy Web build is missing. Run .\\scripts\\setup-andy.ps1 or build the frontend."
}

Write-Output "Andy Web build: $frontendIndex"
exit 0
