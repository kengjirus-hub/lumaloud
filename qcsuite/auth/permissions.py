"""
Permission catalog + default groups (นิยามสิทธิ์ทั้งหมดของระบบไว้ที่เดียว)

กฎ:
  - สิทธิ์ของ user = union ของสิทธิ์ทุก group ที่ user อยู่
  - group "admin" เป็น system group: มีสิทธิ์ทุกตัวเสมอ (แก้ไข/ลบไม่ได้)
  - system group แก้ชื่อ/ลบไม่ได้ แต่ admin ปรับสิทธิ์ของ group อื่นได้
  - ต้องมี admin ที่ active อย่างน้อย 1 คนเสมอ
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class Permission:
    code: str
    label: str
    category: str
    description: str = ""


PERMISSIONS: List[Permission] = [
    # Monitor / QC
    Permission("qc.view", "ดูผล QC / Monitor / รายงาน", "QC", "เปิดหน้า Monitor, ดูรายงาน, ดู Error Shots"),
    Permission("qc.run", "สั่งตรวจ QC", "QC", "เลือกไฟล์แล้วสั่งตรวจ, ยกเลิกงานของตัวเอง"),
    Permission("qc.cancel_any", "ยกเลิกงานของผู้อื่น", "QC"),
    Permission("qc.force", "Force ส่งไฟล์ที่ไม่ผ่านเข้า passed", "QC",
               "ส่งงาน Failed เข้าโฟลเดอร์ผ่านโดยไม่ตรวจใหม่ (ค่าเริ่มต้น: Administrator เท่านั้น)"),
    Permission("shots.recut", "ตัด Error Shots ใหม่", "QC"),
    Permission("reports.download", "ดาวน์โหลดรายงาน / คลิป", "QC"),
    # Loop
    Permission("loop.view", "ดูสถานะ Loop Monitor", "Loop"),
    Permission("loop.control", "เริ่ม / หยุด Loop Monitor", "Loop"),
    # Settings
    Permission("settings.view", "ดูหน้า Settings", "Settings"),
    Permission("settings.edit", "ปรับเกณฑ์ QC พื้นฐาน", "Settings", "ปรับค่าระดับ basic + เลือก Preset"),
    Permission("settings.advanced", "ปรับค่าขั้นสูง / Paths", "Settings", "Path, ค่าระบบ, ค่าลึก (ระดับ Administrator)"),
    # Logs
    Permission("logs.view", "ดู System Log", "System"),
    # Administration
    Permission("users.manage", "จัดการผู้ใช้", "Administration", "สร้าง/แก้ไข/ระงับ/อนุมัติผู้ใช้"),
    Permission("groups.manage", "จัดการกลุ่มและสิทธิ์", "Administration", "สร้าง/แก้ไข/ลบกลุ่ม และกำหนดสิทธิ์"),
    Permission("alerts.broadcast", "ส่งข้อความแจ้งเตือนถึงผู้ใช้", "Administration"),
]
PERMISSION_CODES = [p.code for p in PERMISSIONS]
PERMISSION_MAP: Dict[str, Permission] = {p.code: p for p in PERMISSIONS}

ADMIN_GROUP = "admin"

# ค่าเริ่มต้นของ group (สร้างครั้งแรกเท่านั้น — admin ปรับเปลี่ยนสิทธิ์ได้ภายหลัง ยกเว้น admin)
DEFAULT_GROUPS = [
    {"name": ADMIN_GROUP, "label": "Administrator", "system": True,
     "description": "สิทธิ์ทั้งหมด รวมถึงจัดการผู้ใช้ กลุ่ม และค่าขั้นสูง",
     "permissions": PERMISSION_CODES},
    {"name": "supervisor", "label": "QC Supervisor", "system": True,
     "description": "ตรวจ / Update งานที่ไม่ผ่าน, ยกเลิกงานทุกคน, ควบคุม Loop, ปรับเกณฑ์พื้นฐาน",
     "permissions": ["qc.view", "qc.run", "qc.cancel_any", "shots.recut", "reports.download",
                     "loop.view", "loop.control", "settings.view", "settings.edit", "logs.view"]},
    {"name": "operator", "label": "QC Operator", "system": True,
     "description": "สั่งตรวจไฟล์ / Update งานที่ไม่ผ่าน ดูผล และตัด Error Shots — Force ไม่ได้",
     "permissions": ["qc.view", "qc.run", "shots.recut", "reports.download", "loop.view", "settings.view", "logs.view"]},
    {"name": "viewer", "label": "Viewer", "system": True,
     "description": "ดูผลและรายงานอย่างเดียว",
     "permissions": ["qc.view", "loop.view"]},
]
