# สร้างตัวติดตั้ง Desktop App

ได้ไฟล์:

- macOS: `dist/QCSuite-<version>-macOS-<arm64|x64>.dmg`
- Windows: `dist/QCSuite-<version>-Windows-x64-Setup.exe`

ต้อง build บน OS ปลายทาง (Mac สร้าง .dmg ได้อย่างเดียว ส่วน Windows สร้าง Setup .exe ได้อย่างเดียว) และต้อง build บนเครื่อง Intel แยกถ้าต้องการ .dmg สำหรับ Mac Intel

## Build ในเครื่อง

```bash
.venv/bin/pip install -r requirements-build.txt
```

```bash
.venv/bin/python packaging/build.py
```

Windows ต้องติดตั้ง [Inno Setup 6](https://jrsoftware.org/isinfo.php) ก่อน (`choco install innosetup`)

`packaging/build.py` ทำตามลำดับนี้:

1. สร้างไอคอนจากโค้ด (`packaging/make_icons.py`) ไม่ต้องมีไฟล์ภาพต้นฉบับ:
   - ไอคอนแอป `icon.icns` (macOS ครบ 16–1024 px) และ `icon.ico` (Windows 16–256 px) ใช้กับตัวแอป, ตัวติดตั้ง และไอคอนของ .dmg
   - `qcsuite/desktop/assets/app_icon.png` / `.ico` ใช้กับ Dock, แถบงาน และถาดระบบตอนแอปทำงาน รวมถึงตอนรันจาก source
   - `qcsuite/web/static/img/` ใช้เป็น favicon และโลโก้ในหน้า login, หน้าการเชื่อมต่อ และ header
   - เปลี่ยนรูปไอคอนได้ที่ฟังก์ชัน `draw()` ในไฟล์นี้ แล้วรันใหม่
2. ดาวน์โหลด ffmpeg/ffprobe 9.0.2 แบบ static (`packaging/fetch_ffmpeg.py`) และตรวจ SHA-256 ที่ pin ไว้ในไฟล์
3. รัน PyInstaller ตาม `packaging/qcsuite.spec`
4. รัน `--self-test` กับตัวแอปที่ได้ เพื่อตรวจว่า ffmpeg/ffprobe ที่ใช้มาจากในตัวแอป, PyAV ถอดวิดีโอได้, server ภายในตอบ และหน้าเว็บกับฟอนต์/ไอคอนโหลดได้โดยไม่ต้องใช้เน็ต
5. แพ็กเป็นไฟล์ติดตั้ง:
   - macOS: `hdiutil` ทำ .dmg ที่มีลิงก์ไปโฟลเดอร์ Applications, มีไอคอนของ volume และจัดหน้าต่าง Finder ไว้ให้ลากแอปไป Applications ได้เลย ครั้งแรกที่ build macOS จะถามสิทธิ์ให้ Terminal ควบคุม Finder ถ้าไม่อนุญาต ระบบจะข้ามการจัดหน้าต่าง แต่ได้ .dmg ที่ใช้งานได้เหมือนเดิม (ตั้ง `QC_DMG_LAYOUT=0` เพื่อข้ามเลย)
   - Windows: Inno Setup (`packaging/windows/qcsuite.iss`) ติดตั้งต่อผู้ใช้โดยไม่ต้องใช้สิทธิ์ admin มีตัวเลือกไอคอนบน Desktop และเปิดอัตโนมัติเมื่อเข้าเครื่อง และติดตั้ง WebView2 Runtime ให้ถ้ายังไม่มี

ตรวจตัวแอปที่ติดตั้งแล้วได้ทุกเมื่อ:

```bash
"/Applications/QC Suite.app/Contents/MacOS/QCSuite" --self-test
```

## Build ผ่าน GitHub Actions

ไฟล์ workflow คือ `.github/workflows/desktop-build.yml`

- **Actions → Desktop build → Run workflow**: รันเทสต์แล้ว build ทั้ง 3 แบบ (Mac Apple Silicon, Mac Intel, Windows x64) ดาวน์โหลดไฟล์ได้จาก Artifacts
- **push tag `v*`** (เช่น `git tag v4.0.0 && git push --tags`): build แล้วแนบไฟล์กับ GitHub Release

## Code signing (ไม่บังคับ)

ถ้าไม่ sign ไฟล์ยังใช้งานได้ แต่ OS จะเตือนตอนเปิดครั้งแรก:

- **macOS**: ขึ้นว่า "Apple could not verify..." ให้กด Done แล้วไปที่ System Settings → Privacy & Security เลื่อนลงไปกด **Open Anyway** แล้วยืนยันด้วยรหัสผ่าน (ทำครั้งเดียว) ตั้งแต่ macOS 15 การคลิกขวา → Open ใช้ข้ามคำเตือนนี้ไม่ได้แล้ว
- **Windows**: SmartScreen ขึ้นว่า "Windows protected your PC" ให้กด More info → Run anyway

ตั้งค่าเหล่านี้เพื่อ sign:

| ที่ไหน | ตัวแปร | ความหมาย |
|---|---|---|
| build ในเครื่อง (macOS) | `QC_MAC_SIGN_IDENTITY` | เช่น `Developer ID Application: Company (TEAMID)` ต้องมีใบรับรองใน Keychain |
| | `QC_NOTARY_PROFILE` | ชื่อ profile จาก `xcrun notarytool store-credentials` ใช้ notarize และ staple ไฟล์ .dmg |
| build ในเครื่อง (Windows) | `QC_WIN_CERT_FILE` / `QC_WIN_CERT_PASSWORD` | ไฟล์ .pfx และรหัส ใช้กับ signtool (ต้องมี Windows SDK) |
| GitHub secrets (macOS) | `MAC_CERT_P12_BASE64`, `MAC_CERT_PASSWORD`, `MAC_SIGN_IDENTITY` | ใบรับรอง Developer ID แบบ .p12 เข้ารหัส base64 |
| | `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD` | ใช้ notarize (APPLE_APP_PASSWORD คือ app-specific password) |
| GitHub secrets (Windows) | `WIN_CERT_PFX_BASE64`, `WIN_CERT_PASSWORD` | ใบรับรอง code signing แบบ .pfx เข้ารหัส base64 |

การ sign บน macOS ต้องมีบัญชี Apple Developer Program และใบรับรอง "Developer ID Application" ส่วน Windows ต้องมีใบรับรอง code signing จากผู้ออกใบรับรอง (CA)

## ใบอนุญาตของ FFmpeg

ffmpeg/ffprobe ที่แนบไปกับแอปเป็น FFmpeg 9.0.2 แบบ GPL ที่ไม่ได้แก้ไข มาจาก [martin-riedl.de](https://ffmpeg.martin-riedl.de) (macOS) และ [GyanD/codexffmpeg](https://github.com/GyanD/codexffmpeg) (Windows) ไฟล์แจ้งใบอนุญาตอยู่ในโฟลเดอร์ `bin/` ของตัวแอป ถ้าแจกจ่ายตัวติดตั้งออกนอกองค์กร ต้องปฏิบัติตาม GPL ซึ่งรวมถึงการบอกแหล่ง source code ของ FFmpeg

## เปลี่ยนเวอร์ชัน

- **เวอร์ชันของแอป**: แก้ `__version__` ใน `qcsuite/__init__.py` ซึ่งใช้ตั้งชื่อไฟล์และเป็นเวอร์ชันใน Info.plist และตัวติดตั้ง Windows
- **เวอร์ชันของ FFmpeg**: แก้ URL และ SHA-256 ในตาราง `SOURCES` ของ `packaging/fetch_ffmpeg.py` แหล่งต้นทางเผยแพร่ค่า SHA-256 คู่กับไฟล์
