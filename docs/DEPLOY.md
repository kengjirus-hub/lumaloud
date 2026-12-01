# ขั้นตอนติดตั้งใช้งานจริง: Web App + Desktop App

ลำดับงาน:

1. เอาโค้ดขึ้น GitHub แล้วให้ GitHub สร้างตัวติดตั้งทั้ง 3 แบบ
2. ติดตั้ง Web App บน server
3. ตั้ง Online Folder (Mapping Path) บน Web App
4. ติดตั้ง Desktop App ทีละเครื่อง แล้วเชื่อมต่อกับ Web App
5. ทดสอบตาม checklist ซึ่งรวมการทดสอบบน Windows
6. (ไม่บังคับ) ซื้อใบรับรองและ sign ตัวติดตั้ง

---

## 1. เอาโค้ดขึ้น GitHub และ build ตัวติดตั้ง

### 1.1 commit งานที่ค้าง

เปิด Terminal ที่โฟลเดอร์โปรเจกต์ แล้วดูว่ามีไฟล์อะไรเปลี่ยนบ้าง:

```bash
cd "/Users/Keng/Desktop/AI CHAMPION/dev"
```

```bash
git status
```

ไม่ต้องกังวลเรื่องไฟล์ใหญ่หรือไฟล์ลับ `.gitignore` กันไว้แล้ว ได้แก่ `data/` (ไฟล์วิดีโอ ฐานข้อมูล secret_key), `.venv/`, `build/`, `dist/`, `packaging/bin|build|dist/`

```bash
git add -A
```

```bash
git commit -m "v4.0.0: Desktop App (macOS/Windows), Offline/Online Folder, Web/Desktop roles, installers"
```

### 1.2 สร้าง repository บน GitHub

1. เข้า https://github.com/new
2. ตั้งชื่อ เช่น `qc-suite` และเลือก **Private** (แนะนำ เพราะเป็นระบบภายใน)
3. **ไม่ต้อง**ติ๊ก Add README / .gitignore / license แล้วกด **Create repository**
4. GitHub จะแสดง URL เช่น `https://github.com/<ชื่อบัญชี>/qc-suite.git`

### 1.3 push โค้ดขึ้น GitHub

```bash
git remote add origin https://github.com/<ชื่อบัญชี>/qc-suite.git
```

```bash
git push -u origin main
```

ถ้าระบบถามรหัสผ่าน ให้ใช้ **Personal Access Token** แทนรหัสผ่าน GitHub (สร้างที่ GitHub → Settings → Developer settings → Personal access tokens → Fine-grained → ให้สิทธิ์ Contents: Read and write กับ repo นี้)

### 1.4 สั่ง build

1. ไปที่ repo บน GitHub → แท็บ **Actions**
2. ครั้งแรกถ้ามีปุ่ม "I understand my workflows, go ahead and enable them" ให้กด
3. เลือก **Desktop build** ทางซ้าย → **Run workflow** → **Run workflow**
4. รอประมาณ 20–30 นาที ระบบจะรันเทสต์ก่อน แล้ว build 3 เครื่องพร้อมกัน
5. เมื่อขึ้นเครื่องหมายถูกสีเขียว ให้คลิกเข้าไปในรอบนั้น เลื่อนลงไปที่ **Artifacts** แล้วดาวน์โหลด:
   - `QCSuite-macos-15` → `.dmg` สำหรับ Mac M1/M2/M3/M4
   - `QCSuite-macos-15-intel` → `.dmg` สำหรับ Mac Intel
   - `QCSuite-windows-latest` → `QCSuite-4.0.0-Windows-x64-Setup.exe`

ไฟล์ที่ดาวน์โหลดจาก Artifacts จะเป็น .zip ให้แตกไฟล์ก่อน

**ทำเป็น Release (ไม่บังคับ):** ถ้าต้องการลิงก์ดาวน์โหลดถาวรให้ทีม ให้ติด tag แล้ว push:

```bash
git tag v4.0.0
```

```bash
git push origin v4.0.0
```

ระบบจะ build แล้วสร้างหน้า Releases ที่มีไฟล์ทั้ง 3 ให้อัตโนมัติ

**ถ้า build ไม่ผ่าน:** คลิกที่ขั้นตอนที่มีเครื่องหมาย ✗ เพื่อดู log ขั้น "Build installer (+ self-test of the built app)" จะพิมพ์ผล self-test เป็น JSON ให้ดูว่าข้อไหนขึ้น `FAIL` แล้วส่ง log ส่วนนั้นมาให้ผมดูได้

---

## 2. ติดตั้ง Web App บน server

Web App ทำหน้าที่ Upload, Settings กลาง, ดูผล และเก็บบัญชีผู้ใช้ **ไม่ตรวจ QC เอง**

### 2.1 ความต้องการ

- server Linux หรือ macOS ที่ mount NAS ได้ (Windows server ยังไม่ได้ทดสอบ)
- Python 3.11 ขึ้นไป และ FFmpeg (ใช้อ่าน metadata ตอนดูข้อมูลไฟล์)
- โดเมนหรือ IP ที่เครื่อง Desktop ทุกเครื่องเข้าถึงได้

### 2.2 เตรียม NAS

สร้างโฟลเดอร์บน NAS 1 ชุด (ชื่อหลักตั้งได้ตามใจ ตัวอย่างใช้ `QC_NAS`):

```
QC_NAS/
├── input/        ไฟล์รอตรวจ (Upload จาก Web เข้าที่นี่ / วางไฟล์เองก็ได้)
├── output/       รายงาน JSON / LOG
├── passed/       ไฟล์ที่ผ่าน
├── failed/       ไฟล์ที่ไม่ผ่าน
└── error_shots/  คลิป Error Shot
```

mount NAS บน server ให้ได้ path เช่น `/mnt/qc_nas` (Linux) หรือ `/Volumes/QC_NAS` (macOS) ทุกเครื่องต้องมีสิทธิ์**อ่าน เขียน ลบ และเปลี่ยนชื่อไฟล์**ใน NAS ได้ เพราะระบบย้ายไฟล์และใช้ lock file กันตรวจซ้ำ

### 2.3 ติดตั้งโปรแกรม

```bash
git clone https://github.com/<ชื่อบัญชี>/qc-suite.git /opt/qcsuite
```

```bash
cd /opt/qcsuite && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

### 2.4 สร้าง Node Token

Token นี้ใช้ให้ Desktop ดึงค่ากลางจาก Web ได้ สร้างครั้งเดียว แล้วเก็บไว้ในที่ปลอดภัย เช่น password manager:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

### 2.5 รัน Web App

เก็บค่าลับไว้ในไฟล์แยกที่อ่านได้เฉพาะ root (ไฟล์ service ของ systemd ผู้ใช้ทุกคนในเครื่องอ่านได้ จึงไม่ควรใส่ token ไว้ในนั้น):

```bash
sudo mkdir -p /etc/qcsuite && sudo nano /etc/qcsuite/web.env
```

ใส่ 2 บรรทัดนี้ แล้วกด Ctrl+O, Enter, Ctrl+X เพื่อบันทึก:

```
QC_NODE_TOKEN=<token จากข้อ 2.4>
QC_SECRET_KEY=<สุ่มอีกค่าด้วยคำสั่งเดียวกับข้อ 2.4>
```

```bash
sudo chown root:root /etc/qcsuite/web.env && sudo chmod 600 /etc/qcsuite/web.env
```

ตัวอย่างนี้เป็น systemd บน Linux ให้สร้างไฟล์ `/etc/systemd/system/qcsuite-web.service`:

```ini
[Unit]
Description=QC Suite Web App
After=network-online.target remote-fs.target

[Service]
WorkingDirectory=/opt/qcsuite
EnvironmentFile=/etc/qcsuite/web.env
Environment=QC_COOKIE_SECURE=1
Environment=QC_INPUT_DIR=/mnt/qc_nas/input
Environment=QC_OUTPUT_DIR=/mnt/qc_nas/output
Environment=QC_PASSED_DIR=/mnt/qc_nas/passed
Environment=QC_FAILED_DIR=/mnt/qc_nas/failed
Environment=QC_ERROR_SHOTS_DIR=/mnt/qc_nas/error_shots
ExecStart=/opt/qcsuite/.venv/bin/python -m qcsuite --role web --host 127.0.0.1 --port 8080 --no-browser
Restart=on-failure
User=qc

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now qcsuite-web
```

ตั้ง path ด้วย `QC_*_DIR` แล้ว ค่าจะถูกล็อก แก้จากหน้าเว็บไม่ได้ ซึ่งช่วยกันตั้งผิดโดยไม่ตั้งใจ ถ้าอยากแก้จากหน้าเว็บ ให้ลบ 5 บรรทัดนี้ออก แล้วไปตั้งที่ Settings → Paths แทน

### 2.5 (macOS) ถ้า server เป็น Mac

ใช้ `tools/web_macos.sh` แทนข้อ 2.4–2.5 สคริปต์นี้เก็บ token ใน Keychain ของเครื่อง (ไม่เป็นไฟล์) และติดตั้ง LaunchAgent ให้ Web App เปิดเองทุกครั้งที่ login

macOS ไม่ให้โปรแกรมที่เปิดอัตโนมัติ (launchd) อ่านไฟล์ใน `~/Desktop`, `~/Documents`, `~/Downloads` จึงต้องคัดลอกโปรแกรมไปไว้นอกโฟลเดอร์เหล่านี้ก่อน (`deploy`) และโฟลเดอร์ Online Folder ก็ต้องอยู่นอกโฟลเดอร์เหล่านี้ด้วย เช่น `~/QC_Online`

ปิด QC Suite ตัวที่เปิดใน Terminal ก่อน (Ctrl+C) แล้วสั่ง:

```bash
tools/web_macos.sh deploy
```

```bash
cd ~/QCSuiteServer && tools/web_macos.sh new-token && tools/web_macos.sh install
```

ยังไม่ใช้ Desktop App: สั่ง `tools/web_macos.sh install --standalone` แทน Web App จะตรวจ QC เองที่เครื่องนี้แบบเดิม (ไม่ต้องมี token) · พร้อมใช้ Desktop แล้วค่อยสั่ง `tools/web_macos.sh install` อีกครั้ง

แก้โค้ดในโฟลเดอร์พัฒนาแล้ว อัปเดต server ด้วย `tools/web_macos.sh deploy` (จากโฟลเดอร์พัฒนา) แล้ว `~/QCSuiteServer/tools/web_macos.sh restart` · ข้อมูลใน `~/QCSuiteServer/data` ไม่ถูกทับ

คำสั่งอื่น: `copy-token` (copy token ไปใส่ที่ Desktop), `paste-token` (ใช้ token ที่มีอยู่แล้วจาก clipboard), `status`, `restart`, `uninstall` · log อยู่ที่ `data/state/web.log` · ตั้ง path ทั้ง 5 ที่หน้า Settings → Paths ของ Web App

### 2.6 เปิด HTTPS

**จำเป็น** เพราะรหัสผ่านและ token ส่งผ่านช่องทางนี้ วิธีที่ง่ายที่สุดคือใช้ [Caddy](https://caddyserver.com) ซึ่งขอใบรับรองให้อัตโนมัติ ไฟล์ `/etc/caddy/Caddyfile`:

```
qc.example.com {
    reverse_proxy 127.0.0.1:8080
    request_body {
        max_size 50GB
    }
}
```

ถ้าใช้ในวง LAN ที่ไม่มีโดเมนจริง ให้ฝ่าย IT ออกใบรับรองภายในให้ หรือใช้ `tls internal` ของ Caddy แล้วติดตั้ง root certificate ของ Caddy ลงทุกเครื่อง Desktop

### 2.7 สร้างบัญชี Administrator

1. เปิด `https://qc.example.com` บัญชีแรกที่สมัครจะได้สิทธิ์ Administrator อัตโนมัติ
2. ไปที่ **Settings → การเข้าใช้งาน** แล้วเลือกรูปแบบสมัครสมาชิก (แนะนำ `approval` หรือ `closed`)
3. ไปที่แท็บ **Users** เพื่อสร้างบัญชีให้ทีม และกำหนดกลุ่ม (supervisor / operator / viewer)

---

## 3. ตั้ง Online Folder (Mapping Path)

ทำบน **Web App** แล้วค่าจะถูกส่งไปทุกเครื่อง Desktop ภายใน 1 นาที

1. login ด้วยบัญชี Administrator → **Settings** → หมวด **Online Folder (Mapping Path)**
2. ใส่บรรทัดละ 1 แหล่งในรูปแบบ `ID | path บน Mac | path บน Windows | path บน Linux` เช่น:

   ```
   QC_NAS | /Volumes/QC_NAS | \\nas01\QC_NAS | /mnt/qc_nas
   ```

   - path ต้องชี้ไปที่**โฟลเดอร์หลัก** (ที่มี `input/ output/ ...` อยู่ข้างใน) ตาม path ที่**เครื่อง Desktop** mount ไว้
   - บน Windows ใช้ได้ทั้ง UNC (`\\nas01\QC_NAS`) และ drive ที่ map ไว้ (`Z:\`) แนะนำ UNC เพราะไม่ขึ้นกับว่าแต่ละเครื่อง map เป็นตัวอักษรอะไร
3. กดบันทึก

ตั้งเกณฑ์ QC, Preset, กฎ Pass/Fail และ Metadata Rules ที่ Web App ที่เดียวเช่นกัน Desktop จะดึงไปใช้เอง

---

## 4. ติดตั้ง Desktop App (ทำทุกเครื่อง)

### 4.1 เตรียมเครื่อง

- mount NAS ให้ตรงกับ path ใน Mapping Path
  - Mac: Finder → Go → Connect to Server → `smb://nas01/QC_NAS` แล้วติ๊กให้ Keychain จำรหัสผ่านไว้ จะได้ path `/Volumes/QC_NAS` ถ้าต้องการให้ mount เองตอนเปิดเครื่อง ให้เพิ่มใน System Settings → General → Login Items
  - Windows: เปิด `\\nas01\QC_NAS` ใน File Explorer หนึ่งครั้งแล้วติ๊ก "Remember my credentials"
- ขอ **URL ของ Web App** และ **Node Token** จากผู้ดูแลระบบ

### 4.2 ติดตั้งบน Mac

1. ดับเบิลคลิกไฟล์ `.dmg` ให้ตรงรุ่นเครื่อง (Apple menu → About This Mac: ถ้าขึ้น Chip "Apple M…" ใช้ arm64 ถ้าขึ้น "Intel" ใช้ x64)
2. ลากไอคอน **QC Suite** ไปวางที่โฟลเดอร์ **Applications** แล้ว Eject ไฟล์ .dmg
3. เปิด QC Suite จาก Applications หรือ Launchpad
4. ถ้าตัวติดตั้งยังไม่ได้ sign จะขึ้นว่า "Apple could not verify…" ให้ทำดังนี้:
   - กด **Done**
   - ไปที่ System Settings → **Privacy & Security** เลื่อนลงล่าง แล้วกด **Open Anyway** ข้าง "QC Suite was blocked…"
   - ยืนยันด้วยรหัสผ่านเครื่อง แล้วกด **Open Anyway** อีกครั้ง

   ทำแค่ครั้งแรกครั้งเดียว

### 4.3 ติดตั้งบน Windows

1. ดับเบิลคลิก `QCSuite-4.0.0-Windows-x64-Setup.exe` ไม่ต้องใช้สิทธิ์ admin
2. ถ้าขึ้นหน้าจอสีน้ำเงิน "Windows protected your PC" ให้กด **More info** → **Run anyway** (เกิดขึ้นเพราะยังไม่ได้ sign)
3. ในหน้า Select Additional Tasks:
   - ติ๊ก **Create a desktop shortcut** ถ้าต้องการไอคอนบน Desktop
   - ติ๊ก **Start QC Suite when I sign in to Windows** ถ้าเครื่องนี้ใช้ Auto mode (แนะนำ)
4. กด Install ถ้าเครื่องยังไม่มี WebView2 ตัวติดตั้งจะติดตั้งให้เอง
5. กด Finish เพื่อเปิดโปรแกรม

### 4.4 เชื่อมต่อกับ Web App (ครั้งแรก)

1. เปิดโปรแกรมแล้วจะเจอหน้า **การเชื่อมต่อ Web App**
2. ใส่ **Web App URL** เช่น `https://qc.example.com` และ **Node Token**
3. กด **ทดสอบ** ต้องขึ้นว่า "เชื่อมต่อได้ — Web App มีผู้ใช้ N บัญชี" ถ้าไม่ขึ้น ดูตารางแก้ปัญหาในข้อ 7
4. กด **บันทึก & เชื่อมต่อ** token จะถูกเก็บใน Keychain หรือ Credential Manager ของเครื่อง
5. login ด้วย**อีเมลและรหัสผ่านเดียวกับ Web App**
6. (แนะนำสำหรับเครื่องที่ใช้ Auto mode) เปิดเมนูผู้ใช้มุมขวาบน → **การเชื่อมต่อ Desktop** แล้วติ๊ก **เปิด QC Suite อัตโนมัติเมื่อเข้าเครื่อง**

### 4.5 ตั้งค่าของเครื่อง (Administrator)

แต่ละเครื่องตั้งได้เฉพาะค่าที่เป็นของเครื่องตัวเองที่ **Settings** ค่าอื่นจะขึ้นป้าย "ค่ากลางจาก Web App" และแก้ไม่ได้:

- **Paths:** Offline Folder ในเครื่อง ค่าเริ่มต้นอยู่ในโฟลเดอร์ข้อมูลของแอป
  - Mac: `~/Library/Application Support/QCSuite/data/`
  - Windows: `%APPDATA%\QCSuite\data\`
- **ตรวจพร้อมกัน (max_workers):** แนะนำเท่ากับจำนวน core ÷ 4 เช่น เครื่อง 8 core ตั้ง 2
- **สแกน Offline Folder ทุก:** ส่วน Online Folder สแกนทุก 60 วินาทีเสมอ
- **เริ่ม Loop อัตโนมัติตอนเปิดระบบ:** เปิดไว้ถ้าเครื่องนี้ใช้ Auto mode

### 4.6 การใช้งานประจำวัน

- **Manual:** กด "เลือกไฟล์ตรวจ" แล้วจะเห็นไฟล์ทั้ง Offline (ป้าย `OFF`) และ Online (ป้ายชื่อ ID เช่น `QC_NAS`) ไฟล์ที่เครื่องอื่นกำลังตรวจจะขึ้นว่า "ตรวจโดย <ชื่อเครื่อง>" และเลือกไม่ได้
- **Auto:** กดสลับเป็น Auto แล้วระบบจะตรวจไฟล์ใหม่เองทั้ง 2 แหล่ง
- **ปิดโปรแกรมระหว่างมีงาน:** โปรแกรมจะถามก่อนปิด ถ้าเลือกยกเลิก โปรแกรมจะย่อหน้าต่าง (Mac) หรือซ่อนไปที่ถาดระบบ (Windows) แล้วทำงานต่อ

---

## 5. Checklist ทดสอบหลังติดตั้ง

ทำครั้งแรกกับ Web 1 เครื่อง และ Desktop อย่างน้อย 2 เครื่อง (ควรมี Windows 1 เครื่อง) ใช้ไฟล์ทดสอบที่รู้ผลแน่นอน คือไฟล์ที่ต้องผ่าน 1 ไฟล์ และไฟล์ที่ต้องไม่ผ่าน 1 ไฟล์

| # | ทดสอบ | ทำที่ | ผลที่ต้องได้ |
|---|---|---|---|
| 1 | self-test | Desktop: Mac รัน `"/Applications/QC Suite.app/Contents/MacOS/QCSuite" --self-test` / Windows รัน `"%LOCALAPPDATA%\Programs\QC Suite\QCSuite.exe" --self-test --self-test-out %TEMP%\qc.json` แล้วเปิดดู `%TEMP%\qc.json` | `"ok": true` และ path ของ ffmpeg อยู่ในโฟลเดอร์ของแอป |
| 2 | Login | Desktop | login ด้วยบัญชี Web ได้ ใส่รหัสผิดแล้วถูกปฏิเสธ |
| 3 | ค่ากลาง | แก้ Loudness Target บน Web | Desktop เห็นค่าใหม่ภายใน 1 นาที (หรือกด Sync ตอนนี้) และแก้ค่านี้บน Desktop ไม่ได้ |
| 4 | Upload → Auto | อัปโหลดไฟล์ที่ไม่ผ่านจาก Web โดย Desktop ทั้ง 2 เครื่องเปิด Auto | ภายใน 1–2 นาทีมีเครื่องเดียวรับไปตรวจ Web เห็นความคืบหน้าและชื่อเครื่อง ไฟล์ไปอยู่ที่ `QC_NAS/failed/` |
| 5 | ไม่ตรวจซ้ำ | วางไฟล์ 6 ไฟล์ใน `QC_NAS/input/` พร้อมกัน | แต่ละไฟล์ได้รายงานใน `output/` แค่ 1 ฉบับ และแต่ละเครื่องช่วยกันตรวจ |
| 6 | Update | กด Update ที่ไฟล์ failed บน Web | ไฟล์กลับไป `input/` แล้ว Desktop ตรวจใหม่เอง |
| 7 | Manual + Offline | วางไฟล์ในโฟลเดอร์ input ในเครื่อง แล้วเลือกตรวจแบบ Manual | ตรวจได้ ไฟล์อยู่ใน passed/failed ของเครื่องนั้น |
| 8 | ปิดระหว่างตรวจ | เริ่มตรวจไฟล์ยาวแล้วปิดหน้าต่าง | โปรแกรมถามก่อน ถ้ายืนยันปิด อีกเครื่องรับไฟล์ไปตรวจต่อได้ในรอบสแกนถัดไป |
| 9 | ระงับบัญชี | ระงับผู้ใช้บน Web | ผู้ใช้นั้นถูกออกจาก Desktop ภายใน 1 นาที |
| 10 | ไม่มีเน็ตชั่วคราว | ถอดสาย LAN ประมาณ 1 นาที | Desktop ยังตรวจไฟล์ Offline ต่อได้ พอต่อสายกลับ sync ทำงานเอง |

### เฉพาะ Windows (ส่วนที่ยังไม่เคยทดสอบบนเครื่องจริง)

| # | ทดสอบ | ผลที่ต้องได้ |
|---|---|---|
| W1 | ติดตั้งบนเครื่องที่ไม่มีสิทธิ์ admin | ติดตั้งได้ และมี QC Suite ใน Start menu |
| W2 | ไอคอน | Start menu, แถบงาน, หน้าต่างโปรแกรม และถาดระบบใช้ไอคอน QC Suite |
| W3 | ถาดระบบ | ปิดหน้าต่างตอน Auto เปิดอยู่ → เลือกยกเลิก → หน้าต่างหายไปที่ถาด ดับเบิลคลิกไอคอนแล้วหน้าต่างกลับมา เมนูขวาคลิก "ปิดโปรแกรม" ทำงาน |
| W4 | แจ้งเตือน | ไฟล์ที่ไม่ผ่านขึ้น notification มุมขวาล่าง |
| W5 | เปิดอัตโนมัติ | restart เครื่องแล้วโปรแกรมเปิดเองแบบย่อหน้าต่าง |
| W6 | Network share | Mapping แบบ `\\nas01\QC_NAS` แสดงไฟล์ได้ และปุ่ม Browse ใน Settings เห็น drive ที่ map ไว้ |
| W7 | ถอนการติดตั้ง | Settings → Apps → QC Suite → Uninstall แล้วการเปิดอัตโนมัติหายไป แต่ข้อมูลใน `%APPDATA%\QCSuite` ยังอยู่ |

ถ้ามีข้อไหนไม่ผ่าน ให้ส่งไฟล์ log มาให้ผมดู:

- Desktop:
  - Mac: `~/Library/Application Support/QCSuite/data/state/desktop.log`
  - Windows: `%APPDATA%\QCSuite\data\state\desktop.log`
- Web: `journalctl -u qcsuite-web -n 300`

---

## 6. Code signing (ไม่บังคับ แต่แนะนำถ้าใช้หลายเครื่อง)

ทำแล้วจะไม่มีคำเตือนตอนเปิดหรือติดตั้งตามข้อ 4.2 และ 4.3

### 6.1 macOS

1. สมัคร [Apple Developer Program](https://developer.apple.com/programs/) ค่าใช้จ่ายราว 99 USD ต่อปี ใช้ได้ทั้งบัญชีบุคคลและบริษัท
2. ที่ developer.apple.com → Certificates → **+** → เลือก **Developer ID Application** แล้วทำตามขั้นตอน จากนั้นดาวน์โหลดไปติดตั้งใน Keychain
3. เปิด Keychain Access → คลิกขวาที่ใบรับรอง → Export เป็น `.p12` และตั้งรหัสผ่าน
4. สร้าง app-specific password ที่ https://account.apple.com → Sign-In and Security → App-Specific Passwords
5. ใส่ค่าใน GitHub ที่ repo → Settings → Secrets and variables → Actions → **New repository secret**:

| Secret | ค่า |
|---|---|
| `MAC_CERT_P12_BASE64` | ผลของ `base64 -i cert.p12 \| pbcopy` |
| `MAC_CERT_PASSWORD` | รหัสผ่านที่ตั้งตอน export .p12 |
| `MAC_SIGN_IDENTITY` | เช่น `Developer ID Application: Company Name (AB12CD34EF)` ดูได้จาก `security find-identity -v -p codesigning` |
| `APPLE_ID` | อีเมล Apple ID |
| `APPLE_TEAM_ID` | Team ID 10 ตัว (ดูได้ที่ developer.apple.com → Membership) |
| `APPLE_APP_PASSWORD` | app-specific password จากข้อ 4 |

### 6.2 Windows

1. ซื้อใบรับรอง **Code Signing (OV หรือ EV)** จาก CA เช่น DigiCert, Sectigo หรือ SSL.com ปัจจุบันใบรับรองแบบนี้มักต้องเก็บใน hardware token หรือ cloud HSM ให้ถามผู้ขายว่า export เป็น `.pfx` ได้ไหม ถ้าได้ ใช้กับ workflow นี้ได้ทันที ถ้าไม่ได้ (cloud signing) ต้องปรับขั้นตอน sign ใน `packaging/build.py` ซึ่งผมช่วยปรับได้
2. ใส่ GitHub secrets: `WIN_CERT_PFX_BASE64` (ผลของ `base64 -i cert.pfx`) และ `WIN_CERT_PASSWORD`

ใส่ secrets แล้วให้รัน workflow ใหม่ (ข้อ 1.4) ไฟล์ที่ได้จะถูก sign อัตโนมัติ ส่วน .dmg จะถูก notarize ด้วย

---

## 7. แก้ปัญหาที่พบบ่อย

| อาการ | สาเหตุ / วิธีแก้ |
|---|---|
| กดทดสอบแล้วขึ้น "Token ไม่ถูกต้อง" | token ที่ Desktop ไม่ตรงกับ `QC_NODE_TOKEN` บน Web ให้ copy ใหม่ และระวังช่องว่างหัวท้าย |
| "ปลายทางไม่ใช่ Web App ของ QC Suite…" | Web ไม่ได้รันด้วย `--role web` หรือไม่ได้ตั้ง `QC_NODE_TOKEN` |
| "ใบรับรอง HTTPS ไม่ถูกต้อง" | ใบรับรองของ Web หมดอายุหรือออกเอง ต้องติดตั้ง root CA ภายในลงเครื่อง Desktop |
| Online แสดงว่า "QC_NAS ไม่พร้อม (ยังไม่ได้ mount)" | เครื่องนั้นยังไม่ได้ mount NAS หรือ path ใน Mapping ไม่ตรงกับ path จริงบน OS นั้น |
| ไฟล์ Online ค้าง "ตรวจโดย <เครื่อง>" นาน | เครื่องนั้นดับกลางคัน lock จะหมดอายุใน 10 นาที แล้วเครื่องอื่นตรวจต่อเอง |
| Auto ไม่ตรวจไฟล์ใหม่ | ดูข้อความใต้ปุ่ม Manual/Auto ซึ่งบอกว่าไฟล์ไม่ตรงรูปแบบ (Settings → Loop Monitor → รูปแบบไฟล์), กำลังรอไฟล์คัดลอกเสร็จ หรือตรวจไปแล้ว |
| เปิดโปรแกรมแล้วขึ้น "เปิดอยู่แล้วบนเครื่องนี้" | มีหน้าต่างเปิดอยู่แล้ว ให้ดูใน Dock หรือถาดระบบ |
