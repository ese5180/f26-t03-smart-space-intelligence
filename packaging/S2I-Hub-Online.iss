; S2I Hub's online setup: a small program that asks where to install, makes the folder, downloads the setup program's
; .bin parts, checks each by SHA-256 as it comes, and runs the setup program there (the user, 11/25: "通过下载器选择安装的
; 地址然后自己创建一个文件夹直接下载安装"). Made by make-online-setup.ps1 from a setup folder (make-setup.ps1) and the public
; address of each .bin part. The setup program (4 MB) is inside this one, checked by its SHA-256 before it runs: Box makes
; no direct link to an .exe, and this program is the one people download, from the Box page.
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
#ifndef SetupExe
  #error SetupExe must be given: /DSetupExe="<the setup folder's S2I-Hub-Setup.exe>"
#endif
#ifndef SetupSha
  #error SetupSha must be given: /DSetupSha="<its SHA-256, as the setup folder's SHA256SUMS.txt says>"
#endif
#ifndef LogDir
  #define LogDir "{localappdata}\S2I Hub"
#endif
#ifndef DownloadBytes
  #define DownloadBytes "11100000000"
#endif
#ifndef PackageBytes
  #define PackageBytes "14600000000"
#endif
#ifndef MaxDir
  ; the longest install folder whose deepest file stays within Windows' 260 characters (make-online-setup.ps1 works it
  ; out from the package; install.ps1 checks it again)
  #define MaxDir "90"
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
; the install folder's own disk: the package installed there, and 5% as install.ps1 asks. The temp folder's disk,
; the download and the package unpacked, is checked before anything is downloaded (SpaceProblem), and both together when
; they are one disk
ExtraDiskSpaceRequired={#PackageBytes}

[Files]
; taken out into the temporary folder only when the parts have come (PrepareToInstall), next to them
Source: "{#SetupExe}"; DestName: "S2I-Hub-Setup.exe"; Flags: dontcopy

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

// Too long a path for Windows without long paths: the deepest file could not be opened, and the voice did not start
// (11/25). Checked before anything is downloaded; install.ps1 checks it again.
function TooDeep(Dir: String): String;
var
  LongPaths: Cardinal;
begin
  Result := '';
  if RegQueryDWordValue(HKLM, 'SYSTEM\CurrentControlSet\Control\FileSystem', 'LongPathsEnabled', LongPaths) and (LongPaths = 1) then
    Exit;
  if Length(RemoveBackslashUnlessRoot(Dir)) > {#MaxDir} then
    Result := Dir + ' is too long a path for Windows (' + IntToStr(Length(Dir)) + ' characters). Choose a folder whose path ' +
              'has at most {#MaxDir} characters.';
end;

// Room enough before anything is downloaded: the temp folder's disk takes the download and the package unpacked, the
// install folder's the package; one disk, all of it. 42 GB on the install folder's disk alone was asked for, and the
// temp folder's disk, not looked at, could fill half way (review of P3AT).
function GB(Bytes: Int64): String;
begin
  Result := Format('%.1f GB', [Bytes / 1073741824.0]);
end;

function SpaceProblem(Dir: String): String;
var
  TempFree, TempTotal, AppFree, AppTotal, TempNeeds, AppNeeds: Int64;
  TempDisk, AppDisk: String;
begin
  Result := '';
  TempDisk := ExtractFileDrive(ExpandConstant('{tmp}'));
  AppDisk := ExtractFileDrive(Dir);
  TempNeeds := {#DownloadBytes} + {#PackageBytes};
  AppNeeds := {#PackageBytes} + {#PackageBytes} div 20;   // as install.ps1 asks: the package and 5% (review of P3AU)
  if CompareText(TempDisk, AppDisk) = 0 then
  begin
    TempNeeds := TempNeeds + AppNeeds;
    AppNeeds := 0;
  end;
  if not GetSpaceOnDisk64(TempDisk + '\', TempFree, TempTotal) then
    Result := 'How much room there is on ' + TempDisk + ' could not be read.'
  else if TempFree < TempNeeds then
    Result := TempDisk + ' needs ' + GB(TempNeeds) + ' free for the download and the installing, and has ' + GB(TempFree) + '.'
  else if AppNeeds > 0 then
    if not GetSpaceOnDisk64(AppDisk + '\', AppFree, AppTotal) then
      Result := 'How much room there is on ' + AppDisk + ' could not be read.'
    else if AppFree < AppNeeds then
      Result := AppDisk + ' needs ' + GB(AppNeeds) + ' free for S2I Hub, and has ' + GB(AppFree) + '.';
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
    if TooDeep(Dir) <> '' then
    begin
      SuppressibleMsgBox(TooDeep(Dir), mbError, MB_OK, IDOK);   // a silent install is not left waiting on it
      Result := False;
      Exit;
    end;
    if DirExists(Dir) and not FileExists(AddBackslash(Dir) + 'install.json') then
      if FindFirst(AddBackslash(Dir) + '*', Found) then
      try
        repeat
          if (Found.Name <> '.') and (Found.Name <> '..') then
          begin
            SuppressibleMsgBox(Dir + ' already has other things in it. Choose an empty folder, or one where S2I Hub is ' +
                               'installed.', mbError, MB_OK, IDOK);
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
  Result := TooDeep(ExpandConstant('{app}'));   // silent installs too, before the download
  if Result = '' then
    Result := SpaceProblem(ExpandConstant('{app}'));
  if Result <> '' then
    Exit;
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
  if Result <> '' then
    Exit;
  // the setup program beside its parts, and the one published
  try
    ExtractTemporaryFile('S2I-Hub-Setup.exe');
    if CompareText(GetSHA256OfFile(ExpandConstant('{tmp}\S2I-Hub-Setup.exe')), '{#SetupSha}') <> 0 then
      Result := 'The setup program inside is not the one published. Nothing was installed.';
  except
    Result := 'The setup program inside could not be taken out: ' + GetExceptionMessage + '. Nothing was installed.';
  end;
  if Result <> '' then
    Log(Result);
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
