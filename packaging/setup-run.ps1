# The setup program's way into install.ps1 (S2I-Hub.iss runs it with -File). Every path comes as an argument of its
# own and is never read as PowerShell, so nothing in a path, a quote of any kind, a % or a $, is taken for anything but
# itself (review P3E, B-162: a path with a typographic quote in it ended the string it had been put in). All that
# install.ps1 says goes into the log as UTF-8 text, what stopped it too, and its exit code is this one's. A log that
# cannot be begun runs nothing and ends with 12, and one that cannot be written to on the way never ends with 0
# (review P3F: a log that could not be opened ran nothing, and the setup said it was installed).
param(
    [Parameter(Mandatory)] [string]$Script,
    [Parameter(Mandatory)] [string]$Log,
    [string]$Target,
    [switch]$NoShortcuts,
    [switch]$Preview
)
$ErrorActionPreference = "Stop"
$LogFailed = 12
try {
    [IO.File]::WriteAllText($Log, "", (New-Object Text.UTF8Encoding $false))
} catch {
    [Console]::Error.WriteLine("The install log could not be begun at ${Log}: $($_.Exception.Message)")
    exit $LogFailed
}
$pass = @{}
if ($Target) { $pass.Target = $Target }
if ($NoShortcuts) { $pass.NoShortcuts = $true }
if ($Preview) { $pass.Preview = $true }
$global:LASTEXITCODE = 0
$code = 1   # till install.ps1 is seen to end
try {
    & $Script @pass *>&1 |
        ForEach-Object { if ($_ -is [Management.Automation.ErrorRecord]) { ($_ | Out-String).TrimEnd() } else { [string]$_ } } |
        Out-File -LiteralPath $Log -Append -Encoding utf8 -Width 4096
    $code = if ($null -eq $LASTEXITCODE) { 0 } else { $LASTEXITCODE }
} catch {
    $code = 1
    $stopped = $_
    try {
        ($stopped | Out-String) | Out-File -LiteralPath $Log -Append -Encoding utf8 -Width 4096
    } catch {
        [Console]::Error.WriteLine("The install log could not be written at ${Log}: $($_.Exception.Message)")
        $code = $LogFailed
    }
}
exit $code
