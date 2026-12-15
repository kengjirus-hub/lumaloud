"""
คิวตรวจไฟล์ — ตรวจพร้อมกัน N ไฟล์ (Settings: workers · 0 = อัตโนมัติ) · หยุดคิวชั่วคราวได้
ไฟล์ต้นฉบับถูกเปิดอ่านอย่างเดียว · งานที่ยังไม่เสร็จตอนปิดโปรแกรมจะตรวจต่อเมื่อเปิดใหม่
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from .engine.analyze import analyze
from .engine.probe import ProbeError
from .engine.proc import Cancelled
from .settings import Settings, auto_workers

log = logging.getLogger(__name__)

ACTIVE = ("queued", "running")
FINISHED = ("done", "error", "cancelled")
PUBLIC = ("id", "path", "name", "size", "mtime", "status", "progress", "stage", "created_at", "started_at", "finished_at",
          "source", "folder_id", "profile", "profile_name", "report_id", "verdict", "error", "fails", "warns", "eta")
KEEP_FINISHED = 300


class Queue:
    def __init__(self, store, settings: Settings, on_finish: Optional[Callable[[Dict[str, Any], Optional[Dict[str, Any]]], None]] = None,
                 on_idle: Optional[Callable[[int], None]] = None):
        self.store = store
        self.settings = settings
        self.on_finish = on_finish
        self.on_idle = on_idle
        self.lock = threading.Lock()
        self.wake = threading.Condition(self.lock)
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.order: List[str] = []
        self.threads: List[threading.Thread] = []
        self.paused = False
        self.batch_done = 0
        self.version = 0
        self._stop = False
        for j in store.load_jobs():
            j = {k: j.get(k) for k in PUBLIC}
            if j["status"] in ACTIVE:
                j.update(status="queued", progress=0.0, stage="รอคิว (ต่อจากครั้งก่อน)", started_at=None)
            j["cancel"] = threading.Event()
            self.jobs[j["id"]] = j
            self.order.append(j["id"])
        self.ensure_workers()

    # ------------------------------------------------------------------ workers
    def n_workers(self) -> int:
        return int(self.settings.app()["workers"]) or auto_workers()

    def ensure_workers(self) -> None:
        want = self.n_workers()
        with self.lock:
            self.threads = [t for t in self.threads if t.is_alive()]
            while len(self.threads) < want:
                t = threading.Thread(target=self._worker, daemon=True, name=f"qc-worker-{len(self.threads) + 1}")
                self.threads.append(t)
                t.start()
            self.wake.notify_all()

    def _save_locked(self) -> None:
        self.version += 1
        self.store.save_jobs([{k: self.jobs[j].get(k) for k in PUBLIC} for j in self.order])

    # ------------------------------------------------------------------ public
    def add(self, paths: List[str], source: str = "drop", folder_id: Optional[str] = None,
            profile: Optional[str] = None) -> List[Dict[str, Any]]:
        added = []
        with self.lock:
            busy = {self.jobs[j]["path"] for j in self.order if self.jobs[j]["status"] in ACTIVE}
            for p in paths:
                if p in busy:
                    continue
                busy.add(p)
                try:
                    s = os.stat(p)
                    size, mtime = s.st_size, round(s.st_mtime, 3)
                except OSError:
                    size, mtime = None, None
                jid = uuid.uuid4().hex[:12]
                j = {"id": jid, "path": p, "name": os.path.basename(p), "size": size, "mtime": mtime,
                     "status": "queued", "progress": 0.0, "stage": "รอคิว", "created_at": time.time(),
                     "started_at": None, "finished_at": None, "source": source, "folder_id": folder_id,
                     "profile": profile or None, "profile_name": None, "report_id": None, "verdict": None,
                     "error": None, "fails": 0, "warns": 0, "eta": None, "cancel": threading.Event()}
                self.jobs[jid] = j
                self.order.append(jid)
                added.append(self._public(j))
            self._trim_locked()
            self._save_locked()
            self.wake.notify_all()
        self.ensure_workers()
        return added

    def cancel(self, jid: str) -> bool:
        with self.lock:
            j = self.jobs.get(jid)
            if not j or j["status"] not in ACTIVE:
                return False
            j["cancel"].set()
            if j["status"] == "queued":
                j.update(status="cancelled", stage="ยกเลิกแล้ว", finished_at=time.time())
            self._save_locked()
            return True

    def cancel_all(self) -> int:
        with self.lock:
            ids = [j for j in self.order if self.jobs[j]["status"] in ACTIVE]
        return sum(self.cancel(j) for j in ids)

    def retry(self, jid: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            j = self.jobs.get(jid)
        if not j or not os.path.isfile(j["path"]):
            return None
        res = self.add([j["path"]], j.get("source") or "drop", j.get("folder_id"), j.get("profile"))
        return res[0] if res else None

    def remove(self, jid: str) -> bool:
        with self.lock:
            j = self.jobs.get(jid)
            if not j or j["status"] in ACTIVE:
                return False
            self.order.remove(jid)
            del self.jobs[jid]
            self._save_locked()
            return True

    def clear_finished(self) -> int:
        with self.lock:
            done = [j for j in self.order if self.jobs[j]["status"] in FINISHED]
            for jid in done:
                self.order.remove(jid)
                del self.jobs[jid]
            self._save_locked()
            return len(done)

    def set_paused(self, on: bool) -> None:
        with self.lock:
            self.paused = bool(on)
            self.version += 1
            self.wake.notify_all()

    def busy(self) -> int:
        with self.lock:
            return sum(1 for j in self.jobs.values() if j["status"] in ACTIVE)

    def active_paths(self) -> set:
        with self.lock:
            return {j["path"] for j in self.jobs.values() if j["status"] in ACTIVE}

    def list(self) -> List[Dict[str, Any]]:
        with self.lock:
            return [self._public(self.jobs[j]) for j in reversed(self.order)]

    def stop(self) -> None:
        self._stop = True
        self.cancel_all_running()
        with self.lock:
            self.wake.notify_all()

    def cancel_all_running(self) -> None:
        """ปิดโปรแกรม: หยุดงานที่กำลังตรวจ (คงสถานะ queued ไว้ให้ตรวจต่อครั้งหน้า)"""
        with self.lock:
            for j in self.jobs.values():
                if j["status"] == "running":
                    j["_shutdown"] = True
                    j["cancel"].set()

    @staticmethod
    def _public(j: Dict[str, Any]) -> Dict[str, Any]:
        return {k: j.get(k) for k in PUBLIC}

    def _trim_locked(self) -> None:
        done = [j for j in self.order if self.jobs[j]["status"] in FINISHED]
        for jid in done[:max(0, len(done) - KEEP_FINISHED)]:
            self.order.remove(jid)
            del self.jobs[jid]

    # ------------------------------------------------------------------ worker
    def _next_locked(self) -> Optional[str]:
        q = [j for j in self.order if self.jobs[j]["status"] == "queued"]
        if not q:
            return None
        order = self.settings.app()["queue_order"]
        if order == "size_asc":
            q.sort(key=lambda j: self.jobs[j].get("size") or 0)
        elif order == "size_desc":
            q.sort(key=lambda j: -(self.jobs[j].get("size") or 0))
        return q[0]

    def _worker(self) -> None:
        me = threading.current_thread()
        while not self._stop:
            with self.lock:
                while True:
                    if self._stop:
                        return
                    alive = [t for t in self.threads if t.is_alive()]
                    if me not in alive or alive.index(me) >= self.n_workers():
                        self.threads = [t for t in self.threads if t is not me]
                        return
                    jid = None if self.paused else self._next_locked()
                    if jid:
                        j = self.jobs[jid]
                        j.update(status="running", started_at=time.time(), stage="เริ่มตรวจ", progress=0.0)
                        self._save_locked()
                        break
                    self.wake.wait(1.0)
            try:
                self._run(j)
            except Exception:
                log.exception("worker")
            idle = False
            with self.lock:
                self.batch_done += 1
                if not any(x["status"] in ACTIVE for x in self.jobs.values()):
                    idle, n = True, self.batch_done
                    self.batch_done = 0
            if idle and self.on_idle and not self._stop:
                try:
                    self.on_idle(n)
                except Exception:
                    log.exception("on_idle")

    def _run(self, j: Dict[str, Any]) -> None:
        prof = self.settings.profile(j.get("profile"))
        j["profile_name"] = prof["name"]
        t0 = time.time()

        def progress(f: float, stage: str) -> None:
            with self.lock:
                j["progress"] = round(max(0.0, min(1.0, f)), 4)
                j["stage"] = stage
                el = time.time() - t0
                j["eta"] = round(el / f - el) if f > 0.03 else None
                self.version += 1

        report: Optional[Dict[str, Any]] = None
        rid = uuid.uuid4().hex[:12]
        base = {"id": rid, "path": j["path"], "name": j["name"], "size": j.get("size"), "mtime": j.get("mtime"),
                "source": j.get("source"), "folder_id": j.get("folder_id"), "profile": prof["id"],
                "profile_name": prof["name"], "settings": prof["values"], "started_at": j["started_at"]}
        try:
            if not os.path.isfile(j["path"]):
                raise FileNotFoundError(f"ไม่พบไฟล์: {j['path']}")
            res = analyze(j["path"], prof["values"], progress, j["cancel"])
            report = {**base, **res, "checked_at": time.time()}
            status, err = "done", None
        except Cancelled:
            with self.lock:
                if j.get("_shutdown"):
                    j.update(status="queued", stage="รอคิว (ต่อจากครั้งก่อน)", progress=0.0)
                else:
                    j.update(status="cancelled", stage="ยกเลิกแล้ว", finished_at=time.time())
                self._save_locked()
            return
        except (ProbeError, RuntimeError, OSError, ValueError) as e:
            status, err = "error", str(e)
            log.warning("ตรวจไม่สำเร็จ %s: %s", j["path"], e)
        except Exception as e:      # บั๊กที่ไม่คาดคิด: ไม่ให้ worker ตาย และบันทึกผลว่าตรวจไม่สำเร็จ
            status, err = "error", f"{type(e).__name__}: {e}"
            log.exception("analyze %s", j["path"])
        if report is None:
            report = {**base, "verdict": "error", "error": err, "findings": [], "summary": [], "counts": {},
                      "checked_at": time.time(), "elapsed": round(time.time() - t0, 2)}
        try:
            summ = self.store.save_report(report, int(self.settings.app()["history_keep"]))
        except OSError as e:
            log.error("บันทึกผลตรวจไม่ได้: %s", e)
            summ = self.store.summary(report)
        with self.lock:
            j.update(status=status, error=err, finished_at=time.time(), report_id=rid, verdict=report["verdict"],
                     fails=summ["fails"], warns=summ["warns"], progress=1.0, eta=None,
                     stage="เสร็จสิ้น" if status == "done" else "ตรวจไม่สำเร็จ")
            self._save_locked()
        if self.on_finish:
            try:
                self.on_finish(self._public(j), report)
            except Exception:
                log.exception("on_finish")
