$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backupRoot = Join-Path $root "backups"
$target = Join-Path $backupRoot $timestamp

New-Item -ItemType Directory -Path $target -Force | Out-Null

$files = @(
    "news_alerts_v3.db",
    "news_alerts_v2.db",
    "news_alerts.db"
)

foreach ($file in $files) {
    $source = Join-Path $root $file
    if (Test-Path $source) {
        Copy-Item $source -Destination $target -Force
    }
}

$dirs = @(
    "output\brief_notes",
    "output\content_studio_drafts"
)

foreach ($dir in $dirs) {
    $source = Join-Path $root $dir
    if (Test-Path $source) {
        $name = Split-Path $source -Leaf
        Copy-Item $source -Destination (Join-Path $target $name) -Recurse -Force
    }
}

Write-Host "Backup created at: $target"
