; Inno Setup script -> dist\dynakube-<version>-windows-setup.exe
; Build:  ISCC /DVersion=0.1.0 packaging\windows\dynakube.iss   (after PyInstaller made dist\windows\dynakube\dynakube.exe)
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{8C2F1E8A-5B7D-4E61-9C3A-2D9F0B6A7E41}
AppName=DynaKube
AppVersion={#Version}
AppVerName=DynaKube {#Version}
AppPublisher=Vishal Singh
AppPublisherURL=https://github.com/vishal-9878/dynakube
AppSupportURL=https://github.com/vishal-9878/dynakube/issues
DefaultDirName={localappdata}\Programs\dynakube
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=dynakube-{#Version}-windows-setup
SetupIconFile=..\dynakube.ico
UninstallDisplayIcon={app}\dynakube.exe
UninstallDisplayName=DynaKube
UsePreviousAppDir=no
LicenseFile=..\..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"
Name: "addtopath"; Description: "Add DynaKube to my PATH (start it from any terminal)"; Flags: unchecked

[Files]
Source: "..\..\dist\windows\dynakube\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

; same AppId as Adheera / dctl (the old names), so installing this upgrades an existing install:
; remove the old program folders and shortcuts
[InstallDelete]
Type: filesandordirs; Name: "{localappdata}\Programs\adheera"
Type: files; Name: "{autoprograms}\Adheera.lnk"
Type: files; Name: "{autodesktop}\Adheera.lnk"
Type: filesandordirs; Name: "{localappdata}\Programs\dctl"
Type: files; Name: "{autoprograms}\dctl.lnk"
Type: files; Name: "{autodesktop}\dctl.lnk"

[Icons]
Name: "{autoprograms}\DynaKube"; Filename: "{app}\dynakube.exe"; Comment: "Docker, PM2 & Kubernetes dashboard for many servers"
Name: "{autodesktop}\DynaKube"; Filename: "{app}\dynakube.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; \
  Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\dynakube.exe"; Description: "Start DynaKube now"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsAddPath(Dir: string): Boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Path, Dir: string;
  P: Integer;
begin
  if CurUninstallStep = usPostUninstall then
    if RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then
    begin
      Dir := ExpandConstant('{app}');
      P := Pos(';' + Uppercase(Dir), Uppercase(Path));
      if P > 0 then
      begin
        Delete(Path, P, Length(Dir) + 1);
        RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path);
      end;
    end;
end;
