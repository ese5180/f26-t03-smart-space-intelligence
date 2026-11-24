# Builds the S2I Hub package: a folder that installs the Hub with everything it runs, on a Windows 10/11 x64 computer
# that has no Python, Git, LM Studio or nRF Connect SDK. Run it on the computer the Hub was developed on:
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Out <folder>] [-NoVoice] [-Commit <commit>]
#
# What goes in (packaging plan, sections 2 and 4), all of it from one commit and this computer's tools:
#   runtime\hub     Python 3.12, copied from this computer's install, with the Hub's packages from its environment
#   runtime\voice   the same Python with the voice assistant's packages (torch with CUDA among them)
#   software\hub    the Hub at the commit (git archive), without its tests and the developers' body page
#   models\voice    the voice models the voice assistant loads, by name, and nothing else in that folder; Kokoro for
#                   speech on the processor where there is no NVIDIA card
#   llm\llama-server, models\llm  llama.cpp's llama-server (Vulkan, with the processor's own) and the GGUF it runs, so
#                   that understanding needs no LM Studio
#   THIRD-PARTY.txt what of others' is in the package, under which licence, from where; licenses\ the licence texts
#                   that come with no part's own files
#   firmware\releases  for each signed gateway build not withdrawn: its manifest and its one update image
#   firmware\radar  the radar node's builds (radar*.uf2), for the Hub's radar update
#   install.ps1, uninstall.ps1, Install S2I Hub.cmd, from packaging\ at the same commit
#   manifest.json   every other file's size and SHA-256, which install.ps1 holds the package and the copy to
# What never goes in: signing and encryption keys, memfault.conf, debug symbols and whole-board images (ELF, HEX), this
# computer's rooms, settings, learning and recordings, 0.3.19, and the packages' own tests and install records that
# name this computer's folders.
#
# Each build is made in a new folder and named for its commit when it is whole; one already there is never replaced.
param(
    [string]$Out = (Join-Path (Split-Path (Split-Path $PSScriptRoot)) "build-installer"),
    [string]$Commit = "HEAD",
    [string]$Python = (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312"),
    [string]$HubVenv = (Join-Path $env:USERPROFILE ".s2i\venvs\hub"),
    [string]$VoiceVenv = (Join-Path $env:USERPROFILE ".s2i\venvs\voice"),
    [string]$VoiceModels = (Join-Path $env:USERPROFILE ".s2i\voice-models"),
    [string]$Releases = (Join-Path $env:USERPROFILE ".s2i\private\releases"),
    [string]$RadarImages = (Join-Path $env:USERPROFILE ".s2i\private\releases-xiao"),
    [string[]]$RadarBuilds = @(),   # which of them go in, by file name: a release names them; a preview takes them all
    [string]$Kokoro = (Join-Path $env:USERPROFILE ".s2i\downloads\kokoro-v1_1\unpacked\kokoro-multi-lang-v1_1"),
    [string]$LlamaServer = (Join-Path $env:USERPROFILE ".s2i\llm\llama-b12211\vulkan"),
    [string]$LlamaBuild = "b12211",
    [string]$LlmModel = (Join-Path $env:USERPROFILE ".lmstudio\models\lmstudio-community\Qwen3.5-4B-GGUF\Qwen3.5-4B-Q4_K_M.gguf"),
    # the licence texts that come with no part's own files: llama.cpp's for its build, FunASR's model licence, eSpeak NG's
    [string]$Licenses = (Join-Path $env:USERPROFILE ".s2i\downloads\licenses"),
    # eSpeak NG's source at the commit sherpa-onnx builds with (cmake/espeak-ng-for-piper.cmake, v1.10.46 to v1.12.0)
    [string]$EspeakSource = (Join-Path $env:USERPROFILE ".s2i\downloads\espeak-ng-source\espeak-ng-f6fed6c58b5e0998b8e68c6610125e2d07d595a7.zip"),
    [string]$EspeakSourceSha256 = "70cbf4050e7a014aae19140b05e57249da4720f56128459fbe3a93beaf971ae6",
    # the espeak-ng-data built from that source by build-espeak-ng-data.sh, with its list of SHA-256 and its record:
    # it takes the place of the data Kokoro's download brings, whose build nothing records (review P2Y)
    [string]$EspeakData = (Join-Path $env:USERPROFILE ".s2i\downloads\espeak-ng-data-f6fed6c"),
    [switch]$NoVoice,   # a package without the voice assistant: a few hundred MB instead of about 11 GB
    [switch]$Preview    # a package to try out with something missing: marked so, and install.ps1 takes it only with -Preview
)

$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot
$gaps = @()   # what a preview lacks
if ($NoVoice) {
    # every feature is the product: one without the voice assistant is only ever a preview (review P2U)
    if (-not $Preview) { throw "a package without the voice assistant is a preview: add -Preview" }
    $gaps += "the voice assistant"
}
$withdrawn = @("0.3.19")   # as s2i_hub/ota.py WITHDRAWN: never installed, never shipped
# The voice models by the names the voice worker loads (s2i_hub/voice/worker.py): the wake word, both ways of writing
# down what is said, telling voices apart, the phrases said ahead, the keyword lists and the two Hugging Face models
$voiceNames = @("sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20", "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25",
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09", "speaker", "phrases", "wake-keywords.txt",
    "stop-keywords.txt", "hf\models--Qwen--Qwen3-ASR-0.6B-hf", "hf\models--Qwen--Qwen3-TTS-12Hz-1.7B-CustomVoice")
# The one file of a gateway build that the Hub sends: the encrypted image where the build made one
$imageNames = @("zephyr.signed.encrypted.bin", "zephyr.signed.bin")

function Step([string]$text) { Write-Output ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $text) }
function Long([string]$path) { if ($path.StartsWith('\\?\')) { return $path } return '\\?\' + $path }

function Copy-Tree([string]$from, [string]$to, [string[]]$skipDirs = @(), [string[]]$skipFiles = @()) {
    # robocopy: exit codes below 8 are success. /XJ: no junction or link is followed
    $rcArgs = @($from, $to, "/E", "/XJ", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1")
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
    # the longest paths; their licences stay. Not direct_url.json either: it says where pip took a package from on this
    # computer (review P2S)
    $packages = Join-Path $venv "Lib\site-packages"
    Copy-Tree $packages (Join-Path $to "Lib\site-packages") @("__pycache__", "tests", (Join-Path $packages "torch\include")) @("*.pyc", "direct_url.json")
    # -B: nothing compiled into the package as it is checked, so that each build of a commit is the same files (the
    # installed program compiles its own, which install.ps1 and uninstall.ps1 know for its own)
    $made = & (Join-Path $to "python.exe") -B -E -s -c "import sys; print('%d.%d.%d' % sys.version_info[:3])"
    if ($LASTEXITCODE -ne 0 -or $made -ne (Version-Of $venv)) { throw "the Python in $to does not run as $(Version-Of $venv)" }
}

function Imports([string]$python, [string[]]$modules) {
    # the package's own Python, isolated from this computer's: what the Hub needs must import from the package alone
    $code = "import importlib, sys`nbad = []`nfor m in sys.argv[1:]:`n    try: importlib.import_module(m)`n    except Exception as e: bad.append(m + ': ' + repr(e))`nprint('\n'.join(bad))"
    $bad = & $python -B -E -s -I -c $code @modules
    if ($LASTEXITCODE -ne 0 -or $bad) {
        if (-not $Preview) { throw "the package's Python at $python cannot import: $bad" }
        Write-Warning "a preview: the package's Python cannot import: $bad"
        $script:gaps += "$bad"
    }
}

if (-not (Test-Path (Join-Path $Python "python.exe"))) { throw "no Python at $Python" }
foreach ($venv in @($HubVenv) + $(if ($NoVoice) { @() } else { @($VoiceVenv) })) {
    $base = (Get-Content -LiteralPath (Join-Path $venv "pyvenv.cfg") | Where-Object { $_ -match '^home\s*=' }) -replace '^home\s*=\s*', ''
    if ((Resolve-Path $base).Path -ne (Resolve-Path $Python).Path) { throw "$venv was made from $base, not $Python" }
}
$full = (& git -C $repo rev-parse --verify "$Commit^{commit}").Trim()
if ($LASTEXITCODE -ne 0 -or $full -notmatch '^[0-9a-f]{40}$') { throw "no commit $Commit in $repo" }
$short = $full.Substring(0, 8)
$dirty = & git -C $repo status --porcelain -- software/hub packaging
if ($dirty -and $Commit -eq "HEAD") { Write-Warning "software/hub or packaging has changes not committed; the package takes the commit $short" }

New-Item -ItemType Directory -Force -Path $Out | Out-Null
$final = Join-Path $Out "S2I Hub $short"
if (Test-Path -LiteralPath $final) { throw "$final is already there: move it away first, nothing of it is replaced" }
$stage = Join-Path $Out (".building-{0}-{1}" -f $short, (Get-Date -Format "yyyyMMddHHmmss"))
New-Item -ItemType Directory -Path $stage | Out-Null

Step "the Hub and the installer, from $full"
$archive = Join-Path $stage "source.tar"
& git -C $repo archive --format=tar -o $archive $full software/hub packaging
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
$source = Join-Path $stage ".source"
New-Item -ItemType Directory -Path $source | Out-Null
# Windows' own tar: another on the PATH (Git's GNU tar) takes "C:" in a path for a remote host
& (Join-Path $env:SystemRoot "System32\tar.exe") -x -f $archive -C $source
if ($LASTEXITCODE -ne 0) { throw "unpacking the commit failed" }
Remove-Item -LiteralPath $archive
New-Item -ItemType Directory -Path (Join-Path $stage "software") | Out-Null
Move-Item -LiteralPath (Join-Path $source "software\hub") -Destination (Join-Path $stage "software\hub")
$hub = Join-Path $stage "software\hub"
foreach ($dev in @("tests", ".vscode", "web\body.html", "web\body.js", "install.ps1")) {
    # the developers' body page is no part of the product (review C5-16, C5-17); install.ps1 is for a checkout
    $path = Join-Path $hub $dev
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
}
foreach ($name in @("install.ps1", "uninstall.ps1", "Install S2I Hub.cmd")) {
    Move-Item -LiteralPath (Join-Path $source "packaging\$name") -Destination $stage
}
Remove-Item -LiteralPath $source -Recurse -Force

Step "Python for the Hub"
Runtime $HubVenv (Join-Path $stage "runtime\hub")
# software/hub/requirements.txt, and the Home Assistant link's paho-mqtt, optional there but part of the product
Imports (Join-Path $stage "runtime\hub\python.exe") @("fastapi", "uvicorn", "websockets", "httpx", "smpclient", "serial",
    "bleak", "pydantic", "paho.mqtt.client")
if (-not $NoVoice) {
    Step "Python for the voice assistant"
    Runtime $VoiceVenv (Join-Path $stage "runtime\voice")
    Step "the voice models"
    foreach ($name in $voiceNames) {
        $from = Join-Path $VoiceModels $name
        $to = Join-Path $stage "models\voice\$name"
        if (Test-Path -LiteralPath $from -PathType Container) { Copy-Tree $from $to }
        elseif (Test-Path -LiteralPath $from -PathType Leaf) {
            New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
            Copy-Item -LiteralPath $from -Destination $to
        } else { throw "the voice model $name is not in $VoiceModels" }
    }
    # Kokoro, for speech on the processor (s2i_hub/voice/worker.py KOKORO_DIR), from where it was downloaded
    # every file worker.py cpu_speech opens, not the model alone (review P2W): a Kokoro without its voices, lexicons,
    # rules or espeak-ng data loads and cannot speak
    $kokoroFiles = @("model.onnx", "voices.bin", "tokens.txt", "lexicon-us-en.txt", "lexicon-zh.txt", "phone-zh.fst",
        "date-zh.fst", "number-zh.fst", "LICENSE", "dict\jieba.dict.utf8", "dict\hmm_model.utf8", "dict\user.dict.utf8",
        "dict\idf.utf8", "dict\stop_words.utf8", "espeak-ng-data\phontab", "espeak-ng-data\phonindex",
        "espeak-ng-data\phondata", "espeak-ng-data\intonations", "espeak-ng-data\en_dict", "espeak-ng-data\cmn_dict")
    $missing = @($kokoroFiles | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Kokoro $_) -PathType Leaf) })
    if ($missing) { throw "Kokoro in $Kokoro lacks: $($missing -join ', ')" }
    Copy-Tree $Kokoro (Join-Path $stage "models\voice\kokoro-multi-lang-v1_1")
    # its espeak-ng-data, the one built here from the source the package carries: every file as its list says, and the
    # same files as the data it takes the place of
    $built = Join-Path $EspeakData "espeak-ng-data"
    $listed = @{}
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $EspeakData "espeak-ng-data.sha256"))) {
        if ($line -match '^([0-9a-f]{64})  \./(.+)$') { $listed[$Matches[2]] = $Matches[1] }
    }
    $names = @(Get-ChildItem -LiteralPath $built -Recurse -File | ForEach-Object { $_.FullName.Substring($built.Length + 1) -replace '\\', '/' })
    $wrong = @($names | Where-Object { -not $listed.ContainsKey($_) -or
        (Get-FileHash -LiteralPath (Join-Path $built $_) -Algorithm SHA256).Hash.ToLower() -ne $listed[$_] })
    if ($wrong -or $names.Count -ne $listed.Count) { throw "the espeak-ng-data in $built is not as espeak-ng-data.sha256 lists it: $($wrong | Select-Object -First 5)" }
    $theirs = Join-Path $Kokoro "espeak-ng-data"
    $theirNames = @(Get-ChildItem -LiteralPath $theirs -Recurse -File | ForEach-Object { $_.FullName.Substring($theirs.Length + 1) -replace '\\', '/' })
    if (Compare-Object ($names | Sort-Object) ($theirNames | Sort-Object)) { throw "the espeak-ng-data built has not the files of Kokoro's" }
    $into = Join-Path $stage "models\voice\kokoro-multi-lang-v1_1\espeak-ng-data"
    Remove-Item -LiteralPath $into -Recurse -Force
    Copy-Tree $built $into
    Imports (Join-Path $stage "runtime\voice\python.exe") @("torch", "transformers", "sherpa_onnx", "silero_vad", "soxr", "numpy")
}

Step "the language model"
# llama-server from llama.cpp's own Windows build (Vulkan, which carries the processor's backends as well), and the
# GGUF that LM Studio ran here: the install runs it itself (s2i_hub/voice/llamaserver.py)
if (-not (Test-Path -LiteralPath (Join-Path $LlamaServer "llama-server.exe"))) { throw "no llama-server.exe in $LlamaServer" }
if (-not (Test-Path -LiteralPath $LlmModel)) { throw "no language model at $LlmModel" }
Copy-Tree $LlamaServer (Join-Path $stage "llm\llama-server")
New-Item -ItemType Directory -Force -Path (Join-Path $stage "models\llm") | Out-Null
Copy-Item -LiteralPath $LlmModel -Destination (Join-Path $stage "models\llm")
$llm = [ordered]@{ server = "llm/llama-server/llama-server.exe"; model = "models/llm/" + (Split-Path $LlmModel -Leaf); build = $LlamaBuild }

Step "the signed gateway builds"
$shipped = @()
foreach ($folder in Get-ChildItem -LiteralPath $Releases -Directory | Sort-Object Name) {
    $listing = Join-Path $folder.FullName "manifest.json"
    if (-not (Test-Path $listing) -or (Test-Path (Join-Path $folder.FullName "WITHDRAWN"))) { continue }
    $made = Get-Content -LiteralPath $listing -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($withdrawn -contains $made.version) { continue }
    $listed = @{}
    foreach ($entry in $made.files.PSObject.Properties) { $listed[$entry.Name] = ([string]$entry.Value).ToLower() }
    $image = $imageNames | Where-Object { $listed.ContainsKey($_) } | Select-Object -First 1
    if (-not $image) { throw "$listing lists no update image" }
    # Only the encrypted image goes out: the plain one holds the Memfault project key memfault.conf builds in, and the
    # package was said to bring none (review of P3M)
    if ($image -ne "zephyr.signed.encrypted.bin") { throw "$listing lists no encrypted update image, and a package brings no plain one" }
    # only the image the Hub sends, checked against its build's manifest as it is copied
    $from = Join-Path $folder.FullName $image
    if ((Get-FileHash -LiteralPath $from -Algorithm SHA256).Hash.ToLower() -ne $listed[$image]) { throw "$from is not the file its manifest lists" }
    $to = Join-Path $stage ("firmware\releases\" + $folder.Name)
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    Copy-Item -LiteralPath $from -Destination $to
    Copy-Item -LiteralPath $listing -Destination $to
    $shipped += $made.version
}
Step ("builds: " + ($shipped -join ", "))

Step "the radar node's builds"
$radar = @(Get-ChildItem -LiteralPath $RadarImages -File -Filter "radar*.uf2" | Sort-Object Name)
if (-not $radar) { throw "no radar*.uf2 in $RadarImages" }
if ($RadarBuilds) {
    $unknown = @($RadarBuilds | Where-Object { $_ -notin ($radar | ForEach-Object Name) })
    if ($unknown) { throw "not in ${RadarImages}: $($unknown -join ', ')" }
    $radar = @($radar | Where-Object { $_.Name -in $RadarBuilds })
} elseif (-not $Preview) {
    # the folder holds the experiments of weeks: which of them a user is offered is a choice to make, not a default
    throw "say which radar builds go in: -RadarBuilds <file names from $RadarImages>"
} else {
    $script:gaps += "a choice of radar builds (all $($radar.Count) taken)"
}
New-Item -ItemType Directory -Force -Path (Join-Path $stage "firmware\radar") | Out-Null
foreach ($file in $radar) { Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $stage "firmware\radar") }
Step ("radar: " + (($radar | ForEach-Object Name) -join ", "))

Step "what of others' is in it"
# the licence texts no part brings with it (review P2W), each checked for what it is
$licenceFiles = [ordered]@{
    "llama.cpp-$LlamaBuild-LICENSE.txt" = "MIT License"
    "FunASR-MODEL_LICENSE.txt" = "FunASR Model Open Source License Agreement"
    "espeak-ng-COPYING.txt" = "GNU GENERAL PUBLIC LICENSE"
    "cppjieba-LICENSE.txt" = "The MIT License"
}
New-Item -ItemType Directory -Force -Path (Join-Path $stage "licenses") | Out-Null
foreach ($entry in $licenceFiles.GetEnumerator()) {
    $from = Join-Path $Licenses $entry.Key
    if (-not (Test-Path -LiteralPath $from -PathType Leaf)) { throw "no licence text $($entry.Key) in $Licenses" }
    if ((Get-Content -LiteralPath $from -Raw -Encoding UTF8).IndexOf($entry.Value) -lt 0) { throw "$from is not the $($entry.Value)" }
    Copy-Item -LiteralPath $from -Destination (Join-Path $stage "licenses")
}
# the Apache License 2.0 text, for the parts under it that bring no copy of their own: Kokoro's is that text
$apache = Join-Path $Kokoro "LICENSE"
$apacheText = if (Test-Path -LiteralPath $apache -PathType Leaf) { Get-Content -LiteralPath $apache -Raw -Encoding UTF8 } else { "" }
if ($apacheText.IndexOf("Apache License") -lt 0 -or $apacheText.IndexOf("Version 2.0, January 2004") -lt 0) { throw "$apache is not the Apache License 2.0" }
Copy-Item -LiteralPath $apache -Destination (Join-Path $stage "licenses\Apache-2.0.txt")
# the code llama.cpp builds into llama-server from its vendor folder, whose notices its Windows build leaves out
# (review P2X): fetched from the same tag; the rest of that folder is public domain or Unlicense (THIRD-PARTY.txt)
$vendor = [ordered]@{
    "cpp-httplib-LICENSE.txt" = "Copyright (c) 2017 yhirose"; "nlohmann-json-LICENSE.txt" = "Niels Lohmann"
    "xxhash-LICENSE.txt" = "Yann Collet"; "rotate-bits-LICENSE.md" = "William Casarin"; "sha256-LICENSE.txt" = "Public domain"
}
New-Item -ItemType Directory -Force -Path (Join-Path $stage "licenses\llama.cpp-$LlamaBuild-vendor") | Out-Null
foreach ($entry in $vendor.GetEnumerator()) {
    $from = Join-Path $Licenses "llama.cpp-$LlamaBuild-vendor\$($entry.Key)"
    if (-not (Test-Path -LiteralPath $from -PathType Leaf) -or (Get-Content -LiteralPath $from -Raw -Encoding UTF8).IndexOf($entry.Value) -lt 0) {
        throw "no licence text $($entry.Key) of llama.cpp $LlamaBuild's vendor folder in $Licenses"
    }
    Copy-Item -LiteralPath $from -Destination (Join-Path $stage "licenses\llama.cpp-$LlamaBuild-vendor")
}
# eSpeak NG's source for the espeak-ng-data Kokoro brings, GPL-3.0 section 6 (review P2X): the source of the eSpeak NG
# sherpa-onnx builds with, by the SHA-256 its cmake pins
if (-not $NoVoice) {
    if ((Get-FileHash -LiteralPath $EspeakSource -Algorithm SHA256).Hash.ToLower() -ne $EspeakSourceSha256) { throw "$EspeakSource is not the eSpeak NG source sherpa-onnx pins" }
    New-Item -ItemType Directory -Force -Path (Join-Path $stage "licenses\sources") | Out-Null
    Copy-Item -LiteralPath $EspeakSource -Destination (Join-Path $stage "licenses\sources")
    # and how the data was built from it: the script, the list of what it made, and the record of the build
    foreach ($name in @("build-espeak-ng-data.sh", "espeak-ng-data.sha256", "espeak-ng-data-BUILD.txt")) {
        Copy-Item -LiteralPath (Join-Path $EspeakData $name) -Destination (Join-Path $stage "licenses\sources")
    }
}
$espeakZip = Split-Path $EspeakSource -Leaf
foreach ($own in @("runtime\hub\LICENSE.txt", "llm\llama-server\LICENSE-LLVM-OpenMP")) {
    if (-not (Test-Path -LiteralPath (Join-Path $stage $own) -PathType Leaf)) { throw "the package lacks $own" }
}
if (-not $NoVoice -and -not (Test-Path -LiteralPath (Join-Path $stage "models\voice\kokoro-multi-lang-v1_1\LICENSE") -PathType Leaf)) {
    throw "the package lacks Kokoro's LICENSE"
}
# each part with the licence its own page declares (checked 11/23 and 11/24 on Hugging Face and GitHub)
$notice = @"
S2I Hub: what of others' is in this package
===========================================

Each part, the licence it is under, where its licence text is in this package, and where it comes from. The Python
packages' own licence files are beside each package in runtime\*\Lib\site-packages.

Nothing of others' is changed in this package: each part is as it was downloaded from where it is named below, and
where a part is a conversion or quantization of a model, it is the converter's, as they published it. The one part
made here is Kokoro's espeak-ng-data, built from eSpeak NG's source with nothing in it changed (below). None of the
upstream repositories below has a NOTICE file (looked for on 11/24).

Python 3.12 (runtime\hub, runtime\voice)
    PSF License 2.0, runtime\hub\LICENSE.txt                         https://www.python.org/
Python packages (runtime\*\Lib\site-packages)
    each its own, beside it
llama.cpp $LlamaBuild, llama-server and the ggml libraries (llm\llama-server), its Windows Vulkan build as released
    MIT, Copyright (c) 2023-2026 The ggml authors, licenses\llama.cpp-$LlamaBuild-LICENSE.txt
                                                                      https://github.com/ggml-org/llama.cpp
    libomp.dll: LLVM OpenMP, llm\llama-server\LICENSE-LLVM-OpenMP
    what it builds in from its vendor folder, at the same tag (licenses\llama.cpp-$LlamaBuild-vendor):
      cpp-httplib (MIT, yhirose), nlohmann json (MIT, Niels Lohmann), xxHash (BSD-2-Clause, Yann Collet),
      rotate-bits (MIT, William Casarin), sha256 (public domain, Igor Pavlov); and with no notice to carry:
      sha1 (public domain, Steve Reid); miniaudio (public domain (Unlicense) or MIT No Attribution, taken as public
      domain); stb_image (MIT or public domain (Unlicense), taken as public domain); sheredom's subprocess.h
      (public domain, the Unlicense)
Qwen3.5-4B by the Qwen team, Alibaba Cloud; GGUF Q4_K_M by lmstudio-community (models\llm)
    Apache-2.0, licenses\Apache-2.0.txt                               https://huggingface.co/Qwen/Qwen3.5-4B
Qwen3-TTS-12Hz-1.7B-CustomVoice by the Qwen team (models\voice\hf)
    Apache-2.0, licenses\Apache-2.0.txt                               https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
Qwen3-ASR-0.6B by the Qwen team (models\voice\hf, and sherpa-onnx's int8 conversion)
    Apache-2.0, licenses\Apache-2.0.txt                               https://huggingface.co/Qwen/Qwen3-ASR-0.6B-hf
Kokoro-82M v1.1-zh by hexgrad, as converted by sherpa-onnx (models\voice\kokoro-multi-lang-v1_1)
    Apache-2.0, models\voice\kokoro-multi-lang-v1_1\LICENSE           https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh
    except its espeak-ng-data, which is built for this package (below); the rest as sherpa-onnx's
    kokoro-multi-lang-v1_1 download has it
    its espeak-ng-data: eSpeak NG's compiled data, GPL-3.0, licenses\espeak-ng-COPYING.txt
      built for this package from its source, licenses\sources\$espeakZip, by
      licenses\sources\build-espeak-ng-data.sh, nothing in the source changed; what it made is listed in
      licenses\sources\espeak-ng-data.sha256, and how and where it was built, and how it compares with the data
      sherpa-onnx ships, in licenses\sources\espeak-ng-data-BUILD.txt. The source is csukuangfj/espeak-ng (a fork of
      rhasspy/espeak-ng, eSpeak NG 1.52-dev) at the commit and SHA-256 pinned in sherpa-onnx's
      cmake/espeak-ng-for-piper.cmake, v1.10.46 to v1.12.0. The source's own licence files (COPYING, COPYING.APACHE,
      COPYING.BSD2, COPYING.UCD) are in it.
                                                                      https://github.com/csukuangfj/espeak-ng
                                                                      https://github.com/espeak-ng/espeak-ng
    its dict: CppJieba's dictionaries as csukuangfj/cppjieba (a fork of yanyiwu/cppjieba) released them for
      sherpa-onnx, release sherpa-onnx-2024-04-19, dict.tar.bz2; MIT, licenses\cppjieba-LICENSE.txt
                                                                      https://github.com/csukuangfj/cppjieba/releases/tag/sherpa-onnx-2024-04-19
                                                                      https://github.com/yanyiwu/cppjieba
    its date-zh.fst, number-zh.fst, phone-zh.fst: the Chinese text rules of icefall-tts-aishell3-vits-low-2024-04-06
      by csukuangfj (data/date.fst, data/number.fst, data/phone.fst at revision 57345c00), Apache-2.0,
      licenses\Apache-2.0.txt
                                                                      https://huggingface.co/csukuangfj/icefall-tts-aishell3-vits-low-2024-04-06
sherpa-onnx, its keyword spotter and model conversions (models\voice\sherpa-onnx-*)
    Apache-2.0, licenses\Apache-2.0.txt                               https://github.com/k2-fsa/sherpa-onnx
3D-Speaker CAM++ speaker model, as converted by sherpa-onnx (models\voice\speaker)
    Apache-2.0, licenses\Apache-2.0.txt                               https://github.com/modelscope/3D-Speaker
SenseVoice Small, Cantonese fine-tune sensevoice_small_yue (WSYue-ASR, ASLP-lab), int8 by sherpa-onnx
(models\voice\sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09)
    model name SenseVoiceSmall, by FunAudioLLM, Alibaba Group; fine-tuned by ASLP-lab
    FunASR Model Open Source License Agreement 1.1, licenses\FunASR-MODEL_LICENSE.txt: keep the model name and say
    where it is from and who made it when passing it on
                                                                      https://huggingface.co/FunAudioLLM/SenseVoiceSmall
                                                                      https://huggingface.co/ASLP-lab/WSYue-ASR
"@
[IO.File]::WriteAllText((Join-Path $stage "THIRD-PARTY.txt"), (($notice -replace "`r?`n", "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding $false))

Step "checking what is in it"
$root = (Resolve-Path $stage).Path
$all = @(Get-ChildItem -LiteralPath (Long $root) -Recurse -Force)
$links = @($all | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })
if ($links) { throw ("links in the package: " + (($links | Select-Object -First 5 | ForEach-Object FullName) -join ", ")) }
$secret = @($all | Where-Object { -not $_.PSIsContainer -and ($_.Name -match '\.(pem|key|elf|hex)$' -or $_.Name -eq "memfault.conf" -or $_.Name -like "gateway-*") } |
    Where-Object { $_.FullName -notmatch '\\certifi\\cacert\.pem$' })
if ($secret) { throw ("not for the package: " + (($secret | Select-Object -First 5 | ForEach-Object FullName) -join ", ")) }
# no record of this computer's folders in what is read as text: install records, path files and the Hub's own
$here_ = @($env:USERPROFILE, (Split-Path (Split-Path $repo))) | Select-Object -Unique
$named = @($all | Where-Object { -not $_.PSIsContainer -and $_.Extension -in @(".pth", ".json", ".cfg", ".txt", ".py", ".ps1", ".cmd", ".js", ".html") -and $_.Length -lt 4MB } |
    Where-Object { $text = [IO.File]::ReadAllText($_.FullName); [bool]($here_ | Where-Object { $text.IndexOf($_, [StringComparison]::OrdinalIgnoreCase) -ge 0 }) })
if ($named) { throw ("files that name this computer's folders: " + (($named | Select-Object -First 5 | ForEach-Object FullName) -join ", ")) }

Step "the manifest"
$files = [ordered]@{}
$total = 0
foreach ($file in $all | Where-Object { -not $_.PSIsContainer } | Sort-Object FullName) {
    $name = $file.FullName.Substring((Long $root).Length + 1) -replace '\\', '/'
    $stream = [IO.File]::OpenRead((Long $file.FullName))
    try { $hash = (([Security.Cryptography.SHA256]::Create().ComputeHash($stream)) | ForEach-Object { $_.ToString("x2") }) -join "" }
    finally { $stream.Dispose() }
    $files[$name] = [ordered]@{ bytes = $file.Length; sha256 = $hash }
    $total += $file.Length
}
$manifest = [ordered]@{
    product = "S2I Hub"; format = 2; commit = $full; built = (Get-Date).ToString("s"); voice = -not $NoVoice
    preview = [bool]$Preview; lacks = $gaps
    python = (Version-Of $HubVenv); gateway_builds = $shipped; radar_builds = @($radar | ForEach-Object Name); llm = $llm
    bytes = $total; files = $files
}
$text = $manifest | ConvertTo-Json -Depth 5
[IO.File]::WriteAllText((Join-Path $stage "manifest.json"), $text, (New-Object Text.UTF8Encoding $false))
$digest = (Get-FileHash -LiteralPath (Join-Path $stage "manifest.json") -Algorithm SHA256).Hash.ToLower()

Rename-Item -LiteralPath $stage -NewName (Split-Path $final -Leaf)
# published beside the download, apart from it, for install.ps1 -ManifestSha256
[IO.File]::WriteAllText("$final.manifest.sha256", "$digest  manifest.json`n", (New-Object Text.UTF8Encoding $false))
Step ("done: {0} files, {1:N2} GB in {2}; manifest SHA-256 {3}" -f $files.Count, ($total / 1GB), $final, $digest)
