# Sets Sprout up to run quietly in the background every time you log in,
# starts it now, and opens it in Chrome so you can install it as an app.
param(
    [string]$StartupDir = [Environment]::GetFolderPath('Startup'),
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSScriptRoot  # this script is in scripts\, Sprout is one folder up
$server = Join-Path $here 'server.py'
$url = 'http://127.0.0.1:8765'

Write-Host ''
Write-Host '  Setting up Sprout...' -ForegroundColor Magenta
Write-Host ''

$pythonw = Get-Command pythonw -ErrorAction SilentlyContinue
if (-not $pythonw) {
    Write-Host '  Python is not installed yet (or "Add to PATH" was not ticked).' -ForegroundColor Yellow
    Write-Host '  1. Go to python.org/downloads and install Python.'
    Write-Host '  2. On the first screen, tick "Add python.exe to PATH".'
    Write-Host '  3. Then double-click install-sprout.bat again.'
    exit 1
}

# 1. Start automatically at login (a shortcut in the Windows Startup folder)
$lnkPath = Join-Path $StartupDir 'Sprout.lnk'
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($lnkPath)
$lnk.TargetPath = $pythonw.Source
$lnk.Arguments = '"' + $server + '"'
$lnk.WorkingDirectory = $here
$lnk.WindowStyle = 7
$lnk.Description = 'Sprout job tracker (runs in the background)'
$lnk.Save()
Write-Host '  [ok] Sprout will start by itself when you log in.' -ForegroundColor Green

# 2. Start it now, hidden
Start-Process -FilePath $pythonw.Source -ArgumentList ('"' + $server + '"') -WorkingDirectory $here -WindowStyle Hidden
$ready = $false
for ($i = 0; $i -lt 20; $i++) {
    try { Invoke-WebRequest "$url/api/inbox" -UseBasicParsing -TimeoutSec 1 | Out-Null; $ready = $true; break }
    catch { Start-Sleep -Milliseconds 500 }
}
if (-not $ready) {
    Write-Host '  Sprout did not start. Try double-clicking start-sprout.bat.' -ForegroundColor Yellow
    exit 1
}
Write-Host '  [ok] Sprout is running.' -ForegroundColor Green

# 3. Open it in Chrome (or the default browser)
if (-not $NoBrowser) {
    try { Start-Process chrome $url } catch { Start-Process $url }
    Write-Host ''
    Write-Host '  Last step, in Chrome:' -ForegroundColor Magenta
    Write-Host '  Click the little "Install" icon at the right end of the address bar'
    Write-Host '  (or the three-dot menu > Cast, save and share > Install page as app).'
    Write-Host '  Sprout then gets its own icon in your Start menu and taskbar.'
}
Write-Host ''
