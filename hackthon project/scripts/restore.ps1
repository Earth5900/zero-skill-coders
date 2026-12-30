param(
    [Parameter(Mandatory=$true)]
    [string]$BackupPath
)

if (-not (Test-Path $BackupPath)) {
    Write-Error "Backup path not found: $BackupPath"
    exit 1
}

$DbSource = Join-Path $BackupPath "smg_checkpost.db"
$VaultSource = Join-Path $BackupPath "vault"

if (Test-Path $DbSource) {
    New-Item -ItemType Directory -Force -Path "instance" | Out-Null
    Copy-Item $DbSource "instance\smg_checkpost.db" -Force
    Write-Host "Restored SQLite database."
}

if (Test-Path $VaultSource) {
    New-Item -ItemType Directory -Force -Path "storage\vault" | Out-Null
    Copy-Item -Recurse -Force "$VaultSource\*" "storage\vault\"
    Write-Host "Restored encrypted evidence vault."
}

Write-Host "Restore complete from: $BackupPath"
