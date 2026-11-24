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

$Target = [IO.Path]::GetFullPath($Target).TrimEnd('\')
$recordPath = Join-Path $Target $Record
if ((Is-Link $Target) -or -not (Test-Path -LiteralPath $recordPath)) { throw "$Target is not an S2I Hub install: nothing removed." }
$record = [IO.File]::ReadAllText($recordPath) | ConvertFrom-Json
if ($record.product -ne $Product) { throw "$recordPath is not an S2I Hub install record: nothing removed." }

# ---- closed first ----
$app = Join-Path $Target "app"
$stop = Join-Path $app "software\hub\stop.ps1"
function Running { @(Get-Process | Where-Object { Inside $_.Path $Target }) }
# only a Hub running from this install: stop.ps1 closes the Hub on its port, whichever folder it runs from
if ((Running) -and (Test-Path -LiteralPath $stop)) { & powershell -NoProfile -ExecutionPolicy Bypass -File $stop -Quiet }
$deadline = (Get-Date).AddSeconds(30)
while ((Running) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
if (Running) { throw "S2I Hub is still running from $Target. Close it (Close S2I Hub), then remove it again: nothing removed." }

# ---- the shortcuts it made, while they still point into it ----
$shell = New-Object -ComObject WScript.Shell
$kept = @()
foreach ($path in @($record.shortcuts)) {
    if (-not $path -or -not (Test-Path -LiteralPath $path)) { continue }
    $link = $shell.CreateShortcut($path)
    if ((Inside $link.TargetPath $Target) -or $link.Arguments.IndexOf($Target, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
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
    foreach ($item in $items | Where-Object { -not $_.PSIsContainer }) {
        $name = $item.FullName.Substring((Long $folder).Length + 1) -replace '\\', '/'
        $compiled = $name -match '(^|/)__pycache__/[^/]+\.pyc$'
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { $kept += "$($item.FullName) (a link)"; continue }
        if ($listed.ContainsKey($name) -or $compiled -or ($name -eq "manifest.json" -and $listed.Count)) {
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
