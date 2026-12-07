$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:DATABASE_URL = "sqlite:///./civicpulse-dev.db"
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
