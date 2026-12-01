# QC Suite Standalone (แยกจากโปรเจกต์ Server — พักไว้)

แยกออกมาจาก `~/Desktop/AI CHAMPION/dev` เมื่อ 1 ธ.ค. 2026 เพื่อให้โปรเจกต์ dev ดูแลเฉพาะ Web / Server
โฟลเดอร์นี้เป็นสำเนาเต็มของโค้ด ณ วันที่แยก (Engine / Services ที่แอปใช้ร่วมอยู่ในนี้ด้วย) จึง build และรันได้เอง

- รันแอป: `.venv/bin/python -m qcsuite.standalone`
- ทดสอบ: `.venv/bin/python -m pytest tests/test_standalone.py -q`
- build: `.venv/bin/python packaging/build.py --target standalone --server-url http://<Server>:8080`
  (ต้องติดตั้ง `requirements-build.txt` ก่อน) ได้ไฟล์ใน `dist/`
- เผยแพร่ขึ้นหน้า /download ของ Server: วางไฟล์ไว้ที่ `<Server>/Snapshot/<เวอร์ชัน>/`
  หรือสั่งที่โปรเจกต์ Server: `tools/publish_standalone.py <ไฟล์ .dmg/.exe> --notes "…"`
- คู่มือ: `docs/STANDALONE.md` และ `docs/manuals/` (ส่วนที่ 2 ของ USER_MANUAL)

ต่อกับ Server ผ่าน API เดียวเท่านั้น (Server ฝั่ง dev ยังมีให้):
`POST /api/standalone/signin` · `GET /api/standalone/update` · `GET /api/public/downloads` · `GET /download/files/<ชื่อไฟล์>`
