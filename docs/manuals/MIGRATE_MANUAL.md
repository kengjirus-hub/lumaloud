# คู่มือการย้ายระบบและอัปเกรด (Migrate Manual)

- [1. ข้อมูลอยู่ที่ไหน](#1-ข้อมูลอยู่ที่ไหน)
- [2. สำรองข้อมูล](#2-สำรองข้อมูล)
- [3. อัปเกรด Web Server จาก v3.x เป็น v4.0](#3-อัปเกรด-web-server-จาก-v3x-เป็น-v40)
- [4. เปลี่ยนจาก Server เครื่องเดียว เป็น Web App + Desktop App](#4-เปลี่ยนจาก-server-เครื่องเดียว-เป็น-web-app--desktop-app)
- [5. ย้าย Web Server ไปเครื่องใหม่](#5-ย้าย-web-server-ไปเครื่องใหม่)
- [6. Desktop App: อัปเกรด และย้ายเครื่อง](#6-desktop-app-อัปเกรด-และย้ายเครื่อง)
- [7. แอป Standalone: อัปเกรด และย้ายเครื่อง](#7-แอป-standalone-อัปเกรด-และย้ายเครื่อง)
- [8. ย้อนกลับเวอร์ชันเดิม (Rollback)](#8-ย้อนกลับเวอร์ชันเดิม-rollback)
- [9. แก้ปัญหาหลังย้าย / อัปเกรด](#9-แก้ปัญหาหลังย้าย--อัปเกรด)

ดูเวอร์ชันที่ใช้อยู่: Server = `__version__` ใน `qcsuite/__init__.py` · Desktop App = เมนูผู้ใช้ → การเชื่อมต่อ Desktop · แอป Standalone = ใต้ชื่อแอปมุมซ้ายบน

**กฎหลัก**: สำรองก่อนทุกครั้ง · หยุด Server ก่อนคัดลอกฐานข้อมูล · เก็บ `secret_key` และ Node Token เดิมไว้

---

## 1. ข้อมูลอยู่ที่ไหน

### Web Server

อยู่ในโฟลเดอร์โปรแกรม (หรือ `QC_HOME` ถ้าตั้งไว้)

| ที่อยู่ | เนื้อหา | ต้องย้าย |
|---|---|:-:|
| `config/config.yaml` | ค่าตั้งต้นของผู้ติดตั้ง | ✅ |
| `config/metadata_rules.yaml` | Metadata Rule (Tier 1) | ✅ |
| `data/state/qcsuite.db` (+ `-wal`, `-shm`) | ผู้ใช้, กลุ่ม, สิทธิ์, ค่าส่วนตัว, แจ้งเตือน, Audit Log | ✅ |
| `data/state/settings.json` | ค่ากลางที่บันทึกจากหน้าเว็บ | ✅ |
| `data/state/secret_key` | กุญแจ session และ token ของแอป Standalone (ถ้าไม่ได้ตั้ง `QC_SECRET_KEY`) | ✅ |
| `data/state/disposition.json`, `loop_state.json`, `node_id` | ประวัติการแยกไฟล์, โหมด Manual / Auto, ชื่อเครื่อง | ✅ |
| `data/output/` (Report Output) | รายงาน JSON / LOG ทุกไฟล์ — ใช้แสดงผลย้อนหลังและ Analytics | ✅ |
| `data/passed/`, `data/failed/`, `data/error_shots/` | ไฟล์วิดีโอที่ตรวจแล้ว และคลิป | ✅ (ถ้าอยู่ในเครื่อง) |
| `Snapshot/` | ตัวติดตั้งแอป Standalone ทุกเวอร์ชัน (ค่าเริ่มต้น) | ถ้าใช้ |
| `data/state/*.log` | log | ไม่จำเป็น |

ถ้าตั้ง Paths ไว้บน NAS ไฟล์เหล่านั้นอยู่บน NAS ไม่ต้องย้าย แค่ให้เครื่องใหม่ mount ที่ path เดิม

ค่าที่ตั้งด้วย environment variable (`QC_*`) และ token ใน Keychain (`tools/web_macos.sh`) ไม่อยู่ในโฟลเดอร์ ต้องจดไว้แยก

### Desktop App

| OS | ที่อยู่ |
|---|---|
| macOS | `~/Library/Application Support/QCSuite` |
| Windows | `%APPDATA%\QCSuite` |

ภายในเหมือน Server (`config/`, `data/`) · Node Token อยู่ใน Keychain / Credential Manager · ผู้ใช้ และค่ากลางดึงจาก Web App ใหม่ได้เสมอ

### แอป Standalone

| OS | ที่อยู่ |
|---|---|
| macOS | `~/Library/Application Support/QCSuiteStandalone` |
| Windows | `%APPDATA%\QCSuiteStandalone` |

| ไฟล์ | เนื้อหา |
|---|---|
| `workspaces.json` | Workspace, โฟลเดอร์ที่ปักหมุด, โฟลเดอร์ Export ของแต่ละ Workspace |
| `jobs.json` | รายการ "ไฟล์ที่ตรวจ" |
| `reports/` (+ `index.json`) | ผลตรวจ (200 ล่าสุดต่อ Workspace) |
| `local_settings.json`, `scope.json`, `adjustments.json` | ค่าของเครื่อง, ขอบเขตการตรวจ, ความละเอียดการตรวจ |
| `qc_format.json` | เกณฑ์ที่อัปเดตจาก Server (ไม่มี = ใช้ชุดที่มากับแอป) |
| `session.json` | Server URL และผู้ใช้ที่ Sign in ล่าสุด (token อยู่ใน Keychain / Credential Manager) |
| `previews/` | Preview ทั้งไฟล์ (สร้างใหม่ได้ ไม่ต้องย้าย) |
| `logs/`, `webview/` | log และ cache ของหน้าต่าง (ไม่ต้องย้าย) |

คลิปที่ Export อยู่ในโฟลเดอร์ Export (ค่าเริ่มต้น `~/Movies/QC Suite Error Shots` / `Videos\QC Suite Error Shots`)

---

## 2. สำรองข้อมูล

### 2.1 หยุด Server

| ติดตั้งแบบ | หยุด | เริ่มใหม่ |
|---|---|---|
| macOS LaunchAgent | `tools/web_macos.sh uninstall` | `tools/web_macos.sh install` (หรือ `install --standalone`) |
| Linux systemd | `sudo systemctl stop qcsuite-web` | `sudo systemctl start qcsuite-web` |
| Windows Task Scheduler | Task Scheduler → QC Suite Server → End | Run |
| รันใน Terminal | `Ctrl+C` | `.venv/bin/python -m qcsuite …` |

ต้องหยุดก่อนคัดลอก `qcsuite.db` ไม่งั้นข้อมูลล่าสุดที่ยังอยู่ในไฟล์ `-wal` อาจหาย

### 2.2 สำรอง

macOS / Linux (ในโฟลเดอร์โปรแกรม):

```bash
tar czf ~/qcsuite-backup-$(date +%Y%m%d-%H%M).tgz config data/state data/output
```

รวมไฟล์วิดีโอและคลิปในเครื่องด้วย (ใหญ่):

```bash
tar czf ~/qcsuite-backup-full-$(date +%Y%m%d-%H%M).tgz config data
```

Windows (PowerShell ในโฟลเดอร์โปรแกรม):

```powershell
Compress-Archive -Path config, data\state, data\output -DestinationPath "$env:USERPROFILE\qcsuite-backup-$(Get-Date -Format yyyyMMdd-HHmm).zip"
```

จดค่าเพิ่ม: environment variable ที่ตั้งไว้ (`QC_*`), Node Token (`tools/web_macos.sh copy-token` บน Mac), ไฟล์ service (`/etc/systemd/system/qcsuite-web.service`, `/etc/qcsuite/web.env`)

### 2.3 กู้คืน

หยุด Server → แตกไฟล์สำรองทับในโฟลเดอร์โปรแกรม → เริ่ม Server:

```bash
tar xzf ~/qcsuite-backup-<วันที่>.tgz
```

---

## 3. อัปเกรด Web Server จาก v3.x เป็น v4.0

### 3.1 ขั้นตอน

1. แจ้งผู้ใช้ และรอให้งานที่กำลังตรวจเสร็จ (หรือกดยกเลิก)
2. หยุด Server และสำรองตาม [ข้อ 2](#2-สำรองข้อมูล)
3. อัปเดตโปรแกรม:
   - ใช้ git: `git pull` ในโฟลเดอร์โปรแกรม
   - Mac ที่ใช้ `tools/web_macos.sh`: สั่ง `tools/web_macos.sh deploy` จากโฟลเดอร์โค้ดใหม่ (ข้อมูลใน `~/QCSuiteServer/data` ไม่ถูกทับ)
   - ได้มาเป็นไฟล์: แตกทับโฟลเดอร์เดิม โดย**ไม่ทับ** `data/` และ `config/`
4. อัปเดต library:

   ```bash
   .venv/bin/pip install -r requirements.txt
   ```

5. ตรวจการติดตั้ง:

   ```bash
   .venv/bin/python -m pytest tests/test_system_roles.py tests/test_rules_phase.py -q
   ```

6. เริ่ม Server แล้วให้ผู้ใช้รีเฟรชหน้าเว็บ (หรือ Settings → ค่าส่วนตัว → **ล้าง cache หน้าเว็บ**)
7. ทำ [checklist หลังอัปเกรด](#34-checklist-หลังอัปเกรด)

### 3.2 สิ่งที่ระบบเปลี่ยนให้อัตโนมัติ

ไม่ต้อง migrate เอง ระบบทำตอนเปิดครั้งแรก:

| เรื่อง | สิ่งที่เกิดขึ้น |
|---|---|
| ฐานข้อมูล | สร้างตารางใหม่ที่ยังไม่มี (เช่น ค่าส่วนตัว `user_prefs`) ข้อมูลเดิมอยู่ครบ |
| คิวรอ Approve / Eject เดิม | ไฟล์ใน `disposition.json` ถูกย้ายไป `failed/` |
| `expected_audio_tracks` | เดิมนับ channel → ย้ายไป `expected_audio_channels` ผลตรวจเหมือนเดิม (ถ้าตั้งไว้ใน `config.yaml` / `QC_EXPECTED_AUDIO_TRACKS` / API ต้องเปลี่ยนชื่อเอง) |
| `rule_silent_track` | แยกเป็น "Audio Track ไม่มีเสียง" กับ "Channel ว่างใน Audio Track" โดยใช้ระดับเดิมทั้งคู่ |
| `auth:` ใน `config.yaml` | ยังใช้ได้ เป็นค่าเริ่มต้นของการเข้าใช้งาน แก้ต่อจากหน้าเว็บได้ |
| รายงานเก่า | ผลที่บันทึกไว้ไม่เปลี่ยน · รายงานที่มีค่า `NaN` เปิดได้แล้ว |
| Metadata Rule | ไฟล์เดิมใช้ได้ทันที เพิ่ม level `ignore` |

### 3.3 พฤติกรรมที่เปลี่ยน (ควรรู้ก่อนเปิดให้ใช้)

| เรื่อง | ผลกระทบ | ถ้าไม่ต้องการ |
|---|---|---|
| **Phase / Polarity** เปิดตรวจเป็นค่าเริ่มต้น | ไฟล์ที่กลับขั้วจริง (Inverted) จะไม่ผ่าน · ช่วงเฟสกลับ = Warning | ปิดที่ เกณฑ์ภาพ / เสียง → Phase หรือตั้งกฎเป็น Warning |
| ชื่อเสียงเป็น **Audio Track / Channel** | `A1 Ch3` = track 1 ช่อง 3 (เดิมเรียกทุก channel ว่า Track) | — |
| Phase auto | track หลาย channel ที่ไม่ระบุ layout จับคู่ Ch1/Ch2, Ch3/Ch4 (เดิมเดาเป็น 7.1) | ตั้ง "คู่ Channel ที่ตรวจ" เอง |
| โหมด Auto ไม่สนตัวพิมพ์ใหญ่ / เล็ก | ไฟล์ `.MXF` ที่เดิมถูกข้ามจะถูกตรวจเมื่อเปิด Auto | ตั้งรูปแบบไฟล์ให้เจาะจง |
| หน้า Settings แบ่งเป็นแท็บย่อย | ค่าเดิมอยู่ครบ แค่ย้ายที่: ค่าส่วนตัว / เกณฑ์ตรวจ QC / Error Shot / ไฟล์ / ระบบ · ปุ่มบันทึกอยู่ที่แถบด้านบน | — |
| หน้าผลตรวจ | ข้อมูลไฟล์ (Resolution, Format, fps …) ย้ายไปอยู่ใต้ชื่อไฟล์ | — |
| **หน้าดาวน์โหลด `/download`** ใหม่ | เปิดได้โดยไม่ต้อง login (แสดงเฉพาะไฟล์ชื่อ `QCSuite-Standalone-*`) · หน้า login มีลิงก์ไปหน้านี้ | ไม่วางตัวติดตั้งไว้ในโฟลเดอร์ หน้าจะแสดงว่ายังไม่มีไฟล์ |
| API ของแอป Standalone (`/api/standalone/*`) | Sign in ได้เฉพาะบัญชีที่มีสิทธิ์ `qc.run` · บันทึก Audit Log | — |

### 3.4 Checklist หลังอัปเกรด

| # | ตรวจ | ผลที่ต้องได้ |
|---|---|---|
| 1 | login ด้วยบัญชีเดิม | เข้าได้ กลุ่มและสิทธิ์เหมือนเดิม |
| 2 | Settings ทุกแท็บ | ค่าเดิมอยู่ครบ (เทียบกับ `settings.json` ที่สำรองไว้) |
| 3 | Monitoring | รายงานเก่าแสดงในรายการ เปิดดูได้ |
| 4 | ตรวจไฟล์ที่รู้ผลแน่นอน 2 ไฟล์ | ผลตรงที่คาด (ระวังเรื่อง Phase ในข้อ 3.3) |
| 5 | Analytics | ตัวเลขย้อนหลังแสดงได้ |
| 6 | `/download` (ถ้าใช้แอป Standalone) | เห็นตัวติดตั้งในโฟลเดอร์ที่ตั้งไว้ |

---

## 4. เปลี่ยนจาก Server เครื่องเดียว เป็น Web App + Desktop App

ให้หลายเครื่องช่วยกันตรวจไฟล์บน NAS ขั้นตอนเต็มอยู่ใน [../DEPLOY.md](../DEPLOY.md)

1. สำรองข้อมูล ([ข้อ 2](#2-สำรองข้อมูล))
2. เตรียม NAS: โฟลเดอร์หลักที่มี `input/ output/ passed/ failed/ error_shots/`
3. ย้ายรายงานเก่า (ไม่บังคับ แต่แนะนำ ให้ Web App เห็นประวัติเดิม): คัดลอก `data/output/*` ไป `<NAS>/output/`
4. Settings → Error Shot / ไฟล์ → **Paths**: ชี้ทั้ง 5 path ไปที่โฟลเดอร์ย่อยบน NAS · **Online Folder**: ใส่ Mapping Path
5. สร้าง Node Token แล้วรันเป็น Web App (`--role web` หรือ `tools/web_macos.sh new-token && tools/web_macos.sh install`)
6. ติดตั้ง Desktop App ทุกเครื่องตรวจ แล้วเชื่อมด้วย URL + Node Token
7. ทดสอบตาม [../DEPLOY.md ข้อ 5](../DEPLOY.md#5-checklist-ทดสอบหลังติดตั้ง)

บัญชีผู้ใช้, ค่ากลาง และกฎ อยู่ที่ Web App ที่เดียว Desktop ดึงไปเอง ไม่ต้องตั้งซ้ำ

ย้อนกลับเป็นเครื่องเดียว: รัน Server โดยไม่ใส่ `--role web` (Mac: `tools/web_macos.sh install --standalone`)

---

## 5. ย้าย Web Server ไปเครื่องใหม่

1. ติดตั้งโปรแกรม**เวอร์ชันเดียวกับเครื่องเดิม**บนเครื่องใหม่ ([INSTALL_MACOS.md](INSTALL_MACOS.md#3-web-server) / [INSTALL_WINDOWS.md](INSTALL_WINDOWS.md#3-web-server-จาก-source)) แต่ยังไม่เปิด
2. หยุด Server เครื่องเดิม แล้วสำรองแบบเต็ม ([ข้อ 2.2](#22-สำรอง))
3. คัดลอกไฟล์สำรองไปเครื่องใหม่ แล้วแตกในโฟลเดอร์โปรแกรม
4. ตั้งค่าที่ไม่อยู่ในโฟลเดอร์ให้เหมือนเดิม:
   - environment variable `QC_*` และไฟล์ service
   - **Node Token เดิม** (ถ้าเป็น Web App) — Desktop ทุกเครื่องใช้ต่อได้โดยไม่ต้องแก้ · Mac: `tools/web_macos.sh paste-token` หลัง copy token จากเครื่องเดิม
   - **`secret_key` / `QC_SECRET_KEY` เดิม** — ผู้ใช้ไม่ถูก logout และแอป Standalone ที่ Sign in ไว้ยังใช้ได้
5. mount NAS ที่ path เดิม · ถ้า path ต่างไป แก้ที่ Settings → Paths และ Online Folder
6. ถ้า Paths เป็น path เต็มที่ชี้ในเครื่อง (เช่น `/Users/old/...`) ให้แก้ที่ Settings → Paths
7. เปิด Server แล้วทำ [checklist ข้อ 3.4](#34-checklist-หลังอัปเกรด)
8. **ใช้ชื่อเครื่อง / URL เดิม** (ย้าย DNS หรือ IP มาที่เครื่องใหม่) ดีที่สุด ถ้า URL เปลี่ยน:
   - Desktop App: เมนูผู้ใช้ → การเชื่อมต่อ Desktop → แก้ URL
   - แอป Standalone: ผู้ใช้แก้ Server URL ในหน้าต่าง Sign in (ตัวติดตั้งใหม่ควร build ด้วย `--server-url` ใหม่)
9. ปิด Server เครื่องเดิม (อย่าเปิดสองเครื่องพร้อมกันกับ NAS ชุดเดียวกัน)

---

## 6. Desktop App: อัปเกรด และย้ายเครื่อง

**อัปเกรด**: ปิดแอป (ให้งานค้างเสร็จก่อน) → ติดตั้งเวอร์ชันใหม่ทับ (Mac: ลากไปทับใน Applications → Replace · Windows: รัน Setup ใหม่) ข้อมูลและการเชื่อมต่อเดิมอยู่ครบ · อัปเกรด Web App ก่อน แล้วค่อยอัปเกรด Desktop

**ย้ายเครื่อง**: ติดตั้งใหม่บนเครื่องใหม่แล้วเชื่อมด้วย URL + Node Token · ผู้ใช้และค่ากลางมาจาก Web App เอง

- ถ้าต้องการไฟล์ใน Offline Folder ของเครื่องเดิม ให้คัดลอก `data/` จากโฟลเดอร์ข้อมูลเดิม (ยกเว้น `data/state/node_id`)
- **อย่าคัดลอก `node_id`** ถ้าเครื่องเดิมยังใช้งานอยู่ ไฟล์นี้คือชื่อเครื่องที่ใช้กันตรวจไฟล์ซ้ำบน NAS ถ้าสองเครื่องชื่อเดียวกัน lock จะชนกัน

---

## 7. แอป Standalone: อัปเกรด และย้ายเครื่อง

### 7.1 อัปเกรดแอป

แท็บ **อัปเดต** → Sign in → **ดาวน์โหลดและเปิดตัวติดตั้ง** แล้วติดตั้งทับ (หรือดาวน์โหลดจากหน้า `/download`) ข้อมูลอยู่ครบ

ครั้งแรกที่เปิดรุ่นนี้ แอปปรับข้อมูลเดิมให้เอง:

| เรื่อง | สิ่งที่เกิดขึ้น |
|---|---|
| รายการ "ไฟล์ที่ตรวจ" | สร้างจากผลตรวจที่มีอยู่ (`jobs.json`) |
| ดัชนีผลตรวจ | สร้าง `reports/index.json` จากไฟล์ผลตรวจ |
| Workspace | ผลตรวจและรายการเดิมทั้งหมดอยู่ที่ **ทั่วไป** |
| ค่าตัดคลิปอัตโนมัติ / จำนวนคลิปสูงสุด | ไม่ใช้แล้ว (Export เองแทน) ค่าเดิมในไฟล์ถูกข้าม |
| คลิป Error Shot ที่รุ่นก่อนตัดอัตโนมัติ | ยังอยู่ในโฟลเดอร์ Export เดิม ลบเองได้ รวมโฟลเดอร์ย่อย `.audio` ที่ใช้เก็บเสียงทีละ channel |

**อัปเดตเกณฑ์อย่างเดียว** (Server เปลี่ยนค่ากลาง ไม่ได้ build แอปใหม่): แท็บ อัปเดต → **ตรวจหาอัปเดต** → **อัปเดตเกณฑ์** มีผลกับไฟล์ที่ตรวจหลังจากนั้น

### 7.2 ย้ายไปเครื่องใหม่

1. ติดตั้งแอปบนเครื่องใหม่ เปิดครั้งหนึ่งแล้วปิด
2. คัดลอกโฟลเดอร์ข้อมูลจากเครื่องเดิมไปทับ (ข้าม `previews/`, `logs/`, `webview/` ได้):
   - macOS: `~/Library/Application Support/QCSuiteStandalone`
   - Windows: `%APPDATA%\QCSuiteStandalone`
3. คัดลอกโฟลเดอร์ Export ถ้าต้องการคลิปเดิม และตั้งโฟลเดอร์ Export ใหม่ใน ตั้งค่า / Workspace ⚙ ถ้า path ต่างไป
4. Sign in ใหม่ตอนใช้อัปเดต (token อยู่ใน Keychain ของเครื่องเดิม ไม่ถูกคัดลอก)

ข้อจำกัดหลังย้าย:

- Preview, เลือกฟังทีละ channel และ Export ต้องมีไฟล์วิดีโอต้นฉบับที่ **path เดิม** ถ้าไม่มี ผลตรวจยังเปิดอ่านได้ แต่ดูวิดีโอไม่ได้ ให้ตรวจไฟล์ใหม่จากที่อยู่ใหม่
- โฟลเดอร์ที่ปักหมุดใช้ path เดิม ถ้าเครื่องใหม่ mount NAS เป็น path อื่น ให้เลิกปักหมุดแล้วปักหมุดใหม่ (macOS ↔ Windows ใช้ path คนละแบบเสมอ)
- ย้ายจาก macOS ไป Windows (หรือกลับกัน): ผลตรวจและ Workspace ย้ายได้ แต่ path ของไฟล์และโฟลเดอร์ทั้งหมดใช้ไม่ได้

---

## 8. ย้อนกลับเวอร์ชันเดิม (Rollback)

ใช้เมื่ออัปเกรดแล้วมีปัญหาที่แก้ไม่ทัน

1. หยุด Server
2. ย้อนโปรแกรมเป็นเวอร์ชันเดิม (`git checkout <เวอร์ชันเดิม>` หรือแตกไฟล์โปรแกรมเดิม)
3. **กู้คืน `config/` และ `data/state/` จากไฟล์สำรองก่อนอัปเกรด** ทั้งชุด (ข้อ 2.3) — อย่าใช้ `settings.json` ที่เวอร์ชันใหม่บันทึกแล้ว เพราะบางค่าถูกย้ายชื่อ (เช่น จำนวน Channel ที่ต้องมี) เวอร์ชันเดิมจะอ่านไม่เจอ
4. `.venv/bin/pip install -r requirements.txt` แล้วเริ่ม Server

ผลที่ตามมา: รายงานที่ตรวจด้วยเวอร์ชันใหม่ยังเปิดได้ (ฟิลด์ใหม่ถูกข้าม) · บัญชีที่สร้างหลังอัปเกรดจะหายถ้ากู้ `qcsuite.db` เดิม — ถ้าต้องเก็บไว้ ให้กู้คืนเฉพาะ `settings.json` และ `config/` แทน

Desktop App / แอป Standalone: ติดตั้งตัวติดตั้งเวอร์ชันเดิมทับ ข้อมูลยังอยู่

---

## 9. แก้ปัญหาหลังย้าย / อัปเกรด

| อาการ | สาเหตุ / วิธีแก้ |
|---|---|
| ผู้ใช้ทุกคนถูก logout · แอป Standalone ขึ้น "Sign in หมดอายุ" | `secret_key` / `QC_SECRET_KEY` เปลี่ยน ใช้ค่าเดิม หรือให้ทุกคน login ใหม่ |
| Desktop ขึ้น "Token ไม่ถูกต้อง" | Node Token บน Server ใหม่ไม่ตรงของเดิม ตั้งค่าเดิม หรือใส่ token ใหม่ที่ Desktop ทุกเครื่อง |
| รายงานเก่าไม่แสดง | Report Output ชี้ผิดที่ หรือยังไม่ได้คัดลอก `data/output/` |
| Online Folder "ไม่พร้อม (ยังไม่ได้ mount)" | NAS ยังไม่ได้ mount หรือ path ใน Mapping ไม่ตรงกับเครื่องนั้น |
| ไฟล์บางไฟล์ที่เคยผ่าน ตอนนี้ไม่ผ่าน | ดู [ข้อ 3.3](#33-พฤติกรรมที่เปลี่ยน-ควรรู้ก่อนเปิดให้ใช้) โดยเฉพาะ Phase / Polarity |
| หน้าเว็บแสดงผิด / ปุ่มหาย หลังอัปเกรด | browser ใช้ไฟล์เก่า: Settings → ค่าส่วนตัว → ล้าง cache หน้าเว็บ หรือ Cmd+Shift+R / Ctrl+F5 |
| `database is locked` / ข้อมูลล่าสุดหาย | คัดลอก `qcsuite.db` ตอน Server เปิดอยู่ กู้คืนจากไฟล์สำรองที่ทำหลังหยุด Server |
| แอป Standalone Preview ไม่ขึ้นหลังย้ายเครื่อง | ไฟล์ต้นฉบับไม่อยู่ที่ path เดิม ([ข้อ 7.2](#72-ย้ายไปเครื่องใหม่)) |
