; S2I Hub's online setup: a small program that asks where to install, makes the folder, downloads the setup program and
; its .bin parts, checks each by SHA-256 as it comes, and runs it there (the user, 11/25: "通过下载器选择安装的地址然后自己
; 创建一个文件夹直接下载安装"). Made by make-online-setup.ps1 from a setup folder (make-setup.ps1) and the public address
; of each of its files.
;
; The files come into the setup's own temporary folder and are gone when it closes; the setup program unpacks and
; installs as it always does (install.ps1 checks every file against the package's manifest). No administrator rights.
;
; Its exit code: 0 installed; 21 the setup program failed (what happened is in its log); 22 it could not be run. A file
; that could not be downloaded, or was not the one published, stops it before anything is installed with Inno Setup's
; own 7 (the step before installing failed); its other codes (1 to 8) are its own too.
;
; /NoShortcuts=1 passes on to the setup program, for trying this out without shortcuts or a start at sign-in.

#ifndef Commit
  #define Commit "unknown"
#endif
#ifndef OutDir
  #define OutDir "."
#endif
#ifndef FileList
  #error FileList must be given: /DFileList="<the list of files to download>"
#endif
#ifndef LogDir
  #define LogDir "{localappdata}\S2I Hub"
#endif

[Setup]
AppId=S2IHubOnline
AppName=S2I Hub
AppVersion={#Commit}
AppPublisher=ESE 5180 T03
; chosen on its own page; a folder picked by Browse gets "S2I Hub" put after it, so the install has a folder of its own
DefaultDirName={localappdata}\Programs\S2I Hub
AppendDefaultDirName=yes
DirExistsWarning=no
DisableDirPage=no
CreateAppDir=yes
Uninstallable=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=S2I-Hub-Online-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
DisableReadyPage=no
SetupLogging=yes
; the download is about 11 GB and the setup program unpacks about 14 GB before it installs another 14 GB
ExtraDiskSpaceRequired=42000000000

[Messages]
ReadyLabel1=S2I Hub will be downloaded (about 11 GB) and installed into the folder below.
FinishedLabel=S2I Hub is installed. Open it from the desktop.

[Code]
var
  DownloadPage: TDownloadWizardPage;
  Failed: Integer;
  Note: String;

#include FileList

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Downloading S2I Hub', 'About 11 GB. Each part is checked as it comes.', nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

// The folder is the install's alone: install.ps1 takes only an empty folder or an earlier install of S2I Hub
function NextButtonClick(CurPageID: Integer): Boolean;
var
  Found: TFindRec;
  Dir: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Dir := WizardDirValue;
    if DirExists(Dir) and not FileExists(AddBackslash(Dir) + 'install.json') then
      if FindFirst(AddBackslash(Dir) + '*', Found) then
      try
        repeat
          if (Found.Name <> '.') and (Found.Name <> '..') then
          begin
            MsgBox(Dir + ' already has other things in it. Choose an empty folder, or one where S2I Hub is installed.',
                   mbError, MB_OK);
            Result := False;
            Exit;
          end;
        until not FindNext(Found);
      finally
        FindClose(Found);
      end;
  end;
end;

// Downloaded before anything is installed, silent installs too: a part that does not come, or is not the one
// published, stops the setup with nothing installed
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  DownloadPage.Clear;
  AddFiles(DownloadPage);
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
    except
      if DownloadPage.AbortedByUser then
        Result := 'The download was stopped. Nothing was installed.'
      else
        Result := 'S2I Hub could not be downloaded: ' + GetExceptionMessage + '. Nothing was installed.';
      Log(Result);
    end;
  finally
    DownloadPage.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Checking every file and installing S2I Hub. This takes several minutes...';
    Params := '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="' + ExpandConstant('{#LogDir}\setup-online.log') + '"' +
              ' /Target="' + RemoveBackslashUnlessRoot(ExpandConstant('{app}')) + '"';
    if ExpandConstant('{param:NoShortcuts|0}') = '1' then
      Params := Params + ' /NoShortcuts=1';
    ForceDirectories(ExpandConstant('{#LogDir}'));
    if not Exec(ExpandConstant('{tmp}\S2I-Hub-Setup.exe'), Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      Failed := 22;
      Note := 'The setup program could not be run: ' + SysErrorMessage(ResultCode);
    end
    else if ResultCode <> 0 then
    begin
      Failed := 21;
      Note := 'S2I Hub could not be installed (' + IntToStr(ResultCode) + '). What happened is in ' +
              ExpandConstant('{#LogDir}') + '\install.log.';
    end;
    if Failed <> 0 then
    begin
      Log(Note);
      SuppressibleMsgBox(Note, mbError, MB_OK, IDOK);
    end
    else
      Log('S2I Hub installed in ' + ExpandConstant('{app}'));
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and (Failed <> 0) then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'S2I Hub was not installed';
    WizardForm.FinishedLabel.Caption := Note;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := Failed;
end;
