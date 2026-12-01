"""
Upload ไฟล์วิดีโอจากเครื่องผู้ใช้เข้าโฟลเดอร์ Input ของเซิร์ฟเวอร์

- รับ body ดิบ (ไม่ใช่ multipart) แล้วเขียนเป็นก้อน ๆ ลงดิสก์ทันที -> ไม่กิน RAM / ไม่เขียนซ้ำ 2 รอบ แม้ไฟล์หลาย GB
- เขียนลงไฟล์ซ่อน ".upload-<id>.part" ก่อน แล้ว os.replace เป็นชื่อจริงเมื่อครบ
  (รายการไฟล์ / Loop Monitor ข้ามไฟล์ที่ขึ้นต้นด้วย "." -> ไม่มีใครเห็นไฟล์ที่อัปโหลดไม่ครบ)
- อัปโหลดขาดกลางทาง -> ลบ .part ทิ้ง (ที่ค้างจากเซิร์ฟเวอร์ดับ ล้างได้ที่ Settings → ล้างไฟล์ Cache → ไฟล์ชั่วคราว)
"""
from __future__ import annotations

import os
import shutil
import threading
import unicodedata
import uuid
from typing import Any, Callable, Dict, Optional, Set

VIDEO_EXTS = (".mxf", ".mp4", ".mov", ".mkv", ".avi", ".ts")
PART_PREFIX = ".upload-"
PART_SUFFIX = ".part"
CHUNK = 4 * 1024 * 1024
DISK_RESERVE = 512 * 1024 * 1024        # เหลือพื้นที่ว่างไว้อย่างน้อยเท่านี้หลังอัปโหลด
CONFLICT_MODES = ("error", "replace", "rename")
_BAD_CHARS = set('/\\:*?"<>|')


class UploadError(Exception):
    def __init__(self, msg: str, status: int = 400, code: str = "bad_request"):
        super().__init__(msg)
        self.status, self.code = status, code


def clean_name(raw: Any) -> str:
    """ชื่อไฟล์ที่ปลอดภัย (ภาษาไทยได้) — ห้าม path / ไฟล์ซ่อน / อักขระพิเศษ / นามสกุลที่ไม่ใช่วิดีโอ"""
    name = unicodedata.normalize("NFC", str(raw or "")).strip()
    if not name or name.startswith(".") or any(c in _BAD_CHARS or ord(c) < 32 for c in name):
        raise UploadError("ชื่อไฟล์ไม่ถูกต้อง (ห้ามมี / \\ : * ? \" < > | และห้ามขึ้นต้นด้วยจุด)", 400, "bad_name")
    if len(name.encode("utf-8")) > 240:
        raise UploadError("ชื่อไฟล์ยาวเกินไป", 400, "bad_name")
    if os.path.splitext(name)[1].lower() not in VIDEO_EXTS:
        raise UploadError(f"รองรับเฉพาะไฟล์ {', '.join(e[1:].upper() for e in VIDEO_EXTS)}", 400, "bad_type")
    return name


class UploadStore:
    _lock = threading.Lock()               # กันชื่อชนกันตอนอัปโหลดพร้อมกันหลายคน (ใช้ร่วมทุก instance)

    def __init__(self, directory: str):
        self.dir = directory

    def _free_name(self, name: str) -> str:
        stem, ext = os.path.splitext(name)
        n = 1
        while os.path.exists(os.path.join(self.dir, f"{stem} ({n}){ext}")):
            n += 1
        return f"{stem} ({n}){ext}"

    def precheck(self, name: str, length: Optional[int], max_bytes: int, mode: str,
                 busy: Callable[[], Set[str]]) -> str:
        """ตรวจทุกอย่างก่อนรับข้อมูล (ไม่ต้องรอส่งไฟล์หลาย GB จบแล้วค่อยรู้ว่าไม่ได้)"""
        name = clean_name(name)
        if mode not in CONFLICT_MODES:
            raise UploadError("on_conflict ต้องเป็น error / replace / rename", 400)
        if length is None:
            raise UploadError("ต้องระบุ Content-Length", 411, "length_required")
        if length <= 0:
            raise UploadError("ไฟล์ว่าง", 400, "empty")
        if length > max_bytes:
            raise UploadError(f"ไฟล์ใหญ่เกินกำหนด (สูงสุด {max_bytes / 1024 ** 3:g} GB)", 413, "too_large")
        os.makedirs(self.dir, exist_ok=True)
        if shutil.disk_usage(self.dir).free - length < DISK_RESERVE:
            raise UploadError("พื้นที่ดิสก์ของเซิร์ฟเวอร์ไม่พอ", 507, "disk_full")
        exists = os.path.exists(os.path.join(self.dir, name))
        if exists and mode == "error":
            raise UploadError("มีไฟล์ชื่อนี้ใน Input แล้ว", 409, "exists")
        if exists and mode == "replace" and name in busy():
            raise UploadError("ไฟล์ชื่อนี้กำลังตรวจหรือรอคิวอยู่ — แทนที่ไม่ได้", 409, "busy")
        return name

    def save(self, stream, name: str, length: int, mode: str, busy: Callable[[], Set[str]]) -> Dict[str, Any]:
        part = os.path.join(self.dir, f"{PART_PREFIX}{uuid.uuid4().hex}{PART_SUFFIX}")
        written = 0
        try:
            with open(part, "wb") as f:
                while written < length:
                    try:
                        chunk = stream.read(min(CHUNK, length - written))
                    except Exception:      # ClientDisconnected / timeout
                        chunk = b""
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
                f.flush()
                os.fsync(f.fileno())
            if written != length:
                raise UploadError("อัปโหลดไม่ครบ (การเชื่อมต่อขาด)", 400, "incomplete")
            with self._lock:
                target, replaced = name, False
                if os.path.exists(os.path.join(self.dir, name)):
                    if mode == "rename":
                        target = self._free_name(name)
                    elif mode == "replace":
                        if name in busy():
                            raise UploadError("ไฟล์ชื่อนี้กำลังตรวจหรือรอคิวอยู่ — แทนที่ไม่ได้", 409, "busy")
                        replaced = True
                    else:
                        raise UploadError("มีไฟล์ชื่อนี้ใน Input แล้ว", 409, "exists")
                os.replace(part, os.path.join(self.dir, target))
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
        return {"filename": target, "size_bytes": written, "size_mb": round(written / (1024 * 1024), 2),
                "replaced": replaced, "renamed_from": name if target != name else None}
