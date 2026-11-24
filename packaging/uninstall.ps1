# Removes S2I Hub: closes it, removes the shortcuts its install made and the files of its program copies, and leaves
# everything else. Its data in %USERPROFILE%\.s2i\hub (rooms, settings, what it has learnt, the timeline and the
# recordings) stays, for a later install to take up.
#
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-Target <folder>]
#
# Only what is the install's is removed (reviews P2S to P2V): a shortcut only while it is as the install made it, what
# it points at and its arguments; a file of a program copy only while it is as that copy's manifest lists it, by size
# and SHA-256, or one the program itself makes; a folder only once it is empty; the Start menu folder only if the install
# made it. A copy with a link in it is left whole. What is left is said, and the record stays until the program is
# gone, so that running this again finishes the job.
param([string]$Target = $PSScriptRoot)

$ErrorActionPreference = "Stop"
$Product = "S2I Hub"
$Record = "install.json"
Set-Location -LiteralPath $env:TEMP   # not inside the folder being removed
[Environment]::CurrentDirectory = $env:TEMP

function Say([string]$text) { Write-Output $text }
function Long([string]$path) { if ($path.StartsWith('\\?\')) { return $path } return '\\?\' + $path }
function Short([string]$path) { if ($path.StartsWith('\\?\')) { return $path.Substring(4) } return $path }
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
function Sha256-Of([string]$path) {
    $stream = [IO.File]::OpenRead((Long $path))
    try { return (([Security.Cryptography.SHA256]::Create().ComputeHash($stream)) | ForEach-Object { $_.ToString("x2") }) -join "" }
    finally { $stream.Dispose() }
}
function Walk([string]$root) {
    # everything under root, a level at a time, never into a link (as install.ps1 has it)
    $found = New-Object System.Collections.Generic.List[object]
    $folders = New-Object System.Collections.Generic.Queue[string]
    $folders.Enqueue((Long $root))
    $base = (Long $root).Length + 1
    while ($folders.Count) {
        $folder = $folders.Dequeue()
        foreach ($info in (New-Object IO.DirectoryInfo $folder).EnumerateFileSystemInfos()) {
            $link = [bool]($info.Attributes -band [IO.FileAttributes]::ReparsePoint)
            $dir = [bool]($info.Attributes -band [IO.FileAttributes]::Directory)
            $rel = $info.FullName.Substring($base) -replace '\\', '/'
            $found.Add([pscustomobject]@{ name = $rel; path = $info.FullName; dir = $dir
                                          bytes = $(if ($dir) { 0 } else { $info.Length }); link = $link })
            if ($dir -and -not $link) { $folders.Enqueue($info.FullName) }
        }
    }
    return $found
}
function Is-Made($entry) {
    # what the program writes into its own copy as it runs, and nothing that only looks like it (as install.ps1 has it)
    if ($entry.name -match '(^|/)__pycache__/[^/]+\.pyc$' -and $entry.bytes -ge 16) {
        $stream = [IO.File]::OpenRead($entry.path)
        try { $head = New-Object byte[] 4; [void]$stream.Read($head, 0, 4) } finally { $stream.Dispose() }
        return $head[2] -eq 13 -and $head[3] -eq 10
    }
    return $entry.bytes -eq 0 -and ($entry.name -match '^models/voice/hf/\.locks/.+\.lock$' -or
                                    $entry.name -match '^models/voice/hf/models--[^/]+/\.no_exist/')
}
function Is-Full([string]$path) {
    # a whole path, as Windows takes it whatever the current folder and drive: C:\..., or \\server\share\... (review
    # P2X: IsPathRooted takes C:relative and \relative too, which depend on where the Hub was started)
    return [bool]($path -match '^[A-Za-z]:[\\/]' -or $path -match '^[\\/]{2}[^\\/?.][^\\/]*[\\/][^\\/]+')
}
function Runs-From([string]$folder) {
    @(Get-Process | Where-Object { Inside $_.Path $folder })
}
function Stop-Ours([string]$folder) {
    # the Hub running from this copy, by its own process, its port and its absolute data folder (as install.ps1 has it)
    $ours = Runs-From $folder
    if (-not $ours) { return }
    $ids = @($ours | ForEach-Object Id)
    $hubs = @(Get-CimInstance Win32_Process | Where-Object { $ids -contains $_.ProcessId -and $_.CommandLine -match '-m s2i_hub(\s|$)' })
    $ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
               Where-Object { $hubs.Count -eq 1 -and $_.OwningProcess -eq $hubs[0].ProcessId } | ForEach-Object LocalPort | Select-Object -Unique)
    $stop = Join-Path $folder "software\hub\stop.ps1"
    $data = $null
    if ($hubs.Count -eq 1) {
        $line = $hubs[0].CommandLine
        $data = if ($line -match '--data-dir[= ]+"([^"]+)"') { $Matches[1] } elseif ($line -match '--data-dir[= ]+(\S+)') { $Matches[1] } else { Join-Path $env:USERPROFILE ".s2i\hub" }
    }
    # its stop script only as the copy's manifest lists it: one changed since is not run (review P2W)
    $asMade = $false
    try {
        $made = [IO.File]::ReadAllText((Join-Path $folder "manifest.json")) | ConvertFrom-Json
        $entry = $made.files.'software/hub/stop.ps1'
        $asMade = $made.product -eq $Product -and $entry -and (Test-Path -LiteralPath $stop) -and (Sha256-Of $stop) -eq [string]$entry.sha256
    } catch { $asMade = $false }
    if ($hubs.Count -ne 1 -or $ports.Count -ne 1 -or -not $asMade -or -not (Is-Full $data)) {
        throw "S2I Hub is running from $folder and which one it is cannot be told for sure. Close it (Close S2I Hub), then remove it again: nothing removed."
    }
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

function Recorded-Folder($staged, [string]$target) {
    # the folder the record names a copy as begun in, when it is one an install makes: one name of its own right under
    # the install's folder (.incoming, or .incoming-<16 hex>), and a plain folder there now; "" otherwise, and then
    # nothing of it is touched (review P3H: a file of that name was taken for the folder, and a record could name any)
    if (-not $staged -or -not $staged.folder) { return "" }
    $name = [string]$staged.folder
    if ($name -notmatch '^\.incoming(-[0-9a-f]{16})?$') { return "" }
    # one with an id of its own is that very record's: the install names it by the id it records (review P3I)
    if ($name -ne ".incoming" -and $name -ne ".incoming-$([string]$staged.id)") { return "" }
    $path = Join-Path $target $name
    if (-not (Test-Path -LiteralPath $path -PathType Container)) { return "" }
    if (Is-Link $path) { return "" }
    return $name
}

# ---- before anything is stopped, read or removed: which copies hold a link, and are left whole (review P2V) ----
$kept = @()
$copies = @()
$whole = @()   # the copies left whole for a link: nothing in them is run, read or removed
# a copy an install began is removed only when the record names its folder: another of that name, a copy someone keeps
# there, is left as it is (review P3G)
$recordedFolder = Recorded-Folder $record.staging $Target
$begunCopies = @(if ($recordedFolder) { $recordedFolder })
if ($record.staging -and $record.staging.folder -and -not $recordedFolder) {
    $kept += "$($record.staging.folder) (named in the install record, but not a folder an install makes here: left as it is)"
}
foreach ($other in @(Get-ChildItem -LiteralPath $Target -Force | Where-Object {
        ($_.Name -eq ".incoming" -or $_.Name -like ".incoming-*") -and $_.Name -ne $recordedFolder })) {
    $kept += "$($other.FullName) (no install record names it: kept as it is)"
}
foreach ($copy in $begunCopies + @("app", "app.previous")) {   # the copy begun first: told by app's (P3E, P3F)
    $folder = Join-Path $Target $copy
    if (-not (Test-Path -LiteralPath $folder)) { continue }
    if (Is-Link $folder) { $kept += "$folder (a link: not followed)"; $whole += $folder; continue }
    $entries = @(Walk $folder)
    $linked = @($entries | Where-Object { $_.link })
    if ($linked) { $kept += "$folder (holds a link, $($linked[0].name): nothing in it removed)"; $whole += $folder; continue }
    $copies += [pscustomobject]@{ name = $copy; folder = $folder; entries = $entries }
}

# ---- closed first: a copy found whole by its own stop script; one left whole for a link is not run (review P2W) ----
foreach ($folder in $whole) {
    if (Runs-From $folder) {
        throw "S2I Hub is running from $folder, which holds a link and is left whole, so its stop script is not run. Close it yourself (Close S2I Hub), then remove S2I Hub again: nothing removed."
    }
}
foreach ($copy in @($copies | Where-Object { $begunCopies -notcontains $_.name })) { Stop-Ours $copy.folder }
if (Runs-From $Target) { throw "Something is still running from $Target. Close it, then remove S2I Hub again: nothing removed." }

# ---- the shortcuts it made, while they are as it made them ----
$shell = New-Object -ComObject WScript.Shell
foreach ($entry in @($record.shortcuts)) {
    if ($entry -is [string]) {
        # recorded before what each pointed at was kept: it cannot be told to be as it was made, so it stays (review P2V)
        if ($entry -and (Test-Path -LiteralPath $entry)) { $kept += "$entry (made by an earlier install; remove it yourself if it is S2I Hub's)" }
        continue
    }
    $path = $entry.path
    if (-not $path -or -not (Test-Path -LiteralPath $path)) { continue }
    $link = $shell.CreateShortcut($path)
    if ($link.TargetPath -eq $entry.target -and $link.Arguments -eq $entry.arguments) {
        Remove-Item -LiteralPath $path
    } else {
        $kept += "$path (points elsewhere now)"
    }
}
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) "S2I Hub"
if ($record.menu_made -and (Test-Path -LiteralPath $menu) -and -not (Is-Link $menu) -and
    -not (Get-ChildItem -LiteralPath $menu -Force | Select-Object -First 1)) {
    Remove-Item -LiteralPath $menu   # only the folder the install made, and only empty
}

function Sha256-Start([string]$path, [long]$bytes) {
    # the SHA-256 of a file's first bytes, or "" when it has fewer
    $stream = [IO.File]::OpenRead((Long $path))
    try {
        if ($stream.Length -lt $bytes) { return "" }
        $sha = [Security.Cryptography.SHA256]::Create()
        $buffer = New-Object byte[] (4MB)
        $left = $bytes
        while ($left -gt 0) {
            $read = $stream.Read($buffer, 0, [int][Math]::Min([long]$buffer.Length, $left))
            if ($read -le 0) { return "" }
            [void]$sha.TransformBlock($buffer, 0, $read, $null, 0)
            $left -= $read
        }
        [void]$sha.TransformFinalBlock($buffer, 0, 0)
        return ($sha.Hash | ForEach-Object { $_.ToString("x2") }) -join ""
    } finally { $stream.Dispose() }
}

function Is-Staged($entry, $listed, [string]$listingSha, $staged, [string]$source) {
    # A copy into .incoming that an install began and did not finish, as the install record says: under the name and
    # the id that install gave its half files, of the manifest it began with or of a file that very manifest lists, and
    # no larger than it is to be; and where that package is here to compare with (source), the start of its file byte
    # for byte. Review P3D: a suffix alone took anyone's file of that name for the install's; P3E: so did a name and a
    # length, whatever was in it.
    if (-not $staged -or -not $staged.id) { return $false }
    $match = [regex]::Match($entry.name, '^(.+)\.s2i-partial-([0-9a-f]+)$')
    if (-not $match.Success -or $match.Groups[2].Value -ne [string]$staged.id) { return $false }
    $name = $match.Groups[1].Value
    if ($name -eq "manifest.json") {
        if ($entry.bytes -gt [long]$staged.manifest_bytes) { return $false }
    } else {
        if (-not $listed -or $listingSha -ne [string]$staged.manifest_sha256) { return $false }
        $item = $listed[$name]
        if (-not $item -or $entry.bytes -gt $item.bytes) { return $false }
    }
    # with nothing to tell it by, it is kept (review P3F: name, id and length alone took a half file changed since for
    # the install's); and what it is told by is first found whole, as its manifest has it, and a plain file
    if (-not $source) { return $false }
    $whole = Join-Path $source ($name -replace '/', '\')
    if (-not [IO.File]::Exists((Long $whole))) { return $false }
    if ([IO.File]::GetAttributes((Long $whole)) -band [IO.FileAttributes]::ReparsePoint) { return $false }
    if ($name -ne "manifest.json") {
        if ((New-Object IO.FileInfo (Long $whole)).Length -ne $item.bytes -or (Sha256-Of $whole) -ne $item.sha256) { return $false }
    }
    return (Sha256-Of $entry.path) -eq (Sha256-Start $whole $entry.bytes)
}

function Staged-Source([string]$folder, $staged) {
    # a folder holding the very package a copy under way was of, to compare its half files with; "" when there is none
    if (-not $staged -or -not (Test-Path -LiteralPath $folder)) { return "" }
    $listing = Join-Path $folder "manifest.json"
    if ([IO.File]::Exists((Long $listing)) -and (Sha256-Of $listing) -eq [string]$staged.manifest_sha256) { return $folder }
    return ""
}

# ---- each program copy: the files as its manifest lists them, and what the program made there ----
foreach ($copy in $copies) {
    $listed = @{}
    $listing = Join-Path $copy.folder "manifest.json"
    if (Test-Path -LiteralPath $listing) {
        try {
            $made = [IO.File]::ReadAllText($listing) | ConvertFrom-Json
            if ($made.product -eq $Product) {
                foreach ($item in $made.files.PSObject.Properties) { $listed[$item.Name] = @{ bytes = [long]$item.Value.bytes; sha256 = [string]$item.Value.sha256 } }
            }
        } catch { }
    }
    $staged = if ($begunCopies -contains $copy.name) { $record.staging } else { $null }
    # app tells half files by only as the copy this uninstall goes through, not one left whole for a link (review P3G)
    $appCopy = @($copies | Where-Object { $_.name -eq "app" })
    $source = if ($staged -and $appCopy) { Staged-Source $appCopy[0].folder $staged } else { "" }
    $listingSha = if ($staged -and $listed.Count) { Sha256-Of $listing } else { "" }
    foreach ($entry in $copy.entries | Where-Object { -not $_.dir }) {
        $item = $listed[$entry.name]
        $ours = ($item -and $item.bytes -eq $entry.bytes -and (Sha256-Of $entry.path) -eq $item.sha256) -or (Is-Made $entry) -or
                ($entry.name -eq "manifest.json" -and $listed.Count) -or
                (Is-Staged $entry $(if ($listed.Count) { $listed } else { $null }) $listingSha $staged $source)   # a copy an install began (P3C-P3E)
        if ($ours -and $entry.name -ne "manifest.json") {
            [IO.File]::Delete($entry.path)
        } elseif (-not $ours) {
            $kept += "$(Short $entry.path)$(if ($item) { ' (changed since it was installed)' })"
        }
    }
    # its manifest last, once nothing it lists is left, then the folders left empty, deepest first
    $left = @(Walk $copy.folder | Where-Object { -not $_.dir -and $_.name -ne "manifest.json" })
    if (-not $left -and (Test-Path -LiteralPath $listing)) { [IO.File]::Delete((Long $listing)) }
    foreach ($dir in @(Walk $copy.folder | Where-Object { $_.dir -and -not $_.link } | Sort-Object { $_.path.Length } -Descending)) {
        if (-not [IO.Directory]::EnumerateFileSystemEntries($dir.path).GetEnumerator().MoveNext()) { [IO.Directory]::Delete($dir.path) }
    }
    if (-not [IO.Directory]::EnumerateFileSystemEntries((Long $copy.folder)).GetEnumerator().MoveNext()) { [IO.Directory]::Delete((Long $copy.folder)) }
}

# ---- the record and this script, once the program is gone ----
$left = @("app", "app.previous") + $begunCopies | Where-Object { Test-Path -LiteralPath (Join-Path $Target $_) }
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
