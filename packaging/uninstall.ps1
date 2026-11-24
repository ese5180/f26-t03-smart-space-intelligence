# Removes S2I Hub: closes it, removes the shortcuts its install made and the files of its program copies, and leaves
# everything else. Its data in %USERPROFILE%\.s2i\hub (rooms, settings, what it has learnt, the timeline and the
# recordings) stays, for a later install to take up.
#
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-Target <folder>]
#
# Only what the install record and each copy's manifest name is removed (review P2S): a shortcut only if it still
# points into this install, a file of app or app.previous only if that copy's manifest lists it (or Python compiled it
# there), and a folder only once it is empty. What is left is said, and the record stays until the program is gone,
# so that running this again finishes the job.
param([string]$Target = $PSScriptRoot)

$ErrorActionPreference = "Stop"
$Product = "S2I Hub"
$Record = "install.json"
Set-Location -LiteralPath $env:TEMP   # not inside the folder being removed
[Environment]::CurrentDirectory = $env:TEMP

function Say([string]$text) { Write-Output $text }
function Long([string]$path) { if ($path.StartsWith('\\?\')) { return $path } return '\\?\' + $path }
function Is-Link([string]$path) {
    $item = Get-Item -LiteralPath (Long $path) -Force -ErrorAction SilentlyContinue
    return $item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
}
function Inside([string]$path, [string]$folder) {
    $path -and ([IO.Path]::GetFullPath($path)).StartsWith($folder + '\', [StringComparison]::OrdinalIgnoreCase)
}
function No-Links-On([string]$path) {
    # the folder and every folder above it that is there: removing through a link removes somewhere else (review P2U)
    $at = $path
    while ($at) {
        if ((Test-Path -LiteralPath $at) -and (Is-Link $at)) { throw "$at is a link (junction or symbolic link): nothing removed." }
        $up = Split-Path $at
        if ($up -eq $at) { break }
        $at = $up
    }
}
function Is-Made([string]$name) {
    # what the program writes into its own copy as it runs (as install.ps1 has it)
    return $name -match '(^|/)__pycache__/[^/]+\.pyc$' -or $name -match '^models/voice/hf/\.locks/' -or
           $name -match '^models/voice/hf/models--[^/]+/\.no_exist/'
}
function Runs-From([string]$folder) {
    @(Get-Process | Where-Object { Inside $_.Path $folder })
}
function Stop-Ours([string]$folder) {
    # the Hub running from this copy, by its own process, its port and its data folder (as install.ps1 has it)
    $ours = Runs-From $folder
    if (-not $ours) { return }
    $ids = @($ours | ForEach-Object Id)
    $hubs = @(Get-CimInstance Win32_Process | Where-Object { $ids -contains $_.ProcessId -and $_.CommandLine -match '-m s2i_hub(\s|$)' })
    $ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
               Where-Object { $hubs.Count -eq 1 -and $_.OwningProcess -eq $hubs[0].ProcessId } | ForEach-Object LocalPort | Select-Object -Unique)
    $stop = Join-Path $folder "software\hub\stop.ps1"
    if ($hubs.Count -ne 1 -or $ports.Count -ne 1 -or -not (Test-Path -LiteralPath $stop)) {
        throw "S2I Hub is running from $folder and which one it is cannot be told for sure. Close it (Close S2I Hub), then remove it again: nothing removed."
    }
    $line = $hubs[0].CommandLine
    $data = if ($line -match '--data-dir[= ]+"([^"]+)"') { $Matches[1] } elseif ($line -match '--data-dir[= ]+(\S+)') { $Matches[1] } else { Join-Path $env:USERPROFILE ".s2i\hub" }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $stop -Quiet -Port $ports[0] -DataDir $data
    $deadline = (Get-Date).AddSeconds(30)
    while ((Runs-From $folder) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    if (Runs-From $folder) { throw "S2I Hub is still running from $folder. Close it (Close S2I Hub), then remove it again: nothing removed." }
}

$Target = [IO.Path]::GetFullPath($Target).TrimEnd('\')
$recordPath = Join-Path $Target $Record
No-Links-On $Target
if (-not (Test-Path -LiteralPath $recordPath)) { throw "$Target is not an S2I Hub install: nothing removed." }
$record = [IO.File]::ReadAllText($recordPath) | ConvertFrom-Json
if ($record.product -ne $Product) { throw "$recordPath is not an S2I Hub install record: nothing removed." }

# ---- closed first ----
Stop-Ours (Join-Path $Target "app")
Stop-Ours (Join-Path $Target "app.previous")
if (Runs-From $Target) { throw "Something is still running from $Target. Close it, then remove S2I Hub again: nothing removed." }

# ---- the shortcuts it made, while they still point into it ----
$shell = New-Object -ComObject WScript.Shell
$kept = @()
foreach ($entry in @($record.shortcuts)) {
    # only while it is as this install made it: what it points at and its arguments, as the record has them (review P2U)
    $path = if ($entry -is [string]) { $entry } else { $entry.path }
    if (-not $path -or -not (Test-Path -LiteralPath $path)) { continue }
    $link = $shell.CreateShortcut($path)
    $same = if ($entry -is [string]) { Inside $link.TargetPath $Target } else { $link.TargetPath -eq $entry.target -and $link.Arguments -eq $entry.arguments }
    if ($same) {
        Remove-Item -LiteralPath $path
    } else {
        $kept += "$path (points elsewhere now)"
    }
}
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) "S2I Hub"
if ((Test-Path -LiteralPath $menu) -and -not (Get-ChildItem -LiteralPath $menu -Force | Select-Object -First 1)) {
    Remove-Item -LiteralPath $menu
}

# ---- each program copy: the files its manifest lists, and what Python compiled beside them ----
foreach ($copy in @("app", "app.previous", ".incoming")) {
    $folder = Join-Path $Target $copy
    if (-not (Test-Path -LiteralPath $folder)) { continue }
    if (Is-Link $folder) { $kept += "$folder (a link: not followed)"; continue }
    $listing = Join-Path $folder "manifest.json"
    $listed = @{}
    if (Test-Path -LiteralPath $listing) {
        $made = [IO.File]::ReadAllText($listing) | ConvertFrom-Json
        if ($made.product -eq $Product) { foreach ($entry in $made.files.PSObject.Properties) { $listed[$entry.Name] = $true } }
    }
    $items = @(Get-ChildItem -LiteralPath (Long $folder) -Recurse -Force)
    $linked = @($items | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })
    if ($linked) {
        # a link in it: the listing may have gone through it to somewhere else, so nothing in this copy is removed
        $kept += "$folder (holds a link, $($linked[0].FullName.Substring(4)): nothing in it removed)"
        continue
    }
    foreach ($item in $items | Where-Object { -not $_.PSIsContainer }) {
        $name = $item.FullName.Substring((Long $folder).Length + 1) -replace '\\', '/'
        if ($listed.ContainsKey($name) -or (Is-Made $name) -or ($name -eq "manifest.json" -and $listed.Count)) {
            [IO.File]::Delete($item.FullName)
        } else {
            $kept += $item.FullName.Substring(4)
        }
    }
    # folders, deepest first, once empty; a link to a folder is left as it is
    foreach ($dir in $items | Where-Object { $_.PSIsContainer } | Sort-Object { $_.FullName.Length } -Descending) {
        if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { $kept += "$($dir.FullName.Substring(4)) (a link)"; continue }
        if (-not [IO.Directory]::EnumerateFileSystemEntries($dir.FullName).GetEnumerator().MoveNext()) { [IO.Directory]::Delete($dir.FullName) }
    }
    if (-not [IO.Directory]::EnumerateFileSystemEntries((Long $folder)).GetEnumerator().MoveNext()) { [IO.Directory]::Delete((Long $folder)) }
}

# ---- the record and this script, once the program is gone ----
$left = @("app", "app.previous", ".incoming") | Where-Object { Test-Path -LiteralPath (Join-Path $Target $_) }
$unknown = @($kept | Where-Object { $_ -notmatch '\(points elsewhere now\)$' })
if (-not $left) {
    Remove-Item -LiteralPath $recordPath
    $self = Join-Path $Target "uninstall.ps1"
    if (Test-Path -LiteralPath $self) { Remove-Item -LiteralPath $self }
    if (-not (Get-ChildItem -LiteralPath $Target -Force | Select-Object -First 1)) { Remove-Item -LiteralPath $Target }
}
$data = Join-Path $env:USERPROFILE ".s2i\hub"
if (Test-Path -LiteralPath $Target) {
    Say "S2I Hub is removed, but $Target still holds what was not part of it:"
    $kept | Select-Object -First 20 | ForEach-Object { Say "  $_" }
    if ($left) {
        Say "Its install record stays, so that running this again finishes removing it."
        exit 1
    }
} else {
    if ($kept) { Say "Kept: $($kept -join '; ')" }
    Say "S2I Hub is removed. Its data stays in $data."
}
