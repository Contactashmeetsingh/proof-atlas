param(
    [ValidateSet("research", "chat")]
    [string]$Mode = "research",

    [string]$Project = "my_research_project",

    [string]$InputFile
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $projectRoot ".venv\Scripts\python.exe"
$runtimeRoot = Join-Path $projectRoot "runtime"

if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw "Andy environment is missing. Run .\scripts\setup-andy.ps1 first."
}

if (-not (Test-Path -LiteralPath (Join-Path $runtimeRoot "config.yaml"))) {
    & $pythonExe -m andy --home $runtimeRoot init
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

$andyArgs = @(
    "-m", "andy",
    "--home", $runtimeRoot,
    "shell",
    "--mode", $Mode,
    "--project", $Project
)

if ($InputFile) {
    $resolvedInput = (Resolve-Path -LiteralPath $InputFile).Path
    $andyArgs += @("--input-file", $resolvedInput)
}

Set-Location -LiteralPath $projectRoot
& $pythonExe @andyArgs
exit $LASTEXITCODE
