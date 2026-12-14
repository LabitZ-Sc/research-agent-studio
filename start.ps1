$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# Pick a real interpreter: the bare `python` on this machine may be the
# Windows Store stub in WindowsApps, which exits silently without running.
# Keep this file ASCII-only so Windows PowerShell 5.1 parses it correctly.
function Find-Python {
    $portable = Join-Path $PSScriptRoot 'runtime\python.exe'
    if (Test-Path -LiteralPath $portable) { return $portable }
    $venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venv) { return $venv }
    foreach ($name in 'python', 'python3') {
        foreach ($cmd in @(Get-Command $name -All -ErrorAction SilentlyContinue)) {
            if ($cmd.Source -and $cmd.Source -notlike '*\WindowsApps\*') { return $cmd.Source }
        }
    }
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) { return $launcher.Source }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host 'No usable Python interpreter found.' -ForegroundColor Red
    Write-Host 'Install Python 3.11+ or create a venv:  python -m venv .venv' -ForegroundColor Yellow
    exit 1
}

& $python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Python 3.11+ required, found: $python" -ForegroundColor Red
    exit 1
}

& $python -c "import fastapi, uvicorn" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Missing dependencies. Run:' -ForegroundColor Yellow
    Write-Host "  & '$python' -m pip install -r requirements.txt" -ForegroundColor Yellow
    exit 1
}

Write-Host "Interpreter: $python" -ForegroundColor DarkGray
Write-Host 'Serving http://127.0.0.1:8010' -ForegroundColor Green
& $python -X utf8 launch.py --no-browser
exit $LASTEXITCODE
