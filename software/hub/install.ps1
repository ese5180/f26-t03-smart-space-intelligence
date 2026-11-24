# Set up S2I Hub on a Windows computer: a Python environment, its packages and a desktop icon.
# Run from anywhere: powershell -ExecutionPolicy Bypass -File software\hub\install.ps1
# Add -Voice for the voice assistant on the speaker node. It makes a second environment (%USERPROFILE%\.s2i\venvs\voice)
# that runs the speech models apart from the Hub, about 11 GB in all:
#   PyTorch 2.15 for CUDA 13.2 (RTX 50 cards need CUDA 12.8 or later), transformers 5.15.1, faster-qwen3-tts 0.5.4,
#   silero-vad 6.2.3, sherpa-onnx 2.0.2, pywebrtc-audio 0.2.0 (WebRTC echo cancelling);
#   Qwen3-TTS-12Hz-0.6B-CustomVoice from Hugging Face (into its usual cache, where faster-qwen3-tts looks);
#   sherpa-onnx's zh-en keyword spotter and Qwen3-ASR-0.6B as int8 ONNX (recognition on the CPU) from its GitHub
#   releases, into %USERPROFILE%\.s2i\voice-models;
#   Qwen3.5-4B (Q4_K_M) for LM Studio, if LM Studio is installed.
param([switch]$Voice)

$ErrorActionPreference = "Stop"
$hub = $PSScriptRoot
$venv = Join-Path $env:USERPROFILE ".s2i\venvs\hub"

# A Python 3.12 environment at $path: by the py launcher where there is one, else by the python on PATH. Without the
# launcher the arguments were taken as "python python -m venv", and the error said Python 3.12 was missing when it was
# not; with it, the version was never checked (review C1-13, B-047). The version is asked before anything is made, so a
# wrong one leaves nothing to remove: removing what it made took a folder that was there before with it (Codex's
# review P2O).
function New-HubVenv([string]$path) {
    if (Get-Command py -ErrorAction SilentlyContinue) { $python = "py"; $first = @("-3.12") }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { $python = "python"; $first = @() }
    else { throw "Python 3.12 is needed. Install it from python.org, then run this again." }
    $version = & $python @first -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 is needed. Install it from python.org, then run this again." }
    if ($version -ne "3.12") { throw "Python 3.12 is needed, and the Python found is $version. Install 3.12 from python.org, then run this again." }
    & $python @first -m venv $path
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $path "Scripts\python.exe"))) {
        throw "The Python environment could not be made in $path."
    }
}

if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    Write-Output "Creating the Python environment"
    New-HubVenv $venv
}

Write-Output "Installing packages"
& (Join-Path $venv "Scripts\python.exe") -m pip install --quiet --no-cache-dir -r (Join-Path $hub "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Installing the packages failed. Check the internet connection and run this again." }

if ($Voice) {
    Write-Output "Installing the voice assistant (about 11 GB)"
    $voiceVenv = Join-Path $env:USERPROFILE ".s2i\venvs\voice"
    $vpy = Join-Path $voiceVenv "Scripts\python.exe"
    if (-not (Test-Path $vpy)) { New-HubVenv $voiceVenv }
    & $vpy -m pip install --quiet "torch==2.15.0" --index-url https://download.pytorch.org/whl/cu132
    if ($LASTEXITCODE -ne 0) { throw "Installing PyTorch failed." }
    # transformers is held at 5.15.1: the Qwen3-TTS code breaks on 5.23 (Mimi's upsample became read-only)
    & $vpy -m pip install --quiet "faster-qwen3-tts==0.5.4" "transformers==5.15.1" "silero-vad==6.2.3" "onnxruntime==1.32.0" "sherpa-onnx==2.0.2" "pywebrtc-audio==0.2.0" numpy scipy soundfile soxr accelerate
    if ($LASTEXITCODE -ne 0) { throw "Installing the speech packages failed." }
    $models = Join-Path $env:USERPROFILE ".s2i\voice-models"
    New-Item -ItemType Directory -Force $models | Out-Null
    $base = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
    foreach ($file in @("kws-models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20", "asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25")) {
        $name = Split-Path $file -Leaf
        if (Test-Path (Join-Path $models $name)) { Write-Output "  have $name"; continue }
        $download = Join-Path $models "$name.tar.bz2"
        Write-Output "  fetching $name"
        Invoke-WebRequest -Uri "$base/$file.tar.bz2" -OutFile $download -UseBasicParsing
        tar -xjf $download -C $models
        if ($LASTEXITCODE -ne 0) { throw "Unpacking $download failed" }
        Remove-Item $download
    }
    # Who is speaking (CAM++, Chinese and English, 28 MB, CPU): a conversation answers the voice that started it
    $speaker = Join-Path $models "speaker\3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
    if (-not (Test-Path $speaker)) {
        New-Item -ItemType Directory -Force (Split-Path $speaker) | Out-Null
        Write-Output "  fetching the speaker model"
        Invoke-WebRequest -Uri "$base/speaker-recongition-models/$(Split-Path $speaker -Leaf)" -OutFile $speaker -UseBasicParsing
    }
    Write-Output "  fetching Qwen3-TTS-0.6B from Hugging Face"
    & $vpy -c "from huggingface_hub import snapshot_download as s; s('Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice')"
    if ($LASTEXITCODE -ne 0) { throw "Fetching the speech models failed." }
    $lms = Join-Path $env:USERPROFILE ".lmstudio\bin\lms.exe"
    if (Test-Path $lms) {
        Write-Output "  fetching Qwen3.5-4B for LM Studio"
        & $lms get "https://huggingface.co/lmstudio-community/Qwen3.5-4B-GGUF@Q4_K_M" --gguf -y
    } else {
        Write-Output "  LM Studio is not installed: the assistant will understand by its rules alone"
    }
}

$desktop = [Environment]::GetFolderPath("Desktop")
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop "S2I Hub.lnk"))
$shortcut.TargetPath = Join-Path $venv "Scripts\pythonw.exe"
$shortcut.Arguments = "`"$(Join-Path $hub 'app.py')`""
$shortcut.WorkingDirectory = $hub
$shortcut.IconLocation = Join-Path $hub "icon.ico"
$shortcut.Save()
$close = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop "Close S2I Hub.lnk"))
$close.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$close.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $hub 'stop.ps1')`""
$close.WorkingDirectory = $hub
$close.IconLocation = Join-Path $env:SystemRoot "System32\shell32.dll,27"
$close.WindowStyle = 7
$close.Save()
Write-Output "Done. Open S2I Hub from the desktop; Close S2I Hub closes it and everything it runs."
