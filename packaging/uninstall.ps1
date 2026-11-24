# Removes S2I Hub: closes it, removes its shortcuts and its program folder. Its data in %USERPROFILE%\.s2i\hub (rooms,
# settings, what it has learnt, the timeline and the recordings) stays, for a later install to take up.
#
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-Target <folder>]
param([string]$Target = $PSScriptRoot)

$ErrorActionPreference = "Stop"
$Target = (Resolve-Path -LiteralPath $Target).Path
if (-not (Test-Path -LiteralPath (Join-Path $Target "manifest.json")) -or
    -not (Test-Path -LiteralPath (Join-Path $Target "software\hub\app.py"))) {
    throw "$Target is not an S2I Hub install: nothing removed."
}
$stop = Join-Path $Target "software\hub\stop.ps1"
if (Test-Path -LiteralPath $stop) { & powershell -NoProfile -ExecutionPolicy Bypass -File $stop -Quiet }

$menu = Join-Path ([Environment]::GetFolderPath("Programs")) "S2I Hub"
$links = @((Join-Path ([Environment]::GetFolderPath("Desktop")) "S2I Hub.lnk"),
           (Join-Path ([Environment]::GetFolderPath("Desktop")) "Close S2I Hub.lnk"),
           (Join-Path ([Environment]::GetFolderPath("Startup")) "S2I Hub.lnk"))
foreach ($link in $links) { if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link } }
if (Test-Path -LiteralPath $menu) { Remove-Item -LiteralPath $menu -Recurse }

# The program folder, from outside it: this script is in it
$cleanup = Join-Path $env:TEMP "s2i-hub-uninstall.cmd"
Set-Content -LiteralPath $cleanup -Encoding ASCII -Value @(
    "@echo off", "ping -n 3 127.0.0.1 >nul", ('rmdir /s /q "{0}"' -f $Target), 'del "%~f0"')
Start-Process -FilePath $env:ComSpec -ArgumentList "/c", "`"$cleanup`"" -WindowStyle Hidden
Write-Output "S2I Hub is removed. Its data stays in $(Join-Path $env:USERPROFILE '.s2i\hub')."
