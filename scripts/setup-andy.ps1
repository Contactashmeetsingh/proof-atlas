param(
    [switch]$RecreateEnvironment,
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$environmentDir = Join-Path $projectRoot ".venv"
$pythonExe = Join-Path $environmentDir "Scripts\python.exe"
$runtimeRoot = Join-Path $projectRoot "runtime"

if ($RecreateEnvironment -and (Test-Path -LiteralPath $environmentDir)) {
    $resolvedProjectRoot = (Resolve-Path -LiteralPath $projectRoot).Path
    $resolvedEnvironmentDir = (Resolve-Path -LiteralPath $environmentDir).Path
    if (-not $resolvedEnvironmentDir.StartsWith($resolvedProjectRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove an environment outside the project: $resolvedEnvironmentDir"
    }
    Remove-Item -LiteralPath $resolvedEnvironmentDir -Recurse -Force
}

if (-not (Test-Path -LiteralPath $pythonExe)) {
    $basePython = Get-Command python -ErrorAction Stop
    & $basePython.Source -m venv $environmentDir
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

& $pythonExe -m pip install --upgrade pip setuptools wheel
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

& $pythonExe -m pip install --editable $projectRoot --no-build-isolation
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

& $pythonExe -m andy --home $runtimeRoot init --check-deps
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

if (-not $SkipFrontend) {
    $frontendRoot = Join-Path $projectRoot "frontend"
    $npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npmCommand) {
        $npmCommand = Get-Command npm -ErrorAction SilentlyContinue
    }
    if (-not $npmCommand) {
        throw "Node.js/npm is required to prepare the Andy Web interface. Install Node.js or rerun with -SkipFrontend."
    }

    Push-Location -LiteralPath $frontendRoot
    try {
        & $npmCommand.Source ci --prefer-offline --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
        & $npmCommand.Source run build
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }
}

exit 0
