# Lumaloud



**Luma** (ภาพ) + **Loud** (เสียง) — Desktop app สำหรับวิเคราะห์ไฟล์ภาพและเสียง (macOS / Windows) ทำงานในเครื่องทั้งหมด ไม่มีเว็บ ไม่มี Server ไม่ต้อง Sign in

แอปแสดงข้อมูลของไฟล์ (ภาพ, codec, format, เสียง), ค่าที่วัดได้ และจุดที่พบพร้อมเวลา แล้วบอกว่าไฟล์รองรับการนำไปใช้กับระบบไหน แอปไม่ตัดสินว่าไฟล์ผ่านหรือไม่ผ่าน

## ใช้งาน

- **Drag & drop**: ลากไฟล์หรือโฟลเดอร์มาวางในหน้าต่าง แอปจะวิเคราะห์ไฟล์เหล่านั้นครั้งเดียว (โฟลเดอร์ = ทุกไฟล์ข้างในรวมโฟลเดอร์ย่อย)
- **Add folder**: เปิด Auto check ให้โฟลเดอร์นั้น แอปสแกนตามรอบเวลาและวิเคราะห์ไฟล์ใหม่หรือไฟล์ที่ถูกแก้ไขให้เอง โดยรอให้ไฟล์ copy เสร็จก่อน Auto check ทำงานเฉพาะโฟลเดอร์ที่ Add ไว้เท่านั้น
- หน้าผลวิเคราะห์: Preview พร้อม **Loudness meter** ข้างภาพ (แสดงค่าตามตำแหน่งที่กำลังเล่น) และกระโดดไปยังจุดที่พบ (ปุ่ม J / K) · ภาพนิ่งของแต่ละจุด · ค่า Loudness และกราฟ · สัญญาณภาพและกราฟความสว่าง/การเคลื่อนไหว · ข้อมูลไฟล์ · **รองรับการนำไปใช้กับ** (ด้านล่างสุด) · เลือกฟังเสียงทีละ channel · Export คลิป · Export รายงาน HTML / CSV / JSON
- ไฟล์ต้นฉบับถูกเปิดอ่านอย่างเดียว ไม่ถูกย้ายหรือแก้ไข

## ค่าที่วัด

| สัญญาณภาพ | สัญญาณเสียง (ทุกแทร็กเสียง) |
|---|---|
| Luma min / max / เฉลี่ย · การเคลื่อนไหว | Integrated · Short-term (3 s) สูงสุด · Momentary (400 ms) สูงสุด |
| Frame rate จริง · จำนวนเฟรม · Field order ที่ตรวจจากภาพ | True Peak (oversample 4×) · Sample peak · LRA |
| สัญญาณภาพเกินช่วง 16–235 / 16–240 · Temporal outlier | Phase เฉลี่ย · Peak / RMS / DC offset ต่อ channel |

Loudness meter ข้าง Preview ใช้ค่าที่วัดจากไฟล์ต้นฉบับทุก 100 ms (Momentary, Short-term, Integrated สะสม, True Peak สูงสุด และ Sample peak ต่อ channel) ไม่ได้วัดจากเสียงของ Preview จึงตรงกับค่าในรายงาน
การวัด Loudness ใช้ฟิลเตอร์ ebur128 ของ FFmpeg ตาม ITU-R BS.1770-4 / EBU R128 ค่าที่ได้ตรงกับมิเตอร์ของ FFmpeg (มีเทสต์ยืนยัน)
ทั้งภาพและเสียงทุกชุดวิเคราะห์ใน ffmpeg รอบเดียว อ่านไฟล์ครั้งเดียว

## จุดที่ตรวจจับ (พร้อมเวลา)

แต่ละหัวข้อเปิด / ปิด และปรับความไวได้ใน Settings

| สัญญาณภาพ | สัญญาณเสียง | ไฟล์ |
|---|---|---|
| จอดำ (Black) · ภาพค้าง (Freeze) | เสียงเงียบ · ทั้ง track ไม่มีเสียง · channel ไม่มีเสียง | ถอดรหัสผิดพลาด (ไฟล์เสีย) |
| เฟรมกระตุก · เฟรมซ้ำเป็นจังหวะ (pulldown) | เสียงขาดสั้นๆ (dropout) | ความยาวภาพ/เสียงไม่เท่ากัน |
| เฟรมหาย / timestamp กระโดดหรือย้อน | เสียงแตก (clipping) · DC offset | |
| ภาพแตก / noise · ภาพกะพริบถี่ (Flash, ITU-R BT.1702) | เฟสกลับ (L/R correlation) | |
| Field order ที่ประกาศไม่ตรงกับภาพจริง | | |

## รองรับการนำไปใช้กับ

แอปเทียบค่าที่วัดได้กับเกณฑ์ของทุกระบบพร้อมกัน (`lumaloud/engine/compat.py`) ผลมี 3 แบบ: **รองรับ** · **ไม่รองรับ** (บอกว่าค่าที่วัดได้ต่างจากค่ามาตรฐานเท่าไร) · **ไม่มีข้อมูล** (เช่น ไฟล์ไม่มีเสียง)

| ระบบ | ใช้กับ | ค่ามาตรฐาน |
|---|---|---|
| EBU R128 | ออกอากาศ (ยุโรป / สากล) | -23 ±1 LUFS · True Peak ≤ -1 dBTP |
| EBU R128 s1 | โฆษณา / รายการสั้น | -23 ±1 LUFS · True Peak ≤ -1 dBTP · Short-term ≤ -18 LUFS |
| ATSC A/85 | ออกอากาศ (สหรัฐฯ) | -24 ±2 LKFS · True Peak ≤ -2 dBTP |
| ARIB TR-B32 | ออกอากาศ (ญี่ปุ่น) | -24 ±1 LKFS · True Peak ≤ -1 dBTP |
| Streaming -14 | YouTube · Spotify · Social | -14 ±1 LUFS · True Peak ≤ -1 dBTP |
| Podcast -16 | Podcast / Audio | -16 ±1 LUFS · True Peak ≤ -1 dBTP |
| Broadcast Safe | ออกอากาศ (ระดับสัญญาณภาพ) | ไม่มีช่วงนาน ≥ 0.2 วินาที ที่สัญญาณภาพเกินช่วง 16–235 / 16–240 เกิน 1% ของภาพ |

## Settings

- **Profile** = ชุดค่าการวิเคราะห์ (เปิด / ปิดหัวข้อตรวจจับ + ความไว) มีได้หลายชุด ทำสำเนา / เปลี่ยนชื่อ / คืนค่าเริ่มต้น / Import / Export เป็นไฟล์ .json ได้ (Import ไฟล์ Profile เวอร์ชันเก่าได้)
- โฟลเดอร์ Auto check แต่ละโฟลเดอร์เลือก Profile ของตัวเองได้
- ค่าของโปรแกรม: รอบสแกน, รวมโฟลเดอร์ย่อย, รอ copy ไฟล์เสร็จ, นามสกุลไฟล์, คำที่ไม่วิเคราะห์, จำนวนไฟล์ที่วิเคราะห์พร้อมกัน, ลำดับคิว, รายงานอัตโนมัติ (`<ชื่อไฟล์>.lumaloud.html/csv/json`), Export คลิป, การแจ้งเตือน, ธีม / สี / ขนาดตัวอักษร / รูปแบบเวลา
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
├── app.py          หน้าต่างแอป (pywebview) · เมนู · ลากไฟล์มาวาง · ถามก่อนปิดถ้ายังวิเคราะห์อยู่ · --self-test
├── api.py          คำสั่งที่หน้าจอเรียกผ่าน bridge ของ pywebview (ไม่มี HTTP server / ไม่เปิด port)
├── settings.py     schema ของทุกค่า · Profile
├── jobs.py         คิววิเคราะห์ (หลายไฟล์พร้อมกัน · หยุดคิว · ทำต่อหลังเปิดแอปใหม่)
├── watcher.py      Auto check ของโฟลเดอร์ที่ Add ไว้
├── store.py        ผลวิเคราะห์ / ประวัติ / โฟลเดอร์
├── media.py        Preview · ภาพนิ่ง · Export คลิป
├── export.py       รายงาน HTML / CSV / JSON
├── engine/         probe · video · audio · compat · analyze (ffmpeg + ffprobe เท่านั้น)
└── static/         หน้าจอในหน้าต่างแอป โหลดจากไฟล์ในตัวแอป · ฟอนต์ Anuphan / Unbounded / JetBrains Mono · ไอคอน Phosphor
packaging/          PyInstaller spec · build.py · fetch_ffmpeg.py · Inno Setup (Windows)
tests/              engine (ตรวจจับตรงเวลา, Loudness ตรงกับมิเตอร์, compat) · settings (รวมการย้ายค่าจากเวอร์ชันเก่า) · คิว · Auto check · bridge
```
