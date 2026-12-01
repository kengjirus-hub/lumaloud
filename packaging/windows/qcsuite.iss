; Inno Setup 6 — ตัวติดตั้ง QC Suite สำหรับ Windows (เรียกผ่าน packaging/build.py)
;   ISCC /DAppVersion=4.0.0 /DSourceDir=<dist\QCSuite> /DOutputDir=<dist> /DIconFile=<icon.ico> /DWebView2=<bootstrapper.exe> qcsuite.iss
; ติดตั้งต่อผู้ใช้ (ไม่ต้องใช้สิทธิ์ admin) -> %LOCALAPPDATA%\Programs\QC Suite
; ข้อมูลของแอป (%APPDATA%\QCSuite) ไม่ถูกลบตอนถอนการติดตั้ง

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6E8B7C55-3E0B-4F4C-9B3A-6B1D0C2A9F41}
AppName=QC Suite
AppVersion={#AppVersion}
AppVerName=QC Suite {#AppVersion}
AppPublisher=Broadcast Media QC Suite
DefaultDirName={autopf}\QC Suite
DefaultGroupName=QC Suite
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=QCSuite-{#AppVersion}-Windows-x64-Setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\QCSuite.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Start QC Suite when I sign in to Windows (minimized)"; GroupDescription: "Startup:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebView2}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{group}\QC Suite"; Filename: "{app}\QCSuite.exe"
Name: "{group}\Uninstall QC Suite"; Filename: "{uninstallexe}"
Name: "{autodesktop}\QC Suite"; Filename: "{app}\QCSuite.exe"; Tasks: desktopicon

[Registry]
; ชื่อเดียวกับ qcsuite/desktop/autostart.py (ผู้ใช้เปิด/ปิดเองได้ในแอป: เมนูผู้ใช้ -> การเชื่อมต่อ Desktop)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "QCSuite"; \
  ValueData: """{app}\QCSuite.exe"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; \
  StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Check: NeedsWebView2; Flags: waituntilterminated
Filename: "{app}\QCSuite.exe"; Description: "{cm:LaunchProgram,QC Suite}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C reg delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v QCSuite /f"; \
  Flags: runhidden; RunOnceId: "RemoveAutostart"

[Code]
// WebView2 Runtime ติดตั้งแล้วหรือยัง (ทั้งแบบเครื่อง และแบบต่อผู้ใช้)
function NeedsWebView2: Boolean;
var v: String;
begin
  Result := not (
    RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) or
    RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) or
    RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v));
  if not Result then Result := (v = '') or (v = '0.0.0.0');
end;
