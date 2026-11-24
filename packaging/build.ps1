# Builds the S2I Hub package: a folder that installs the Hub with everything it runs, on a Windows 10/11 x64 computer
# that has no Python, Git, LM Studio or nRF Connect SDK. Run it on the computer the Hub was developed on:
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Out <folder>] [-NoVoice] [-NoHash]
#
# What goes in (packaging plan, sections 2 and 4):
#   runtime\hub     Python 3.12, copied from this computer's install, with the Hub's packages from its environment
#   runtime\voice   the same Python with the voice assistant's packages (torch with CUDA among them)
#   software\hub    the Hub from this commit (git archive), without its tests and the developers' body page
#   models\voice    the voice models: wake word, speech to text, the voice it speaks with, the phrases said ahead
#   firmware\releases  the signed gateway builds, each only with the files its manifest lists, and not one withdrawn
#   manifest.json   every file's size and SHA-256, for install.ps1 to check the copy against
#   install.ps1, uninstall.ps1, Install S2I Hub.cmd
# What never goes in: signing and encryption keys (only manifest-listed build files are taken from the releases
# folder), memfault.conf, this computer's rooms, settings, learning and recordings, and 0.3.19.
param(
    [string]$Out = (Join-Path (Split-Path (Split-Path $PSScriptRoot)) "build-installer"),
    [string]$Python = (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312"),
    [string]$HubVenv = (Join-Path $env:USERPROFILE ".s2i\venvs\hub"),
    [string]$VoiceVenv = (Join-Path $env:USERPROFILE ".s2i\venvs\voice"),
    [string]$VoiceModels = (Join-Path $env:USERPROFILE ".s2i\voice-models"),
    [string]$Releases = (Join-Path $env:USERPROFILE ".s2i\private\releases"),
    [switch]$NoVoice,   # a package without the voice assistant: a few hundred MB instead of about 11 GB
    [switch]$NoHash     # sizes only in the manifest, for a quick look at the layout
)

$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot
$stage = Join-Path $Out "S2I Hub"
$withdrawn = @("0.3.19")   # as s2i_hub/ota.py WITHDRAWN: never installed, never shipped

function Step([string]$text) { Write-Output ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $text) }

function Copy-Tree([string]$from, [string]$to, [string[]]$skipDirs = @(), [string[]]$skipFiles = @()) {
    # robocopy: exit codes below 8 are success
    $rcArgs = @($from, $to, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1")
    if ($skipDirs.Count) { $rcArgs += "/XD"; $rcArgs += $skipDirs }
    if ($skipFiles.Count) { $rcArgs += "/XF"; $rcArgs += $skipFiles }
    & robocopy @rcArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copying $from failed (robocopy $LASTEXITCODE)" }
}

function Version-Of([string]$venv) {
    $line = Get-Content -LiteralPath (Join-Path $venv "pyvenv.cfg") | Where-Object { $_ -match '^version\s*=' }
    return ($line -split '=')[1].Trim()
}

function Runtime([string]$venv, [string]$to) {
    # A Python of its own: the base install (no site-packages, tests, IDLE, Tk or docs) and the environment's packages
    Copy-Tree $Python $to @((Join-Path $Python "Lib\site-packages"), (Join-Path $Python "Lib\test"),
        (Join-Path $Python "Lib\idlelib"), (Join-Path $Python "Lib\tkinter"), (Join-Path $Python "tcl"),
        (Join-Path $Python "Tools"), (Join-Path $Python "Doc"), (Join-Path $Python "Scripts"),
        (Join-Path $Python "include"), (Join-Path $Python "libs"), "__pycache__") @("*.pyc")
    # not the packages' own tests, nor torch's C++ headers (for building extensions): nothing runs them, and they held
    # the longest paths; their licences stay
    $packages = Join-Path $venv "Lib\site-packages"
    Copy-Tree $packages (Join-Path $to "Lib\site-packages") @("__pycache__", "tests", (Join-Path $packages "torch\include")) @("*.pyc")
    $made = & (Join-Path $to "python.exe") -E -s -c "import sys; print('%d.%d.%d' % sys.version_info[:3])"
    if ($LASTEXITCODE -ne 0 -or $made -ne (Version-Of $venv)) { throw "the Python in $to does not run as $(Version-Of $venv)" }
}

if (-not (Test-Path (Join-Path $Python "python.exe"))) { throw "no Python at $Python" }
foreach ($venv in @($HubVenv) + $(if ($NoVoice) { @() } else { @($VoiceVenv) })) {
    $base = (Get-Content -LiteralPath (Join-Path $venv "pyvenv.cfg") | Where-Object { $_ -match '^home\s*=' }) -replace '^home\s*=\s*', ''
    if ((Resolve-Path $base).Path -ne (Resolve-Path $Python).Path) { throw "$venv was made from $base, not $Python" }
}
$commit = (& git -C $repo rev-parse --short HEAD).Trim()
if ($LASTEXITCODE -ne 0) { throw "not a Git checkout: $repo" }
$dirty = & git -C $repo status --porcelain -- software/hub packaging
if ($dirty) { Write-Warning "software/hub or packaging has changes not committed; the package takes the commit $commit" }

if (Test-Path $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null

Step "the Hub, from $commit"
$archive = Join-Path $Out "hub-$commit.tar"
& git -C $repo archive --format=tar -o $archive HEAD software/hub
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
& tar -x -f $archive -C $stage
if ($LASTEXITCODE -ne 0) { throw "unpacking the Hub failed" }
Remove-Item -LiteralPath $archive
$hub = Join-Path $stage "software\hub"
foreach ($dev in @("tests", ".vscode", "web\body.html", "web\body.js", "install.ps1")) {
    # the developers' body page is no part of the product (review C5-16, C5-17); install.ps1 is for a checkout
    $path = Join-Path $hub $dev
    if (Test-Path $path) { Remove-Item -LiteralPath $path -Recurse -Force }
}

Step "Python for the Hub"
Runtime $HubVenv (Join-Path $stage "runtime\hub")
if (-not $NoVoice) {
    Step "Python for the voice assistant"
    Runtime $VoiceVenv (Join-Path $stage "runtime\voice")
    Step "the voice models"
    Copy-Tree $VoiceModels (Join-Path $stage "models\voice") @((Join-Path $VoiceModels "_download"))
}

Step "the signed gateway builds"
$shipped = @()
foreach ($folder in Get-ChildItem -LiteralPath $Releases -Directory | Sort-Object Name) {
    $listing = Join-Path $folder.FullName "manifest.json"
    if (-not (Test-Path $listing) -or (Test-Path (Join-Path $folder.FullName "WITHDRAWN"))) { continue }
    $made = Get-Content -LiteralPath $listing -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($withdrawn -contains $made.version) { continue }
    $to = Join-Path $stage ("firmware\releases\" + $folder.Name)
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    foreach ($entry in $made.files.PSObject.Properties) {
        # only what the build's manifest lists, checked as it is copied: nothing else in the folder goes
        $from = Join-Path $folder.FullName $entry.Name
        $hash = (Get-FileHash -LiteralPath $from -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne ([string]$entry.Value).ToLower()) { throw "$from is not the file its manifest lists" }
        Copy-Item -LiteralPath $from -Destination $to
    }
    Copy-Item -LiteralPath $listing -Destination $to
    $shipped += $made.version
}
Step ("builds: " + ($shipped -join ", "))

Step "the installer's own files"
foreach ($name in @("install.ps1", "uninstall.ps1", "Install S2I Hub.cmd")) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $stage
}

Step "the manifest"
$files = [ordered]@{}
$total = 0
$root = (Resolve-Path $stage).Path
foreach ($file in Get-ChildItem -LiteralPath $root -Recurse -File | Sort-Object FullName) {
    $name = $file.FullName.Substring($root.Length + 1) -replace '\\', '/'
    $entry = [ordered]@{ bytes = $file.Length }
    if (-not $NoHash) { $entry.sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLower() }
    $files[$name] = $entry
    $total += $file.Length
}
$manifest = [ordered]@{
    product = "S2I Hub"; commit = $commit; built = (Get-Date).ToString("s"); voice = -not $NoVoice
    python = (Version-Of $HubVenv); gateway_builds = $shipped; bytes = $total; files = $files
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $stage "manifest.json") -Encoding UTF8
Step ("done: {0} files, {1:N2} GB in {2}" -f $files.Count, ($total / 1GB), $stage)
