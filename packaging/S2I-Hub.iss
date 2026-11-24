; S2I Hub's setup program: one .exe and its .bin parts, made from a package folder that build.ps1 built.
;   powershell -ExecutionPolicy Bypass -File packaging\make-setup.ps1 -Package "<the package folder>"
; It unpacks the package into a folder of its own under the user's temp folder and runs the package's install.ps1, which
; checks every file against the manifest by SHA-256 (a part of the download that came damaged is caught there) and does
; the install as it always does. Removing S2I Hub stays with its own uninstall.ps1 (Start menu), so this setup leaves no
; uninstaller of its own. No administrator rights.
;
; Its exit code: 0 installed; 10 install.ps1 ran and failed (what happened is in the log); 11 install.ps1 could not be
; run at all (cmd not started, or no PowerShell for it to run install.ps1 with). Inno Setup's own codes (1 to 8) are
; for the setup program itself (review P2W: a silent install that failed ended with 0).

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
; for trying the setup program out on small packages, apart from a real install: its own id, log folder and runner
#ifndef AppId
  #define AppId "S2IHub"
#endif
#ifndef LogDir
  #define LogDir "{localappdata}\S2I Hub"
#endif
#ifndef Runner
  #define Runner "{cmd}"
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

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
  Shell: String;
begin
  if CurStep = ssPostInstall then
  begin
    LogFile := ExpandConstant('{#LogDir}\install.log');
    ForceDirectories(ExtractFileDir(LogFile));
    WizardForm.StatusLabel.Caption := 'Checking every file and installing S2I Hub. This takes several minutes...';
    Shell := ExpandConstant('{#Shell}');
    // the whole command in one more pair of quotes: cmd /c takes off the first and the last (review P2X)
    Params := '/c ""' + Shell + '" -NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\p\install.ps1') +
              '" {#InstallArgs}';
    if '{#TryTarget}' <> '' then
      Params := Params + ' -Target "{#TryTarget}" -NoShortcuts';
    Params := Params + ' > "' + LogFile + '" 2>&1"';
    if not FileExists(Shell) then
    begin
      // no PowerShell to run install.ps1 with: cmd would only have said 1 (review P2X)
      Failed := 11;
      Log('install.ps1 could not be run: there is no PowerShell at ' + Shell);
    end
    else if not Exec(ExpandConstant('{#Runner}'), Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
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
