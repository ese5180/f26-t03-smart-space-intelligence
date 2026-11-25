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
; It runs setup-run.ps1 with -File, each path an argument of its own: no path is ever read as PowerShell (review P3E: a
; path with a typographic quote in it, put into PowerShell in quotes, ended the string).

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
; the setup's own way into install.ps1, beside the package and not in it (the package is checked against its manifest)
Source: "setup-run.ps1"; DestDir: "{tmp}"; Flags: ignoreversion

[Code]
var
  LogFile: String;
  Failed: Integer;   // 0, or the exit code to end with: 10 install.ps1 failed, 11 it could not be run

function Arg(Name, Value: String): String;
begin
  // one argument, in double quotes: none can be in a Windows path, and none of these paths ends in a backslash
  Result := ' ' + Name + ' "' + Value + '"';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
  Shell: String;
  Target: String;
begin
  if CurStep = ssPostInstall then
  begin
    LogFile := ExpandConstant('{#LogDir}\install.log');
    ForceDirectories(ExtractFileDir(LogFile));
    WizardForm.StatusLabel.Caption := 'Checking every file and installing S2I Hub. This takes several minutes...';
    Shell := ExpandConstant('{#Shell}');
    // setup-run.ps1 runs install.ps1, everything it says into the log as UTF-8 text, and passes its exit code on; one
    // that stops on an error says it in the log and ends with 1
    Params := '-NoProfile -ExecutionPolicy Bypass' + Arg('-File', ExpandConstant('{tmp}\setup-run.ps1')) +
              Arg('-Script', ExpandConstant('{tmp}\p\install.ps1')) + Arg('-Log', LogFile) + ' {#InstallArgs}';
    // where to install, as the online setup chose it (/Target="<folder>"); install.ps1 takes only an empty folder
    // or an earlier install. /NoShortcuts=1 for trying the online setup out (the user, 11/25: a downloader that asks
    // where to install, makes its folder and installs)
    Target := RemoveBackslashUnlessRoot(ExpandConstant('{param:Target|}'));
    if '{#TryTarget}' <> '' then
      Params := Params + Arg('-Target', '{#TryTarget}') + ' -NoShortcuts'
    else if Target <> '' then
    begin
      Params := Params + Arg('-Target', Target);
      if ExpandConstant('{param:NoShortcuts|0}') = '1' then
        Params := Params + ' -NoShortcuts';
    end;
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
    else if ResultCode = 12 then
    begin
      // setup-run.ps1: the log could not be begun (nothing was run) or written to on the way (review P3F)
      Failed := 10;
      Log('install.ps1 could not write its log (12): ' + LogFile);
    end
    else if ResultCode <> 0 then
    begin
      Failed := 10;
      Log('install.ps1 failed (' + IntToStr(ResultCode) + '): ' + LogFile);
    end
    else
      Log('install.ps1 finished');
    // suppressible, so that a silent install (/VERYSILENT /SUPPRESSMSGBOXES) is not left waiting on a message
    if (Failed = 10) and (ResultCode = 12) then
      SuppressibleMsgBox('S2I Hub could not be installed: its log could not be written at ' + LogFile + '.', mbError, MB_OK, IDOK)
    else if Failed <> 0 then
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
