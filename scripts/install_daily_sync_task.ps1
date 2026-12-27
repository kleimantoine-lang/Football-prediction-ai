param(
    [string]$TaskName = "FootballPredictionAI-DailySync",
    [string]$StartTime = "06:15"
)

$ErrorActionPreference = "Stop"

try {
    $parsedTime = [TimeSpan]::ParseExact($StartTime, "hh\:mm", [Globalization.CultureInfo]::InvariantCulture)
}
catch {
    throw "Heure invalide : indique HH:mm, par exemple -StartTime '06:15'."
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $projectRoot "scripts\run_daily_sync.ps1"

if (-not (Test-Path -LiteralPath $runner)) {
    throw "Script d'exécution introuvable : $runner"
}

$powerShellExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
if (-not (Test-Path -LiteralPath $powerShellExe)) {
    throw "Windows PowerShell introuvable : $powerShellExe"
}
$arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$runner`""

$action = New-ScheduledTaskAction -Execute $powerShellExe -Argument $arguments -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.Add($parsedTime))
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 10)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "Synchronise les calendriers et scores API-Football dans PostgreSQL local." -Force | Out-Null

Write-Host "Tâche '$TaskName' enregistrée : tous les jours à $StartTime (heure locale)." -ForegroundColor Green
Write-Host "Elle s'exécute lorsque cette session Windows est ouverte."
Write-Host "Les appels API-Football utilisent le quota partagé et la clé API_FOOTBALL_KEY."
Write-Host "Pour tester maintenant : Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Journaux : $env:LOCALAPPDATA\FootballPredictionAI\logs"
