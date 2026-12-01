# คู่มือติดตั้งบน Windows

> **สถานะการทดสอบ**: ตัวติดตั้ง Windows (Desktop App และแอป Standalone) และการรัน Web Server บน Windows **ยังไม่ได้ทดสอบบนเครื่อง Windows จริง** ขั้นตอนในคู่มือนี้เขียนจากตัวติดตั้ง (Inno Setup) และโค้ดที่รองรับ Windows ไว้แล้ว ติดตั้งครั้งแรกให้ทำ checklist ใน [ข้อ 4](#4-checklist-หลังติดตั้งครั้งแรก) และแจ้งผู้ดูแลถ้ามีข้อไหนไม่ผ่าน

เลือกหัวข้อตามสิ่งที่จะติดตั้ง:

1. [แอป Standalone](#1-แอป-standalone) — ผู้ใช้ทั่วไปที่ตรวจไฟล์บนเครื่องตัวเอง
2. [Desktop App](#2-desktop-app) — เครื่องตรวจ QC ที่เชื่อมกับ Web App
3. [Web Server](#3-web-server-จาก-source) — ถ้าจำเป็นต้องใช้ Windows เป็น Server (แนะนำ macOS / Linux)
4. [Checklist หลังติดตั้ง](#4-checklist-หลังติดตั้งครั้งแรก)
5. [สร้างตัวติดตั้งแอป Standalone สำหรับ Windows](#5-สร้างตัวติดตั้งแอป-standalone-สำหรับ-windows)
6. [แก้ปัญหา](#6-แก้ปัญหา)

## ความต้องการของเครื่อง

| รายการ | แอป Standalone / Desktop App | Web Server |
|---|---|---|
| Windows | Windows 10 / 11 แบบ 64-bit | Windows 10 / 11 / Server 2019 ขึ้นไป |
| WebView2 Runtime | ต้องมี (Windows 11 และ Windows 10 ที่อัปเดตแล้วมีอยู่แล้ว ตัวติดตั้งลงให้ถ้ายังไม่มี) | ไม่ต้อง |
| สิทธิ์ | **ไม่ต้องใช้สิทธิ์ Administrator** (ติดตั้งต่อผู้ใช้) | ต้องติดตั้ง Python และ FFmpeg ได้ |
| พื้นที่ว่าง | แอป ~300 MB + Preview ของไฟล์ที่เปิดดู | เผื่อเท่าขนาดไฟล์ที่ตรวจ |
| อื่นๆ | ไม่ต้องติดตั้ง Python / FFmpeg (มีในแอปแล้ว) | Python 3.11 ขึ้นไป, FFmpeg |

---

## 1. แอป Standalone

### 1.1 ดาวน์โหลด

เปิดหน้าดาวน์โหลดของ Server หลักใน browser เช่น `https://qc.example.com/download` (ไม่ต้อง login) แล้วกดปุ่ม **Windows · 64-bit**

- ชื่อไฟล์: `QCSuite-Standalone-<เวอร์ชัน>-Windows-x64-Setup.exe`
- ตรวจไฟล์ที่ดาวน์โหลด (ไม่บังคับ) เทียบกับ SHA-256 ในตาราง "ทุกเวอร์ชัน" (PowerShell):

  ```powershell
  Get-FileHash "$env:USERPROFILE\Downloads\QCSuite-Standalone-*-Setup.exe" -Algorithm SHA256
  ```

หรือเปิดจาก Share ที่หน้าดาวน์โหลดบอกไว้ เช่น พิมพ์ `\\nas01\QC_Dist\Standalone` ในช่อง address ของ File Explorer

### 1.2 ติดตั้ง

1. ดับเบิลคลิกไฟล์ `Setup.exe`
2. ถ้าขึ้นหน้าจอสีน้ำเงิน **"Windows protected your PC"** (ตัวติดตั้งยังไม่ได้ sign) ให้กด **More info** → **Run anyway**
3. หน้า **Select Additional Tasks**: ติ๊ก **Create a desktop shortcut** ถ้าต้องการไอคอนบน Desktop
4. กด **Install** (ถ้าเครื่องยังไม่มี WebView2 ตัวติดตั้งจะลงให้ก่อน)
5. กด **Finish** เพื่อเปิดแอป

ติดตั้งที่ `%LOCALAPPDATA%\Programs\QC Suite Standalone` และมีใน Start menu ชื่อ **QC Suite Standalone**

### 1.3 ตรวจว่าใช้ได้

- แอปเปิดที่แท็บ **ตรวจไฟล์** ได้ทันที ไม่ต้อง Sign in
- ลากไฟล์วิดีโอ 1 ไฟล์มาวางที่หน้าต่าง แล้วรอผล "ตรงมาตรฐาน" หรือ "ไม่ตรงมาตรฐาน"
- ตรวจตัวแอปแบบละเอียด (ไม่ใช้เครือข่าย) ใน Command Prompt แล้วเปิดไฟล์ผลดู ต้องมี `"ok": true` (แอปแบบหน้าต่างไม่มีข้อความออกทาง console จึงต้องเขียนผลลงไฟล์):

  ```bat
  "%LOCALAPPDATA%\Programs\QC Suite Standalone\QCSuiteStandalone.exe" --self-test --self-test-out "%TEMP%\qcsa.json"
  ```

  ```bat
  notepad "%TEMP%\qcsa.json"
  ```

### 1.4 ตั้งค่าแนะนำหลังติดตั้ง

- **ตั้งค่า → Export Error Shot → โฟลเดอร์ Export**: ค่าเริ่มต้น `%USERPROFILE%\Videos\QC Suite Error Shots`
- **ตั้งค่า → คิวตรวจหลายไฟล์**: ปล่อยเป็น Auto และ "ไฟล์เล็กก่อน"
- ถ้าใช้ไฟล์จาก NAS: เปิด `\\nas01\QC_NAS` ใน File Explorer หนึ่งครั้ง ติ๊ก **Remember my credentials** แล้วปักหมุดโฟลเดอร์ใน Workspace ด้วย path แบบ UNC (`\\nas01\QC_NAS\งาน`) แนะนำ UNC มากกว่า drive letter (`Z:\`) เพราะไม่ขึ้นกับว่าแต่ละเครื่อง map เป็นตัวอักษรอะไร

### 1.5 อัปเดต / ถอนการติดตั้ง

- **อัปเดต**: แท็บ **อัปเดต** → Sign in ด้วยบัญชีของเว็บ (ต้องมีสิทธิ์ "สั่งตรวจ QC") → **ดาวน์โหลดและเปิดตัวติดตั้ง** → ติดตั้งทับได้เลย ข้อมูลเดิมอยู่ครบ (ปิดแอปก่อนกด Install ถ้าตัวติดตั้งถาม)
- **ถอนการติดตั้ง**: Settings → Apps → Installed apps → **QC Suite Standalone** → Uninstall
  - ข้อมูลอยู่ที่ `%APPDATA%\QCSuiteStandalone` (ผลตรวจ, Workspace, ค่าที่ตั้ง, Preview) **ไม่ถูกลบ** ลบเองถ้าไม่ต้องการ
  - token ของการ Sign in อยู่ใน Credential Manager → Windows Credentials ชื่อ `QCSuiteStandalone`
  - คลิปที่ Export ไว้ไม่ถูกลบ

---

## 2. Desktop App

ใช้เมื่อเครื่องนี้ทำหน้าที่ตรวจ QC ให้ทีม (ทำงานคู่กับ Web App) ขั้นตอนครบทั้งทีมอยู่ใน [../DEPLOY.md](../DEPLOY.md)

### 2.1 เตรียม

ขอจากผู้ดูแลระบบ: ไฟล์ `QCSuite-<เวอร์ชัน>-Windows-x64-Setup.exe`, **URL ของ Web App**, **Node Token** และบัญชีผู้ใช้

เปิด NAS ใน File Explorer หนึ่งครั้ง (เช่น `\\nas01\QC_NAS`) แล้วติ๊ก **Remember my credentials** path ต้องตรงกับคอลัมน์ Windows ใน Mapping Path ที่ Web App ตั้งไว้

### 2.2 ติดตั้ง

1. ดับเบิลคลิก `Setup.exe` (ไม่ต้องใช้สิทธิ์ admin) ถ้าขึ้น "Windows protected your PC" ให้กด **More info** → **Run anyway**
2. หน้า **Select Additional Tasks**:
   - **Create a desktop shortcut** ถ้าต้องการไอคอนบน Desktop
   - **Start QC Suite when I sign in to Windows (minimized)** สำหรับเครื่องที่ใช้ Auto mode (แนะนำ)
3. กด **Install** แล้ว **Finish**

ติดตั้งที่ `%LOCALAPPDATA%\Programs\QC Suite`

### 2.3 เชื่อมต่อกับ Web App (ครั้งแรก)

1. หน้า **การเชื่อมต่อ Web App** เปิดขึ้นเอง
2. ใส่ Web App URL และ Node Token แล้วกด **ทดสอบ** ต้องขึ้น "เชื่อมต่อได้ — Web App มีผู้ใช้ N บัญชี"
3. กด **บันทึก & เชื่อมต่อ** (token เก็บใน Windows Credential Manager)
4. login ด้วยอีเมลและรหัสผ่านเดียวกับ Web App

ปิดหน้าต่างระหว่างที่มีงานหรือ Auto เปิดอยู่: แอปจะถามก่อน ถ้าเลือกยกเลิก แอปจะซ่อนไปที่ถาดระบบ (มุมขวาล่าง) และทำงานต่อ ดับเบิลคลิกไอคอนที่ถาดเพื่อเปิดหน้าต่างอีกครั้ง

### 2.4 ตรวจว่าใช้ได้

```bat
"%LOCALAPPDATA%\Programs\QC Suite\QCSuite.exe" --self-test --self-test-out "%TEMP%\qc.json"
```

```bat
notepad "%TEMP%\qc.json"
```

ต้องมี `"ok": true` และ path ของ ffmpeg อยู่ในโฟลเดอร์ของแอป

- ข้อมูลของแอป: `%APPDATA%\QCSuite`
- log: `%APPDATA%\QCSuite\data\state\desktop.log`

---

## 3. Web Server (จาก source)

> แนะนำให้ใช้ macOS ([INSTALL_MACOS.md](INSTALL_MACOS.md#3-web-server)) หรือ Linux ([../DEPLOY.md](../DEPLOY.md#2-ติดตั้ง-web-app-บน-server)) เป็น Server การรันบน Windows ยังไม่ได้ทดสอบ

คำสั่งทั้งหมดในหัวข้อนี้ใช้ **PowerShell**

### 3.1 ติดตั้งเครื่องมือ

```powershell
winget install Python.Python.3.12 Gyan.FFmpeg Git.Git
```

ปิดแล้วเปิด PowerShell ใหม่ (ให้ PATH อัปเดต) แล้วตรวจ:

```powershell
py -3.12 --version; ffmpeg -version | Select-Object -First 1; ffprobe -version | Select-Object -First 1
```

ถ้า `ffmpeg` ยังหาไม่เจอ ให้ตั้ง path เต็มแทน เช่น `setx QC_FFMPEG "C:\ffmpeg\bin\ffmpeg.exe"` และ `setx QC_FFPROBE "C:\ffmpeg\bin\ffprobe.exe"`

### 3.2 ติดตั้งโปรแกรม

```powershell
git clone https://github.com/<บัญชี>/qc-suite.git C:\QCSuiteServer
```

```powershell
cd C:\QCSuiteServer; py -3.12 -m venv .venv; .\.venv\Scripts\python -m pip install -r requirements.txt
```

ตรวจการติดตั้ง:

```powershell
.\.venv\Scripts\python -m pytest tests\test_system_roles.py tests\test_rules_phase.py -q
```

### 3.3 เปิด

```powershell
.\.venv\Scripts\python -m qcsuite
```

เปิด <http://127.0.0.1:8080> → **สมัครสมาชิก** บัญชีแรกได้สิทธิ์ Administrator · Windows Firewall จะถามว่าให้ Python รับการเชื่อมต่อไหม → เลือก **Private networks** แล้วกด Allow

Web App (ไม่ตรวจเอง ให้ Desktop ตรวจ): สร้าง token แล้วตั้งเป็นตัวแปรของผู้ใช้ก่อนเปิด

```powershell
$t = py -3.12 -c "import secrets; print(secrets.token_urlsafe(32))"; setx QC_NODE_TOKEN $t; Write-Output $t
```

เปิด PowerShell ใหม่ แล้ว:

```powershell
cd C:\QCSuiteServer; .\.venv\Scripts\python -m qcsuite --role web --no-browser
```

### 3.4 ให้เปิดเองเมื่อเปิดเครื่อง (Task Scheduler)

1. เปิด **Task Scheduler** → **Create Task…**
2. แท็บ General: ชื่อ `QC Suite Server` · เลือก **Run whether user is logged on or not**
3. แท็บ Triggers: **New… → At startup**
4. แท็บ Actions: **New…**
   - Program: `C:\QCSuiteServer\.venv\Scripts\python.exe`
   - Arguments: `-m qcsuite --no-browser` (Web App ใส่ `-m qcsuite --role web --no-browser`)
   - Start in: `C:\QCSuiteServer`
5. แท็บ Settings: ติ๊ก **If the task fails, restart every 1 minute**
6. กด OK แล้วใส่รหัสผ่านของบัญชีที่ใช้รัน

บัญชีที่ใช้รันต้องเข้าถึง NAS ได้ (ใช้ path แบบ UNC ใน Settings → Paths เพราะ drive letter ที่ map ไว้ไม่มีให้ task ที่รันตอนยังไม่ login)

### 3.5 เปิดให้เครื่องอื่นเข้า

ใช้ HTTPS ผ่าน reverse proxy (เช่น Caddy for Windows) ตามตัวอย่างใน [../DEPLOY.md ข้อ 2.6](../DEPLOY.md#26-เปิด-https) และตั้ง `setx QC_COOKIE_SECURE 1` ถ้ายังไม่ใช้ HTTPS ให้ใช้ในวง LAN ที่ไว้ใจได้เท่านั้น

จากนั้นตั้งค่าตาม [SETTINGS_MANUAL.md → ตั้งค่าครั้งแรก](SETTINGS_MANUAL.md#ตั้งค่าครั้งแรกหลังติดตั้ง-administrator)

---

## 4. Checklist หลังติดตั้งครั้งแรก

ทำครั้งแรกบนเครื่อง Windows 1 เครื่อง แล้วแจ้งผลกับผู้ดูแล

| # | ทดสอบ | ผลที่ต้องได้ |
|---|---|---|
| W1 | ติดตั้งด้วยบัญชีที่ไม่มีสิทธิ์ admin | ติดตั้งได้ และมีชื่อแอปใน Start menu |
| W2 | self-test (ข้อ 1.3 / 2.4) | `"ok": true` และ ffmpeg อยู่ในโฟลเดอร์ของแอป |
| W3 | ไอคอน | Start menu, แถบงาน และหน้าต่างใช้ไอคอน QC Suite |
| W4 | ลากไฟล์มาวาง (Standalone) | ไฟล์เข้าคิวและได้ผลตรวจ |
| W5 | ลากโฟลเดอร์มาวาง (Standalone) | ทุกไฟล์วิดีโอในโฟลเดอร์ (รวมโฟลเดอร์ย่อย) เข้าคิว เรียงไฟล์เล็กก่อน |
| W6 | Preview + เลือกฟัง channel (Standalone) | Preview เล่นได้ กดเลือก A1 / A2 แล้วเสียงเปลี่ยน |
| W7 | Export Error Shot (Standalone) | คลิป `.mp4` อยู่ใน `Videos\QC Suite Error Shots\<ชื่อไฟล์>\` |
| W8 | Network share | ปักหมุด `\\nas01\...` แล้วเห็นจำนวนไฟล์ และปุ่ม Browse เห็น drive ที่ map ไว้ |
| W9 | แจ้งเตือน | ไฟล์ที่ไม่ตรงมาตรฐาน / ไม่ผ่าน ขึ้น notification มุมขวาล่าง |
| W10 | ถาดระบบ (Desktop App) | ปิดหน้าต่างตอน Auto เปิดอยู่ → เลือกยกเลิก → หน้าต่างไปอยู่ที่ถาด ดับเบิลคลิกแล้วกลับมา |
| W11 | เปิดอัตโนมัติ (Desktop App) | restart เครื่องแล้วแอปเปิดเองแบบย่อหน้าต่าง |
| W12 | ถอนการติดตั้ง | แอปหายจาก Start menu ข้อมูลใน `%APPDATA%` ยังอยู่ |

---

## 5. สร้างตัวติดตั้งแอป Standalone สำหรับ Windows

ทำบนเครื่อง Windows (สร้างจาก Mac ไม่ได้) · GitHub Actions ในโปรเจกต์ build เฉพาะ Desktop App ยังไม่ build แอป Standalone เพราะต้องใช้ค่ากลางจริงของ Server

1. ติดตั้งตามข้อ 3.1–3.2 และ [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup`)
2. ติดตั้งเครื่องมือ build:

   ```powershell
   .\.venv\Scripts\python -m pip install -r requirements-build.txt
   ```

3. **ให้เกณฑ์ในแอปตรงกับ Server จริง**: คัดลอกจากเครื่อง Server มาไว้ในโฟลเดอร์เดียว เช่น `C:\qc-server-copy`
   - `config\config.yaml` และ `config\metadata_rules.yaml` → `C:\qc-server-copy\config\`
   - `data\state\settings.json` → `C:\qc-server-copy\data\state\`
4. build:

   ```powershell
   .\.venv\Scripts\python packaging\build.py --target standalone --server-url https://qc.example.com --server-root C:\qc-server-copy
   ```

5. ได้ไฟล์ `dist\QCSuite-Standalone-<เวอร์ชัน>-Windows-x64-Setup.exe` คัดลอกไปไว้ในโฟลเดอร์ดาวน์โหลดของ Server (Settings → Error Shot / ไฟล์ → Standalone / หน้าดาวน์โหลด) หน้า `/download` จะแสดงทันที

เพิ่มเลขเวอร์ชันใน `qcsuite\__init__.py` ทุกครั้งที่ build ใหม่ ไม่งั้นแอปที่ติดตั้งแล้วจะไม่เห็นว่ามีอัปเดต

---

## 6. แก้ปัญหา

| อาการ | วิธีแก้ |
|---|---|
| "Windows protected your PC" | กด **More info** → **Run anyway** (ตัวติดตั้งยังไม่ได้ sign) |
| ตัวติดตั้งถูก antivirus ลบ / กัน | เทียบ SHA-256 กับหน้าดาวน์โหลด แล้วให้ IT อนุญาตไฟล์ หรือ sign ตัวติดตั้ง ([../DEPLOY.md ข้อ 6.2](../DEPLOY.md#62-windows)) |
| หน้าต่างว่างขาว / เปิดไม่ขึ้น | ยังไม่มี WebView2 Runtime ติดตั้งจาก <https://developer.microsoft.com/microsoft-edge/webview2/> |
| เปิดแล้วขึ้น "โปรแกรมเปิดอยู่แล้วบนเครื่องนี้" | มีหน้าต่างเปิดอยู่แล้ว ดูที่แถบงานหรือถาดระบบ |
| ลากไฟล์มาวางแล้วไม่เข้าคิว (Standalone) | ใช้ปุ่ม **เลือกไฟล์** แทน และส่ง log ให้ผู้ดูแล |
| โฟลเดอร์ที่ปักหมุดขึ้น "เข้าถึงไม่ได้" | เปิด path นั้นใน File Explorer ก่อน (ใส่รหัสผ่าน NAS) แล้วกลับมาที่แอป |
| `py` / `python` ไม่รู้จัก | เปิด PowerShell ใหม่หลังติดตั้ง Python หรือติดตั้งจาก <https://www.python.org> โดยติ๊ก "Add python.exe to PATH" |
| `ffmpeg` ไม่รู้จัก | เปิด PowerShell ใหม่ หรือตั้ง `QC_FFMPEG` / `QC_FFPROBE` เป็น path เต็ม |
| เครื่องอื่นเปิดเว็บไม่ได้ | Windows Firewall กันพอร์ต 8080 อนุญาต Python ใน Private networks หรือเพิ่ม inbound rule ของพอร์ต |

แก้ไม่ได้ ให้ส่ง log ให้ผู้ดูแล:

- แอป Standalone: `%APPDATA%\QCSuiteStandalone\logs\standalone.log`
- Desktop App: `%APPDATA%\QCSuite\data\state\desktop.log`
- Web Server: ข้อความใน PowerShell ที่รันอยู่ และ `C:\QCSuiteServer\data\state\`
