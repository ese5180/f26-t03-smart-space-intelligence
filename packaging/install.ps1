# Installs S2I Hub from this folder, for this Windows user, without administrator rights:
#   the program in %LOCALAPPDATA%\Programs\S2I Hub\app, the version before it kept beside it as app.previous;
#   "S2I Hub" and "Close S2I Hub" on the desktop and in the Start menu, and S2I Hub started at sign-in, with no window,
#   unless -NoAutostart. The Hub's data stays in %USERPROFILE%\.s2i\hub, untouched by installing, upgrading or removing.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 [-Target <folder>] [-NoAutostart] [-NoShortcuts]
#                                                        [-ManifestSha256 <the digest published with the download>]
#
# What it holds to (reviews P2S to P2V): the package is exactly what its manifest lists, every file by SHA-256; the
# copy is made beside the installed one and checked whole before it takes its place; only a folder that is empty or
# holds an S2I Hub install record is installed into, never through a link; a file of an old copy is the install's only
# while it is as that copy's manifest lists it, by size and SHA-256, or one the program itself makes, and anything else
# stops the install before it changes anything; and the install record says what is the install's, for uninstall.ps1.
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA "Programs\S2I Hub"),
    [switch]$NoAutostart,
    [switch]$NoShortcuts,   # no shortcuts and no start at sign-in: an install to try out, or for a script
    [string]$ManifestSha256,
    [switch]$Preview        # take a package built as a preview, with something missing
)

$ErrorActionPreference = "Stop"
$Product = "S2I Hub"
$Format = 2
$Record = "install.json"
$Required = @("software/hub/app.py", "software/hub/stop.ps1", "runtime/hub/python.exe", "runtime/hub/pythonw.exe",
              "install.ps1", "uninstall.ps1")
$here = (Resolve-Path -LiteralPath $PSScriptRoot).Path

function Say([string]$text) { Write-Output $text }
# Paths past 260 characters, as a long user name and the models' own folders can make, by their \\?\ form: Windows
# PowerShell 5.1's own commands took such files for missing.
function Long([string]$path) { if ($path.StartsWith('\\?\')) { return $path } return '\\?\' + $path }
function Short([string]$path) { if ($path.StartsWith('\\?\')) { return $path.Substring(4) } return $path }

function Sha256-Of([string]$path) {
    $stream = [IO.File]::OpenRead((Long $path))
    try { return (([Security.Cryptography.SHA256]::Create().ComputeHash($stream)) | ForEach-Object { $_.ToString("x2") }) -join "" }
    finally { $stream.Dispose() }
}

function Is-Link([string]$path) {
    $item = Get-Item -LiteralPath (Long $path) -Force -ErrorAction SilentlyContinue
    return $item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

function No-Links-On([string]$path) {
    # the folder and every folder above it that is there: installing through a link writes somewhere else
    $at = $path
    while ($at) {
        if ((Test-Path -LiteralPath $at) -and (Is-Link $at)) { throw "$at is a link (junction or symbolic link): S2I Hub is not installed through one." }
        $up = Split-Path $at
        if ($up -eq $at) { break }
        $at = $up
    }
}

function Walk([string]$root) {
    # Everything under root, a level at a time, never into a link: Windows PowerShell 5.1's recursive listing went into
    # junctions, so what it listed was not always under root (review P2V). Each entry: its name from root with forward
    # slashes, its full path, whether a folder, its size, and whether a link (not gone into).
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

function Files-Under([string]$root) {
    # every file, by its name from root with forward slashes; a link anywhere in it is refused
    $names = @{}
    foreach ($entry in Walk $root) {
        if ($entry.link) { throw "$(Short $entry.path) is a link: not part of S2I Hub." }
        if (-not $entry.dir) { $names[$entry.name] = $entry.bytes }
    }
    return $names
}

function Read-Manifest([string]$path) {
    $text = [IO.File]::ReadAllText($path)
    try { $made = $text | ConvertFrom-Json } catch { throw "manifest.json cannot be read: download S2I Hub again." }
    if ($made.product -ne $Product -or $made.format -ne $Format -or $made.files -isnot [Management.Automation.PSCustomObject] -or -not $made.commit) {
        throw "manifest.json is not an S2I Hub package's: download S2I Hub again."
    }
    if ($made.preview -and -not $Preview) {
        throw "This is a preview build of S2I Hub ($(@($made.lacks) -join '; ') missing); install it with -Preview only to try it out."
    }
    $entries = [ordered]@{}
    foreach ($entry in $made.files.PSObject.Properties) {
        $name = $entry.Name
        # a name inside the package: relative, forward slashes, no empty, '.' or '..' part, no drive or stream
        if ($name -notmatch '^[^/\\:*?"<>|]+(/[^/\\:*?"<>|]+)*$' -or ($name -split '/' | Where-Object { $_ -in @('.', '..') -or $_.Trim() -ne $_ })) {
            throw "manifest.json lists a file outside the package ($name): download S2I Hub again."
        }
        $full = [IO.Path]::GetFullPath((Join-Path $here ($name -replace '/', '\')))
        if (-not $full.StartsWith($here + '\', [StringComparison]::OrdinalIgnoreCase)) { throw "manifest.json lists $name outside the package." }
        if ($name -ieq "manifest.json") { throw "manifest.json lists itself." }
        $bytes, $sha = $entry.Value.bytes, [string]$entry.Value.sha256
        if ($bytes -isnot [int] -and $bytes -isnot [long] -or $bytes -lt 0 -or $sha -notmatch '^[0-9a-f]{64}$') {
            throw "manifest.json has no size and SHA-256 for ${name}: download S2I Hub again."
        }
        $entries[$name] = @{ bytes = [long]$bytes; sha256 = $sha }
    }
    foreach ($name in $Required) { if (-not $entries.Contains($name)) { throw "manifest.json does not list ${name}: download S2I Hub again." } }
    if ($made.voice) { foreach ($name in @("runtime/voice/python.exe")) { if (-not $entries.Contains($name)) { throw "manifest.json does not list ${name}." } } }
    if ($made.llm) {
        # the language model it brings: its server and its model, both listed (llamaserver.py)
        foreach ($name in @($made.llm.server, $made.llm.model)) { if (-not $name -or -not $entries.Contains($name)) { throw "manifest.json does not list the language model's ${name}." } }
    }
    return @{ made = $made; files = $entries }
}

function Check-Whole([string]$root, $files, [string]$what) {
    # exactly the files listed, each its size and SHA-256: what is not, is named
    $there = Files-Under $root
    $bad = @()
    foreach ($name in $there.Keys) { if ($name -ne "manifest.json" -and -not $files.Contains($name)) { $bad += "not part of it: $name" } }
    $count = 0
    foreach ($name in $files.Keys) {
        $count++
        if ($count % 2000 -eq 0) { Say ("  {0} of {1} files" -f $count, $files.Count) }
        if (-not $there.ContainsKey($name)) { $bad += "missing: $name"; continue }
        if ($there[$name] -ne $files[$name].bytes) { $bad += "wrong size: $name"; continue }
        if ((Sha256-Of (Join-Path $root ($name -replace '/', '\'))) -ne $files[$name].sha256) { $bad += "damaged: $name" }
    }
    if ($bad) { throw ("$what is not whole:`n" + (($bad | Select-Object -First 10) -join "`n")) }
}

function Is-Made($entry) {
    # What the program writes into its own copy as it runs, and nothing that only looks like it (review P2V): Python's
    # compiled files, which begin with Python's own mark, and the model cache's lock files and its marks for files a
    # model does not have, which are empty.
    if ($entry.name -match '(^|/)__pycache__/[^/]+\.pyc$' -and $entry.bytes -ge 16) {
        $stream = [IO.File]::OpenRead($entry.path)
        try { $head = New-Object byte[] 4; [void]$stream.Read($head, 0, 4) } finally { $stream.Dispose() }
        return $head[2] -eq 13 -and $head[3] -eq 10
    }
    return $entry.bytes -eq 0 -and ($entry.name -match '^models/voice/hf/\.locks/.+\.lock$' -or
                                    $entry.name -match '^models/voice/hf/models--[^/]+/\.no_exist/')
}

function Copy-Listing([string]$folder) {
    # a copy's own manifest, by name: size and SHA-256 of each file it lists; $null when it has none that can be read
    $listing = Join-Path $folder "manifest.json"
    if (-not (Test-Path -LiteralPath $listing)) { return $null }
    try { $made = [IO.File]::ReadAllText($listing) | ConvertFrom-Json } catch { return $null }
    if ($made.product -ne $Product -or $made.files -isnot [Management.Automation.PSCustomObject]) { return $null }
    $entries = @{}
    foreach ($entry in $made.files.PSObject.Properties) { $entries[$entry.Name] = @{ bytes = [long]$entry.Value.bytes; sha256 = [string]$entry.Value.sha256 } }
    return $entries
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

function Write-Record($record) {
    # whole or not at all: written beside it, then put in its place
    $tmp = "$recordPath.tmp"
    [IO.File]::WriteAllText($tmp, ($record | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding $false))
    Move-Item -LiteralPath $tmp -Destination $recordPath -Force
}

function Sort-Copy([string]$folder, $Staged, [string]$Source) {
    # What in an old copy is the install's: each file as its own manifest lists it, by size and SHA-256, or one the
    # program made. Anything else, a file someone put there or one changed since, is theirs (review P2V).
    $result = @{ ours = @(); theirs = @(); links = @() }
    if (-not (Test-Path -LiteralPath $folder)) { return $result }
    if (Is-Link $folder) { $result.links += "(the folder itself)"; return $result }
    # its links first, before anything in it is read: a manifest read through a link is another's (review P2W)
    $entries = @(Walk $folder)
    $result.links = @($entries | Where-Object { $_.link } | ForEach-Object { $_.name })
    if ($result.links) { return $result }
    $listed = Copy-Listing $folder
    $listing = Join-Path $folder "manifest.json"
    $listingSha = if ($Staged -and $listed) { Sha256-Of $listing } else { "" }
    foreach ($entry in $entries) {
        if ($entry.dir) { continue }
        if ($entry.name -eq "manifest.json" -and $listed) { $result.ours += $entry; continue }
        $item = if ($listed) { $listed[$entry.name] } else { $null }
        if ($item -and $item.bytes -eq $entry.bytes -and (Sha256-Of $entry.path) -eq $item.sha256) { $result.ours += $entry }
        elseif (Is-Made $entry) { $result.ours += $entry }
        elseif (Is-Staged $entry $listed $listingSha $Staged $Source) { $result.ours += $entry }   # a copy an install began
        else { $result.theirs += $(if ($item) { "$($entry.name) (changed since it was installed)" } else { $entry.name }) }
    }
    if (-not $listed -and $result.theirs) { $result.unlisted = $true }
    return $result
}

function Remove-Ours([string]$folder, $sorted) {
    # the files found the install's, then the folders left empty: nothing else is touched
    if (-not (Test-Path -LiteralPath $folder)) { return }
    if ($sorted.theirs -or $sorted.links) { throw "$folder holds what is not S2I Hub's; it is kept as it is." }
    foreach ($entry in $sorted.ours) { [IO.File]::Delete($entry.path) }
    $dirs = @(Walk $folder | Where-Object { $_.dir -and -not $_.link } | Sort-Object { $_.path.Length } -Descending)
    foreach ($dir in $dirs) {
        if (-not [IO.Directory]::EnumerateFileSystemEntries($dir.path).GetEnumerator().MoveNext()) { [IO.Directory]::Delete($dir.path) }
    }
    if ([IO.Directory]::EnumerateFileSystemEntries((Long $folder)).GetEnumerator().MoveNext()) {
        throw "$folder still holds files that are not part of S2I Hub; they are kept. Move them elsewhere, then install again."
    }
    [IO.Directory]::Delete((Long $folder))
}

function Is-Full([string]$path) {
    # a whole path, as Windows takes it whatever the current folder and drive: C:\..., or \\server\share\... (review
    # P2X: IsPathRooted takes C:relative and \relative too, which depend on where the Hub was started)
    return [bool]($path -match '^[A-Za-z]:[\\/]' -or $path -match '^[\\/]{2}[^\\/?.][^\\/]*[\\/][^\\/]+')
}
function Runs-From([string]$folder) {
    @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($folder + '\', [StringComparison]::OrdinalIgnoreCase) })
}

function Stop-Ours([string]$folder) {
    # The Hub running from this copy, by its own process: the port it listens on and the data folder on its command
    # line, for stop.ps1, which closes the Hub on a port and its data folder whichever copy it runs from (review P2U).
    # A data folder given relative to where it was started cannot be told from here (review P2V). Not known for sure:
    # the user closes it.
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
    $listed = Copy-Listing $folder
    $asMade = $listed -and $listed["software/hub/stop.ps1"] -and (Test-Path -LiteralPath $stop) -and
              (Sha256-Of $stop) -eq $listed["software/hub/stop.ps1"].sha256
    if ($hubs.Count -ne 1 -or $ports.Count -ne 1 -or -not $asMade -or -not (Is-Full $data)) {
        throw "S2I Hub is running from $folder and which one it is cannot be told for sure. Close it (Close S2I Hub), then install again."
    }
    Say "Closing the S2I Hub that is running from $folder (port $($ports[0]))"
    & powershell -NoProfile -ExecutionPolicy Bypass -File $stop -Quiet -Port $ports[0] -DataDir $data
    $deadline = (Get-Date).AddSeconds(30)
    while ((Runs-From $folder) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    if (Runs-From $folder) { throw "S2I Hub is still running from $folder. Close it (Close S2I Hub), then install again." }
}

function Shortcut([string]$path, [string]$target, [string]$arguments, [string]$folder, [string]$icon, [string]$about) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $link.TargetPath = $target
    $link.Arguments = $arguments
    $link.WorkingDirectory = $folder
    $link.IconLocation = $icon
    $link.Description = $about
    $link.Save()
    return [pscustomobject]@{ path = $path; target = $link.TargetPath; arguments = $link.Arguments }
}

function Is-Ours($recorded, [string]$path) {
    # a shortcut at path that this install made and that is still as it made it
    if (-not (Test-Path -LiteralPath $path)) { return $false }
    $entry = @($recorded | Where-Object { $_ -and $_.path -eq $path }) | Select-Object -First 1
    if (-not $entry) { return $false }
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    return $link.TargetPath -eq $entry.target -and $link.Arguments -eq $entry.arguments
}

# ---- the package ----
$package = Read-Manifest (Join-Path $here "manifest.json")
$made = $package.made
if ($ManifestSha256 -and (Sha256-Of (Join-Path $here "manifest.json")) -ne $ManifestSha256.Trim().ToLower()) {
    throw "manifest.json is not the one published with S2I Hub: download it again."
}
Say "S2I Hub $($made.commit.Substring(0, 8)), built $($made.built): $([math]::Round($made.bytes / 1GB, 2)) GB"
if (-not [Environment]::Is64BitOperatingSystem) { throw "S2I Hub needs 64-bit Windows." }

# ---- where it goes ----
$Target = [IO.Path]::GetFullPath($Target).TrimEnd('\')
if ($Target -eq [IO.Path]::GetPathRoot($Target).TrimEnd('\')) { throw "$Target is a whole drive: choose a folder." }
if ($Target.StartsWith($here + '\', [StringComparison]::OrdinalIgnoreCase) -or $here.StartsWith($Target + '\', [StringComparison]::OrdinalIgnoreCase) -or $Target -ieq $here) {
    throw "$Target and the package folder are one inside the other: choose another with -Target."
}
No-Links-On $Target
# Every file's whole path within what Windows takes without long paths, unless they are turned on: a folder chosen deep
# enough left the voice's Python unable to open its own files past 259 characters, and the voice did not start (the
# online setup's try-out, 11/25: a 260-character path under transformers)
$longest = ($package.files.Keys | Measure-Object -Property Length -Maximum).Maximum
$longPaths = (Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction SilentlyContinue).LongPathsEnabled -eq 1
$room = 259 - "\app\".Length - $longest
if (-not $longPaths -and $Target.Length -gt $room) {
    throw "$Target is too long a path ($($Target.Length) characters): its deepest file would pass Windows' 260. Choose a folder whose path has at most $room characters."
}
$recordPath = Join-Path $Target $Record
$record = $null
if (Test-Path -LiteralPath $Target) {
    if (Test-Path -LiteralPath $recordPath) {
        $record = [IO.File]::ReadAllText($recordPath) | ConvertFrom-Json
        if ($record.product -ne $Product) { throw "$recordPath is not an S2I Hub install record: nothing changed." }
    } elseif (Get-ChildItem -LiteralPath $Target -Force | Select-Object -First 1) {
        throw "$Target has other things in it and no S2I Hub install record: choose an empty folder with -Target."
    }
}
$drive = Split-Path -Qualifier $Target
$free = (Get-PSDrive -Name $drive.TrimEnd(':')).Free
$app = Join-Path $Target "app"
$previous = Join-Path $Target "app.previous"
$room = $made.bytes * 1.05
if ($free -lt $room) { throw ("Not enough room on {0}: {1:N1} GB free, {2:N1} GB needed." -f $drive, ($free / 1GB), ($room / 1GB)) }

Say "Checking this folder (every file)"
Check-Whole $here $package.files "This copy of S2I Hub"

# ---- the copies already there: anything in app.previous that is not S2I Hub's stops the install before it changes
# anything; a copy an install began and did not finish (.incoming, .incoming-<id>) is removed when all of it is the
# install's, and otherwise kept as it is, and this copy goes to a folder of its own (review P3F) ----
Say "Checking the copies already there"
$previousSorted = Sort-Copy $previous
$kept = @($previousSorted.theirs | ForEach-Object { "app.previous\$($_ -replace '/', '\')" }) +
        @($previousSorted.links | ForEach-Object { "app.previous\$($_ -replace '/', '\') (a link)" })
if ($kept) {
    throw ("These files in $Target are not part of S2I Hub as it installed them, and installing would remove the folder they are in. " +
           "Move them elsewhere, then install again; nothing was changed:`n" + (($kept | Select-Object -First 10) -join "`n"))
}
$stagedBefore = if ($record) { $record.staging } else { $null }
$sourceHere = Staged-Source $here $stagedBefore
$begun = @()   # those that go: each wholly the install's
$leftBegun = @()   # those kept as they are
# only the folder the record says a copy was begun in is the install's to tidy: one of that name that no install record
# names (a copy someone keeps there) is left as it is, whatever is in it (review P3G)
$recordedFolder = if (Test-Path -LiteralPath $Target) { Recorded-Folder $stagedBefore $Target } else { "" }
if (Test-Path -LiteralPath $Target) {
    foreach ($folder in @(Get-ChildItem -LiteralPath $Target -Force | Where-Object { $_.Name -eq ".incoming" -or $_.Name -like ".incoming-*" })) {
        if ($folder.Name -ne $recordedFolder) {
            $leftBegun += $folder.Name
            Say "$($folder.FullName) is kept as it is: no install record names it as a copy S2I Hub began."
            continue
        }
        $sorted = Sort-Copy $folder.FullName $stagedBefore $sourceHere
        if ($sorted.theirs -or $sorted.links) {
            $leftBegun += $folder.Name
            $why = @($sorted.theirs | Select-Object -First 5 | ForEach-Object { "  $($folder.Name)\$($_ -replace '/', '\')" }) +
                   @($sorted.links | Select-Object -First 5 | ForEach-Object { "  $($folder.Name)\$($_ -replace '/', '\') (a link)" })
            Say ("$($folder.FullName) is kept as it is: not all in it can be told to be S2I Hub's. It can be deleted once " +
                 "nothing in it is wanted.`n" + ($why -join "`n"))
        } else {
            $begun += [pscustomobject]@{ path = $folder.FullName; sorted = $sorted }
        }
    }
}
if ((Test-Path -LiteralPath $app) -and (Is-Link $app)) { throw "$app is a link (junction or symbolic link): nothing was changed." }
$appLinks = if (Test-Path -LiteralPath $app) { @(Walk $app | Where-Object { $_.link }) } else { @() }
if ($appLinks) { throw "$app holds a link ($($appLinks[0].name)): nothing was changed." }

# ---- the copy, beside the installed one: its manifest first, so a copy that stops part way can be told ----
New-Item -ItemType Directory -Force -Path $Target | Out-Null
if (-not $record) {
    # the folder is the install's from now on
    $record = [pscustomobject]@{ product = $Product; format = $Format; commit = $null; shortcuts = @() }
    Write-Record $record
}
foreach ($one in $begun) { Remove-Ours $one.path $one.sorted }
# what is copied, said in the record before the first file: a copy that stops part way is known for the install's by
# it, and by nothing else (review P3D)
$listingHere = Join-Path $here "manifest.json"
$staging = [pscustomobject]@{
    id = [guid]::NewGuid().ToString("N").Substring(0, 16)   # this install's own: its half files are named by it (review P3E)
    manifest_sha256 = (Sha256-Of $listingHere); manifest_bytes = (Get-Item -LiteralPath $listingHere).Length; began = (Get-Date).ToString("s") }
# .incoming, or with anything at all of that name there still (a folder kept, a file), a folder of this install's own;
# named in the record, as the one to tidy (review P3H: a file named .incoming stopped the install)
$incoming = Join-Path $Target ".incoming"
if (Test-Path -LiteralPath $incoming) { $incoming = Join-Path $Target ".incoming-$($staging.id)" }
$staging | Add-Member -NotePropertyName folder -NotePropertyValue (Split-Path -Leaf $incoming)
$record | Add-Member -Force -NotePropertyName staging -NotePropertyValue $staging
Write-Record $record
Say "Copying to $incoming"
foreach ($name in @("manifest.json") + @($package.files.Keys)) {
    # each under a name of its own till it is whole, then given its name: a copy that stops part way leaves no half
    # file under a listed name for the next install to take for someone's (review P3C)
    $to = Join-Path $incoming ($name -replace '/', '\')
    $part = "$to.s2i-partial-$($staging.id)"
    [IO.Directory]::CreateDirectory((Long (Split-Path $to))) | Out-Null
    # written from the start on, never made its full size first (as a file copy may be): a half file is the start of
    # the package's file, which the next install can tell byte for byte (review P3E)
    $from = [IO.File]::OpenRead((Long (Join-Path $here ($name -replace '/', '\'))))
    try {
        $into = New-Object IO.FileStream((Long $part), [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None, 1MB)
        try { $from.CopyTo($into, 4MB) } finally { $into.Dispose() }
    } finally { $from.Dispose() }
    if ([IO.File]::Exists((Long $to))) { [IO.File]::Delete((Long $to)) }
    [IO.File]::Move((Long $part), (Long $to))
}
Say "Checking the copy (every file)"
Check-Whole $incoming $package.files "The copy in $incoming"

# ---- the switch ----
Stop-Ours $app
Stop-Ours $previous
Remove-Ours $previous $previousSorted
if (Test-Path -LiteralPath $app) { [IO.Directory]::Move((Long $app), (Long $previous)) }
try {
    [IO.Directory]::Move((Long $incoming), (Long $app))
} catch {
    if (-not (Test-Path -LiteralPath $app) -and (Test-Path -LiteralPath $previous)) { [IO.Directory]::Move((Long $previous), (Long $app)) }
    throw "The new copy could not take the old one's place, which is back as it was: $($_.Exception.Message)"
}
# the old copy is kept whole as app.previous, whatever is in it; the next install checks it file by file
Copy-Item -LiteralPath (Join-Path $app "uninstall.ps1") -Destination (Join-Path $Target "uninstall.ps1") -Force

# ---- shortcuts, each kept in the record ----
$hub = Join-Path $app "software\hub"
$pythonw = Join-Path $app "runtime\hub\pythonw.exe"
$icon = Join-Path $hub "icon.ico"
$run = '"{0}" --gateway auto --simulate --images "{1}" --radar-images "{2}"' -f (Join-Path $hub "app.py"),
    (Join-Path $app "firmware\releases"), (Join-Path $app "firmware\radar")
if ($made.voice) {
    $run += ' --voice-python "{0}" --voice-models "{1}"' -f (Join-Path $app "runtime\voice\python.exe"), (Join-Path $app "models\voice")
} else {
    $run += " --no-voice"
}
if ($made.llm) {
    $run += ' --llm-server "{0}" --llm-model-file "{1}"' -f (Join-Path $app ($made.llm.server -replace '/', '\')), (Join-Path $app ($made.llm.model -replace '/', '\'))
}
$powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$close = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f (Join-Path $hub "stop.ps1")
# Each made only where there is none, or where the one there is this install's as it made it: a shortcut of the same
# name that is somebody else's is left as it is (review P2U). The record keeps what each points at.
$recorded = @($record.shortcuts | Where-Object { $_ -and $_.path })
$links = @()
function Place([string]$path, [string]$target, [string]$arguments, [string]$folder, [string]$about) {
    if ((Test-Path -LiteralPath $path) -and -not (Is-Ours $recorded $path)) {
        Say "$path is there already and is not this install's: it is left as it is."
        return
    }
    $script:links += Shortcut $path $target $arguments $folder $icon $about
}
$menuMade = [bool]$record.menu_made
if (-not $NoShortcuts) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "S2I Hub"
    if (-not (Test-Path -LiteralPath $menu)) {
        New-Item -ItemType Directory -Path $menu | Out-Null
        $menuMade = $true   # the Start menu folder is the install's only if it made it (review P2V)
    }
    foreach ($folder in @($desktop, $menu)) {
        Place (Join-Path $folder "S2I Hub.lnk") $pythonw $run $hub "Open S2I Hub, starting it if it is not running"
        Place (Join-Path $folder "Close S2I Hub.lnk") $powershell $close $hub "Close S2I Hub and everything it runs"
    }
    Place (Join-Path $menu "Uninstall S2I Hub.lnk") $powershell ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f (Join-Path $Target "uninstall.ps1")) $env:TEMP "Remove S2I Hub; its data stays"
    $startup = Join-Path ([Environment]::GetFolderPath("Startup")) "S2I Hub.lnk"
    if ($NoAutostart) {
        if (Is-Ours $recorded $startup) { Remove-Item -LiteralPath $startup }
    } else {
        # at sign-in the Hub starts with no window: the page opens from the desktop shortcut (review P2S)
        Place $startup $pythonw "$run --background" $hub "Start S2I Hub at sign-in"
    }
}
# what was made now, and what was made before and is still there as it was made
$keptLinks = @($recorded | Where-Object { $p = $_.path; -not ($links | Where-Object { $_.path -eq $p }) -and (Is-Ours $recorded $p) })
$record = [pscustomobject]@{
    product = $Product; format = $Format; commit = $made.commit; installed = (Get-Date).ToString("s")
    previous = $(if (Test-Path -LiteralPath $previous) { [IO.File]::ReadAllText((Join-Path $previous "manifest.json")) | ConvertFrom-Json | ForEach-Object commit } else { $null })
    shortcuts = @($links + $keptLinks); menu_made = $menuMade
}
Write-Record $record   # and with it the copy is no longer one under way

if ($NoShortcuts) { Say "S2I Hub is installed in $app, with no shortcuts." }
else { Say "S2I Hub is installed. Open it from the desktop." }
