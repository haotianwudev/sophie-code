# Install SOPHIE on Windows from this clone:
#   1. sync the repo's own venv with uv (from uv.lock)
#   2. put a `sophie` launcher on PATH (%USERPROFILE%\.local\bin\sophie.cmd) that runs
#      `uv run --project <repo> sophie`, so the venv re-syncs from the lock on every launch (when another
#      SOPHIE window holds the venv's files the sync is skipped and the installed version starts)
#   3. put a SOPHIE shortcut on the Desktop: Windows Terminal -> sophie in -StartIn
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1 -StartIn F:\workspace
param(
    [string]$StartIn = $env:USERPROFILE,
    [string]$Name = "SOPHIE",
    [switch]$NoShortcut
)
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv is required: https://docs.astral.sh/uv/" -ForegroundColor Red; exit 1
}
uv sync --project $repo --all-extras --quiet

$bin = Join-Path $env:USERPROFILE ".local\bin"
New-Item -ItemType Directory -Force $bin | Out-Null
$launcher = Join-Path $bin "sophie.cmd"
Set-Content -Path $launcher -Encoding ascii -Value @(
    "@echo off",
    "rem SOPHIE: runs in its own uv-managed venv (the repo .venv, synced from uv.lock on each launch).",
    "rem A sync fails while another SOPHIE window holds the venv's files: then start the installed version.",
    "uv sync --project `"$repo`" --all-extras --quiet 2>nul || echo SOPHIE: another window is using her environment, so it was not updated; close the other windows and start again to update.",
    "uv run --project `"$repo`" --all-extras --no-sync --quiet python -m sophie_code %*"
)
if (-not (($env:PATH -split ";") -contains $bin)) {
    Write-Host "Add $bin to PATH to run sophie from any terminal." -ForegroundColor Yellow
}
Write-Host "Launcher: $launcher"
if ($NoShortcut) { exit 0 }

$home_ = if ($env:SOPHIE_HOME) { $env:SOPHIE_HOME } else { Join-Path $env:USERPROFILE "sophie-code-cache" }
New-Item -ItemType Directory -Force $home_ | Out-Null
$icon = Join-Path $home_ "sophie.ico"
Copy-Item (Join-Path $PSScriptRoot "sophie.ico") $icon -Force
$wt = (Get-Command wt.exe -ErrorAction SilentlyContinue).Source
$link = Join-Path ([Environment]::GetFolderPath("Desktop")) "$Name.lnk"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
if ($wt) {
    $s.TargetPath = $wt
    $s.Arguments = "-d `"$StartIn`" --title $Name cmd /c `"$launcher`""
} else {
    $s.TargetPath = "cmd.exe"
    $s.Arguments = "/c `"$launcher`""
}
$s.WorkingDirectory = $StartIn
$s.IconLocation = $icon
$s.Description = "SOPHIE terminal coding agent"
$s.Save()
Write-Host "Shortcut: $link  ->  sophie in $StartIn"
