"""ไอคอนที่ System Tray — Windows เท่านั้น (pystray)

macOS ไม่ใช้: pystray กับ pywebview ต้องใช้ main thread ของ Cocoa ร่วมกัน -> ชนกัน
บน macOS ใช้การย่อหน้าต่างไว้ใน Dock แทน (งานยังทำต่อ)

เมนู: เปิดหน้าต่าง · ปิดโปรแกรม  (ดับเบิลคลิกไอคอน = เปิดหน้าต่าง)
สร้างไม่ได้ (ไม่มี pystray / Pillow) -> คืน None แล้วแอปทำงานแบบไม่มี tray
"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)
ICON = Path(__file__).resolve().parent / "assets" / "app_icon.ico"   # สร้างโดย packaging/make_icons.py (หลายขนาด)


def supported() -> bool:
    return os.name == "nt"


def start(title: str, on_show: Callable[[], None], on_quit: Callable[[], None]):
    if not supported():
        return None
    try:
        import pystray
        from PIL import Image
    except Exception as e:
        log.info("ไม่มี tray (%s)", e)
        return None
    try:
        image = Image.open(ICON)
        menu = pystray.Menu(pystray.MenuItem("เปิดหน้าต่าง QC Suite", lambda *_: on_show(), default=True),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem("ปิดโปรแกรม", lambda *_: on_quit()))
        icon = pystray.Icon("QCSuite", image, title, menu)
        threading.Thread(target=icon.run, daemon=True, name="tray").start()
        return icon
    except Exception as e:
        log.warning("สร้าง tray ไม่ได้: %s", e)
        return None


def stop(icon: Optional[object]) -> None:
    if icon is not None:
        try:
            icon.stop()
        except Exception:
            pass
