# Makes S2I Hub's online setup (S2I-Hub-Online-Setup.exe, a few MB) from a setup folder make-setup.ps1 made and the
# public address of each of its files, with Inno Setup 6 (installed for this user):
#
#   powershell -ExecutionPolicy Bypass -File packaging\make-online-setup.ps1 -Setup "<the setup folder>" -Urls <list>
#
# The list has one line for each file of the setup: its name, then its address, e.g.
#   S2I-Hub-Setup.exe https://upenn.box.com/shared/static/....exe
# Each file's SHA-256 comes from the setup folder's SHA256SUMS.txt, and the online setup checks every file by it as it
# is downloaded. The online setup goes in a new folder beside the setup folder, with its own SHA256SUMS.txt.
param(
    [Parameter(Mandatory)] [string]$Setup,
    [Parameter(Mandatory)] [string]$Urls,
    [string]$Out,
    [string]$Iscc = (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
)

$ErrorActionPreference = "Stop"
$Setup = (Resolve-Path -LiteralPath $Setup).Path
if (-not (Test-Path -LiteralPath $Iscc)) { throw "no Inno Setup compiler at $Iscc" }
if ((Split-Path -Leaf $Setup) -notmatch '^S2I Hub setup ([0-9a-f]{8})$') {
    throw "$Setup is not a release's setup folder (S2I Hub setup <commit>); a try-out setup installs to a fixed folder"
}
$short = $Matches[1]

# what each file is, by the setup folder's own list
$sums = @{}
foreach ($line in [IO.File]::ReadAllLines((Join-Path $Setup "SHA256SUMS.txt"))) {
    if ($line -match '^([0-9a-f]{64})  (\S+)$' -and $Matches[2] -ne "manifest.json") { $sums[$Matches[2]] = $Matches[1] }
}
$files = @(Get-ChildItem -LiteralPath $Setup -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | Sort-Object Name)
if (-not ($files | Where-Object Name -eq "S2I-Hub-Setup.exe")) { throw "$Setup has no S2I-Hub-Setup.exe" }
foreach ($file in $files) {
    if (-not $sums.ContainsKey($file.Name)) { throw "$($file.Name) is not in SHA256SUMS.txt" }
}

# where each is, by the list given
$where = @{}
foreach ($line in [IO.File]::ReadAllLines((Resolve-Path -LiteralPath $Urls).Path)) {
    if ($line.Trim() -eq "" -or $line.TrimStart().StartsWith("#")) { continue }
    $name, $url = $line.Trim() -split '\s+', 2
    # https only; plain http only to this computer, for trying it out
    if ($url -notmatch '^https://\S+$' -and $url -notmatch '^http://127\.0\.0\.1(:\d+)?/\S*$') { throw "not an https address for ${name}: $url" }
    $where[$name] = $url
}
foreach ($file in $files) {
    if (-not $where.ContainsKey($file.Name)) { throw "no address for $($file.Name) in $Urls" }
}

if (-not $Out) { $Out = Join-Path (Split-Path $Setup) "S2I Hub online setup $short" }
if (Test-Path -LiteralPath $Out) { throw "$Out is already there: move it away first, nothing of it is replaced" }
New-Item -ItemType Directory -Path $Out | Out-Null

# the files to download, as Pascal for the online setup's [Code]: a quote in an address is doubled
$list = Join-Path $Out "files.iss"
$code = @("procedure AddFiles(Page: TDownloadWizardPage);", "begin")
foreach ($file in $files) {
    $code += "  Page.Add('{0}', '{1}', '{2}');" -f $where[$file.Name].Replace("'", "''"), $file.Name, $sums[$file.Name]
}
$code += "end;"
[IO.File]::WriteAllLines($list, $code)

& $Iscc "/DCommit=$short" "/DOutDir=$Out" "/DFileList=$list" (Join-Path $PSScriptRoot "S2I-Hub-Online.iss")
if ($LASTEXITCODE -ne 0) { throw "the online setup was not made (ISCC $LASTEXITCODE)" }
Remove-Item -LiteralPath $list

$exe = Join-Path $Out "S2I-Hub-Online-Setup.exe"
[IO.File]::WriteAllLines((Join-Path $Out "SHA256SUMS.txt"),
    @("{0}  S2I-Hub-Online-Setup.exe" -f (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()))
Write-Output ("online setup in {0}: {1:N1} MB, {2} files to download" -f $Out, ((Get-Item -LiteralPath $exe).Length / 1MB), $files.Count)
