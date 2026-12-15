"""ตัวช่วยเรียก ffmpeg: ไม่เปิดหน้าต่าง console บน Windows · ยกเลิกได้ · อ่าน stderr ไม่ให้ค้าง"""
from __future__ import annotations

import os
import subprocess
import threading
from typing import Callable, List, Optional

NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}


class Cancelled(Exception):
    """ผู้ใช้ยกเลิกงาน"""


def popen(cmd: List[str], cwd: Optional[str] = None) -> subprocess.Popen:
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            cwd=cwd, text=True, encoding="utf-8", errors="replace", bufsize=1, **NO_WINDOW)


def drain(stream, on_line: Callable[[str], None]) -> threading.Thread:
    def run():
        for line in stream:
            line = line.rstrip()
            if line:
                on_line(line)
    t = threading.Thread(target=run, daemon=True, name="ffmpeg-stderr")
    t.start()
    return t


def watch_cancel(p: subprocess.Popen, cancel: Optional[threading.Event]) -> Optional[threading.Thread]:
    """ฆ่าโปรเซสทันทีเมื่อ cancel ถูกตั้ง (ไม่ต้องรอบรรทัดถัดไปจาก stdout)"""
    if cancel is None:
        return None

    def run():
        while p.poll() is None:
            if cancel.wait(0.25):
                try:
                    p.kill()
                except OSError:
                    pass
                return
    t = threading.Thread(target=run, daemon=True, name="ffmpeg-cancel")
    t.start()
    return t
