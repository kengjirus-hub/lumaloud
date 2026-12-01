; Inno Setup 6 — ตัวติดตั้ง QC Suite Standalone สำหรับ Windows (เรียกผ่าน packaging/build.py --target standalone)
;   ISCC /DAppVersion=4.0.0 /DSourceDir=<dist\QCSuiteStandalone> /DOutputDir=<dist> /DIconFile=<icon.ico> /DWebView2=<bootstrapper.exe> standalone.iss
; ติดตั้งต่อผู้ใช้ (ไม่ต้องใช้สิทธิ์ admin) -> %LOCALAPPDATA%\Programs\QC Suite Standalone
; ข้อมูลของแอป (%APPDATA%\QCSuiteStandalone) ไม่ถูกลบตอนถอนการติดตั้ง · ติดตั้งเวอร์ชันใหม่ทับเวอร์ชันเดิมได้เลย (AppId เดียวกัน)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{B3F1D2A4-7C59-4E21-9A86-2D4C1E7B5F30}
AppName=QC Suite Standalone
AppVersion={#AppVersion}
AppVerName=QC Suite Standalone {#AppVersion}
AppPublisher=Broadcast Media QC Suite
DefaultDirName={autopf}\QC Suite Standalone
DefaultGroupName=QC Suite Standalone
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=QCSuite-Standalone-{#AppVersion}-Windows-x64-Setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\QCSuiteStandalone.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebView2}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{group}\QC Suite Standalone"; Filename: "{app}\QCSuiteStandalone.exe"
Name: "{group}\Uninstall QC Suite Standalone"; Filename: "{uninstallexe}"
Name: "{autodesktop}\QC Suite Standalone"; Filename: "{app}\QCSuiteStandalone.exe"; Tasks: desktopicon

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; \
  StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Check: NeedsWebView2; Flags: waituntilterminated
Filename: "{app}\QCSuiteStandalone.exe"; Description: "{cm:LaunchProgram,QC Suite Standalone}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsWebView2: Boolean;
var v: String;
begin
  Result := not (
    RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) or
    RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) or
    RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v));
  if not Result then Result := (v = '') or (v = '0.0.0.0');
end;
