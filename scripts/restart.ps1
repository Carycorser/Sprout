# Restarts Sprout so it picks up new files (after an update), then opens it.
# Easiest: double-click restart-sprout.bat, which runs this script.
# -NoOpen: don't open the browser (used by the Update button, which reloads the page itself).
param([switch]$NoOpen)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSScriptRoot  # this script is in scripts\, Sprout is one folder up
$server = Join-Path $here 'server.py'
$port = if ($env:SPROUT_PORT) { [int]$env:SPROUT_PORT } else { 8765 }  # SPROUT_PORT: only for testing a second copy
$url = "http://127.0.0.1:$port"

# 1. Stop the Sprout that is running from this folder (and nothing else).
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$server*" }
foreach ($p in $running) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
if ($running) { Write-Host "Stopped Sprout." }

# Wait until the port is free again (up to 5 seconds).
for ($i = 0; $i -lt 20; $i++) {
    if (-not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 250
}

# 2. Start it again, hidden.
$pythonw = Get-Command pythonw -ErrorAction SilentlyContinue
if (-not $pythonw) {
    Write-Host 'Python is not installed, or "Add python.exe to PATH" was not ticked. Install it from python.org/downloads.'
    exit 1
}
Start-Process -FilePath $pythonw.Source -ArgumentList ('"' + $server + '"') -WorkingDirectory $here -WindowStyle Hidden

# 3. Wait until it answers (up to 10 seconds), then open it.
for ($i = 0; $i -lt 40; $i++) {
    try { Invoke-WebRequest "$url/api/inbox" -UseBasicParsing -TimeoutSec 1 | Out-Null; $ok = $true; break } catch { Start-Sleep -Milliseconds 250 }
}
if (-not $ok) {
    Write-Host "Sprout didn't start. Try restarting the computer."
    exit 1
}
Write-Host "Sprout restarted."
if (-not $NoOpen) { Start-Process $url }
