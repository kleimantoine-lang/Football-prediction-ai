param(
    [switch]$DryRun,
    [switch]$Apply
)

if ($DryRun -and $Apply) {
    throw "Choisis -DryRun ou -Apply, pas les deux."
}

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$syncScript = Join-Path $projectRoot "scripts\sync_fixtures.py"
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
    "Source : Open-Matchday" | Add-Content -LiteralPath $logFile

    $arguments = @($syncScript)
    if ($Apply) {
        $arguments += "--apply"
        "Mode : synchronisation réelle Open-Matchday." | Add-Content -LiteralPath $logFile
    }
    else {
        "Mode : simulation par défaut, aucune écriture PostgreSQL." | Add-Content -LiteralPath $logFile
    }

    & $pythonExe @arguments *>> $logFile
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
