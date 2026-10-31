# Set up S2I Hub on a Windows computer: a Python environment, its packages and a desktop icon.
# Run from anywhere: powershell -ExecutionPolicy Bypass -File software\hub\install.ps1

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

$desktop = [Environment]::GetFolderPath("Desktop")
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop "S2I Hub.lnk"))
$shortcut.TargetPath = Join-Path $venv "Scripts\pythonw.exe"
$shortcut.Arguments = "`"$(Join-Path $hub 'app.py')`""
$shortcut.WorkingDirectory = $hub
$shortcut.IconLocation = Join-Path $hub "icon.ico"
$shortcut.Save()
Write-Output "Done. Open S2I Hub from the desktop."
