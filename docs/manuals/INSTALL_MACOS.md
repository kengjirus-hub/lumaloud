# คู่มือติดตั้งบน macOS

เลือกหัวข้อตามสิ่งที่จะติดตั้ง:

1. [แอป Standalone](#1-แอป-standalone) — ผู้ใช้ทั่วไปที่ตรวจไฟล์บนเครื่องตัวเอง
2. [Desktop App](#2-desktop-app) — เครื่องตรวจ QC ที่เชื่อมกับ Web App
3. [Web Server](#3-web-server) — เครื่อง Server (ทำครั้งเดียว โดย IT / Administrator)
4. [แก้ปัญหา](#4-แก้ปัญหา)

## ความต้องการของเครื่อง

| รายการ | แอป Standalone / Desktop App | Web Server |
|---|---|---|
| macOS | 11 (Big Sur) ขึ้นไป | 12 ขึ้นไป (ทดสอบบน macOS 26) |
| ชิป | Apple Silicon (M1 ขึ้นไป) ใช้ไฟล์ `arm64` · Intel ใช้ไฟล์ `x64` | ทั้งสองแบบ |
| พื้นที่ว่าง | แอป ~300 MB + Preview ของไฟล์ที่เปิดดู | เผื่อเท่าขนาดไฟล์ที่ตรวจ (×2 ถ้าตั้งแยกไฟล์แบบ copy) |
| อื่นๆ | ไม่ต้องติดตั้ง Python / FFmpeg (มีในแอปแล้ว) | Python 3.11 ขึ้นไป, FFmpeg, Homebrew |

ดูชิปของเครื่อง: เมนู Apple () → **About This Mac** ถ้าบรรทัด Chip ขึ้น "Apple M…" = Apple Silicon ถ้าขึ้น Processor "Intel" = Intel

---

## 1. แอป Standalone

### 1.1 ดาวน์โหลด

เปิดหน้าดาวน์โหลดของ Server หลักใน browser เช่น `https://qc.example.com/download` (ไม่ต้อง login)

- หน้าเว็บแนะนำไฟล์ที่ตรงกับเครื่องให้ ถ้า browser บอกชิปไม่ได้ (Safari) จะแสดงทั้ง Apple Silicon และ Intel ให้เลือกตามข้อด้านบน
- ชื่อไฟล์: `QCSuite-Standalone-<เวอร์ชัน>-macOS-arm64.dmg` หรือ `-macOS-x64.dmg`
- ตรวจไฟล์ที่ดาวน์โหลด (ไม่บังคับ) เทียบกับ SHA-256 ในตาราง "ทุกเวอร์ชัน":

  ```bash
  shasum -a 256 ~/Downloads/QCSuite-Standalone-*.dmg
  ```

หรือเปิดจาก Share ที่หน้าดาวน์โหลดบอกไว้ เช่น Finder → Go → Connect to Server → `smb://nas01/QC_Dist`

### 1.2 ติดตั้ง

1. ดับเบิลคลิกไฟล์ `.dmg`
2. ลาก **QC Suite Standalone** ไปที่โฟลเดอร์ **Applications** ในหน้าต่างที่เปิดขึ้น
3. Eject ไฟล์ .dmg (คลิกขวาที่ไอคอนบน Desktop → Eject)
4. เปิด **QC Suite Standalone** จาก Applications หรือ Launchpad

### 1.3 เปิดครั้งแรก (ถ้าขึ้นคำเตือนของ Apple)

ถ้าตัวติดตั้งยังไม่ได้ sign จะขึ้นว่า **"Apple could not verify 'QC Suite Standalone' is free of malware…"**:

1. กด **Done** (อย่ากด Move to Trash)
2. เปิด System Settings → **Privacy & Security** เลื่อนลงไปที่ส่วน Security
3. กด **Open Anyway** ข้างข้อความ "QC Suite Standalone was blocked…"
4. ใส่รหัสผ่านเครื่อง แล้วกด **Open Anyway** อีกครั้ง

ทำครั้งเดียว ครั้งถัดไปเปิดได้ปกติ (ตั้งแต่ macOS 15 การคลิกขวา → Open ใช้ข้ามคำเตือนนี้ไม่ได้แล้ว)

### 1.4 ตรวจว่าใช้ได้

- แอปเปิดที่แท็บ **ตรวจไฟล์** ได้ทันที ไม่ต้อง Sign in
- ลากไฟล์วิดีโอ 1 ไฟล์มาวางที่หน้าต่าง แล้วรอผล "ตรงมาตรฐาน" หรือ "ไม่ตรงมาตรฐาน"
- ตรวจตัวแอปแบบละเอียด (ไม่ใช้เครือข่าย) ใน Terminal ต้องได้ `"ok": true`:

  ```bash
  "/Applications/QC Suite Standalone.app/Contents/MacOS/QCSuiteStandalone" --self-test
  ```

### 1.5 ตั้งค่าแนะนำหลังติดตั้ง

- **ตั้งค่า → Export Error Shot → โฟลเดอร์ Export**: ค่าเริ่มต้น `~/Movies/QC Suite Error Shots` เปลี่ยนได้
- **ตั้งค่า → คิวตรวจหลายไฟล์**: ปล่อยเป็น Auto และ "ไฟล์เล็กก่อน"
- ถ้าใช้ไฟล์จาก NAS: เชื่อม NAS ใน Finder (Connect to Server) และติ๊กให้ Keychain จำรหัสผ่าน แล้วปักหมุดโฟลเดอร์ใน Workspace (ดู [USER_MANUAL.md](USER_MANUAL.md#22-workspace-และโฟลเดอร์ที่ปักหมุด))

### 1.6 อัปเดต / ถอนการติดตั้ง

- **อัปเดต**: แท็บ **อัปเดต** → Sign in ด้วยบัญชีของเว็บ (ต้องมีสิทธิ์ "สั่งตรวจ QC") → กด **ดาวน์โหลดและเปิดตัวติดตั้ง** แล้วลากแอปไปทับใน Applications (เลือก Replace) ข้อมูลเดิมอยู่ครบ
- **ถอนการติดตั้ง**: ลาก `QC Suite Standalone.app` จาก Applications ลงถังขยะ
  - ข้อมูลอยู่ที่ `~/Library/Application Support/QCSuiteStandalone` (ผลตรวจ, Workspace, ค่าที่ตั้ง, Preview) ลบโฟลเดอร์นี้ถ้าไม่ต้องการเก็บไว้
  - token ของการ Sign in อยู่ใน Keychain Access ชื่อ `QCSuiteStandalone`
  - คลิปที่ Export ไว้ไม่ถูกลบ

---

## 2. Desktop App

ใช้เมื่อเครื่องนี้ทำหน้าที่ตรวจ QC ให้ทีม (ทำงานคู่กับ Web App) ขั้นตอนครบทั้งทีมอยู่ใน [../DEPLOY.md](../DEPLOY.md)

### 2.1 เตรียม

ขอจากผู้ดูแลระบบ:

- ไฟล์ `QCSuite-<เวอร์ชัน>-macOS-<arm64|x64>.dmg`
- **URL ของ Web App** เช่น `https://qc.example.com`
- **Node Token**
- บัญชีผู้ใช้ของ Web App

เชื่อม NAS ให้ path ตรงกับ Mapping Path ที่ Web App ตั้งไว้: Finder → Go → **Connect to Server** → `smb://nas01/QC_NAS` → ติ๊ก "Remember this password in my keychain" จะได้ `/Volumes/QC_NAS` ถ้าต้องการให้เชื่อมเองตอนเปิดเครื่อง ให้ลาก NAS ใส่ System Settings → General → Login Items

### 2.2 ติดตั้ง

1. ดับเบิลคลิก `.dmg` แล้วลาก **QC Suite** ไปที่ **Applications**
2. เปิด QC Suite ถ้ามีคำเตือนของ Apple ให้ทำแบบ [ข้อ 1.3](#13-เปิดครั้งแรก-ถ้าขึ้นคำเตือนของ-apple) (ข้อความจะเป็น "QC Suite was blocked…")

### 2.3 เชื่อมต่อกับ Web App (ครั้งแรก)

1. หน้า **การเชื่อมต่อ Web App** เปิดขึ้นเอง
2. ใส่ Web App URL และ Node Token แล้วกด **ทดสอบ** ต้องขึ้น "เชื่อมต่อได้ — Web App มีผู้ใช้ N บัญชี"
3. กด **บันทึก & เชื่อมต่อ** (token เก็บใน Keychain)
4. login ด้วยอีเมลและรหัสผ่านเดียวกับ Web App
5. เครื่องที่ใช้ Auto mode: เมนูผู้ใช้มุมขวาบน → **การเชื่อมต่อ Desktop** → ติ๊ก **เปิด QC Suite อัตโนมัติเมื่อเข้าเครื่อง**

### 2.4 ตรวจว่าใช้ได้

```bash
"/Applications/QC Suite.app/Contents/MacOS/QCSuite" --self-test
```

ต้องได้ `"ok": true` จากนั้นทำ checklist ใน [../DEPLOY.md ข้อ 5](../DEPLOY.md#5-checklist-ทดสอบหลังติดตั้ง)

- ข้อมูลของแอป: `~/Library/Application Support/QCSuite`
- log: `~/Library/Application Support/QCSuite/data/state/desktop.log`

---

## 3. Web Server

ติดตั้งจาก source บน Mac ที่จะเป็น Server (เปิดเครื่องไว้ตลอด) เลือกโหมด:

- **เครื่องเดียว**: Server ตรวจ QC เอง ไม่ต้องมี Desktop App
- **Web App**: ไม่ตรวจเอง ให้ Desktop App ตรวจ (ต้องมี Node Token และ NAS)

> คัดลอกคำสั่งทีละกล่องไปวางใน Terminal — ในกล่องไม่มี `#` comment เพราะ zsh จะส่ง `#` เป็น argument ของคำสั่ง

### 3.1 ติดตั้งเครื่องมือ

ติดตั้ง [Homebrew](https://brew.sh) ก่อน (ถ้ายังไม่มี) แล้ว:

```bash
brew install python@3.12 ffmpeg
```

ตรวจ (ต้องเห็นเลขเวอร์ชันทั้ง 3 บรรทัด):

```bash
python3 --version && ffmpeg -version | head -1 && ffprobe -version | head -1
```

### 3.2 ติดตั้งโปรแกรม

macOS ไม่ให้โปรแกรมที่เปิดอัตโนมัติอ่านไฟล์ใน `~/Desktop`, `~/Documents`, `~/Downloads` จึงควรวางโปรแกรมไว้ที่ `~/QCSuiteServer` (ถ้าได้ไฟล์มาเป็นโฟลเดอร์ ให้ย้ายมาไว้ที่นี่ หรือใช้ `git clone`):

```bash
git clone https://github.com/<บัญชี>/qc-suite.git ~/QCSuiteServer
```

```bash
cd ~/QCSuiteServer && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

ตรวจการติดตั้ง (~1 นาที ต้องผ่านทั้งหมด):

```bash
.venv/bin/python -m pytest tests/test_system_roles.py tests/test_rules_phase.py -q
```

### 3.3 ลองเปิด

```bash
.venv/bin/python -m qcsuite
```

เปิด <http://127.0.0.1:8080> → กด **สมัครสมาชิก** บัญชีแรกได้สิทธิ์ Administrator อัตโนมัติ · กด `Ctrl+C` เพื่อปิด

ตัวเลือก: `--port 8090` (เปลี่ยนพอร์ต) · `--host 127.0.0.1` (ใช้เฉพาะเครื่องนี้) · `--no-browser` · `--role web` (Web App)

### 3.4 ให้เปิดเองทุกครั้งที่ login (LaunchAgent)

ใช้สคริปต์ `tools/web_macos.sh` (เก็บ Node Token ใน Keychain ไม่เป็นไฟล์):

- **เครื่องเดียว**:

  ```bash
  cd ~/QCSuiteServer && tools/web_macos.sh install --standalone
  ```

- **Web App** (สร้าง token เก็บใน Keychain และ copy ไว้ใน clipboard เพื่อนำไปใส่ที่ Desktop):

  ```bash
  cd ~/QCSuiteServer && tools/web_macos.sh new-token && tools/web_macos.sh install
  ```

คำสั่งอื่น: `tools/web_macos.sh status` · `restart` · `uninstall` · `copy-token` · log อยู่ที่ `data/state/web.log`

ถ้าโค้ดอยู่ในโฟลเดอร์อื่น (เช่นโฟลเดอร์พัฒนาบน Desktop) ใช้ `tools/web_macos.sh deploy` จากโฟลเดอร์นั้นเพื่อคัดลอกไป `~/QCSuiteServer` ก่อน

### 3.5 ให้เครื่องอื่นเข้าได้อย่างปลอดภัย

- เปิดผ่าน **HTTPS** เสมอ (รหัสผ่านและ token ส่งผ่านช่องทางนี้) วิธีง่ายสุดคือ [Caddy](https://caddyserver.com) เป็น reverse proxy ตัวอย่างอยู่ที่ [../DEPLOY.md ข้อ 2.6](../DEPLOY.md#26-เปิด-https) แล้วตั้ง `QC_COOKIE_SECURE=1`
- ถ้ายังไม่ใช้ HTTPS ให้ใช้ในวง LAN ที่ไว้ใจได้เท่านั้น
- macOS จะถามว่าให้ Python รับการเชื่อมต่อจากเครือข่ายไหม → กด **Allow**

### 3.6 ตั้งค่าครั้งแรก

ทำตาม [SETTINGS_MANUAL.md → ตั้งค่าครั้งแรก](SETTINGS_MANUAL.md#ตั้งค่าครั้งแรกหลังติดตั้ง-administrator)

### 3.7 สร้างตัวติดตั้งแอป Standalone ให้ผู้ใช้ (ไม่บังคับ)

ทำบนเครื่อง Server เพื่อให้เกณฑ์ที่ฝังในแอปตรงกับ Server:

```bash
.venv/bin/pip install -r requirements-build.txt
```

```bash
.venv/bin/python packaging/build.py --target standalone --server-url https://qc.example.com --publish
```

`--publish` คัดลอกตัวติดตั้งไปที่โฟลเดอร์ดาวน์โหลด (Settings → Error Shot / ไฟล์ → Standalone / หน้าดาวน์โหลด) แล้วหน้า `/download` จะแสดงทันที · Mac สร้างได้เฉพาะ `.dmg` ของชิปเครื่องนั้น ไฟล์ Windows ต้องสร้างบน Windows ([INSTALL_WINDOWS.md](INSTALL_WINDOWS.md#5-สร้างตัวติดตั้งแอป-standalone-สำหรับ-windows)) รายละเอียดอยู่ที่ [../BUILD.md](../BUILD.md)

---

## 4. แก้ปัญหา

| อาการ | วิธีแก้ |
|---|---|
| "QC Suite … was blocked" / "Apple could not verify…" | ทำตาม [ข้อ 1.3](#13-เปิดครั้งแรก-ถ้าขึ้นคำเตือนของ-apple) |
| "…is damaged and can't be opened" | ไฟล์ดาวน์โหลดไม่ครบ หรือคัดลอกผ่าน share ที่ตัด extended attributes ให้ดาวน์โหลด .dmg ใหม่ และเทียบ SHA-256 |
| เปิดแล้วขึ้น "โปรแกรมเปิดอยู่แล้วบนเครื่องนี้" | มีหน้าต่างเปิดอยู่แล้ว ดูที่ Dock |
| ลากไฟล์มาวางแล้วไม่เข้าคิว (Standalone) | ใช้ปุ่ม **เลือกไฟล์** แทน แล้วส่ง `~/Library/Application Support/QCSuiteStandalone/logs/standalone.log` ให้ผู้ดูแล |
| โฟลเดอร์ที่ปักหมุดขึ้น "เข้าถึงไม่ได้" | NAS ยังไม่ได้เชื่อม เปิด Finder → Connect to Server แล้วกลับมาที่แอป |
| Preview ขึ้น "ไม่พบไฟล์ต้นฉบับที่เดิม" | ไฟล์วิดีโอถูกย้าย / NAS หลุด เชื่อม NAS ให้ path เดิม หรือตรวจไฟล์ใหม่จากที่อยู่ใหม่ |
| `zsh: command not found: #` | คัดลอกคำสั่งที่มี comment ท้ายบรรทัด คัดลอกเฉพาะตัวคำสั่ง |
| `cd: no such file or directory` | path ผิด หรือ path มีช่องว่างแต่ไม่มี `"…"` ครอบ |
| `brew: command not found` | ติดตั้ง Homebrew ก่อน → <https://brew.sh> |
| `No module named qcsuite` / `flask` / `av` | ไม่ได้อยู่ในโฟลเดอร์โปรแกรม หรือไม่ได้ใช้ `.venv/bin/python` |
| `Address already in use` | พอร์ต 8080 ถูกใช้ ปิดตัวเดิม หรือใช้ `--port 8090` · ดูว่าใครใช้: `lsof -nP -iTCP:8080 -sTCP:LISTEN` |
| LaunchAgent เปิดไม่ขึ้น "can't open input file" | โปรแกรมอยู่ใน `~/Desktop` / `~/Documents` ใช้ `tools/web_macos.sh deploy` ย้ายไป `~/QCSuiteServer` |

แก้ไม่ได้ ให้ส่ง log ให้ผู้ดูแล:

- แอป Standalone: `~/Library/Application Support/QCSuiteStandalone/logs/standalone.log`
- Desktop App: `~/Library/Application Support/QCSuite/data/state/desktop.log`
- Web Server: `~/QCSuiteServer/data/state/web.log`
