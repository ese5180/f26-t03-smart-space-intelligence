# Set up S2I Hub on a Windows computer: a Python environment, its packages and a desktop icon.
# Run from anywhere: powershell -ExecutionPolicy Bypass -File software\hub\install.ps1
# Add -Voice for the voice assistant on the speaker node: sherpa-onnx and its models, about 320 MB from the
# k2-fsa/sherpa-onnx releases on GitHub (Apache-2.0), into %USERPROFILE%\.s2i\voice-models.
param([switch]$Voice)

$ErrorActionPreference = "Stop"
$hub = $PSScriptRoot
$venv = Join-Path $env:USERPROFILE ".s2i\venvs\hub"

$python = Get-Command py -ErrorAction SilentlyContinue
if ($python) { $make = @("py", "-3.12") } else { $make = @("python") }
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    Write-Output "Creating the Python environment"
    & $make[0] $make[1..($make.Length - 1)] -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 is needed. Install it from python.org, then run this again." }
}

Write-Output "Installing packages"
& (Join-Path $venv "Scripts\python.exe") -m pip install --quiet --no-cache-dir -r (Join-Path $hub "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Installing the packages failed. Check the internet connection and run this again." }

if ($Voice) {
    Write-Output "Installing the voice assistant"
    & (Join-Path $venv "Scripts\python.exe") -m pip install --quiet --no-cache-dir "sherpa-onnx==2.0.2" numpy
    if ($LASTEXITCODE -ne 0) { throw "Installing sherpa-onnx failed. Check the internet connection and run this again." }
    $models = Join-Path $env:USERPROFILE ".s2i\voice-models"
    New-Item -ItemType Directory -Force $models | Out-Null
    $base = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
    $files = @(
        @{url = "$base/asr-models/silero_vad.onnx"; name = "silero_vad.onnx"},
        @{url = "$base/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09.tar.bz2"; name = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"},
        @{url = "$base/tts-models/kokoro-int8-multi-lang-v1_1.tar.bz2"; name = "kokoro-int8-multi-lang-v1_1"}
    )
    foreach ($file in $files) {
        $target = Join-Path $models $file.name
        if (Test-Path $target) { Write-Output "  have $($file.name)"; continue }
        $download = Join-Path $models ([IO.Path]::GetFileName($file.url))
        Write-Output "  fetching $($file.url)"
        Invoke-WebRequest -Uri $file.url -OutFile $download -UseBasicParsing
        if ($download.EndsWith(".tar.bz2")) {
            tar -xjf $download -C $models
            if ($LASTEXITCODE -ne 0) { throw "Unpacking $download failed" }
            Remove-Item $download
        }
    }
}

$desktop = [Environment]::GetFolderPath("Desktop")
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop "S2I Hub.lnk"))
$shortcut.TargetPath = Join-Path $venv "Scripts\pythonw.exe"
$shortcut.Arguments = "`"$(Join-Path $hub 'app.py')`""
$shortcut.WorkingDirectory = $hub
$shortcut.IconLocation = Join-Path $hub "icon.ico"
$shortcut.Save()
Write-Output "Done. Open S2I Hub from the desktop."
