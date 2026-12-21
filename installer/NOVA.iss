#define AppName "NOVA"
#define AppVersion "0.19.12"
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
; The model cannot ride inside this setup: a GitHub release asset has to stay under
; 2 GiB and the model alone is 2.0. So the setup downloads it here, before it says it
; has finished, which is why the app is complete the moment the install ends. It
; resumes where a lost connection left it, and the window shows a real percentage.
Filename: "{app}\NOVA.exe"; Parameters: "--install-brain"; StatusMsg: "Downloading NOVA's brain (about 2 GB)..."; Flags: waituntilterminated
Filename: "{app}\NOVA.exe"; Description: "Launch NOVA"; Flags: postinstall nowait skipifsilent
