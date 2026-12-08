$ErrorActionPreference = 'Stop'

$repo = 'E:\srp'
$envFile = Join-Path $repo 'backend\.env'
$tokenLine = Get-Content $envFile | Where-Object { $_ -match '^MOBILE_API_TOKEN=' } | Select-Object -First 1
if (-not $tokenLine) {
    throw 'MOBILE_API_TOKEN is missing from backend\.env.'
}

$token = $tokenLine.Substring('MOBILE_API_TOKEN='.Length).Trim()
if (-not $token) {
    throw 'MOBILE_API_TOKEN is empty in backend\.env.'
}

Set-Location (Join-Path $repo 'mobile_replacement')
& C:\flutter\bin\flutter.bat build apk --release `
    --dart-define="CIVICPULSE_API_BASE_URL=https://civicpulse-manik.fly.dev" `
    --dart-define="CIVICPULSE_MOBILE_TOKEN=$token"
if ($LASTEXITCODE -ne 0) {
    throw "Flutter APK build failed with exit code $LASTEXITCODE."
}

Copy-Item `
    -LiteralPath 'build\app\outputs\flutter-apk\app-release.apk' `
    -Destination (Join-Path $repo 'CivicPulseWorker.apk') `
    -Force
Write-Output 'Updated CivicPulseWorker.apk with the deployed API URL and credential.'
