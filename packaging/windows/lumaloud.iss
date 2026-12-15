; Inno Setup 6 — ตัวติดตั้ง Lumaloud สำหรับ Windows (เรียกผ่าน packaging/build.py)
;   ISCC /DAppVersion=1.0.0 /DSourceDir=<dist\Lumaloud> /DOutputDir=<dist> /DIconFile=<icon.ico> /DWebView2=<bootstrapper.exe> lumaloud.iss
; ติดตั้งต่อผู้ใช้ (ไม่ต้องใช้สิทธิ์ admin) -> %LOCALAPPDATA%\Programs\Lumaloud
; ข้อมูลของแอป (%APPDATA%\Lumaloud) ไม่ถูกลบตอนถอนการติดตั้ง · ติดตั้งเวอร์ชันใหม่ทับเวอร์ชันเดิมได้เลย (AppId เดียวกัน)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{5E0C7A21-93D4-4B8F-A6E2-1C9D7F3B8A54}
AppName=Lumaloud
AppVersion={#AppVersion}
AppVerName=Lumaloud {#AppVersion}
AppPublisher=Lumaloud
DefaultDirName={autopf}\Lumaloud
DefaultGroupName=Lumaloud
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=Lumaloud-{#AppVersion}-Windows-x64-Setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\Lumaloud.exe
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
Name: "{group}\Lumaloud"; Filename: "{app}\Lumaloud.exe"
Name: "{group}\Uninstall Lumaloud"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Lumaloud"; Filename: "{app}\Lumaloud.exe"; Tasks: desktopicon

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; \
  StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Check: NeedsWebView2; Flags: waituntilterminated
Filename: "{app}\Lumaloud.exe"; Description: "{cm:LaunchProgram,Lumaloud}"; Flags: nowait postinstall skipifsilent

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
