; Inno Setup script. build/build.ps1 passes AppVersion, SourceDir and OutDir.
#ifndef AppVersion
  #error Run build\build.ps1 instead of compiling this file directly.
#endif

[Setup]
AppId={{6E0B7C1C-3B0B-4C52-9C1E-6B1E0C6E7A41}
AppName=Ulukun
AppVersion={#AppVersion}
AppPublisher=Ulukun
DefaultDirName={autopf}\Ulukun
DisableProgramGroupPage=yes
DisableDirPage=auto
; installs for the current user only, so no administrator password is needed
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
LicenseFile={#SourceDir}\_internal\LICENSE
SetupIconFile=..\assets\ulukun.ico
UninstallDisplayIcon={app}\Ulukun.exe
OutputDir={#OutDir}
OutputBaseFilename=Ulukun-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Ulukun hides next to the clock when its window closes, so [Code] closes it
CloseApplications=no
ChangesEnvironment=WizardIsTaskSelected('command')

[Tasks]
Name: startup; Description: "Start Ulukun with Windows (hidden next to the clock)"
Name: desktop; Description: "Create a desktop shortcut"; Flags: unchecked
Name: command; Description: "Add the ""ulukun"" command to terminals (for scripts; Claude doesn't need it)"; Flags: unchecked

[InstallDelete]
; parts of an older version must not stay behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "ulukun.cmd"; DestDir: "{app}\bin"; Flags: ignoreversion

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}\bin"; Tasks: command; Check: not InPath

[Icons]
Name: "{userprograms}\Ulukun"; Filename: "{app}\Ulukun.exe"
Name: "{userdesktop}\Ulukun"; Filename: "{app}\Ulukun.exe"; Tasks: desktop
Name: "{userstartup}\Ulukun"; Filename: "{app}\Ulukun.exe"; Parameters: "--minimized"; Tasks: startup

[Run]
Filename: "{app}\Ulukun.exe"; Description: "Start Ulukun now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Claude must not keep looking for a program that is gone
Filename: "{app}\ulukun-cli.exe"; Parameters: "setup --remove"; Flags: runhidden; RunOnceId: "claude"

[UninstallDelete]
; the app can create this one itself (Settings > Start with Windows)
Type: files; Name: "{userstartup}\Ulukun.lnk"

[Code]
const
  RunningMutex = 'Ulukun-single-instance';   // held while Ulukun runs, see ulukun/single.py

// Closes a running Ulukun. The program is only started for this if a copy really is running: a damaged
// leftover of an older version would just show an error.
function CloseUlukun(): Boolean;
var
  Code: Integer;
begin
  if CheckForMutexes(RunningMutex) then
    Exec(ExpandConstant('{app}\Ulukun.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := not CheckForMutexes(RunningMutex);
end;

// The user's own list of folders where terminals look for commands
function InPath(): Boolean;
var
  Path: String;
begin
  Result := RegQueryStringValue(HKCU, 'Environment', 'Path', Path)
            and (Pos(Lowercase(ExpandConstant(';{app}\bin;')), Lowercase(';' + Path + ';')) > 0);
end;

procedure RemoveFromPath();
var
  Path, Entry: String;
  At: Integer;
begin
  Entry := ExpandConstant('{app}\bin');
  if not InPath() then exit;
  RegQueryStringValue(HKCU, 'Environment', 'Path', Path);
  Path := ';' + Path + ';';
  At := Pos(Lowercase(';' + Entry + ';'), Lowercase(Path));
  Delete(Path, At, Length(Entry) + 1);
  Path := Copy(Path, 2, Length(Path) - 2);            // without the two ; added above
  RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Path);
end;

// AI apps keep ulukun-cli.exe open as long as they run, and open files can't be replaced. It holds no data, so it
// can simply be ended; the AI app starts it again when it needs it.
procedure EndCommands();
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ulukun-cli.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

// Ends them and removes the old program, so that nobody can start it again while the files are being replaced.
function RemoveCommand(): Boolean;
var
  Cli: String;
  Tries: Integer;
begin
  Cli := ExpandConstant('{app}\ulukun-cli.exe');
  Result := not FileExists(Cli);
  for Tries := 1 to 20 do
  begin
    if Result then exit;
    EndCommands();
    Sleep(250);
    Result := DeleteFile(Cli);
  end;
end;

// Runs before anything is changed: if this says no, the installed version stays as it is.
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if not CloseUlukun() then
    Result := 'Ulukun is still running. Right-click its icon next to the clock, choose Quit, then try again.'
  else if not RemoveCommand() then
    Result := 'An AI app is still using Ulukun. Quit it completely (for Claude: right-click its icon next to the clock, choose Quit), then try again.'
  else
    Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  Result := CloseUlukun();
  EndCommands();
  if not Result then
    SuppressibleMsgBox('Ulukun is still running. Right-click its icon next to the clock, choose Quit, then try again.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemoveFromPath();
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('Also delete your Ulukun settings (modes, colors, LED layout)?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{%USERPROFILE}\.ulukun'), True, True, True);
end;
