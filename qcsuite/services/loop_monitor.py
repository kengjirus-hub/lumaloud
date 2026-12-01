"""
Loop Monitor — เฝ้าโฟลเดอร์ Input แล้วส่งไฟล์ใหม่เข้าคิว QC อัตโนมัติ
ค่าทั้งหมด (โฟลเดอร์ / ช่วงเวลา / pattern) มาจาก AppConfig

แหล่งไฟล์ (ดู qcsuite/services/sources.py):
  - Offline Folder (input_dir ในเครื่อง)  สแกนทุก loop_interval_seconds
  - Online Folder  (Mapping Path บน NAS)   สแกนทุก 60 วินาทีเสมอ + claim lock กันหลายเครื่องตรวจซ้ำ
ส่งงานเข้า QCManager พร้อมกันได้สูงสุด max_workers ไฟล์ (เดิมทีละไฟล์)
"""
import fnmatch
import json
import re
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from qcsuite.settings import AppConfig
from qcsuite.services.sources import OFFLINE_ID, ONLINE_POLL_SECONDS, ClaimError

logger = logging.getLogger(__name__)

TICK_SECONDS = 0.5


class LoopMonitor:
    """Watch the input folders (Offline + Online) and feed new files to the QC queue in parallel."""

    def __init__(self, config: AppConfig, qc_manager):
        self.config = config
        self.qc_manager = qc_manager
        self.state_file = config.root / "data" / "state" / "loop_state.json"
        self.skip_completed = True

        self.is_running = False
        self.is_paused = False
        self.monitor_thread: Optional[threading.Thread] = None
        # ref -> "size:mtime" ของไฟล์ที่ตรวจแล้ว (ไฟล์ชื่อเดิมแต่เนื้อหาใหม่ = ตรวจใหม่อัตโนมัติ) | None = รายการเก่า
        #   ref: Offline = "<ชื่อไฟล์>" (เหมือนเดิม) · Online = "<ID>/<ชื่อไฟล์>"
        self.processed_files: Dict[str, Optional[str]] = {}
        self.processing_queue: List[Dict[str, Any]] = []
        self._stable: Dict[str, tuple] = {}
        self._active: Dict[str, Dict[str, Any]] = {}       # job id -> {"ref", "sig"} งานที่ Loop ส่งเข้าคิว
        self._next_scan: Dict[str, float] = {}             # source id -> เวลาที่จะสแกนรอบถัดไป
        # ผลการสแกนรอบล่าสุด (แสดงในหน้า Monitoring ว่าทำไมยังไม่มีงาน)
        self.last_scan: Dict[str, Any] = {}
        self.scans: Dict[str, Dict[str, Any]] = {}         # source id -> ผลสแกนล่าสุดของแหล่งนั้น
        self.current_file: Optional[str] = None
        self.started_by: Optional[Dict[str, Any]] = None
        self.stats = {"total_processed": 0, "passed": 0, "failed": 0, "started_at": None, "last_check": None}
        self._load_processed_history()

    # live values (เปลี่ยนจากหน้า Settings แล้วมีผลทันที)
    @property
    def watch_folder(self) -> str:
        return str(self.config.path("input_dir"))

    @property
    def interval(self) -> int:
        return int(self.config["loop_interval_seconds"])

    def interval_for(self, ws) -> int:
        return ONLINE_POLL_SECONDS if ws.is_online else self.interval

    @staticmethod
    def patterns(spec: str) -> list:
        """"*.mxf, *.mp4" -> ["*.mxf", "*.mp4"] (คั่นด้วย , ; หรือช่องว่าง) — ว่าง = *.*"""
        return [p for p in re.split(r"[,;\s]+", str(spec or "")) if p] or ["*.*"]

    @classmethod
    def matches(cls, name: str, spec: str) -> bool:
        """ไม่สนตัวพิมพ์ใหญ่/เล็ก (A.MXF ตรงกับ *.mxf) + ต้องเป็นไฟล์วิดีโอที่ระบบตรวจได้"""
        from .uploads import VIDEO_EXTS
        low = name.lower()
        if not low.endswith(tuple(VIDEO_EXTS)):
            return False
        return any(fnmatch.fnmatchcase(low, p.lower()) for p in cls.patterns(spec))

    @property
    def file_pattern(self) -> str:
        return self.config["loop_file_pattern"]

    @property
    def enabled(self) -> bool:
        return self.is_running

    # ------------------------------------------------------------------ state
    def _load_processed_history(self) -> None:
        candidates = [self.state_file, Path(self.watch_folder) / ".qc_state.json"]  # legacy location
        for f in candidates:
            if f.exists():
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    pf = data.get("processed_files", {})
                    self.processed_files = dict(pf) if isinstance(pf, dict) else {n: None for n in pf}
                    logger.info("Loaded %d processed files from %s", len(self.processed_files), f)
                    return
                except Exception as e:
                    logger.warning("Could not load state file %s: %s", f, e)

    def _save_processed_history(self) -> None:
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"processed_files": dict(sorted(self.processed_files.items())),
                                       "last_updated": datetime.now().isoformat()}, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.state_file)
        except Exception as e:
            logger.warning("Could not save state file: %s", e)

    # ------------------------------------------------------------------ control
    def start(self, user: Optional[Dict[str, Any]] = None) -> bool:
        if self.is_running or self.config.is_web:     # Web App ไม่ตรวจ QC เอง
            return False
        self.is_running = True
        self.is_paused = False
        self.started_by = user
        self.stats["started_at"] = datetime.now()
        self._next_scan.clear()          # เริ่มแล้วสแกนทุกแหล่งทันที
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True, name="loop-monitor")
        self.monitor_thread.start()
        logger.info("🔄 Loop monitor started - watching %s",
                    ", ".join(ws.input for ws in self.qc_manager.workspaces.values()))
        return True

    def stop(self) -> bool:
        self.is_running = False
        self._save_processed_history()
        logger.info("🛑 Loop monitor stopped")
        return True

    def pause(self) -> bool:
        if not self.is_running:
            return False
        self.is_paused = True
        return True

    def resume(self) -> bool:
        if not self.is_running:
            return False
        self.is_paused = False
        return True

    def _active_names(self) -> List[str]:
        return [a["ref"] for a in list(self._active.values())]

    def get_status(self) -> Dict[str, Any]:
        active = self._active_names()
        return {
            "is_running": self.is_running,
            "is_paused": self.is_paused,
            "current_file": self.current_file,
            "current_files": active,
            "queue_size": len(self.processing_queue),
            "processed_count": self.stats["total_processed"],
            "passed": self.stats["passed"],
            "failed": self.stats["failed"],
            "uptime_seconds": (datetime.now() - self.stats["started_at"]).total_seconds()
            if self.stats["started_at"] else 0,
            "file_pattern": self.file_pattern,
            "scan": dict(self.last_scan),
            "sources": [dict(s) for s in self.scans.values()],
        }

    def get_config(self) -> Dict[str, Any]:
        return {"enabled": self.is_running, "watch_folder": self.watch_folder, "interval_seconds": self.interval,
                "online_interval_seconds": ONLINE_POLL_SECONDS,
                "file_pattern": self.file_pattern, "process_mode": "parallel",
                "max_parallel": self.qc_manager.max_workers,
                "skip_completed": self.skip_completed, "move_after_processing": False}

    # ------------------------------------------------------------------ loop
    def _monitor_loop(self) -> None:
        while self.is_running:
            try:
                if not self.is_paused:
                    now = time.time()
                    for ws in list(self.qc_manager.workspaces.values()):
                        if now >= self._next_scan.get(ws.id, 0):
                            self._next_scan[ws.id] = now + self.interval_for(ws)
                            self._scan(ws)
                    self._merge_scans()
                    self._process_queue()
                self.stats["last_check"] = datetime.now()
            except Exception as e:
                logger.error("Error in monitor loop: %s", e)
            time.sleep(TICK_SECONDS)

    def _check_folder(self) -> None:
        """สแกนทุกแหล่งทันที (ใช้ตอนทดสอบ / สั่งเอง)"""
        for ws in list(self.qc_manager.workspaces.values()):
            self._scan(ws)
        self._merge_scans()

    def _scan(self, ws) -> None:
        folder = Path(ws.input)
        scan = {"time": time.time(), "source": ws.id, "kind": ws.kind, "label": ws.label, "folder": str(folder),
                "interval": self.interval_for(ws), "found": 0, "queued": 0, "waiting": [], "done": 0, "busy": 0,
                "claimed": 0, "unmatched": [], "error": None}
        self.scans[ws.id] = scan
        if not folder.is_dir():
            logger.warning("Watch folder not found: %s", folder)
            scan["error"] = "ไม่พบโฟลเดอร์ Input" if not ws.is_online else f"{ws.id} ไม่พร้อม (ยังไม่ได้ mount)"
            return
        queued = {f["ref"] for f in self.processing_queue}
        # ไฟล์ที่อยู่ในคิว / กำลังตรวจ (รวมงานที่สั่งจาก Manual) -> ไม่ส่งตรวจซ้ำ
        m = self.qc_manager
        with m.lock:
            skip = {j.get("ref", j["filename"]) for j in m.jobs.values() if j["status"] in m.ACTIVE}
        try:
            entries = sorted(folder.iterdir())
        except OSError as e:
            scan["error"] = f"อ่านโฟลเดอร์ไม่ได้: {e}"
            return
        for file_path in entries:
            name = file_path.name
            try:
                if name.startswith(".") or not file_path.is_file():
                    continue
            except OSError:
                continue
            if not self.matches(name, self.file_pattern):
                scan["unmatched"].append(name)
                continue
            ref = ws.ref(name)
            scan["found"] += 1
            if ref in skip:
                scan["busy"] += 1
                continue
            try:  # ข้ามไฟล์ที่ยังคัดลอกไม่เสร็จ
                st = file_path.stat()
                if self.skip_completed and ref in self.processed_files and \
                        self.processed_files[ref] in (None, self._sig(st)):
                    scan["done"] += 1
                    continue
                sig = (st.st_size, st.st_mtime)
                prev = self._stable.get(ref)
                self._stable[ref] = sig
                if prev != sig or (time.time() - st.st_mtime) < 2:
                    scan["waiting"].append(name)     # ยังคัดลอกไม่เสร็จ / รอขนาดนิ่ง 1 รอบ
                    continue
            except OSError:
                continue
            if ws.is_online:
                h = m.claims.holder(ws, name)
                if h and h.get("node") != m.node:     # เครื่องอื่นกำลังตรวจ
                    scan["claimed"] += 1
                    continue
            scan["queued"] += 1
            if ref in queued:
                continue
            self.processing_queue.append({"name": name, "ref": ref, "source": ws.id, "path": str(file_path),
                                          "size_mb": st.st_size / 1024 / 1024,
                                          "queued_at": datetime.now().isoformat()})
            queued.add(ref)
            logger.info("📁 Found new file: %s", ref)

    def _merge_scans(self) -> None:
        """สรุปผลสแกนทุกแหล่งเป็นก้อนเดียว (โครงเดิมที่หน้า Monitoring ใช้) — error = Offline เท่านั้น
        Online ที่ไม่พร้อมแสดงแยกใน "sources" """
        scans = list(self.scans.values())
        if not scans:
            return
        off = self.scans.get(OFFLINE_ID) or {}
        merged = {"time": max(s["time"] for s in scans), "folder": off.get("folder", self.watch_folder),
                  "error": off.get("error")}
        for k in ("found", "queued", "done", "busy", "claimed"):
            merged[k] = sum(s.get(k, 0) for s in scans)
        for k in ("waiting", "unmatched"):
            merged[k] = [n for s in scans for n in s.get(k, [])]
        self.last_scan = merged

    def _process_queue(self) -> None:
        """เก็บผลงานที่เสร็จ แล้วส่งไฟล์ในคิวเข้า QC จนเต็ม max_workers"""
        if self.is_paused:
            return
        m = self.qc_manager
        changed = False
        for jid, a in list(self._active.items()):
            j = m.get_job(jid)
            if j is not None and j["status"] not in ("completed", "error", "cancelled"):
                continue
            self._active.pop(jid, None)
            self.stats["total_processed"] += 1
            self.processed_files[a["ref"]] = a["sig"]
            if j and j["status"] == "completed" and j.get("verdict") in ("PASSED", "WARNING"):
                self.stats["passed"] += 1
            else:
                self.stats["failed"] += 1
            changed = True
        while self.is_running and self.processing_queue and len(self._active) < max(1, m.max_workers):
            info = self.processing_queue.pop(0)
            ref = info["ref"]
            try:
                sig = self._sig(os.stat(info["path"]))
            except OSError:
                continue                                   # ไฟล์หายไปแล้ว (ย้าย/ลบ หรือเครื่องอื่นตรวจเสร็จ)
            submitted = {"id": (self.started_by or {}).get("id"),
                         "name": f"Loop ({(self.started_by or {}).get('name', 'system')})"}
            try:
                job = m.enqueue(ref, submitted_by=submitted)
            except (ClaimError, FileNotFoundError) as e:
                logger.info("ข้าม %s: %s", ref, e)          # เครื่องอื่นจองไปแล้ว — ไม่นับว่าตรวจแล้ว
                continue
            except Exception as e:
                logger.error("Error processing %s: %s", ref, e)
                self.stats["failed"] += 1
                self.processed_files[ref] = sig
                changed = True
                continue
            self._active[job["id"]] = {"ref": ref, "sig": sig}
        active = self._active_names()
        self.current_file = active[0] if active else None
        if changed:
            self._save_processed_history()

    @staticmethod
    def _sig(st) -> str:
        return f"{st.st_size}:{int(st.st_mtime)}"

    def get_queue(self) -> List[Dict[str, Any]]:
        return list(self.processing_queue)

    def clear_processed_history(self) -> bool:
        self.processed_files.clear()
        self._save_processed_history()
        return True
