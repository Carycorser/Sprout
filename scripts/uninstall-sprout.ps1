# Stops Sprout and stops it starting at login. Your files (CV, tracker, jobs) are not touched.
param([string]$StartupDir = [Environment]::GetFolderPath('Startup'))
$lnkPath = Join-Path $StartupDir 'Sprout.lnk'
if (Test-Path $lnkPath) { Remove-Item $lnkPath -Force }
$server = Join-Path (Split-Path -Parent $PSScriptRoot) 'server.py'
# Only the Sprout running from this folder, whatever the folder is called.
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$server*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Write-Host ''
Write-Host '  Sprout is stopped and will no longer start at login.' -ForegroundColor Green
Write-Host '  Your files are untouched. To remove the app icon, right-click it and choose Uninstall.'
Write-Host ''
