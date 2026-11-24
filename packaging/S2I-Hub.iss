; S2I Hub's setup program: one .exe and its .bin parts, made from a package folder that build.ps1 built.
;   powershell -ExecutionPolicy Bypass -File packaging\make-setup.ps1 -Package "<the package folder>"
; It unpacks the package into a folder of its own under the user's temp folder and runs the package's install.ps1, which
; checks every file against the manifest by SHA-256 (a part of the download that came damaged is caught there) and does
; the install as it always does. Removing S2I Hub stays with its own uninstall.ps1 (Start menu), so this setup leaves no
; uninstaller of its own. No administrator rights.
;
; Its exit code: 0 installed; 10 install.ps1 ran and failed (what happened is in the log); 11 install.ps1 could not be
; run at all (no PowerShell, or one that would not start). Inno Setup's own codes (1 to 8) are for the setup program
; itself (review P2W: a silent install that failed ended with 0).
;
; PowerShell is started by itself, not through cmd, and writes the log itself: cmd /c expanded a %NAME% in the paths it
; was given (the user's temp folder, the log's), and an install into a folder with one in it failed (review P3D, B-162).
; Every path is handed over in single quotes, a quote in it doubled: nothing in it is read as PowerShell.

#ifndef Package
  #error Package must be given: /DPackage="<the package folder>"
#endif
#ifndef Commit
  #define Commit "unknown"
#endif
#ifndef OutDir
  #define OutDir "."
#endif
#ifndef InstallArgs
  ; for a preview, -Preview. A release passes none
  #define InstallArgs ""
#endif
#ifndef TryTarget
  ; a setup to try out installs into a folder of its own, spaces and all, with no shortcuts
  #define TryTarget ""
#endif
; for trying the setup program out on small packages, apart from a real install: its own id and log folder
#ifndef AppId
  #define AppId "S2IHub"
#endif
#ifndef LogDir
  #define LogDir "{localappdata}\S2I Hub"
#endif
#ifndef Shell
  ; Windows PowerShell by its own path, not by the PATH: one that is not there is told before anything is run
  #define Shell "{sys}\WindowsPowerShell\v1.0\powershell.exe"
#endif

[Setup]
AppId={#AppId}
AppName=S2I Hub
AppVersion={#Commit}
AppPublisher=ESE 5180 T03
DefaultDirName={localappdata}\Programs\S2I Hub
CreateAppDir=no
Uninstallable=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=S2I-Hub-Setup
; about 11 GB: in parts of 1.9 GB, kept beside the .exe
DiskSpanning=yes
DiskSliceSize=1900000000
; the models are already compressed; the runtimes are not, and gain a little
Compression=lzma2/fast
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=8
SolidCompression=no
WizardStyle=modern
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
SetupLogging=yes

[Files]
; into a short folder: the package's deepest paths are 164 characters
Source: "{#Package}\*"; DestDir: "{tmp}\p"; Flags: recursesubdirs createallsubdirs ignoreversion

[Code]
var
  LogFile: String;
  Failed: Integer;   // 0, or the exit code to end with: 10 install.ps1 failed, 11 it could not be run

function PsQuoted(Text: String): String;
begin
  // a PowerShell string that is only ever text: in single quotes, a single quote in it doubled
  StringChangeEx(Text, #39, #39#39, True);
  Result := #39 + Text + #39;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
  Script: String;
  Shell: String;
begin
  if CurStep = ssPostInstall then
  begin
    LogFile := ExpandConstant('{#LogDir}\install.log');
    ForceDirectories(ExtractFileDir(LogFile));
    WizardForm.StatusLabel.Caption := 'Checking every file and installing S2I Hub. This takes several minutes...';
    Shell := ExpandConstant('{#Shell}');
    // install.ps1 run in this PowerShell, everything it says into the log as text, and its exit code passed on; one
    // that stops on an error says it in the log and ends with 1
    Script := '$global:LASTEXITCODE = 0; try { & ' + PsQuoted(ExpandConstant('{tmp}\p\install.ps1')) + ' {#InstallArgs}';
    if '{#TryTarget}' <> '' then
      Script := Script + ' -Target ' + PsQuoted('{#TryTarget}') + ' -NoShortcuts';
    Script := Script + ' *>&1 | ForEach-Object { if ($_ -is [Management.Automation.ErrorRecord]) { ($_ | Out-String).TrimEnd() } else { [string]$_ } }' +
              ' | Out-File -LiteralPath ' + PsQuoted(LogFile) + ' -Encoding utf8 -Width 4096; $code = $LASTEXITCODE }' +
              ' catch { ($_ | Out-String) | Out-File -LiteralPath ' + PsQuoted(LogFile) + ' -Append -Encoding utf8 -Width 4096; $code = 1 };' +
              ' exit $code';
    // no double quote is in it (none can be in a Windows path), so the whole of it is one argument
    Params := '-NoProfile -ExecutionPolicy Bypass -Command "' + Script + '"';
    if not FileExists(Shell) then
    begin
      // no PowerShell to run install.ps1 with: cmd would only have said 1 (review P2X)
      Failed := 11;
      Log('install.ps1 could not be run: there is no PowerShell at ' + Shell);
    end
    else if not Exec(Shell, Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      Failed := 11;
      Log('install.ps1 could not be run: ' + SysErrorMessage(ResultCode));
    end
    else if ResultCode <> 0 then
    begin
      Failed := 10;
      Log('install.ps1 failed (' + IntToStr(ResultCode) + '): ' + LogFile);
    end
    else
      Log('install.ps1 finished');
    // suppressible, so that a silent install (/VERYSILENT /SUPPRESSMSGBOXES) is not left waiting on a message
    if Failed <> 0 then
      SuppressibleMsgBox('S2I Hub could not be installed. What happened is in ' + LogFile + '.', mbError, MB_OK, IDOK)
    else
      SuppressibleMsgBox('S2I Hub is installed. Open it from the desktop.', mbInformation, MB_OK, IDOK);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  // the last page says what happened, not the wizard's own "has finished installing"
  if (CurPageID = wpFinished) and (Failed <> 0) then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'S2I Hub was not installed';
    WizardForm.FinishedLabel.Caption := 'What happened is in ' + LogFile + '.';
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := Failed;
end;
