# Makes S2I Hub's setup program (S2I-Hub-Setup.exe and its .bin parts) from a package folder build.ps1 built, with
# Inno Setup 6 (installed for this user):
#
#   powershell -ExecutionPolicy Bypass -File packaging\make-setup.ps1 -Package "<the package folder>" [-Out <folder>]
#
# The setup's parts go in a new folder named for the package's commit, with SHA256SUMS.txt beside them for the
# download page, and the package's manifest digest.
param(
    [Parameter(Mandatory)] [string]$Package,
    [string]$Out,   # by default build-installer beside the repository
    [string]$Iscc = (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    [string]$TryTarget   # a setup to try out: it installs there, with no shortcuts, and its folder is named so
)

$ErrorActionPreference = "Stop"
# here, not as the default: Windows PowerShell 5.1 has no $PSScriptRoot yet for an advanced script's defaults
if (-not $Out) { $Out = Join-Path (Split-Path (Split-Path $PSScriptRoot)) "build-installer" }
$Package = (Resolve-Path -LiteralPath $Package).Path
$made = [IO.File]::ReadAllText((Join-Path $Package "manifest.json")) | ConvertFrom-Json
if ($made.product -ne "S2I Hub") { throw "$Package is not an S2I Hub package" }
if ($made.preview) { Write-Warning "$Package is a preview ($(@($made.lacks) -join '; ')): its setup is one too" }
if (-not (Test-Path -LiteralPath $Iscc)) { throw "no Inno Setup compiler at $Iscc" }
if ($TryTarget) {
    # checked before anything is made: the setup quotes it, so spaces are fine (review P2W); a quote of either kind
    # would end the setup's own string
    if ($TryTarget -match "[`"']") { throw "a try-out folder with no quote in its path, please" }
    # the setup runs install.ps1 through cmd /c, which would expand a %NAME% in it: "%TEMP%\x" became a path with a
    # second drive in it, and the try-out failed (exit 10)
    if ($TryTarget -match "%") { throw "a try-out folder with no % in its path, please: give the folder itself" }
}
$short = $made.commit.Substring(0, 8)
$to = Join-Path $Out ("S2I Hub setup $short" + $(if ($TryTarget) { " (try-out)" } else { "" }))
if (Test-Path -LiteralPath $to) { throw "$to is already there: move it away first, nothing of it is replaced" }
New-Item -ItemType Directory -Path $to | Out-Null

$args_ = @()
if ($made.preview) { $args_ += "-Preview" }
$defines = @("/DPackage=$Package", "/DCommit=$short", "/DOutDir=$to", "/DInstallArgs=$($args_ -join ' ')")
if ($TryTarget) { $defines += "/DTryTarget=$([IO.Path]::GetFullPath($TryTarget))" }
& $Iscc @defines (Join-Path $PSScriptRoot "S2I-Hub.iss")
if ($LASTEXITCODE -ne 0) { throw "the setup was not made (ISCC $LASTEXITCODE)" }

$lines = foreach ($file in Get-ChildItem -LiteralPath $to -File | Sort-Object Name) {
    "{0}  {1}" -f (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLower(), $file.Name
}
$lines += "{0}  manifest.json (inside: install.ps1 -ManifestSha256)" -f (Get-FileHash -LiteralPath (Join-Path $Package "manifest.json") -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllLines((Join-Path $to "SHA256SUMS.txt"), $lines)
$total = (Get-ChildItem -LiteralPath $to -File | Measure-Object Length -Sum).Sum
Write-Output ("setup in {0}: {1} files, {2:N2} GB" -f $to, @(Get-ChildItem -LiteralPath $to -File).Count, ($total / 1GB))
