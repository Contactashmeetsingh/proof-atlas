param(
    [ValidateSet("127.0.0.1", "localhost", "::1")]
    [string]$BindAddress = "127.0.0.1",

    [ValidateRange(1, 65535)]
    [int]$Port = 8765
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $projectRoot ".venv\\Scripts\\python.exe"
$runtimeRoot = Join-Path $projectRoot "runtime"
$frontendRoot = Join-Path $projectRoot "frontend"
$frontendIndex = Join-Path $frontendRoot "dist\\client\\index.html"

if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw "Andy environment is missing. Run .\\scripts\\setup-andy.ps1 first."
}

if (-not (Test-Path -LiteralPath $frontendIndex)) {
    $npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npmCommand) {
        $npmCommand = Get-Command npm -ErrorAction SilentlyContinue
    }
    if (-not $npmCommand) {
        throw "The frontend build is missing and npm is unavailable. Run .\\scripts\\setup-andy.ps1 on a machine with Node.js."
    }

    Push-Location -LiteralPath $frontendRoot
    try {
        if (-not (Test-Path -LiteralPath (Join-Path $frontendRoot "node_modules"))) {
            & $npmCommand.Source ci --prefer-offline --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) {
                exit $LASTEXITCODE
            }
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

Set-Location -LiteralPath $projectRoot
& $pythonExe -m andy --home $runtimeRoot web --host $BindAddress --port $Port
exit $LASTEXITCODE
