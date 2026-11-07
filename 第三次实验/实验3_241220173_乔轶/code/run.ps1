param([int]$Port = 8081)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $env:PYTHONIOENCODING = 'utf-8'
    python -m market --port $Port --seed-demo
}
finally { Pop-Location }
