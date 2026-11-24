# Installs S2I Hub from this folder, for this Windows user, without administrator rights:
#   the program in %LOCALAPPDATA%\Programs\S2I Hub (replaced as a whole on an upgrade),
#   "S2I Hub" and "Close S2I Hub" on the desktop and in the Start menu, and S2I Hub started at sign-in unless
#   -NoAutostart. The Hub's data stays in %USERPROFILE%\.s2i\hub, untouched by installing, upgrading or removing it.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 [-Target <folder>] [-NoAutostart] [-Quick]
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA "Programs\S2I Hub"),
    [switch]$NoAutostart,
    [switch]$NoShortcuts,   # no shortcuts and no start at sign-in: an install to try out, or for a script
    [switch]$Quick   # check the copy by sizes only, not SHA-256 (a minute instead of several for 11 GB)
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$manifest = Get-Content -LiteralPath (Join-Path $here "manifest.json") -Raw -Encoding UTF8 | ConvertFrom-Json

function Say([string]$text) { Write-Output $text }

# Paths past 260 characters, as a long user name and the models' own folders can make, by their \\?\ form: Windows
# PowerShell 5.1's own commands took such files for missing.
function Long([string]$path) { if ($path.StartsWith('\\?\')) { return $path } return '\\?\' + $path }

function Sha256-Of([string]$path) {
    $stream = [System.IO.File]::OpenRead((Long $path))
    try {
        $sha = [System.Security.Cryptography.SHA256]::Create()
        return (($sha.ComputeHash($stream) | ForEach-Object { $_.ToString("x2") }) -join "")
    } finally { $stream.Dispose() }
}

function Check-Files([string]$root, [bool]$hashes) {
    # every file the manifest lists, as it lists it: what was not, is named
    $bad = @()
    foreach ($entry in $manifest.files.PSObject.Properties) {
        $path = Join-Path $root ($entry.Name -replace '/', '\')
        $info = New-Object System.IO.FileInfo (Long $path)
        if (-not $info.Exists) { $bad += "missing: $($entry.Name)"; continue }
        if ($info.Length -ne $entry.Value.bytes) { $bad += "wrong size: $($entry.Name)"; continue }
        if ($hashes -and $entry.Value.sha256 -and (Sha256-Of $path) -ne $entry.Value.sha256) { $bad += "damaged: $($entry.Name)" }
    }
    return $bad
}

function Shortcut([string]$path, [string]$target, [string]$arguments, [string]$folder, [string]$icon, [string]$about) {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $target
    $link.Arguments = $arguments
    $link.WorkingDirectory = $folder
    $link.IconLocation = $icon
    $link.Description = $about
    $link.Save()
}

Say "S2I Hub $($manifest.commit), built $($manifest.built): $([math]::Round($manifest.bytes / 1GB, 2)) GB"
if ([Environment]::Is64BitOperatingSystem -eq $false) { throw "S2I Hub needs 64-bit Windows." }
$free = (Get-PSDrive -Name (Split-Path -Qualifier $Target).TrimEnd(':')).Free
if ($free -lt $manifest.bytes * 1.1) { throw ("Not enough room on {0}: {1:N1} GB free, {2:N1} GB needed." -f (Split-Path -Qualifier $Target), ($free / 1GB), ($manifest.bytes * 1.1 / 1GB)) }

Say "Checking this folder"
$bad = Check-Files $here (-not $Quick)
if ($bad) { throw ("This copy of S2I Hub is not whole; download it again.`n" + ($bad | Select-Object -First 10 | Out-String)) }

# An S2I Hub already running from the folder being replaced is closed first: its files cannot be replaced under it
$stop = Join-Path $Target "software\hub\stop.ps1"
if (Test-Path -LiteralPath $stop) {
    Say "Closing the S2I Hub that is running"
    & powershell -NoProfile -ExecutionPolicy Bypass -File $stop -Quiet
}

# replaced as a whole: only a folder that is empty or holds an S2I Hub install, never one with anything else in it
if ((Test-Path -LiteralPath $Target) -and (Get-ChildItem -LiteralPath $Target -Force | Select-Object -First 1) -and
    -not (Test-Path -LiteralPath (Join-Path $Target "manifest.json"))) {
    throw "$Target has other things in it, and installing replaces the whole folder. Choose another with -Target."
}
Say "Copying to $Target"
New-Item -ItemType Directory -Force -Path $Target | Out-Null
& robocopy $here $Target /MIR /NFL /NDL /NJH /NJS /NP /R:2 /W:2 | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying failed (robocopy $LASTEXITCODE). Close S2I Hub and try again." }
$bad = Check-Files $Target $false
if ($bad) { throw ("The copy in $Target is not whole.`n" + ($bad | Select-Object -First 10 | Out-String)) }

$hub = Join-Path $Target "software\hub"
$pythonw = Join-Path $Target "runtime\hub\pythonw.exe"
$icon = Join-Path $hub "icon.ico"
$run = '"{0}" --gateway auto --simulate --images "{1}"' -f (Join-Path $hub "app.py"), (Join-Path $Target "firmware\releases")
if ($manifest.voice) {
    $run += ' --voice-python "{0}" --voice-models "{1}"' -f (Join-Path $Target "runtime\voice\python.exe"), (Join-Path $Target "models\voice")
} else {
    $run += " --no-voice"
}
$close = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f (Join-Path $hub "stop.ps1")
$powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
if ($NoShortcuts) {
    Say "S2I Hub is installed in $Target, with no shortcuts."
    return
}
$desktop = [Environment]::GetFolderPath("Desktop")
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) "S2I Hub"
New-Item -ItemType Directory -Force -Path $menu | Out-Null
foreach ($folder in @($desktop, $menu)) {
    Shortcut (Join-Path $folder "S2I Hub.lnk") $pythonw $run $hub $icon "Open S2I Hub, starting it if it is not running"
    Shortcut (Join-Path $folder "Close S2I Hub.lnk") $powershell $close $hub $icon "Close S2I Hub and everything it runs"
}
Shortcut (Join-Path $menu "Uninstall S2I Hub.lnk") $powershell ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f (Join-Path $Target "uninstall.ps1")) $Target $icon "Remove S2I Hub; its data stays"
$startup = Join-Path ([Environment]::GetFolderPath("Startup")) "S2I Hub.lnk"
if ($NoAutostart) {
    if (Test-Path -LiteralPath $startup) { Remove-Item -LiteralPath $startup }
} else {
    Shortcut $startup $pythonw $run $hub $icon "Start S2I Hub at sign-in"
}

Say "S2I Hub is installed. Open it from the desktop."
