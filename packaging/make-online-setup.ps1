# Makes S2I Hub's online setup (S2I-Hub-Online-Setup.exe, a few MB) from a setup folder make-setup.ps1 made and the
# public address of each of its .bin parts, with Inno Setup 6 (installed for this user):
#
#   powershell -ExecutionPolicy Bypass -File packaging\make-online-setup.ps1 -Setup "<the setup folder>" -Urls <list>
#
# The list has one line for each .bin part of the setup: its name, then its address, e.g.
#   S2I-Hub-Setup-1.bin https://upenn.box.com/shared/static/....bin
# The setup program itself, S2I-Hub-Setup.exe (4 MB), goes inside the online setup, not on the list: Box makes no
# direct link to an .exe ("For security purposes, you cannot create a direct link for .dll, .exe, .jar, and .msi
# files"), and the online setup is itself the program people download, from the Box page. Each file's SHA-256 comes
# from the setup folder's SHA256SUMS.txt: the online setup checks every part by it as it is downloaded, and the setup
# program by it before it runs. The online setup goes in a new folder beside the setup folder, with its own
# SHA256SUMS.txt.
param(
    [Parameter(Mandatory)] [string]$Setup,
    [Parameter(Mandatory)] [string]$Urls,
    [string]$Out,
    [string]$Iscc = (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    # only to try it out on a made-up setup folder with no package beside it: room and path length estimated
    [switch]$Estimate,
    # only to try it out on a made-up setup folder: the size of a whole part, else S2I-Hub.iss's DiskSliceSize
    [long]$SliceBytes = 0
)

$ErrorActionPreference = "Stop"
$Setup = (Resolve-Path -LiteralPath $Setup).Path
if (-not (Test-Path -LiteralPath $Iscc)) { throw "no Inno Setup compiler at $Iscc" }
if ((Split-Path -Leaf $Setup) -notmatch '^S2I Hub setup ([0-9a-f]{8})$') {
    throw "$Setup is not a release's setup folder (S2I Hub setup <commit>); a try-out setup installs to a fixed folder"
}
$short = $Matches[1]

# What the setup is, by its own list, SHA256SUMS.txt: every file it names, each once, there in the folder, and
# nothing in the folder it does not name. Built from what was on disk, a part the list named and the folder lacked was
# left out of the download, and the online setup could never install (review of P3AT).
$sums = [ordered]@{}
$manifestSha = $null   # the package's manifest.json, as make-setup.ps1 wrote it down: which package this setup is of
foreach ($line in [IO.File]::ReadAllLines((Join-Path $Setup "SHA256SUMS.txt"))) {
    if ($line -match '^([0-9a-f]{64})  manifest\.json') {
        if ($manifestSha) { throw "SHA256SUMS.txt names manifest.json twice" }
        $manifestSha = $Matches[1]
        continue
    }
    if ($line -notmatch '^([0-9a-f]{64})  (\S+)$') { throw "SHA256SUMS.txt has a line that is not a file and its SHA-256: $line" }
    if ($sums.Contains($Matches[2])) { throw "SHA256SUMS.txt names $($Matches[2]) twice" }
    $sums[$Matches[2]] = $Matches[1]
}
if (-not $sums.Contains("S2I-Hub-Setup.exe")) { throw "SHA256SUMS.txt does not name S2I-Hub-Setup.exe" }
$there = @(Get-ChildItem -LiteralPath $Setup -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" })
foreach ($file in $there) { if (-not $sums.Contains($file.Name)) { throw "$($file.Name) is in $Setup but not in SHA256SUMS.txt" } }
$files = foreach ($name in $sums.Keys) {
    $file = $there | Where-Object Name -eq $name
    if (-not $file) { throw "$name is in SHA256SUMS.txt but not in $Setup" }
    $file
}

# the setup program goes inside; the same one SHA256SUMS.txt names, or it is not this setup's
$inside = $files | Where-Object Name -eq "S2I-Hub-Setup.exe"
$insideSha = (Get-FileHash -LiteralPath $inside.FullName -Algorithm SHA256).Hash.ToLower()
if ($insideSha -ne $sums["S2I-Hub-Setup.exe"]) {
    throw "S2I-Hub-Setup.exe in $Setup is not the one SHA256SUMS.txt names: its SHA-256 is $insideSha"
}
$parts = @($files | Where-Object Name -ne "S2I-Hub-Setup.exe")

# and the parts are all of the setup program's: S2I-Hub-Setup-1.bin to -N.bin one after another, nothing else, each
# but the last a whole part (S2I-Hub.iss's DiskSliceSize; the first a little less, the setup's own header being in the
# program), the last less than one. A part left out of SHA256SUMS.txt, the folder and the list alike was not missed,
# and the online setup could never install (review of cc373be).
if ($SliceBytes -le 0) {
    if ([IO.File]::ReadAllText((Join-Path $PSScriptRoot "S2I-Hub.iss")) -notmatch '(?m)^DiskSliceSize=(\d+)\s*$') {
        throw "S2I-Hub.iss gives no DiskSliceSize"
    }
    $SliceBytes = [long]$Matches[1]
}
foreach ($file in $parts) {
    if ($file.Name -notmatch '^S2I-Hub-Setup-([1-9]\d*)\.bin$') { throw "$($file.Name) is not a part of the setup program (S2I-Hub-Setup-<n>.bin)" }
}
if ($parts.Count -eq 0) { throw "$Setup has no .bin parts of the setup program" }
$parts = @($parts | Sort-Object { [int]($_.Name -replace '^S2I-Hub-Setup-(\d+)\.bin$', '$1') })
for ($i = 0; $i -lt $parts.Count; $i++) {
    $part = $parts[$i]
    if ($part.Name -ne "S2I-Hub-Setup-$($i + 1).bin") { throw "S2I-Hub-Setup-$($i + 1).bin is missing: the parts must run from 1 to $($parts.Count)" }
    if ($i -lt $parts.Count - 1) {
        if ($part.Length -gt $SliceBytes -or $part.Length -lt [long]($SliceBytes * 0.99)) {
            throw "$($part.Name) has $($part.Length) bytes, not a whole part ($SliceBytes): it is not one of the setup program's"
        }
    } elseif ($part.Length -ge $SliceBytes) {
        throw "the last part, $($part.Name), is a whole part ($($part.Length) bytes): a part after it is missing"
    }
}

# where each part is, by the list given
$where = @{}
foreach ($line in [IO.File]::ReadAllLines((Resolve-Path -LiteralPath $Urls).Path)) {
    if ($line.Trim() -eq "" -or $line.TrimStart().StartsWith("#")) { continue }
    $name, $url = $line.Trim() -split '\s+', 2
    # https only; plain http only to this computer, for trying it out
    if ($url -notmatch '^https://\S+$' -and $url -notmatch '^http://127\.0\.0\.1(:\d+)?/\S*$') { throw "not an https address for ${name}: $url" }
    if ($where.ContainsKey($name)) { throw "$Urls gives $name twice" }
    if ($name -eq "S2I-Hub-Setup.exe") { throw "$Urls gives S2I-Hub-Setup.exe: it goes inside the online setup, give only the .bin parts" }
    if (-not $sums.Contains($name)) { throw "$Urls gives $name, which is not part of the setup" }
    $where[$name] = $url
}
foreach ($file in $parts) {
    if (-not $where.ContainsKey($file.Name)) { throw "no address for $($file.Name) in $Urls" }
}

# how long the install folder may be: Windows' 259 characters less "\app\" and the package's deepest file, from the
# package beside the setup folder (build.ps1's), or the 164 of the packages so far
$maxDir = 90
# and how much room it takes: the download, and the package unpacked from it (once in the temp folder, once installed)
$download = ($files | Measure-Object Length -Sum).Sum
$unpacked = [long]($download * 1.45)
$package = Join-Path (Split-Path $Setup) "S2I Hub $short\manifest.json"
if (Test-Path -LiteralPath $package) {
    # this setup's own package, by the digest its SHA256SUMS.txt gives, not by the folder's name: another manifest put
    # there, or another build of the same commit, gave the wrong room and the wrong longest path (review of P3AV)
    if (-not $manifestSha) { throw "SHA256SUMS.txt does not say which package the setup is of (no manifest.json line)" }
    $found = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLower()
    if ($found -ne $manifestSha) { throw "$package is not this setup's package: its SHA-256 is $found, the setup's $manifestSha" }
    $made = [IO.File]::ReadAllText($package) | ConvertFrom-Json
    if ($made.product -ne "S2I Hub" -or -not "$($made.commit)".StartsWith($short)) {
        throw "$package is not S2I Hub's package of commit $short"
    }
    $longest = ($made.files.PSObject.Properties.Name | Measure-Object -Property Length -Maximum).Maximum
    $maxDir = 259 - 5 - $longest
    $unpacked = [long](($made.files.PSObject.Properties.Value | Measure-Object -Property bytes -Sum).Sum)
} elseif ($Estimate) {
    Write-Warning "no package beside $Setup to measure: the install folder may have at most $maxDir characters, and the package is taken as $unpacked bytes"
} else {
    # a release is made from its own package's sizes and paths, never guessed (review of P3AU)
    # before anything is made: a half-made folder stopped the next try ("already there")
    throw "no package beside $Setup ($package): build.ps1's package of the same commit is needed to measure it"
}
if (-not $Out) { $Out = Join-Path (Split-Path $Setup) "S2I Hub online setup $short" }
$Out = [IO.Path]::GetFullPath($Out)
if (Test-Path -LiteralPath $Out) { throw "$Out is already there: move it away first, nothing of it is replaced" }

# made in a folder of this run's own and given its name only once whole: whatever stops it half way (the compiler,
# a file not written, the checksum list) leaves nothing in the way of the next try (review of P3AV)
$work = "$Out.making-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
New-Item -ItemType Directory -Path $work | Out-Null
try {
    # the files to download, as Pascal for the online setup's [Code]: a quote in an address is doubled
    $list = Join-Path $work "files.iss"
    $code = @("procedure AddFiles(Page: TDownloadWizardPage);", "begin")
    foreach ($file in $parts) {
        $code += "  Page.Add('{0}', '{1}', '{2}');" -f $where[$file.Name].Replace("'", "''"), $file.Name, $sums[$file.Name]
    }
    $code += "end;"
    [IO.File]::WriteAllLines($list, $code)

    & $Iscc "/DCommit=$short" "/DOutDir=$work" "/DFileList=$list" "/DSetupExe=$($inside.FullName)" "/DSetupSha=$insideSha" "/DMaxDir=$maxDir" "/DDownloadBytes=$download" "/DPackageBytes=$unpacked" (Join-Path $PSScriptRoot "S2I-Hub-Online.iss")
    if ($LASTEXITCODE -ne 0) { throw "the online setup was not made (ISCC $LASTEXITCODE)" }
    Remove-Item -LiteralPath $list

    $exe = Join-Path $work "S2I-Hub-Online-Setup.exe"
    [IO.File]::WriteAllLines((Join-Path $work "SHA256SUMS.txt"),
        @("{0}  S2I-Hub-Online-Setup.exe" -f (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()))
    $size = (Get-Item -LiteralPath $exe).Length
    # a rename beside it, refused when $Out has come meanwhile (another run of this): Move-Item put the folder inside
    # the one already there and said it was done (review of P3AW)
    [IO.Directory]::Move($work, $Out)
} catch {
    Remove-Item -Recurse -Force -LiteralPath $work -ErrorAction SilentlyContinue
    throw
}
Write-Output ("online setup in {0}: {1:N1} MB, the setup program inside, {2} parts to download" -f $Out, ($size / 1MB), $parts.Count)
