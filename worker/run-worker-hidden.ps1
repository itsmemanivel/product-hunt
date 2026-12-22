$ErrorActionPreference = "Continue"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv310\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = Join-Path $projectRoot ".venv\Scripts\python.exe" }
if (-not (Test-Path $python)) { throw "Python environment not found under $projectRoot" }

$logDirectory = Join-Path $projectRoot "logs"
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$logPath = Join-Path $logDirectory "worker.log"
Set-Location $projectRoot
& $python -u -m worker.windows_worker *>> $logPath
exit $LASTEXITCODE
