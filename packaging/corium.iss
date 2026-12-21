; iscc /DVersion=0.1.0 packaging\corium.iss   (after PyInstaller)
#ifndef Version
  #define Version "0.1.0"
#endif

[Setup]
AppId={{86209B39-8D4A-4AA8-906A-202C4F469A52}
AppName=Corium
AppVersion={#Version}
AppPublisher=Murat Emre Biçici
DefaultDirName={autopf}\Corium
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=Corium-{#Version}-setup
SetupIconFile=corium.ico
UninstallDisplayIcon={app}\Corium.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Corium\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Corium"; Filename: "{app}\Corium.exe"

[Run]
Filename: "{app}\Corium.exe"; Description: "{cm:LaunchProgram,Corium}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\Corium.exe"; Parameters: "--quit"; RunOnceId: "Quit"; Flags: skipifdoesntexist

[UninstallDelete]
; The settings stay
Type: files; Name: "{localappdata}\ium\modules\corium.json"

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usPostUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Corium');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\Corium.exe')) then
  begin
    Exec(ExpandConstant('{app}\Corium.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
  end;
  Result := '';
end;
