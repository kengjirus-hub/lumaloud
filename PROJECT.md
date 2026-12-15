# Lumaloud (Desktop app)

Lumaloud = **Luma** (สัญญาณภาพ) + **Loud** (ความดังของเสียง) — แอปตรวจไฟล์ภาพและเสียงในเครื่อง
พัฒนาต่อจาก QC Suite Standalone 4.x (ธ.ค. 2026) เปลี่ยนชื่อ เริ่มเวอร์ชันใหม่ที่ 1.0.0

- เอาออก: Sign in / ผู้ใช้ / Role, การต่อ Server หลัก (QC Format, อัปเดตจาก Server), Workspace, Web server / โหมด browser / HTTP API (Flask), Analytics, Desktop App แบบ node, PyAV / numpy
- เป็นแอปอย่างเดียว: หน้าจอโหลดจากไฟล์ในตัวแอป คุยกับโปรแกรมผ่าน bridge ของ pywebview ไม่เปิด port ใดๆ
- Engine ใช้ ffmpeg + ffprobe อย่างเดียว: ภาพ (Black, Freeze, Stutter, Cadence, Frame gap, Broadcast range, Glitch, Flash, Field order) และเสียง (Integrated, Short-term, Momentary, True Peak, LRA, Silence, Dropout, Clipping, Phase, DC) วิเคราะห์ในรอบเดียว
- การใช้งาน: Drag & drop = ตรวจครั้งเดียว · Add folder = Auto check
- Settings: Profile หลายชุด + Preset มาตรฐาน + Import / Export · ค่าของโปรแกรมแยกต่างหาก
- ข้อมูลผู้ใช้อยู่ที่โฟลเดอร์ `Lumaloud` (ไม่ใช้ข้อมูลของ `QCSuiteStandalone` เดิม)

รัน: `.venv/bin/python -m lumaloud` · ทดสอบ: `.venv/bin/python -m pytest tests/ -q` · build: `python packaging/build.py`
