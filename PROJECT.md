# Lumaloud (Desktop app)

Lumaloud = **Luma** (สัญญาณภาพ) + **Loud** (ความดังของเสียง) — แอปวิเคราะห์ไฟล์ภาพและเสียงในเครื่อง
พัฒนาต่อจาก QC Suite Standalone 4.x (ธ.ค. 2026) เปลี่ยนชื่อ เริ่มเวอร์ชันใหม่ที่ 1.0.0

**2.0.0** — เปลี่ยนจากระบบตรวจ (ผ่าน / ไม่ผ่าน) เป็นระบบวิเคราะห์: เอา verdict / ระดับ Fail-Warn / Preset / สเปกไฟล์ออก · เพิ่ม "รองรับการนำไปใช้กับ" (compat) · ย้ายค่า Settings และอ่านรายงานจาก 1.x ได้ · ไฟล์รายงานอัตโนมัติเปลี่ยนเป็น `<ชื่อไฟล์>.lumaloud.<ext>`

**2.1.0** — Loudness meter ข้าง Preview (ค่าทุก 100 ms จากไฟล์ต้นฉบับ เก็บที่ `reports/<id>.meter.json`) · ปรับศัพท์ภาษาไทย (ค่ามาตรฐาน, แทร็กเสียง, จุดที่พบ, Broadcast Safe)

- เอาออก: Sign in / ผู้ใช้ / Role, การต่อ Server หลัก (QC Format, อัปเดตจาก Server), Workspace, Web server / โหมด browser / HTTP API (Flask), Analytics, Desktop App แบบ node, PyAV / numpy
- เป็นแอปอย่างเดียว: หน้าจอโหลดจากไฟล์ในตัวแอป คุยกับโปรแกรมผ่าน bridge ของ pywebview ไม่เปิด port ใดๆ
- เป็นระบบวิเคราะห์ ไม่ตัดสินผ่าน / ไม่ผ่าน: แสดงข้อมูลไฟล์ + ค่าที่วัดได้ + จุดที่พบ (พร้อมเวลา) + รองรับการนำไปใช้กับระบบไหน (EBU R128, EBU R128 s1, ATSC A/85, ARIB TR-B32, Streaming -14, Podcast -16, Broadcast Safe)
- Engine ใช้ ffmpeg + ffprobe อย่างเดียว: ค่าวัดภาพ (Luma, motion, ระดับสัญญาณภาพ, temporal outlier, field order) และเสียง (Integrated, Short-term, Momentary, True Peak, LRA, phase) · จุดที่ตรวจจับ (Black, Freeze, Stutter, Cadence, Frame gap, Glitch, Flash, Field order, Silence, Dropout, Clipping, Phase, DC) วิเคราะห์ในรอบเดียว
- การใช้งาน: Drag & drop = วิเคราะห์ครั้งเดียว · Add folder = Auto check
- Settings: Profile หลายชุด (เปิด/ปิดหัวข้อ + ความไว) + Import / Export · ค่าของโปรแกรมแยกต่างหาก
- รายงานรุ่น 2 (`report_version`): ไม่มี verdict / level / spec · มี compat · รายงานรุ่นเก่าคำนวณ compat จากค่าที่วัดไว้ตอนเปิดดู
- ข้อมูลผู้ใช้อยู่ที่โฟลเดอร์ `Lumaloud` (ไม่ใช้ข้อมูลของ `QCSuiteStandalone` เดิม)

รัน: `.venv/bin/python -m lumaloud` · ทดสอบ: `.venv/bin/python -m pytest tests/ -q` · build: `python packaging/build.py`
