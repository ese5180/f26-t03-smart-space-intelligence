# The setup program's way into install.ps1 (S2I-Hub.iss runs it with -File). Every path comes as an argument of its
# own and is never read as PowerShell, so nothing in a path, a quote of any kind, a % or a $, is taken for anything but
# itself (review P3E, B-162: a path with a typographic quote in it ended the string it had been put in). All that
# install.ps1 says goes into the log as UTF-8 text, what stopped it too, and its exit code is this one's.
param(
    [Parameter(Mandatory)] [string]$Script,
    [Parameter(Mandatory)] [string]$Log,
    [string]$Target,
    [switch]$NoShortcuts,
    [switch]$Preview
)
$pass = @{}
if ($Target) { $pass.Target = $Target }
if ($NoShortcuts) { $pass.NoShortcuts = $true }
if ($Preview) { $pass.Preview = $true }
$global:LASTEXITCODE = 0
try {
    & $Script @pass *>&1 |
        ForEach-Object { if ($_ -is [Management.Automation.ErrorRecord]) { ($_ | Out-String).TrimEnd() } else { [string]$_ } } |
        Out-File -LiteralPath $Log -Encoding utf8 -Width 4096
    $code = $LASTEXITCODE
} catch {
    ($_ | Out-String) | Out-File -LiteralPath $Log -Append -Encoding utf8 -Width 4096
    $code = 1
}
exit $code
