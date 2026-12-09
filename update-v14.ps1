# PyERP v14 auto-update (GitHub release zip)
$ErrorActionPreference = "Stop"
$repo = "https://github.com/saeedali98711-hue/pyerp/archive/refs/heads/main.zip"
$tmp  = Join-Path $env:TEMP "pyerp_update"
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory -Path $tmp | Out-Null
Write-Host "Downloading latest PyERP..."
Invoke-WebRequest -Uri $repo -OutFile "$tmp\pyerp.zip" -UseBasicParsing
Expand-Archive -Path "$tmp\pyerp.zip" -DestinationPath $tmp -Force
$src = Get-ChildItem $tmp -Directory | Select-Object -First 1
Write-Host "Updating files from $($src.Name)..."
Copy-Item -Path "$($src.FullName)\*" -Destination "." -Recurse -Force
Write-Host "Update done. Restart PyERP (install-v14.bat)."