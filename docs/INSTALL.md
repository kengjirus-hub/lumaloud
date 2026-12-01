# การติดตั้ง

## ความต้องการ

| รายการ | เวอร์ชันที่ทดสอบ | หมายเหตุ |
|---|---|---|
| Python | 3.11 ขึ้นไป | ทดสอบบน 3.14.8 |
| FFmpeg (มี `ffmpeg` + `ffprobe` ใน PATH) | 6 ขึ้นไป (ทดสอบ 9.0.2) | ใช้ตัด Error Shot และอ่าน metadata |
| PyAV | 12 ขึ้นไป | ถอดรหัสภาพ/เสียงทีละเฟรม |
| ระบบปฏิบัติการ | macOS / Linux / Windows | Windows: ติดตั้ง FFmpeg ให้อยู่ใน PATH (`winget install Gyan.FFmpeg`) หรือตั้ง `QC_FFMPEG` / `QC_FFPROBE` ยังไม่ได้ทดสอบบนเครื่อง Windows จริง |
| พื้นที่ดิสก์ | เผื่อเท่าขนาดไฟล์ที่ตรวจ | ถ้าตั้ง `transfer_mode = copy` ต้องเผื่อเป็นสองเท่า |

## ขั้นตอน

> คัดลอกทีละกล่องไปวางใน Terminal ได้เลย — ในกล่องคำสั่งไม่มี comment (`#`) เพราะ zsh บน macOS (ค่าเริ่มต้น) จะส่ง `#` และข้อความหลังจากนั้นเป็น argument ของคำสั่ง ทำให้คำสั่งพัง

### 1) ติดตั้ง FFmpeg

macOS (ต้องมี [Homebrew](https://brew.sh)):
```bash
brew install ffmpeg
```

Ubuntu / Debian:
```bash
sudo apt install ffmpeg
```

ตรวจว่าใช้ได้ (ต้องเห็นเลขเวอร์ชันทั้งสองบรรทัด):
```bash
ffmpeg -version | head -1
ffprobe -version | head -1
```

### 2) สร้าง Python environment

เข้าโฟลเดอร์โปรเจกต์ (โฟลเดอร์ที่มีไฟล์ `requirements.txt`) — แก้ path ให้ตรงกับเครื่อง ชื่อโฟลเดอร์มีช่องว่างจึงต้องมีเครื่องหมายคำพูด:
```bash
cd "$HOME/Desktop/AI CHAMPION/dev"
```

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3) ตรวจว่าใช้ได้ (~1 นาที ต้องผ่านทั้งหมด)

```bash
python -m pytest tests/test_system_roles.py tests/test_rules_phase.py -q
```

### 4) เปิดระบบ

```bash
python -m qcsuite
```

เปิดเบราว์เซอร์ที่ <http://127.0.0.1:8080> (ระบบเปิดให้เอง) · กด `Ctrl+C` เพื่อปิด
เปลี่ยนพอร์ต / ใช้เฉพาะเครื่องนี้ / ไม่เปิดเบราว์เซอร์:
```bash
python -m qcsuite --port 8090 --host 127.0.0.1 --no-browser
```

ครั้งต่อไปไม่ต้องติดตั้งใหม่ — เข้าโฟลเดอร์โปรเจกต์ แล้ว `source .venv/bin/activate` และ `python -m qcsuite`

### แก้ปัญหาที่พบบ่อย

| อาการ | สาเหตุ / วิธีแก้ |
|---|---|
| `zsh: command not found: #` หรือ `No available formula with the name "#"` / `unrecognized arguments: # ...` | วางคำสั่งที่มี comment ท้ายบรรทัดลงใน zsh — คัดลอกเฉพาะคำสั่ง (เอกสารนี้ไม่มี comment ในกล่องแล้ว) หรือเปิด `setopt interactivecomments` |
| `cd: no such file or directory` | path ไม่ตรงกับเครื่อง หรือลืมใส่ `"…"` ครอบ path ที่มีช่องว่าง (`AI CHAMPION`) |
| `sudo: apt: command not found` | ใช้คำสั่ง Linux บน macOS — ใช้ `brew install ffmpeg` |
| `brew: command not found` | ยังไม่ได้ติดตั้ง Homebrew → <https://brew.sh> |
| `No module named qcsuite` | รันจากนอกโฟลเดอร์โปรเจกต์ — `cd` เข้าโฟลเดอร์ที่มี `requirements.txt` ก่อน |
| `No module named av` / `flask` | ยังไม่ได้ `source .venv/bin/activate` (ต้องเห็น `(.venv)` หน้า prompt) หรือยังไม่ได้ `pip install -r requirements.txt` |
| `pip install` ค้าง/ล้มตอน build `av` | ปกติ PyAV มี wheel สำเร็จรูปแล้ว (ทดสอบ Python 3.14 + av 19 ได้) — อัปเดต pip: `python -m pip install --upgrade pip` แล้วติดตั้งใหม่ · ถ้ายังต้อง build เอง: `brew install pkg-config` แล้ว `pip install --no-binary av av` |
| `Address already in use` / พอร์ต 8080 ถูกใช้ | มีโปรแกรมอื่นใช้พอร์ตอยู่ (หรือเปิดระบบค้างไว้อีกหน้าต่าง) — ปิดตัวเดิม หรือใช้ `--port 8090` · ดูว่าใครใช้: `lsof -nP -iTCP:8080 -sTCP:LISTEN` |
| `ffmpeg not installed` ใน test / Error Shot ไม่สร้าง | `ffmpeg` / `ffprobe` ไม่อยู่ใน PATH — ทำขั้นตอน 1 แล้วเปิด Terminal ใหม่ |

ครั้งแรกให้กด **สมัครสมาชิก** ผู้ใช้คนแรกจะเป็น Administrator อัตโนมัติ

## ตั้งค่าครั้งแรก (Administrator)

1. **Settings → Error Shot / ไฟล์ → Paths**: กด **Browse** เลือกโฟลเดอร์ Input / Output / passed / failed / Error Shots (เลือกโฟลเดอร์บน NAS ได้ เช่น `/Volumes/...`)
2. **Settings → Preset**: เลือกเกณฑ์ เช่น EBU R128 หรือ Baton Standard แล้วกดบันทึก
3. **Settings → กฎตัดสิน Pass / Fail**:
   - **Tier 1**: เพิ่ม Metadata Rule เช่น `video.resolution` อยู่ใน `1920x1080`, `audio.sample_rate = 48000` (เลือกไฟล์ตัวอย่างเพื่อดูค่าจริง)
   - **Tier 2**: ตั้งว่าแต่ละหัวข้อเป็น Fail / Warning / Ignore (ค่าเริ่มต้น = พฤติกรรมเดิม)
   - ทีละขั้นดูได้ที่ [TUTORIAL.md](TUTORIAL.md#6-เขียน-metadata-rule-administrator)
4. **Settings → การเข้าใช้งาน**: เลือกรูปแบบสมัครสมาชิก (open / approval / closed) และโดเมนอีเมลที่อนุญาต
5. **Users**: สร้างผู้ใช้หรืออนุมัติผู้สมัคร แล้วกำหนดกลุ่ม (supervisor / operator / viewer)

## รันเป็น service (Linux systemd)

```ini
# /etc/systemd/system/qcsuite.service
[Unit]
Description=Broadcast Media QC Suite
After=network.target

[Service]
WorkingDirectory=/opt/qcsuite
Environment=QC_SECRET_KEY=<สุ่มยาว 64 ตัว>
ExecStart=/opt/qcsuite/.venv/bin/python -m qcsuite --host 127.0.0.1 --port 8080 --no-browser
Restart=on-failure
User=qc

[Install]
WantedBy=multi-user.target
```

ระบบใช้ Flask development server (ทำงานแบบ multi-thread) เหมาะกับการใช้งานภายในทีม
ถ้าจะเปิดให้เข้าจากภายนอก ให้ตั้ง reverse proxy ที่เป็น HTTPS (nginx / Caddy) ไว้ด้านหน้า และตั้ง `QC_COOKIE_SECURE=1`

## Desktop App (macOS / Windows) + Web App

> ขั้นตอนติดตั้งใช้งานจริงแบบละเอียด (GitHub → Web server → NAS → Desktop ทุกเครื่อง → checklist ทดสอบ → code signing) ดูที่ [DEPLOY.md](DEPLOY.md)

Desktop App ตรวจไฟล์เป็นหลัก (Primary) ส่วน Web App ทำหน้าที่ Upload / Settings กลาง / ดูผล โดยไม่ตรวจเอง
รายละเอียดบทบาทของแต่ละเครื่องอยู่ใน [CONFIG.md](CONFIG.md) หัวข้อ "บทบาทของเครื่อง"

**1) Web App (เครื่อง server)** — ตั้ง path ทั้ง 5 ให้ชี้ไปที่โฟลเดอร์ย่อยของ Online Folder บน NAS และตั้ง token:

```bash
export QC_NODE_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
```

```bash
.venv/bin/python -m qcsuite --role web
```

เก็บค่า `QC_NODE_TOKEN` ไว้ใส่ที่ Desktop ทุกเครื่อง และเปิด Web App ผ่าน HTTPS (เช่น reverse proxy) เพราะ token และรหัสผ่านจาก Desktop ส่งผ่านช่องทางนี้

**2) Desktop App (เครื่องผู้ใช้แต่ละเครื่อง)**

ทางที่ง่ายที่สุดคือใช้ตัวติดตั้ง ซึ่งรวม Python, ffmpeg/ffprobe, ฟอนต์และไอคอนไว้แล้ว ไม่ต้องติดตั้งอะไรเพิ่ม (วิธีสร้างไฟล์อยู่ใน [BUILD.md](BUILD.md)):

- macOS: เปิด `QCSuite-<version>-macOS-<arm64|x64>.dmg` แล้วลาก QC Suite ไปที่ Applications
- Windows: รัน `QCSuite-<version>-Windows-x64-Setup.exe` (ไม่ต้องใช้สิทธิ์ admin)
- ถ้าไฟล์ยังไม่ได้ sign ระบบจะเตือนตอนเปิดครั้งแรก ดูวิธีเปิดใน [BUILD.md](BUILD.md#code-signing-ไม่บังคับ)

หรือรันจาก source: ติดตั้งตามขั้นตอนด้านบน แล้วติดตั้งส่วนของ Desktop เพิ่ม:

```bash
.venv/bin/pip install -r requirements-desktop.txt
```

```bash
.venv/bin/python -m qcsuite.desktop
```

- ครั้งแรกจะเปิดหน้า "การเชื่อมต่อ Web App" ให้ใส่ URL ของ Web App และ Node Token แล้วกด "ทดสอบ" และ "บันทึก & เชื่อมต่อ" จากนั้น login ด้วยบัญชีของ Web App
- Token ถูกเก็บใน macOS Keychain / Windows Credential Manager ส่วน URL เก็บที่ `data/state/desktop.json`
- ข้อมูลของ Desktop อยู่ที่ `~/Library/Application Support/QCSuite` (macOS) หรือ `%APPDATA%\QCSuite` (Windows) ตั้ง `QC_HOME` เพื่อย้ายไปที่อื่น
- Windows ต้องมี Microsoft Edge WebView2 Runtime (มีใน Windows 10/11 รุ่นปัจจุบัน)
- ถ้าเครื่องไม่มี WebView ใช้ `python -m qcsuite.desktop --browser` เพื่อเปิดใน browser แทน
- **เปิดอัตโนมัติเมื่อเข้าเครื่อง**: ติ๊กที่หน้า "การเชื่อมต่อ Desktop" (เมนูผู้ใช้ → การเชื่อมต่อ Desktop) แอปจะเปิดแบบย่อหน้าต่าง และ Auto mode กับการ sync จะเริ่มทำงานทันที บน Windows ตัวติดตั้งก็มีตัวเลือกนี้ให้
- **ปิดหน้าต่างระหว่างมีงาน**: ถ้ามีงานค้างหรือ Auto mode เปิดอยู่ แอปจะถามก่อนปิด ถ้าเลือก "ยกเลิก" แอปจะย่อหน้าต่าง (macOS) หรือซ่อนไปที่ถาดระบบ (Windows) แล้วทำงานต่อ ตอนปิดจริง แอปจะคืนไฟล์ที่จองไว้บน NAS ให้เครื่องอื่นทันที
- Web App แสดงงานที่ Desktop กำลังตรวจพร้อมความคืบหน้า (อัปเดตทุกประมาณ 10 วินาที) และชื่อเครื่องที่ตรวจ
- Log ของ Desktop อยู่ที่ `data/state/desktop.log` ในโฟลเดอร์ข้อมูล

## ความปลอดภัย

- **พอร์ตเครือข่าย**: ค่าเริ่มต้นเปิดที่ `0.0.0.0` (ทุกเครื่องในเครือข่ายเข้าถึงได้ แต่ต้อง login) ถ้าใช้เครื่องเดียวให้ใส่ `--host 127.0.0.1`
- **Browse โฟลเดอร์**: Administrator เห็นรายชื่อโฟลเดอร์ทั้งเครื่อง Server ได้ (ไม่เห็นไฟล์) ให้มอบสิทธิ์ `settings.advanced` เฉพาะคนที่ไว้ใจ
- **สำรองข้อมูล**: `data/state/` (ฐานข้อมูลผู้ใช้, settings, ประวัติ) และ `config/`

## อัปเกรดจากเวอร์ชันก่อน

- **คิวรอ Approve/Eject เดิม**: ไฟล์ใน `data/state/disposition.json` ถูกย้ายไป `failed/` อัตโนมัติตอนเปิดระบบครั้งแรก
- **ค่า `auth:` ใน config.yaml**: ยังใช้ได้ ระบบอ่านเป็นค่าเริ่มต้นของ `auth_*` แล้วแก้ต่อจากหน้าเว็บได้
- **ฐานข้อมูล**: สร้างตารางใหม่ (`user_prefs`) ให้เองตอนเปิดระบบ ไม่ต้อง migrate
- **กฎตัดสิน Pass / Fail (`rule_*`)**: ค่าเริ่มต้นให้ผลเหมือนเวอร์ชันก่อนทุกหัวข้อ ไม่ต้องตั้งอะไรเพิ่ม
- **Phase / Polarity**: เปิดตรวจเป็นค่าเริ่มต้น (`phase_check_enabled`) — Polarity Inverted = Fail, ช่วงเฟสกลับ = Warning ไฟล์ที่เคยผ่านอาจไม่ผ่านถ้ากลับเฟสจริง ปิดได้ใน Settings → Phase / Polarity Checker หรือตั้งกฎเป็น Warning
- **Audio Track / Channel**: ระบบเรียก audio stream ของไฟล์ว่า **Audio Track** และช่องภายในว่า **Channel** (เดิมเรียกแต่ละ channel ว่า Track) · `expected_audio_tracks` ตอนนี้นับ track — ค่าเดิมใน `settings.json` (ซึ่งนับ channel) ถูกย้ายไป `expected_audio_channels` ให้อัตโนมัติ ผลตรวจเหมือนเดิม · ถ้าตั้งไว้ใน `config.yaml` / env `QC_EXPECTED_AUDIO_TRACKS` หรือส่งค่าเฉพาะงานผ่าน API ให้เปลี่ยนเป็น `expected_audio_channels` เอง
- **Phase auto**: track หลาย channel ที่ไม่ระบุ layout (เช่น MXF 8 ch `unknown`) จับคู่เรียง Ch1/Ch2, Ch3/Ch4 … (เดิมเดาเป็น 7.1)
- **ความเงียบทั้งรายการ**: แยกเป็น `rule_silent_track` (ทั้ง Audio Track เงียบ) และ `rule_silent_channel` (บาง channel ว่างใน track ที่ยังมีเสียง) — ถ้าเคยตั้ง `rule_silent_track` ไว้ ระบบใช้ค่าเดียวกันกับ `rule_silent_channel` ให้อัตโนมัติ รายงานเก่าแสดงข้อความแบบใหม่ (บอก stream / channel จริง) โดยใช้ระดับที่บันทึกไว้
- **โหมด Auto**: `loop_file_pattern` ไม่สนตัวพิมพ์ใหญ่/เล็กแล้ว — ไฟล์ `.MXF` ที่เดิมถูกข้ามจะถูกตรวจเมื่อเปิด Auto
- **Metadata Rule**: level ใหม่ `ignore` (เก็บ rule ไว้แต่ไม่ตรวจ) ไฟล์ `metadata_rules.yaml` เดิมใช้ต่อได้ทันที
- **รายงานเก่า**: verdict ที่บันทึกไว้ไม่เปลี่ยน รายงานที่มีค่า `NaN` เปิดได้แล้ว (ระบบส่งเป็น `null`) รายงานใหม่บันทึกเป็น `null` ตั้งแต่แรก
- หลังอัปเกรดให้ **รีสตาร์ทเซิร์ฟเวอร์** และให้ผู้ใช้รีเฟรชหน้าเว็บ (หรือ Settings → ล้าง cache หน้าเว็บ)
