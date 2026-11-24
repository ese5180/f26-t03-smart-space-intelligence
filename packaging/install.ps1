# Installs S2I Hub from this folder, for this Windows user, without administrator rights:
#   the program in %LOCALAPPDATA%\Programs\S2I Hub\app, the version before it kept beside it as app.previous;
#   "S2I Hub" and "Close S2I Hub" on the desktop and in the Start menu, and S2I Hub started at sign-in, with no window,
#   unless -NoAutostart. The Hub's data stays in %USERPROFILE%\.s2i\hub, untouched by installing, upgrading or removing.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 [-Target <folder>] [-NoAutostart] [-NoShortcuts]
#                                                        [-ManifestSha256 <the digest published with the download>]
#
# What it holds to (review P2S): the package is exactly what its manifest lists, every file by SHA-256; the copy is
# made beside the installed one and checked whole before it takes its place; only a folder that is empty or holds an
# S2I Hub install record is installed into, never through a link; and the install record says what is the install's,
# for uninstall.ps1 to remove that and nothing else.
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
$Ours = @("app", "app.previous", ".incoming", $Record, "uninstall.ps1")   # what an install puts in its folder
$Required = @("software/hub/app.py", "software/hub/stop.ps1", "runtime/hub/python.exe", "runtime/hub/pythonw.exe",
              "install.ps1", "uninstall.ps1")
$here = (Resolve-Path -LiteralPath $PSScriptRoot).Path

function Say([string]$text) { Write-Output $text }
# Paths past 260 characters, as a long user name and the models' own folders can make, by their \\?\ form: Windows
# PowerShell 5.1's own commands took such files for missing.
function Long([string]$path) { if ($path.StartsWith('\\?\')) { return $path } return '\\?\' + $path }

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

function Files-Under([string]$root) {
    # every file, by its name from root with forward slashes; a link anywhere in it is refused
    $names = @{}
    foreach ($item in Get-ChildItem -LiteralPath (Long $root) -Recurse -Force) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "$($item.FullName) is a link: not part of S2I Hub." }
        if (-not $item.PSIsContainer) { $names[$item.FullName.Substring((Long $root).Length + 1) -replace '\\', '/'] = $item.Length }
    }
    return $names
}

function Read-Manifest([string]$path) {
    $text = [IO.File]::ReadAllText($path)
    try { $made = $text | ConvertFrom-Json } catch { throw "manifest.json cannot be read: download S2I Hub again." }
    if ($made.product -ne $Product -or $made.format -ne $Format -or $made.files -isnot [psobject] -or -not $made.commit) {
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
    if ($made.voice) { foreach ($name in @("runtime/voice/python.exe")) { if (-not $entries.Contains($name)) { throw "manifest.json does not list $name." } } }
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

function Is-Made([string]$name) {
    # what the program writes into its own copy as it runs: Python's compiled files, and the Hugging Face cache's
    # locks and its marks for files a model does not have
    return $name -match '(^|/)__pycache__/[^/]+\.pyc$' -or $name -match '^models/voice/hf/\.locks/' -or
           $name -match '^models/voice/hf/models--[^/]+/\.no_exist/'
}

function Listed-In([string]$folder, $fallback) {
    # the names a copy's own manifest lists, or the fallback's (a copy that stopped before its manifest was written)
    $listing = Join-Path $folder "manifest.json"
    if (Test-Path -LiteralPath $listing) {
        try {
            $made = [IO.File]::ReadAllText($listing) | ConvertFrom-Json
            if ($made.product -eq $Product) {
                $names = @{}
                foreach ($entry in $made.files.PSObject.Properties) { $names[$entry.Name] = $true }
                $names["manifest.json"] = $true
                return $names
            }
        } catch { }
    }
    $names = @{ "manifest.json" = $true }
    if ($fallback) { foreach ($name in $fallback.Keys) { $names[$name] = $true } }
    return $names
}

function Strays([string]$folder, $listed) {
    # the files in a copy that are neither listed nor made by the program: somebody's, and kept (review P2U)
    if (-not (Test-Path -LiteralPath $folder)) { return @() }
    return @((Files-Under $folder).Keys | Where-Object { -not $listed.ContainsKey($_) -and -not (Is-Made $_) } | Sort-Object)
}

function Remove-Ours([string]$folder, $listed) {
    # a copy this install made (.incoming, app.previous): its listed and made files, then its folders once empty. A
    # copy with anything else in it was refused before anything changed (Strays); one left now stops the install.
    if (-not (Test-Path -LiteralPath $folder)) { return }
    $items = @(Get-ChildItem -LiteralPath (Long $folder) -Recurse -Force)
    foreach ($item in $items) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "$($item.FullName) is a link: not part of S2I Hub." }
    }
    foreach ($item in $items | Where-Object { -not $_.PSIsContainer }) {
        $name = $item.FullName.Substring((Long $folder).Length + 1) -replace '\\', '/'
        if ($listed.ContainsKey($name) -or (Is-Made $name)) { [IO.File]::Delete($item.FullName) }
    }
    foreach ($dir in $items | Where-Object { $_.PSIsContainer } | Sort-Object { $_.FullName.Length } -Descending) {
        if (-not [IO.Directory]::EnumerateFileSystemEntries($dir.FullName).GetEnumerator().MoveNext()) { [IO.Directory]::Delete($dir.FullName) }
    }
    if ([IO.Directory]::EnumerateFileSystemEntries((Long $folder)).GetEnumerator().MoveNext()) {
        throw "$folder still holds files that are not part of S2I Hub; they are kept. Move them elsewhere, then install again."
    }
    [IO.Directory]::Delete((Long $folder))
}

function Runs-From([string]$folder) {
    @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($folder + '\', [StringComparison]::OrdinalIgnoreCase) })
}

function Stop-Ours([string]$folder) {
    # The Hub running from this copy, by its own process: the port it listens on and the data folder on its command
    # line, for stop.ps1, which closes the Hub on a port and its data folder whichever copy it runs from (review P2U).
    # Not known for sure: the user closes it.
    $ours = Runs-From $folder
    if (-not $ours) { return }
    $ids = @($ours | ForEach-Object Id)
    $hubs = @(Get-CimInstance Win32_Process | Where-Object { $ids -contains $_.ProcessId -and $_.CommandLine -match '-m s2i_hub(\s|$)' })
    $ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
               Where-Object { $hubs.Count -eq 1 -and $_.OwningProcess -eq $hubs[0].ProcessId } | ForEach-Object LocalPort | Select-Object -Unique)
    $stop = Join-Path $folder "software\hub\stop.ps1"
    if ($hubs.Count -ne 1 -or $ports.Count -ne 1 -or -not (Test-Path -LiteralPath $stop)) {
        throw "S2I Hub is running from $folder and which one it is cannot be told for sure. Close it (Close S2I Hub), then install again."
    }
    $line = $hubs[0].CommandLine
    $data = if ($line -match '--data-dir[= ]+"([^"]+)"') { $Matches[1] } elseif ($line -match '--data-dir[= ]+(\S+)') { $Matches[1] } else { Join-Path $env:USERPROFILE ".s2i\hub" }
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
$incoming = Join-Path $Target ".incoming"
$room = $made.bytes * 1.05
if (Test-Path -LiteralPath $previous) { $room -= ((Files-Under $previous).Values | Measure-Object -Sum).Sum }
if ($free -lt $room) { throw ("Not enough room on {0}: {1:N1} GB free, {2:N1} GB needed." -f $drive, ($free / 1GB), ($room / 1GB)) }

Say "Checking this folder (every file)"
Check-Whole $here $package.files "This copy of S2I Hub"

# ---- the copies already there: anything in them that is not S2I Hub's stops the install before it changes anything ----
$previousListed = Listed-In $previous $null
$incomingListed = Listed-In $incoming $package.files
$kept = @(Strays $previous $previousListed | ForEach-Object { "app.previous\$($_ -replace '/', '\')" }) +
        @(Strays $incoming $incomingListed | ForEach-Object { ".incoming\$($_ -replace '/', '\')" })
if ($kept) {
    throw ("These files in $Target are not part of S2I Hub, and installing would remove the folder they are in. " +
           "Move them elsewhere, then install again; nothing was changed:`n" + (($kept | Select-Object -First 10) -join "`n"))
}
$appStrays = @(Strays $app (Listed-In $app $null))
if ($appStrays) { Say "$($appStrays.Count) files in $app are not part of S2I Hub; they stay, in app.previous." }

# ---- the copy, beside the installed one ----
New-Item -ItemType Directory -Force -Path $Target | Out-Null
if (-not $record) {
    # the folder is the install's from now on
    $record = [pscustomobject]@{ product = $Product; format = $Format; commit = $null; shortcuts = @() }
    [IO.File]::WriteAllText($recordPath, ($record | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding $false))
}
Remove-Ours $incoming $incomingListed
Say "Copying to $incoming"
foreach ($name in @($package.files.Keys) + @("manifest.json")) {
    $to = Join-Path $incoming ($name -replace '/', '\')
    [IO.Directory]::CreateDirectory((Long (Split-Path $to))) | Out-Null
    [IO.File]::Copy((Long (Join-Path $here ($name -replace '/', '\'))), (Long $to), $true)
}
Say "Checking the copy (every file)"
Check-Whole $incoming $package.files "The copy in $incoming"

# ---- the switch ----
Stop-Ours $app
Stop-Ours $previous
Remove-Ours $previous $previousListed
if (Test-Path -LiteralPath $app) { [IO.Directory]::Move((Long $app), (Long $previous)) }
try {
    [IO.Directory]::Move((Long $incoming), (Long $app))
} catch {
    if (-not (Test-Path -LiteralPath $app) -and (Test-Path -LiteralPath $previous)) { [IO.Directory]::Move((Long $previous), (Long $app)) }
    throw "The new copy could not take the old one's place, which is back as it was: $($_.Exception.Message)"
}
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
if (-not $NoShortcuts) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "S2I Hub"
    New-Item -ItemType Directory -Force -Path $menu | Out-Null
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
    shortcuts = @($links + $keptLinks)
}
$tmp = "$recordPath.tmp"
[IO.File]::WriteAllText($tmp, ($record | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding $false))
Move-Item -LiteralPath $tmp -Destination $recordPath -Force

if ($NoShortcuts) { Say "S2I Hub is installed in $app, with no shortcuts." }
else { Say "S2I Hub is installed. Open it from the desktop." }
