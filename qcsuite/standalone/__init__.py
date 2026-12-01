"""
QC Suite Standalone — แอปตรวจไฟล์บนเครื่องผู้ใช้ (client) ใช้ Engine ชุดเดียวกับ Server หลัก

    python -m qcsuite.standalone [--browser] [--debug]

- ฟีเจอร์หลัก (ตรวจไฟล์ / ประวัติ / ดูเกณฑ์ / ปรับความละเอียด) ใช้ได้ทันทีโดยไม่ต้อง Sign in และไม่ติดต่อ Server
- Sign in (บัญชีของ Server หลัก) = sub-access ขอเฉพาะตอนใช้บริการที่ต้องส่ง request ไป Server เช่น อัปเดต
- เกณฑ์ตรวจ = QC Format ของ Server หลัก (อ่านอย่างเดียว) — เปลี่ยนได้ด้วยการอัปเดตเท่านั้น
  ผู้ใช้ปรับได้เฉพาะความละเอียดการตรวจ (ระยะเวลาขั้นต่ำของจอดำ / เสียงเงียบ / ดัง-เบาเกิน / เฟสกลับ)
- ไม่มี Watch Folder · ไม่ย้าย/พักไฟล์ · ไม่มี Pass / Fail / Force
- Preview ทั้งไฟล์ + Error Shot เป็นจุดกระโดดไปช่วงที่พบ · ไม่ตัดคลิปอัตโนมัติ ผู้ใช้เลือก Export เอง
  (ค่าเริ่มต้น ~/Movies|~/Videos/QC Suite Error Shots เปลี่ยนได้ใน ตั้งค่า)
  ผลตรวจ = "ตรงมาตรฐาน" หรือ "ไม่ตรงมาตรฐาน" พร้อมรายการแจ้งเตือน (+ แจ้งเตือนของ OS)
"""
from qcsuite import __version__

APP_NAME = "QCSuiteStandalone"        # โฟลเดอร์ข้อมูลของผู้ใช้ (แยกจาก Desktop App)
APP_TITLE = "QC Suite Standalone"
STANDALONE_VERSION = __version__
