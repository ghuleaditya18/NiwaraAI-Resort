$ErrorActionPreference = "Stop"

$backendRoot = $PSScriptRoot
$envFile = Join-Path $backendRoot ".env"
$python = Join-Path $backendRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    throw "Missing shared Resort API environment file: $envFile"
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Backend virtual environment Python was not found: $python"
}

Get-Content -LiteralPath $envFile | ForEach-Object {
    if ($_ -match '^\s*([^#=]+)=(.*)$') {
        $key = $matches[1].Trim()
        $value = $matches[2].Trim().Trim('"').Trim("'")
        [Environment]::SetEnvironmentVariable($key, $value, "Process")
    }
}

if (-not $env:DATABASE_URL -or $env:DATABASE_URL -match 'newaraai_(packages|activities)_dev|\.sqlite') {
    throw "The shared Resort API must use the PostgreSQL database configured in backend/.env."
}

$existingServer = Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object -First 1
if ($existingServer) {
    Write-Host "The unified Resort API is already running on http://127.0.0.1:8000 (PID $($existingServer.OwningProcess))."
    exit 0
}

Set-Location -LiteralPath $backendRoot
& $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
