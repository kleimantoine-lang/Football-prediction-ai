$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$syncScript = Join-Path $projectRoot "scripts\sync_fixtures.py"
$secretsFile = Join-Path $projectRoot ".streamlit\secrets.toml"
$logRoot = Join-Path $env:LOCALAPPDATA "FootballPredictionAI\logs"
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logFile = Join-Path $logRoot "fixture_sync_$timestamp.log"

New-Item -ItemType Directory -Path $logRoot -Force | Out-Null

if (-not (Test-Path -LiteralPath $syncScript)) {
    throw "Script de synchronisation introuvable : $syncScript"
}

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPython) {
    $pythonExe = $venvPython
}
else {
    $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw "Python introuvable. Installe Python ou crée l'environnement .venv du projet."
    }
    $pythonExe = $pythonCommand.Source
}

Push-Location $projectRoot
try {
    "Début : $(Get-Date -Format o)" | Set-Content -LiteralPath $logFile
    "Projet : $projectRoot" | Add-Content -LiteralPath $logFile
    "Interpréteur : $pythonExe" | Add-Content -LiteralPath $logFile

    # Load the API key from Streamlit secrets when it is not already in the environment.
    if ([string]::IsNullOrWhiteSpace($env:API_FOOTBALL_KEY)) {
        if (-not (Test-Path -LiteralPath $secretsFile)) {
            throw "Clé API absente : variable API_FOOTBALL_KEY non définie et fichier .streamlit\secrets.toml introuvable."
        }

        $apiKey = & $pythonExe -c "import sys, tomllib; from pathlib import Path; data = tomllib.loads(Path(sys.argv[1]).read_text(encoding='utf-8')); print(data.get('api', {}).get('API_FOOTBALL_KEY', data.get('API_FOOTBALL_KEY', '')))" $secretsFile
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($apiKey -join '').Trim())) {
            throw "Impossible de lire API_FOOTBALL_KEY depuis .streamlit\secrets.toml. Vérifie le format TOML et la version Python (3.11+)."
        }
        $env:API_FOOTBALL_KEY = ($apiKey -join '').Trim()
    }

    "Clé API chargée depuis l'environnement ou secrets.toml." | Add-Content -LiteralPath $logFile
    & $pythonExe $syncScript *>> $logFile
    $exitCode = $LASTEXITCODE
    "Code de sortie : $exitCode" | Add-Content -LiteralPath $logFile
    "Fin : $(Get-Date -Format o)" | Add-Content -LiteralPath $logFile
    Get-Content -LiteralPath $logFile
    if ($exitCode -ne 0) {
        throw "La synchronisation a échoué (code $exitCode). Consulte le journal : $logFile"
    }
}
catch {
    $_ | Out-String | Add-Content -LiteralPath $logFile
    Write-Error "Synchronisation interrompue. Journal : $logFile"
    exit 1
}
finally {
    Pop-Location
}
