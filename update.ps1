# Updates Sprout to the latest version from GitHub, then restarts it.
# Easiest: double-click update-sprout.bat, which runs this script.
# Only Sprout's code is downloaded. Your CV, tracker, inbox, notes, job folders, settings,
# key and saved jobs are never in the download and are never touched.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$zipUrl = 'https://github.com/Carycorser/Sprout/archive/refs/heads/main.zip'

# Files that belong to the person, never to the code. Even if one turned up in the download,
# it would be skipped.
$personal = @('master-resume.md', 'applications.csv', 'inbox.md', 'learnings.md', 'canva-layout.md',
              'settings.json', 'collector\config.json', 'collector\secrets.json', 'collector\jobs.db')

$tmp = Join-Path ([IO.Path]::GetTempPath()) ('sprout-update-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    Write-Host 'Downloading the latest Sprout...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    try {
        Invoke-WebRequest $zipUrl -OutFile "$tmp\sprout.zip" -UseBasicParsing
    } catch {
        Write-Host "Couldn't download the update. Check the internet connection and try again."
        exit 1
    }
    Expand-Archive "$tmp\sprout.zip" -DestinationPath "$tmp\x"
    $src = (Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1).FullName
    if (-not $src -or -not (Test-Path "$src\server.py")) {
        Write-Host "The download doesn't look like Sprout. Nothing was changed."
        exit 1
    }

    $changed = @()
    Get-ChildItem $src -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($src.Length + 1)
        if ($personal -contains $rel) { return }
        $dest = Join-Path $here $rel
        if ((Test-Path $dest) -and ((Get-FileHash $dest).Hash -eq (Get-FileHash $_.FullName).Hash)) { return }
        New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
        Copy-Item $_.FullName $dest -Force
        $changed += $rel
    }

    if (-not $changed) {
        Write-Host 'Sprout is already up to date.'
        exit 0
    }
    Write-Host ("Updated {0} file(s):" -f $changed.Count)
    $changed | ForEach-Object { Write-Host "  $_" }
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

# Restart so the new version is used.
& (Join-Path $here 'restart.ps1')
