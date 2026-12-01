"""
หา ffmpeg / ffprobe แบบข้ามแพลตฟอร์ม (macOS / Windows / Linux)

ลำดับ:
  1. Environment variable  QC_FFMPEG / QC_FFPROBE  (path เต็มของไฟล์)
  2. ไฟล์ที่แนบมากับแอป: <bundle>/bin/ (PyInstaller: sys._MEIPASS) หรือ <project>/bin/
  3. PATH ของระบบ (shutil.which)
  4. ชื่อเปล่า "ffmpeg" / "ffprobe" (ให้ subprocess แจ้ง error เองถ้าไม่มีจริง)
"""
from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path
from typing import List

EXE = ".exe" if os.name == "nt" else ""


def _bundle_dirs() -> List[Path]:
    dirs = []
    meipass = getattr(sys, "_MEIPASS", None)          # แอปที่ build ด้วย PyInstaller
    if meipass:
        dirs.append(Path(meipass) / "bin")
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "bin")
    dirs.append(Path(__file__).resolve().parents[2] / "bin")
    return dirs


@lru_cache(maxsize=None)
def find(name: str) -> str:
    env = os.environ.get(f"QC_{name.upper()}")
    if env and os.path.isfile(env):
        return env
    for d in _bundle_dirs():
        p = d / f"{name}{EXE}"
        if p.is_file():
            return str(p)
    return shutil.which(name) or name


def ffmpeg() -> str:
    return find("ffmpeg")


def ffprobe() -> str:
    return find("ffprobe")
