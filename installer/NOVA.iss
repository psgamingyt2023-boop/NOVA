#define AppName "NOVA"
#define AppVersion "0.20.0"
#define AppPublisher "NOVA"

[Setup]
AppId={{8F2B17E4-29AC-4A54-91A2-5A2C9E13F04D}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\NOVA
DefaultGroupName=NOVA
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64
OutputDir=..\dist-installer
OutputBaseFilename=NOVA-Setup-x64
UninstallDisplayIcon={app}\NOVA.exe
SetupIconFile=..\app\assets\nova.ico
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
UsePreviousAppDir=yes
UsePreviousTasks=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "startup"; Description: "Start NOVA automatically when I sign in"; GroupDescription: "Startup:"; 
[Files]
Source: "..\dist\NOVA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\NOVA"; Filename: "{app}\NOVA.exe"
Name: "{autodesktop}\NOVA"; Filename: "{app}\NOVA.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "NOVA"; ValueData: """{app}\NOVA.exe"""; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\NOVA.exe"; Description: "Launch NOVA"; Flags: postinstall nowait skipifsilent


  end;
end;
