; Installs for the current user only, so it needs no administrator. The person can choose the folder.
[Setup]
AppId={{6B0C2F0E-7A53-4E0B-9C1D-5D2E3A8F41C7}
AppName=Hawaltlak
AppVersion={#Version}
AppPublisher=Hawaltlak contributors
DefaultDirName={autopf}\Hawaltlak
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=Hawaltlak-{#Version}-windows-setup
SetupIconFile=icon.ico
UninstallDisplayName=Hawaltlak
UninstallDisplayIcon={app}\Hawaltlak.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
#if FileExists(CompilerPath + "Languages\Arabic.isl")
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
#endif
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Hawaltlak"; Filename: "{app}\Hawaltlak.exe"
Name: "{autodesktop}\Hawaltlak"; Filename: "{app}\Hawaltlak.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Hawaltlak.exe"; Description: "{cm:LaunchProgram,Hawaltlak}"; Flags: nowait postinstall skipifsilent
; Removing the app keeps the person's data in %LOCALAPPDATA%\Hawaltlak.
