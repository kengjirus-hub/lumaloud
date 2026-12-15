# Lumaloud



**Luma** (ภาพ) + **Loud** (เสียง) — Desktop app สำหรับตรวจไฟล์ภาพและเสียง (macOS / Windows) ทำงานในเครื่องทั้งหมด ไม่มีเว็บ ไม่มี Server ไม่ต้อง Sign in

## ใช้งาน

- **Drag & drop**: ลากไฟล์หรือโฟลเดอร์มาวางในหน้าต่าง แอปจะตรวจไฟล์เหล่านั้นครั้งเดียว (โฟลเดอร์ = ทุกไฟล์ข้างในรวมโฟลเดอร์ย่อย)
- **Add folder**: เปิด Auto check ให้โฟลเดอร์นั้น แอปสแกนตามรอบเวลาและตรวจไฟล์ใหม่หรือไฟล์ที่ถูกแก้ไขให้เอง โดยรอให้ไฟล์ copy เสร็จก่อน Auto check ทำงานเฉพาะโฟลเดอร์ที่ Add ไว้เท่านั้น
- ผลตรวจมี 4 แบบ: **ผ่าน** · **ผ่าน (มีข้อเตือน)** · **ไม่ผ่าน** · **ตรวจไม่สำเร็จ**
- หน้าผลตรวจ: Preview พร้อมกระโดดไปจุดที่พบปัญหา (ปุ่ม J / K) · ภาพนิ่งของแต่ละจุด · กราฟ Loudness และกราฟความสว่าง/การเคลื่อนไหว · เลือกฟังเสียงทีละ channel · Export คลิปของจุดที่พบ · Export รายงาน HTML / CSV / JSON
- ไฟล์ต้นฉบับถูกเปิดอ่านอย่างเดียว ไม่ถูกย้ายหรือแก้ไข

## สิ่งที่ตรวจ

ทุกหัวข้อตั้งระดับได้ว่า **ไม่ผ่าน** / **เตือน** / **ปิด** และปรับ threshold ได้ทุกค่า

| สัญญาณภาพ | สัญญาณเสียง (ทุกชุดเสียง) | ไฟล์ |
|---|---|---|
| จอดำ (Black) | Integrated Loudness เทียบเป้า ± tolerance | ถอดรหัสผิดพลาด (ไฟล์เสีย) |
| ภาพค้าง (Freeze) | Short-term (3 s) สูงสุด / เกินเกณฑ์ | ความยาวภาพ/เสียงไม่เท่ากัน |
| เฟรมกระตุก (เฟรมซ้ำสั้นๆ กลางภาพเคลื่อนไหว) | Momentary (400 ms) สูงสุด / เกินเกณฑ์ | สเปกไฟล์: container, codec, ขนาด, fps, scan, pixel format, bit depth, sample rate, จำนวน stream / channel, ความยาว |
| เฟรมซ้ำเป็นจังหวะ (pulldown / แปลง frame rate) | True Peak (oversample 4×) พร้อมตำแหน่งที่เกิน | |
| เฟรมหาย / timestamp กระโดดหรือย้อน | Loudness Range (LRA) | |
| สัญญาณเกินช่วง Broadcast (Luma/Chroma) | เสียงเงียบ · ทั้ง track ไม่มีเสียง · channel ไม่มีเสียง | |
| ภาพแตก / noise (temporal outlier) | เสียงขาดสั้นๆ (dropout) | |
| ภาพกะพริบถี่ (Flash, แนวทาง ITU-R BT.1702) | เสียงแตก (clipping) · DC offset | |
| Field order ที่ประกาศไม่ตรงกับภาพจริง | เฟสกลับ (L/R correlation) | |

การวัด Loudness ใช้ฟิลเตอร์ ebur128 ของ FFmpeg ตาม ITU-R BS.1770-4 / EBU R128 ค่าที่ได้ตรงกับมิเตอร์ของ FFmpeg (มีเทสต์ยืนยัน)
ทั้งภาพและเสียงทุกชุดวิเคราะห์ใน ffmpeg รอบเดียว อ่านไฟล์ครั้งเดียว

## Settings

- **Profile** = ชุดเกณฑ์ตรวจ มีได้หลายชุด สร้างจาก Preset (EBU R128, EBU R128 s1, ATSC A/85, ARIB TR-B32, Streaming -14, Podcast -16, เข้มงวด) ทำสำเนา / เปลี่ยนชื่อ / คืนค่า / Import / Export เป็นไฟล์ .json ได้
- โฟลเดอร์ Auto check แต่ละโฟลเดอร์เลือก Profile ของตัวเองได้
- ค่าของโปรแกรม: รอบสแกน, รวมโฟลเดอร์ย่อย, รอไฟล์นิ่ง, นามสกุลไฟล์, คำที่ไม่ตรวจ, จำนวนไฟล์ที่ตรวจพร้อมกัน, ลำดับคิว, รายงานอัตโนมัติ, Export คลิป, การแจ้งเตือน, ธีม / สี / ขนาดตัวอักษร / รูปแบบเวลา
- ไม่มีระบบผู้ใช้หรือสิทธิ์ ทุกค่าบันทึกอัตโนมัติ เพิ่มค่าใหม่ได้ที่ `lumaloud/settings.py` (หน้า Settings สร้างฟอร์มจาก schema เอง)

## พัฒนา

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # ต้องมี ffmpeg ในเครื่อง
.venv/bin/python -m lumaloud                 # เปิดแอป (--debug = เปิด DevTools)
.venv/bin/python -m pytest tests/ -q        # ทดสอบ (สร้างไฟล์ทดสอบที่มีปัญหาตามเวลาที่กำหนดด้วย ffmpeg)
```

Build ตัวติดตั้ง (บน OS ปลายทาง): `pip install -r requirements-build.txt` แล้ว `python packaging/build.py` ได้ `dist/Lumaloud-<เวอร์ชัน>-macOS-<arch>.dmg` หรือ `dist/Lumaloud-<เวอร์ชัน>-Windows-x64-Setup.exe` (มี ffmpeg ในตัว) · push tag `v*` ให้ GitHub Actions build ทั้งสอง OS

ข้อมูลของแอปอยู่ที่ `~/Library/Application Support/Lumaloud` (macOS) หรือ `%APPDATA%\Lumaloud` (Windows) ตั้งที่อื่นได้ด้วย `LUMALOUD_HOME`

## โครงสร้าง

```
lumaloud/
├── app.py          หน้าต่างแอป (pywebview) · เมนู · ลากไฟล์มาวาง · ถามก่อนปิดถ้ายังตรวจอยู่ · --self-test
├── api.py          คำสั่งที่หน้าจอเรียกผ่าน bridge ของ pywebview (ไม่มี HTTP server / ไม่เปิด port)
├── settings.py     schema ของทุกค่า · Preset · Profile
├── jobs.py         คิวตรวจ (ตรวจพร้อมกันหลายไฟล์ · หยุดคิว · ตรวจต่อหลังเปิดแอปใหม่)
├── watcher.py      Auto check ของโฟลเดอร์ที่ Add ไว้
├── store.py        ผลตรวจ / ประวัติ / โฟลเดอร์
├── media.py        Preview · ภาพนิ่ง · Export คลิป
├── export.py       รายงาน HTML / CSV / JSON
├── engine/         probe · video · audio · spec · analyze (ffmpeg + ffprobe เท่านั้น)
└── static/         หน้าจอในหน้าต่างแอป โหลดจากไฟล์ในตัวแอป · ฟอนต์ Anuphan / Unbounded / JetBrains Mono · ไอคอน Phosphor
packaging/          PyInstaller spec · build.py · fetch_ffmpeg.py · Inno Setup (Windows)
tests/              engine (ตรวจจับตรงเวลา, Loudness ตรงกับมิเตอร์) · settings · คิว · Auto check · bridge
```
