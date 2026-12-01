"""
Preview ทั้งไฟล์ (Server และแอป Standalone ใช้ร่วมกัน) — browser เล่น MXF / MPEG-2 / AVC-Intra / PCM ไม่ได้ จึงทำสำเนาเบา (360p H.264 + AAC)

  <data>/previews/<ชื่อผลตรวจ>/proxy.mp4   ภาพ + เสียงตั้งต้น (channel 1 ซ้าย / 2 ขวา) เวลาตรงกับไฟล์ต้นฉบับ
                                ch<N>.mp4    ภาพ copy จาก proxy + เสียงเฉพาะ channel N (สร้างเมื่อผู้ใช้เลือกฟัง)

- สร้างเมื่อผู้ใช้เปิดผลตรวจ (ไม่สร้างทุกไฟล์ที่ตรวจ) ทีละไฟล์ มีความคืบหน้า แล้วใช้ซ้ำ
- ไฟล์ต้นฉบับเปลี่ยน (เวลาแก้ไขใหม่กว่า proxy) = สร้างใหม่
- เก็บ Preview ไว้ KEEP ไฟล์ล่าสุด (ลบอันเก่าสุดเมื่อสร้างใหม่)
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from qcsuite.engine import error_shots as es

log = logging.getLogger(__name__)
KEEP = 10
HEIGHT = 360


class Previews:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.lock = threading.Lock()
        self.work = threading.Semaphore(1)            # สร้างทีละไฟล์ (ไม่แย่ง CPU กับการตรวจมากเกินไป)
        self.jobs: Dict[str, Dict[str, Any]] = {}     # report -> {state, progress, error, cancel}
        self.variant_locks: Dict[str, threading.Lock] = {}

    def dir(self, report: str) -> Path:
        return self.root / Path(report).stem

    def proxy(self, report: str) -> Path:
        return self.dir(report) / "proxy.mp4"

    def _fresh(self, report: str, src: Optional[str]) -> bool:
        p = self.proxy(report)
        if not p.is_file():
            return False
        try:
            return not src or not os.path.exists(src) or p.stat().st_mtime >= os.path.getmtime(src)
        except OSError:
            return False

    def status(self, report: str, src: Optional[str]) -> Dict[str, Any]:
        with self.lock:
            j = self.jobs.get(report)
            if j and j["state"] in ("queued", "running"):
                return {k: j[k] for k in ("state", "progress")}
        if self._fresh(report, src):
            p = self.proxy(report)
            return {"state": "done", "progress": 1.0, "url": f"/preview/{report}?v={int(p.stat().st_mtime * 1000)}"}
        if j and j["state"] == "error":
            return {"state": "error", "progress": 0, "error": j["error"]}
        return {"state": "none", "progress": 0,
                "error": None if src and os.path.isfile(src) else "ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย/ลบ)"}

    def start(self, report: str, src: str) -> Dict[str, Any]:
        if not src or not os.path.isfile(src):
            return self.status(report, src)
        with self.lock:
            j = self.jobs.get(report)
            if (j and j["state"] in ("queued", "running")) or self._fresh(report, src):
                pass
            else:
                self.jobs[report] = {"state": "queued", "progress": 0.0, "error": None, "cancel": threading.Event()}
                threading.Thread(target=self._run, args=(report, src), daemon=True, name="standalone-preview").start()
        return self.status(report, src)

    def _run(self, report: str, src: str) -> None:
        j = self.jobs[report]
        with self.work:
            if j["cancel"].is_set():
                return
            j["state"] = "running"
            d = self.dir(report)
            shutil.rmtree(d, ignore_errors=True)        # สำเนาเก่า (ต้นฉบับเปลี่ยน) + ไฟล์เสียงชุดเดิม
            t0 = time.time()
            try:
                es.make_proxy(src, str(self.proxy(report)), HEIGHT,
                              progress=lambda f: j.__setitem__("progress", round(f, 3)), cancel=j["cancel"])
                j.update(state="done", progress=1.0)
                log.info("Preview %s: %.1f s", report, time.time() - t0)
                self._cleanup(keep=report)
            except Exception as e:
                j.update(state="error", error=f"สร้าง Preview ไม่สำเร็จ: {e}")
                log.warning("Preview %s: %s", report, e)

    def _cleanup(self, keep: str) -> None:
        dirs = sorted((d for d in self.root.glob("*") if d.is_dir() and (d / "proxy.mp4").exists()),
                      key=lambda d: (d / "proxy.mp4").stat().st_mtime, reverse=True)
        for d in dirs[KEEP:]:
            if d.name != Path(keep).stem:
                shutil.rmtree(d, ignore_errors=True)

    def cancel_all(self) -> None:
        with self.lock:
            for j in self.jobs.values():
                j["cancel"].set()

    def variant(self, report: str, src: str, ch: int) -> Path:
        """Preview ทั้งไฟล์ที่เสียงเป็น channel เดียว (ภาพ copy จาก proxy) — ต้องมี proxy แล้ว"""
        proxy = self.proxy(report)
        if not proxy.is_file():
            raise FileNotFoundError("ยังไม่มี Preview")
        out = self.dir(report) / f"ch{int(ch)}.mp4"
        lock = self.variant_locks.setdefault(str(out), threading.Lock())
        with lock:
            if not (out.is_file() and out.stat().st_mtime >= proxy.stat().st_mtime):
                if not src or not os.path.isfile(src):
                    raise FileNotFoundError("ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย/ลบ) จึงเลือกฟังทีละ channel ไม่ได้")
                es.audio_variant(src, str(proxy), 0.0, None, int(ch), str(out))
        return out

    def file(self, report: str, ch: Optional[int]) -> Optional[Path]:
        p = self.dir(report) / (f"ch{int(ch)}.mp4" if ch else "proxy.mp4")
        return p if p.is_file() else None
