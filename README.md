# Broadcast Media QC Suite v3

ระบบตรวจ QC ไฟล์ออกอากาศ (MXF AVC-Intra 1080i50 และอื่นๆ) ผ่านหน้าเว็บ ตรวจเป็น 2 ชั้น:
- **Tier 1: Metadata Pre-check** (ffprobe ไม่ถึง 1 วินาที) ตรวจตาม Rule เช่น ความละเอียด, codec, fps, จำนวน channel
- **Tier 2: Focus Value** (ถอดรหัสทีละเฟรม)
  - **ภาพ**: จอดำ
  - **เสียง**: Loudness EBU R128 (Integrated / Short-term / Momentary / True Peak / LRA), เสียงเงียบ, จำนวน Audio Track / Channel, Mono Sum Clipping, **Phase / Polarity** (กลับเฟส)
- **กฎตัดสิน Pass / Fail**: ทุกหัวข้อตั้งได้ว่าเจอแล้วเป็น **Fail** (ไม่ผ่าน), **Warning** (เตือนแต่ผ่าน) หรือ **Ignore** (ไม่นำมาตัดสิน)
- **Sync Error Shot**: ตัดคลิปภาพ+เสียงรอบจุดที่มีปัญหา

ระบบแยกไฟล์เป็น Success / Failed ให้อัตโนมัติ งานที่ Failed ตรวจใหม่ได้ด้วยปุ่ม Update หรือส่งผ่านด้วย Force (Admin)
มีโหมด Manual และ Auto (เฝ้าโฟลเดอร์), อัปโหลดไฟล์จากเครื่อง, หน้า Analytics, ผู้ใช้ / กลุ่ม / สิทธิ์, ค่าส่วนตัวต่อผู้ใช้, การแจ้งเตือน, 4 ธีม และสลับภาษา ไทย / English

```bash
cd "$HOME/Desktop/AI CHAMPION/dev"
source .venv/bin/activate
python -m qcsuite
```
เปิดที่ <http://127.0.0.1:8080> · ตัวเลือก: `--port 8090 --host 127.0.0.1 --no-browser` · ติดตั้งครั้งแรกดู [docs/INSTALL.md](docs/INSTALL.md)
ครั้งแรกให้กด **สมัครสมาชิก** ผู้ใช้คนแรกจะเป็น Administrator อัตโนมัติ

![Workflow](docs/QC_WORKFLOW.svg)

## คู่มือ

| คู่มือ | สำหรับ |
|---|---|
| [ติดตั้งบน macOS](docs/manuals/INSTALL_MACOS.md) · [ติดตั้งบน Windows](docs/manuals/INSTALL_WINDOWS.md) | IT / Administrator / ผู้ใช้: Web Server, Desktop App, แอป Standalone |
| [User Manual](docs/manuals/USER_MANUAL.md) | ผู้ใช้ทุกคน: ตรวจไฟล์ อ่านผล จัดการงานที่ไม่ผ่าน ใช้แอป Standalone |
| [Setting Manual](docs/manuals/SETTINGS_MANUAL.md) | Supervisor / Administrator: ตั้งค่าทุกหน้าจอ |
| [Migrate Manual](docs/manuals/MIGRATE_MANUAL.md) | IT / Administrator: อัปเกรด ย้ายเครื่อง สำรอง / กู้คืน ย้อนเวอร์ชัน |

เริ่มที่ [docs/manuals/README.md](docs/manuals/README.md) ถ้ายังไม่แน่ใจว่าต้องติดตั้งส่วนไหน

## เอกสาร

| เอกสาร | เนื้อหา |
|---|---|
| [docs/TUTORIAL.md](docs/TUTORIAL.md) | **เริ่มต้นใช้งาน** ทีละขั้น: ตรวจไฟล์แรก, อ่านผล, ตั้งกฎ Pass/Fail, เขียน Metadata Rule |
| [docs/STANDALONE.md](docs/STANDALONE.md) | แอป **Standalone** (ตรวจไฟล์บนเครื่องผู้ใช้), หน้าดาวน์โหลด `/download`, การอัปเดต, การ build และเผยแพร่ |
| [docs/INSTALL.md](docs/INSTALL.md) | ติดตั้ง, ตั้งค่าครั้งแรก, รันเป็น service, ความปลอดภัย, อัปเกรด |
| [docs/USAGE.md](docs/USAGE.md) | คู่มือใช้งานทุกหน้าและทุก role |
| [docs/INTEGRATION.md](docs/INTEGRATION.md) | Watch folder, REST API, รูปแบบรายงาน, Google Sign-In, การทดสอบ |
| [docs/CONFIG.md](docs/CONFIG.md) | ค่า Settings ทุกตัว, Presets, Rules, ENV, สิทธิ์, API routes (สร้างอัตโนมัติจากโค้ด) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Diagram ระบบ, Lifecycle งาน, การตัดสิน Verdict, วิธีเพิ่มค่า Setting / หัวข้อตรวจใหม่ |
| [docs/QC_WORKFLOW.excalidraw](docs/QC_WORKFLOW.excalidraw) | Workflow แบบแก้ไขได้ (excalidraw.com) |

## โครงสร้างโฟลเดอร์

```
dev/
├── qcsuite/
│   ├── settings/     parameters.py (★ ค่าทุกตัวอยู่ที่นี่) · config.py · presets.py
│   ├── engine/       analyzer · loudness · phase · error_shots · metadata (ffprobe) · metadata_rules
│   │                 qc_rules (★ ตัดสิน Verdict ที่เดียว) · jsonsafe
│   ├── services/     qc_manager · loop_monitor · analytics · maintenance · uploads
│   ├── auth/         db (SQLite) · service · permissions · google
│   └── web/          app · security · routes_qc / routes_auth / routes_admin / routes_system · static · templates
├── config/           config.yaml · metadata_rules.yaml
├── data/             input · output · passed · failed (+ _replaced) · error_shots · state   (ไม่อยู่ใน git)
├── docs/             คู่มือ + Workflow (.excalidraw / .svg)
├── tests/            pytest (ทุก endpoint × ทุก role, Settings, Metadata, Analytics …) + สคริปต์ทดสอบไฟล์จริง
└── tools/            gen_docs.py · gen_workflow_excalidraw.py · seed_role_users.py
```

## สิทธิ์โดยย่อ

| | Administrator | QC Supervisor | QC Operator | Viewer |
|---|:-:|:-:|:-:|:-:|
| ดูผล / Analytics / ค่าส่วนตัว | ✅ | ✅ | ✅ | ✅ |
| สั่งตรวจ, **Update** งาน Failed | ✅ | ✅ | ✅ | |
| ยกเลิกงานคนอื่น, สลับ Manual/Auto, แก้ค่ากลาง + กฎ Pass/Fail (Tier 2) | ✅ | ✅ | | |
| **Force** → passed, ค่าขั้นสูง / Path / Metadata Rule (Tier 1) / Cache, จัดการผู้ใช้ | ✅ | | | |

ตารางสิทธิ์ครบทุกตัวดูได้ที่ [docs/CONFIG.md](docs/CONFIG.md#สิทธิ์ของกลุ่มเริ่มต้น)

## ทดสอบ

```bash
.venv/bin/python -m pytest tests/ -q --ignore=tests/test_e2e_api.py --ignore=tests/test_lufs_shots.py --ignore=tests/test_presets_real.py
```
