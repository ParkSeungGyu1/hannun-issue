$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$backupRoot = Join-Path $root "backups"
$keepDays = 14

if (-not (Test-Path $backupRoot)) {
    Write-Host "No backups folder found."
    exit 0
}

$threshold = (Get-Date).AddDays(-$keepDays)
$targets = Get-ChildItem -Path $backupRoot -Directory | Where-Object { $_.LastWriteTime -lt $threshold }

foreach ($target in $targets) {
    Remove-Item -LiteralPath $target.FullName -Recurse -Force
}

Write-Host ("Removed {0} backup folder(s) older than {1} days." -f $targets.Count, $keepDays)
