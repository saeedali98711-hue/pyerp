# Download free support tools for PyERP (Windows, single-exe, no install).
# restic 0.20.0  - encrypted deduplicated backups (https://restic.github.io)
# Caddy  v2.11.9 - reverse proxy with automatic HTTPS (https://caddyserver.com)
# rclone v1.76.1 - sync backups to Google Drive / S3 / cloud (https://rclone.org)
# SHA256 values are the official publisher hashes from each GitHub release.
$ErrorActionPreference = "Stop"
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$dl = Join-Path $base "downloads"
New-Item -ItemType Directory -Force -Path $dl | Out-Null

$items = @(
  @{ Url = "https://github.com/restic/restic/releases/download/v0.20.0/restic_0.20.0_windows_amd64.zip"
     File = "restic_0.20.0_windows_amd64.zip"; Sha = "bba9061c3dce081701ab353ec8cb73a78be73b71a538aad560f2d1067602b7fe"
     Exe = "restic_0.20.0_windows_amd64.exe"; Out = "restic.exe" },
  @{ Url = "https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_windows_amd64.zip"
     File = "caddy_2.11.9_windows_amd64.zip"; Sha = "AD93112D335EE687100C4C9F11BCED16CA590377976B7FE7883882B9E797E472"
     Exe = "caddy.exe"; Out = "caddy.exe" },
  @{ Url = "https://github.com/rclone/rclone/releases/download/v1.76.1/rclone-v1.76.1-windows-amd64.zip"
     File = "rclone-v1.76.1-windows-amd64.zip"; Sha = "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8"
     Exe = "rclone.exe"; Out = "rclone.exe" }
)

foreach ($i in $items) {
  $zip = Join-Path $dl $i.File
  $out = Join-Path $base $i.Out
  if (Test-Path -LiteralPath $out) { Write-Host "OK (exists): $($i.Out)"; continue }
  if (-not (Test-Path -LiteralPath $zip)) {
    Write-Host "Downloading $($i.File) ..."
    Invoke-WebRequest -Uri $i.Url -OutFile $zip -UseBasicParsing
  }
  $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
  if ($hash -ne $i.Sha) { throw "SHA256 mismatch for $($i.File): got $hash" }
  Write-Host "SHA256 verified: $($i.File)"
  $tmp = Join-Path $dl ([IO.Path]::GetFileNameWithoutExtension($i.File))
  Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
  $exe = Get-ChildItem -LiteralPath $tmp -Recurse -Filter $i.Exe | Select-Object -First 1
  if (-not $exe) { throw "Exe $($i.Exe) not found inside $($i.File)" }
  Copy-Item -LiteralPath $exe.FullName -Destination $out -Force
  Write-Host "Installed: $($i.Out)"
}
Write-Host "`nDone. Tools are in: $base"
& (Join-Path $base "restic.exe") version
& (Join-Path $base "caddy.exe") version
& (Join-Path $base "rclone.exe") version | Select-Object -First 1
