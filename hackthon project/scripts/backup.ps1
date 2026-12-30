param(
    [string]$BackupRoot = "backups"
)

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$Dest = Join-Path $BackupRoot "smg_backup_$Timestamp"
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

if (Test-Path "instance\smg_checkpost.db") {
    Copy-Item "instance\smg_checkpost.db" (Join-Path $Dest "smg_checkpost.db") -Force
    Write-Host "Backed up SQLite database."
}

if (Test-Path "storage\vault") {
    Copy-Item -Recurse "storage\vault" (Join-Path $Dest "vault") -Force
    Write-Host "Backed up encrypted evidence vault."
}

Write-Host "Backup complete: $Dest"
