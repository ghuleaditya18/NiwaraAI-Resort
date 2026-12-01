$ErrorActionPreference = "Stop"
Write-Host "All Resort modules use the shared API and database. Starting the unified Resort server..."
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "run_resort_dev.ps1")
exit $LASTEXITCODE
