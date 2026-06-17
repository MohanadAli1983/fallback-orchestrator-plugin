# Telemetry log rotation. Caps each .jsonl at $MaxMB, keeps $KeepDays daily backups.
# Run from a scheduled task: powershell -File log_rotation.ps1 -LogDir <path>

param(
    [Parameter(Mandatory)][string]$LogDir,
    [int]$MaxMB = 10,
    [int]$KeepDays = 30
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $LogDir)) { Write-Host "log dir not found: $LogDir"; exit 0 }

$cap = $MaxMB * 1MB
$today = (Get-Date).ToString("yyyy-MM-dd")

Get-ChildItem -Path $LogDir -Filter "*.jsonl" -File | ForEach-Object {
    if ($_.Length -ge $cap) {
        $rotated = Join-Path $LogDir "$($_.BaseName).$today.jsonl"
        Move-Item -Path $_.FullName -Destination $rotated -Force
        New-Item -ItemType File -Path $_.FullName | Out-Null
        Write-Host "rotated: $($_.Name) -> $(Split-Path $rotated -Leaf)"
    }
}

$cutoff = (Get-Date).AddDays(-$KeepDays)
Get-ChildItem -Path $LogDir -Filter "*.jsonl" -File |
    Where-Object { $_.LastWriteTime -lt $cutoff -and $_.Name -match '\.\d{4}-\d{2}-\d{2}\.jsonl$' } |
    ForEach-Object {
        Remove-Item -Path $_.FullName -Force
        Write-Host "expired: $($_.Name)"
    }
