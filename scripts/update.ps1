# Updates Sprout to the latest version from GitHub, then restarts it.
# Easiest: the Update button in Sprout's Settings, or double-click update-sprout.bat.
# Only Sprout's code is downloaded. Your CV, tracker, inbox, notes, job folders, settings,
# key and saved jobs are never in the download and are never touched.
# -NoOpen: don't open the browser afterwards (the Update button reloads the page itself).
# Progress goes to .update-status.json (read by the Settings page); the installed version to version.json.
param([switch]$NoOpen)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSScriptRoot  # this script is in scripts\, Sprout is one folder up
$repo = 'Carycorser/Sprout'
$statusFile = Join-Path $here '.update-status.json'
$started = (Get-Date).ToString('s')

# Files that belong to the person, never to the code. Even if one turned up in the download,
# it would be skipped. Everything personal lives in my-data\ (skipped as a whole below); the
# names after it are where those files were before my-data\ existed, for copies not yet moved.
$personal = @('master-resume.md', 'applications.csv', 'inbox.md', 'learnings.md', 'canva-layout.md',
              'settings.json', 'linkedin.pdf', 'version.json', '.update-status.json',
              'collector\config.json', 'collector\secrets.json', 'collector\jobs.db', 'collector\skills.local.json')

function Set-Status($state, $message, $files = @()) {
    $o = [ordered]@{ state = $state; started = $started; message = $message; files = @($files) }
    if ($state -ne 'running') { $o.finished = (Get-Date).ToString('s') }
    [IO.File]::WriteAllText($statusFile, ($o | ConvertTo-Json -Compress))
}
function Stop-Update($message) {
    Write-Host $message
    Set-Status 'error' $message
    exit 1
}

if (Test-Path (Join-Path $here '.git')) {
    Stop-Update 'This copy of Sprout is a git checkout: update it with git pull instead.'
}
Set-Status 'running' 'Downloading the latest Sprout...'

$tmp = Join-Path ([IO.Path]::GetTempPath()) ('sprout-update-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    Write-Host 'Downloading the latest Sprout...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    # Ask which version is newest first, so version.json records exactly what was installed.
    $sha = $null; $when = $null
    try {
        $c = Invoke-RestMethod "https://api.github.com/repos/$repo/commits/main" -Headers @{ 'User-Agent' = 'Sprout' } -TimeoutSec 20
        $sha = $c.sha
        $when = ([datetime]$c.commit.committer.date).ToString('yyyy-MM-dd')
    } catch { }
    if ($env:SPROUT_UPDATE_ZIP) {  # testing only: install from a local zip
        Copy-Item $env:SPROUT_UPDATE_ZIP "$tmp\sprout.zip"
        $sha = 'local-test'; $when = (Get-Date).ToString('yyyy-MM-dd')
    } else {
        $zipUrl = if ($sha) { "https://github.com/$repo/archive/$sha.zip" } else { "https://github.com/$repo/archive/refs/heads/main.zip" }
        try {
            Invoke-WebRequest $zipUrl -OutFile "$tmp\sprout.zip" -UseBasicParsing
        } catch {
            Stop-Update "Couldn't download the update. Check the internet connection and try again."
        }
    }
    Expand-Archive "$tmp\sprout.zip" -DestinationPath "$tmp\x"
    $src = (Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1).FullName
    if (-not $src -or -not (Test-Path "$src\server.py")) {
        Stop-Update "The download doesn't look like Sprout. Nothing was changed."
    }

    $changed = @()
    Get-ChildItem $src -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($src.Length + 1)
        if ($personal -contains $rel -or $rel -like 'my-data\*' -or $rel -like 'jobs\*') { return }
        $dest = Join-Path $here $rel
        if ((Test-Path $dest) -and ((Get-FileHash $dest).Hash -eq (Get-FileHash $_.FullName).Hash)) { return }
        New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
        Copy-Item $_.FullName $dest -Force
        $changed += $rel
    }
    if ($sha) {
        [IO.File]::WriteAllText((Join-Path $here 'version.json'), ([ordered]@{ sha = $sha; date = $when } | ConvertTo-Json -Compress))
    }

    if (-not $changed) {
        Write-Host 'Sprout is already up to date.'
        Set-Status 'uptodate' 'Sprout was already up to date.'
        exit 0
    }
    Write-Host ("Updated {0} file(s):" -f $changed.Count)
    $changed | ForEach-Object { Write-Host "  $_" }
    Set-Status 'done' ("Updated {0} file(s)." -f $changed.Count) $changed
} catch {
    Stop-Update "The update failed: $($_.Exception.Message)"
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

# Restart so the new version is used.
& (Join-Path $PSScriptRoot 'restart.ps1') -NoOpen:$NoOpen
