"""
Auto check — ใช้เฉพาะโฟลเดอร์ที่ผู้ใช้กด “Add folder” (Drag & drop = ตรวจครั้งเดียว ไม่เฝ้าโฟลเดอร์)
สแกนทุก watch_interval วินาที · ไฟล์ใหม่ (หรือถูกแก้ไขหลังตรวจ) ที่ขนาดไม่เปลี่ยนนาน watch_stable_sec วินาที -> เข้าคิว
โฟลเดอร์ที่เข้าถึงไม่ได้ (Drive หลุด) จะแสดงสถานะ offline และกลับมาสแกนเองเมื่อเข้าถึงได้
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

MAX_FILES = 20000


def exts_of(app: Dict[str, Any]) -> set:
    return {("." + e.strip().lower().lstrip(".")) for e in str(app["file_extensions"]).split(",") if e.strip()}


def ignored(name: str, app: Dict[str, Any]) -> bool:
    low = name.lower()
    if low.startswith("."):
        return True
    pats = [p.strip().lower() for p in str(app["ignore_patterns"]).split(",") if p.strip()]
    return any(p in low for p in pats)


def media_files(path: str, app: Dict[str, Any], recursive: bool = True, limit: int = MAX_FILES) -> List[str]:
    """ไฟล์สื่อในโฟลเดอร์ (เรียงตามชื่อ · ข้ามไฟล์/โฟลเดอร์ซ่อน)"""
    exts = exts_of(app)
    out: List[str] = []
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if recursive else []
        for f in sorted(files):
            if os.path.splitext(f)[1].lower() in exts and not ignored(f, app):
                out.append(os.path.join(root, f))
                if len(out) >= limit:
                    return out
    return out


def expand(paths: List[str], app: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Drag & drop: ไฟล์ = ตามเดิม · โฟลเดอร์ = ไฟล์สื่อทั้งหมดข้างใน -> (รับ, ปฏิเสธ)"""
    exts = exts_of(app)
    ok: List[str] = []
    bad: List[str] = []
    seen = set()
    for p in paths:
        p = str(p or "")
        if not p or not os.path.isabs(p):
            bad.append(p)
            continue
        if os.path.isdir(p):
            items = media_files(p, app, True)
        elif os.path.isfile(p) and os.path.splitext(p)[1].lower() in exts:
            items = [p]
        else:
            bad.append(p)
            continue
        for x in items:
            if x not in seen:
                seen.add(x)
                ok.append(x)
    return ok, bad


class Watcher:
    def __init__(self, store, settings, queue):
        self.store = store
        self.settings = settings
        self.queue = queue
        self.state: Dict[str, Dict[str, Any]] = {}          # folder id -> {online, files, pending, last_scan, error}
        self.seen: Dict[str, Tuple[int, float, float]] = {}  # path -> (size, mtime, first time seen with this size)
        self.baseline: Dict[str, set] = {}                    # folder id -> ไฟล์ที่มีอยู่ตอนเพิ่ม (กรณีไม่ตรวจไฟล์เดิม)
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="watcher")

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.wake.set()

    def poke(self) -> None:
        self.wake.set()

    def on_added(self, folder: Dict[str, Any]) -> None:
        """โฟลเดอร์ใหม่: ไม่ตรวจไฟล์เดิม (ถ้าตั้งไว้) = จำไฟล์ที่มีอยู่ตอนนี้เป็น baseline"""
        app = self.settings.app()
        if not app["watch_check_existing"]:
            try:
                files = media_files(folder["path"], app, app["watch_recursive"])
            except OSError:
                files = []
            with self.lock:
                self.baseline[folder["id"]] = set(files)
            fs = self.store.folders()
            for f in fs:
                if f["id"] == folder["id"]:
                    f["baseline"] = files[:MAX_FILES]
            self.store.save_folders(fs)
        self.poke()

    def status(self) -> Dict[str, Dict[str, Any]]:
        with self.lock:
            return {k: dict(v) for k, v in self.state.items()}

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan()
            except Exception:
                log.exception("watcher")
            interval = max(2, int(self.settings.app()["watch_interval"]))
            self.wake.wait(interval)
            self.wake.clear()

    def scan(self, only: Optional[str] = None) -> int:
        app = self.settings.app()
        checked = self.store.checked()
        active = self.queue.active_paths()
        now = time.time()
        total = 0
        for f in self.store.folders():
            if only and f["id"] != only:
                continue
            st: Dict[str, Any] = {"online": False, "files": 0, "pending": 0, "waiting": 0, "last_scan": now, "error": None}
            if not f.get("enabled", True) and not only:
                st["paused"] = True
                with self.lock:
                    st.update({k: self.state.get(f["id"], {}).get(k, 0) for k in ("files",)})
                    self.state[f["id"]] = st
                continue
            if not os.path.isdir(f["path"]):
                st["error"] = "เข้าถึงโฟลเดอร์ไม่ได้ (ถูกย้าย / Drive ไม่ได้เชื่อมต่อ)"
                with self.lock:
                    self.state[f["id"]] = st
                continue
            try:
                files = media_files(f["path"], app, app["watch_recursive"])
            except OSError as e:
                st["error"] = str(e)
                with self.lock:
                    self.state[f["id"]] = st
                continue
            st["online"] = True
            st["files"] = len(files)
            base = set(f.get("baseline") or []) | self.baseline.get(f["id"], set())
            todo: List[str] = []
            for p in files:
                if p in active or p in base:
                    continue
                try:
                    s = os.stat(p)
                except OSError:
                    continue
                size, mtime = s.st_size, round(s.st_mtime, 3)
                prev = checked.get(p)
                if prev and prev[0] == size and (not app["watch_recheck_modified"] or (prev[1] is not None and mtime <= float(prev[1]) + 0.001)):
                    continue
                if size == 0:
                    continue
                with self.lock:
                    seen = self.seen.get(p)
                    if not seen or seen[0] != size or seen[1] != mtime:
                        self.seen[p] = (size, mtime, now)
                        seen = self.seen[p]
                if now - seen[2] < int(app["watch_stable_sec"]):
                    st["waiting"] += 1
                    continue
                todo.append(p)
            st["pending"] = len(todo)
            if todo:
                self.queue.add(todo, "folder", f["id"], f.get("profile") or None)
                total += len(todo)
                log.info("Auto check %s: %d ไฟล์ใหม่", f["path"], len(todo))
            with self.lock:
                self.state[f["id"]] = st
        return total
