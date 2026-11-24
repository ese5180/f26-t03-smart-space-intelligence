; S2I Hub's setup program: one .exe and its .bin parts, made from a package folder that build.ps1 built.
;   powershell -ExecutionPolicy Bypass -File packaging\make-setup.ps1 -Package "<the package folder>"
; It unpacks the package into a folder of its own under the user's temp folder and runs the package's install.ps1, which
; checks every file against the manifest by SHA-256 (a part of the download that came damaged is caught there) and does
; the install as it always does. Removing S2I Hub stays with its own uninstall.ps1 (Start menu), so this setup leaves no
; uninstaller of its own. No administrator rights.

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
  ; for a preview, -Preview; for a try-out, a -Target of its own and -NoShortcuts. A release passes none
  #define InstallArgs ""
#endif

[Setup]
AppId=S2IHub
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

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
begin
  if CurStep = ssPostInstall then
  begin
    LogFile := ExpandConstant('{localappdata}\S2I Hub\install.log');
    ForceDirectories(ExtractFileDir(LogFile));
    WizardForm.StatusLabel.Caption := 'Checking every file and installing S2I Hub. This takes several minutes...';
    Params := '/c powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\p\install.ps1') +
              '" {#InstallArgs} > "' + LogFile + '" 2>&1';
    // suppressible, so that a silent install (/VERYSILENT /SUPPRESSMSGBOXES) is not left waiting on a message
    if not Exec(ExpandConstant('{cmd}'), Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
    begin
      Log('install.ps1 failed (' + IntToStr(ResultCode) + '): ' + LogFile);
      SuppressibleMsgBox('S2I Hub could not be installed. What happened is in ' + LogFile + '.', mbError, MB_OK, IDOK);
    end
    else
    begin
      Log('install.ps1 finished');
      SuppressibleMsgBox('S2I Hub is installed. Open it from the desktop.', mbInformation, MB_OK, IDOK);
    end;
  end;
end;
