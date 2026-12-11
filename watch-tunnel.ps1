# PyERP tunnel watchdog.
# Keeps the cloudflared quick tunnel alive and server_url.txt current.
# If cloudflared dies, it is restarted and the new public URL is written
# to server_url.txt (quick-tunnel URLs change on every tunnel restart).
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$cf = Join-Path $base "cloudflared\cloudflared.exe"
$errLog = Join-Path $base "tunnel.err"
$urlFile = Join-Path $base "server_url.txt"

while ($true) {
    try {
        $running = Get-Process cloudflared -ErrorAction SilentlyContinue
        if (-not $running) {
            Write-Host "$(Get-Date -Format o) cloudflared not running - starting tunnel"
            "" | Out-File -Encoding utf8 $errLog
            Start-Process -FilePath $cf `
                -ArgumentList @("tunnel", "--url", "http://localhost:8069", "--no-autoupdate") `
                -RedirectStandardError $errLog -RedirectStandardOutput (Join-Path $base "tunnel.out") `
                -WindowStyle Hidden
            Start-Sleep -Seconds 8
        }
        if (Test-Path $errLog) {
            $content = Get-Content $errLog -Raw -ErrorAction SilentlyContinue
            if ($content -match "(https://[a-z0-9-]+\.trycloudflare\.com)") {
                $url = $Matches[1]
                $cur = ""
                if (Test-Path $urlFile) { $cur = (Get-Content $urlFile -Raw).Trim() }
                if ($cur -ne $url) {
                    $url | Out-File -Encoding ascii $urlFile
                    Write-Host "$(Get-Date -Format o) tunnel URL -> $url"
                }
            }
        }
    } catch {
        Write-Host "$(Get-Date -Format o) watchdog error: $_"
    }
    Start-Sleep -Seconds 20
}
