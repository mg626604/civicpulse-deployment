$ErrorActionPreference = 'Stop'

$backend = 'E:\srp\backend'
$frontend = 'E:\srp'
$python = 'C:\Users\manik\AppData\Local\Microsoft\WindowsApps\python3.12.exe'
$tokenLine = Get-Content (Join-Path $backend '.env') | Where-Object { $_ -match '^MOBILE_API_TOKEN=' } | Select-Object -First 1
if (-not $tokenLine) {
    throw 'MOBILE_API_TOKEN is missing from backend\.env.'
}
$mobileToken = $tokenLine.Substring('MOBILE_API_TOKEN='.Length).Trim()
if (-not $mobileToken) {
    throw 'MOBILE_API_TOKEN is empty in backend\.env.'
}

$apiPort = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if (-not $apiPort) {
    $env:DATABASE_URL = 'sqlite:///civicpulse-dev.db'
    $env:MOBILE_API_TOKEN = $mobileToken
    Start-Process -FilePath $python -ArgumentList '-m uvicorn app.main:app --host 127.0.0.1 --port 8000' -WorkingDirectory $backend -WindowStyle Hidden
}

$webPort = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
if (-not $webPort) {
    Start-Process -FilePath 'npm.cmd' -ArgumentList 'run dev -- --host 127.0.0.1' -WorkingDirectory $frontend -WindowStyle Hidden
}
