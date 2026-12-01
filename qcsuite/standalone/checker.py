"""
ตัวตรวจไฟล์ของแอป Standalone — ขั้นตอนเดียวกับ Server หลัก (Tier 1 Metadata -> Tier 2 ภาพ/เสียง)
แต่ไม่ย้าย / พักไฟล์ และไม่มี Pass / Fail
Error Shot: ไม่ตัดอัตโนมัติ — หน้าผลตรวจแสดงช่วงปัญหาให้กระโดดไปดูใน Preview และผู้ใช้เลือก Export เอง (server.py)

ผลตรวจ:
  status = "conform"      ตรงมาตรฐาน (ไม่มีหัวข้อที่ QC Format ตั้งเป็น Fail)
           "nonconform"   ไม่ตรงมาตรฐาน (พบหัวข้อระดับ Fail อย่างน้อย 1)
           "error"        ตรวจไม่สำเร็จ (ไฟล์เสีย / อ่านไม่ได้)
  alerts = [{key, level: fail|warn, text}]   fail = ไม่ตรงมาตรฐาน · warn = ข้อสังเกต (ไม่ทำให้ไม่ตรงมาตรฐาน)
  events = [{key, start, end, duration, where}]  ช่วงเวลาที่พบปัญหา (จอดำ / ดัง-เบา / เงียบ / เฟสกลับ)
คิวตรวจหลายไฟล์: ตรวจพร้อมกัน N ไฟล์ (Auto ตามจำนวน core) · หยิบไฟล์เล็กก่อน (ได้ผลเร็ว ไม่ต้องรอไฟล์ใหญ่)
  — ตั้งได้ที่ Store.local_settings: queue_workers / queue_order · ไฟล์ต้นฉบับถูกเปิดอ่านอย่างเดียว
รายการไฟล์ที่ตรวจถูกบันทึกที่ <data>/jobs.json — ปิดแล้วเปิดโปรแกรมใหม่ รายการและผลยังอยู่
(ไฟล์ที่ยังตรวจไม่เสร็จตอนปิดโปรแกรม = "ยกเลิก — ปิดโปรแกรม" กดตรวจอีกครั้งได้)
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from qcsuite.engine import metadata_rules, qc_rules
from qcsuite.engine.metadata import FFprobeMetadataExtractor
from qcsuite.services.uploads import VIDEO_EXTS

from . import qcformat
from qcsuite.engine import scope as sc

log = logging.getLogger(__name__)
FINISHED = ("completed", "error", "cancelled")
MAX_EVENTS = 300
EVENT_LABEL = {"black": "จอดำ", "too_loud": "ดังเกิน", "too_low": "เบาเกิน", "silence": "เสียงเงียบ",
               "phase_out": "เฟสกลับ"}


def is_video(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in VIDEO_EXTS


def run_pipeline(path: str, settings: Dict[str, Any], rules_cfg: Dict[str, Any],
                 progress: Callable[[Dict[str, Any]], None] = lambda p: None,
                 log_cb: Callable[[str, str], None] = lambda l, m: None,
                 cancel: Optional[threading.Event] = None, scope: Optional[Dict[str, Any]] = None,
                 decode_threads: Optional[int] = None) -> Dict[str, Any]:
    """ตรวจ 1 ไฟล์ -> results (โครงเดียวกับรายงานของ Server) — ไม่แตะไฟล์ต้นฉบับ
    scope = ขอบเขตที่ผู้ใช้เลือก (scope.py) — None = ตรวจทั้งหมด"""
    decode = True
    if scope is not None:
        settings, rules_cfg, _kinds, decode = sc.apply(settings, rules_cfg, scope)
        log_cb("INFO", f"ขอบเขตการตรวจ: {sc.describe(scope)}")
    from qcsuite.engine.analyzer import VideoAsset
    from qcsuite.services.qc_manager import QCManager, StreamableQCAnalyzer
    cancel = cancel or threading.Event()
    name = os.path.basename(path)
    progress({"stage": "Metadata Check", "progress": 1})
    tech = FFprobeMetadataExtractor.extract_metadata(path)
    mc = metadata_rules.evaluate(rules_cfg, tech)
    for v in mc["violations"]:
        log_cb("ERROR" if v["level"] == "error" else "WARN", f"Metadata: {v['message']}")
    rules = qc_rules.rules_from(settings)
    metadata_only = (not decode) or (mc["enabled"] and (qc_rules.metadata_stops_qc(mc, rules)
                                                        or (mc["passed"] and mc["on_pass"] == "pass")))
    if cancel.is_set():
        raise InterruptedError()
    if metadata_only:
        results = QCManager._metadata_only_results(name, tech, mc, rules)
    else:
        analyzer = StreamableQCAnalyzer(settings)
        analyzer.decode_threads = decode_threads or max(2, (os.cpu_count() or 4) - 1)
        results = analyzer.run_qc_stream(asset=VideoAsset(path), min_silence_duration=settings["min_silence_duration"],
                                         progress_callback=progress, log_callback=log_cb, cancel_event=cancel)
        results["qc_mode"] = "full"
        if mc["enabled"]:
            results["metadata_check"] = mc
            qc_rules.apply(results["summary_status"], rules, mc)
    results["technical_metadata"] = tech
    results["settings_used"] = dict(settings)
    if scope is not None:
        results["scope"] = dict(scope)
    return results


def outcome(results: Dict[str, Any]) -> Dict[str, Any]:
    """ผลแบบ Standalone: ตรงมาตรฐาน / ไม่ตรงมาตรฐาน + รายการแจ้งเตือน + ช่วงเวลาที่พบ"""
    from qcsuite.services.qc_manager import QCManager
    alerts = QCManager._collect_issue_items(results)
    s = results.get("summary_status") or {}
    if s.get("verdict") == "PASSED":       # ไม่มีหัวข้อที่ถูกนับ -> ไม่ต้องมีข้อความ "พบความผิดปกติ" ทั่วไป
        alerts = [a for a in alerts if a["key"] != "other"]
    status = "nonconform" if any(a["level"] == "fail" for a in alerts) else "conform"
    return {"status": status, "alerts": alerts, "events": events(results)}


def events(results: Dict[str, Any]) -> List[Dict[str, Any]]:
    """ช่วงเวลาที่พบปัญหา เฉพาะหัวข้อที่ QC Format ไม่ได้ตั้งเป็น ignore — เรียงตามเวลา"""
    s = results.get("summary_status") or {}
    keep = lambda k: qc_rules.level_of(s, k) != "ignore"
    out: List[Dict[str, Any]] = []

    def add(key, p, where=""):
        out.append({"key": key, "label": EVENT_LABEL[key], "level": qc_rules.level_of(s, key),
                    "start": p.get("start"), "end": p.get("end"),
                    "duration": p.get("duration", round((p.get("end") or 0) - (p.get("start") or 0), 3)),
                    "where": where})

    if keep("black"):
        for p in results.get("black_periods") or []:
            add("black", p, "ภาพ")
    for t in results.get("audio_tracks_stats") or []:
        where = t.get("label") or f"Track {t.get('track_index', 0) + 1}"
        for a in t.get("volume_alerts") or []:
            k = "too_loud" if a.get("type") == "TOO_LOUD" else "too_low"
            if keep(k):
                add(k, a, where)
        if not t.get("is_silent_track") and keep("silence"):
            for p in t.get("silence_periods") or []:
                add("silence", p, where)
    if keep("phase_out"):
        for pr in (results.get("phase_check") or {}).get("pairs") or []:
            for p in pr.get("out_of_phase_periods") or []:
                add("phase_out", p, pr.get("label", ""))
    out.sort(key=lambda e: (e["start"] is None, e["start"] or 0))
    return out[:MAX_EVENTS]


KEEP_JOBS = 100
PUBLIC_KEYS = ("id", "path", "filename", "status", "created_at", "started_at", "finished_at", "progress",
               "result_status", "alert_count", "fail_count", "report", "error", "adjusted",
               "format_version", "interrupted", "scope", "scope_text", "size", "mtime", "workspace")
INTERRUPTED = "ยกเลิก — ปิดโปรแกรมระหว่างตรวจ"


class Checker:
    """คิวตรวจไฟล์ (ทีละไฟล์) — ผลถูกบันทึกลง Store.reports · รายการไฟล์บันทึกที่ jobs.json"""

    def __init__(self, store, notifier: Optional[Callable[[str, str], None]] = None):
        self.store = store
        self.notifier = notifier
        self.lock = threading.Lock()
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.order: List[str] = []
        self._file = store.root / "jobs.json"
        self._restore()
        self._wake = threading.Condition(self.lock)
        self._threads: List[threading.Thread] = []
        self._ensure_workers()

    # ------------------------------------------------------------------ workers
    def workers(self) -> int:
        st = self.store.local_settings()
        return st["queue_workers"] or st["queue_workers_auto"]

    def _ensure_workers(self) -> None:
        """จำนวน thread = ค่าที่ตั้ง (เพิ่มได้ทันที · ลดแล้ว thread ส่วนเกินหยุดเองเมื่องานปัจจุบันจบ)"""
        want = self.workers()
        with self.lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            for _ in range(want - len(self._threads)):
                t = threading.Thread(target=self._worker, daemon=True, name=f"standalone-qc-{len(self._threads) + 1}")
                self._threads.append(t)
                t.start()
            self._wake.notify_all()

    # ------------------------------------------------------------------ persistence
    def _restore(self) -> None:
        """โหลดรายการจาก jobs.json · ครั้งแรก (ยังไม่มีไฟล์) = สร้างจากผลตรวจย้อนหลังที่มีอยู่"""
        import json
        try:
            saved = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if not isinstance(saved, list):
            saved = [{"id": uuid.uuid4().hex[:12], "path": r.get("path") or "", "filename": r.get("filename") or "",
                      "status": "completed" if r.get("status") != "error" else "error", "result_status": r.get("status"),
                      "report": r["report"], "finished_at": r.get("checked_at"), "alert_count": r.get("alerts"),
                      "workspace": r.get("workspace"),
                      "progress": {"stage": "เสร็จสิ้น", "progress": 100}}
                     for r in reversed(self.store.list_reports(KEEP_JOBS))]
        for j in saved:
            if not isinstance(j, dict) or not j.get("id"):
                continue
            j = {k: j.get(k) for k in PUBLIC_KEYS}
            j["workspace"] = j.get("workspace") or "default"          # งานก่อนมี Workspace = ทั่วไป
            if j["status"] not in FINISHED:          # ตรวจไม่เสร็จตอนปิดโปรแกรม
                j.update(status="cancelled", interrupted=True, progress={"stage": INTERRUPTED, "progress": 0})
            if not isinstance(j.get("progress"), dict):
                j["progress"] = {"stage": "", "progress": 100}
            j["logs"] = []
            self.jobs[j["id"]] = j
            self.order.append(j["id"])
        with self.lock:
            self._save_locked()

    def _save_locked(self) -> None:
        import json
        data = [{k: self.jobs[j].get(k) for k in PUBLIC_KEYS} for j in self.order[-KEEP_JOBS:]]
        try:
            tmp = self._file.with_name(self._file.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self._file)
        except OSError as e:
            log.error("บันทึกรายการไฟล์ที่ตรวจไม่ได้: %s", e)

    # ------------------------------------------------------------------ queue
    def enqueue(self, paths: List[str], user: Optional[Dict[str, Any]] = None,
                scope: Optional[Dict[str, Any]] = None, workspace: Optional[str] = None) -> List[Dict[str, Any]]:
        workspace = workspace or self.store.current_workspace()
        fmt = self.store.qc_format()
        scope = sc.clean(scope) if scope is not None else self.store.scope()
        settings = qcformat.effective(fmt, self.store.adjustments())
        added = []
        with self.lock:
            for p in paths:
                jid = uuid.uuid4().hex[:12]
                try:
                    st_ = os.stat(p)
                    size, mtime = st_.st_size, round(st_.st_mtime, 3)
                except OSError:
                    size, mtime = 0, None
                self.jobs[jid] = {"id": jid, "path": p, "filename": os.path.basename(p), "status": "queued", "size": size,
                                  "mtime": mtime, "workspace": workspace,
                                  "created_at": time.time(), "progress": {"stage": "รอคิว", "progress": 0},
                                  "settings": settings, "rules": fmt["metadata_rules"],
                                  "scope": scope, "scope_text": sc.describe(scope),
                                  "format_version": fmt["format_version"], "user": user,
                                  "adjusted": sorted(k for k in qcformat.ADJUSTABLE
                                                     if settings[k] != fmt["settings"][k]),
                                  "cancel": threading.Event(), "logs": []}
                self.order.append(jid)
                added.append(self._public(self.jobs[jid]))
            self._trim_locked()
            self._save_locked()
            self._wake.notify_all()
        self._ensure_workers()
        return added

    def retry(self, jid: str, user: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """ตรวจไฟล์ของงานเดิมอีกครั้ง (งานใหม่ — ใช้เกณฑ์ / ค่าปัจจุบัน)"""
        with self.lock:
            j = self.jobs.get(jid)
            path = j and j.get("path")
        if not path or not os.path.isfile(path):
            return None
        return self.enqueue([path], user, j.get("scope"), j.get("workspace"))[0]

    def _trim_locked(self, keep: int = KEEP_JOBS) -> None:
        done = [j for j in self.order if self.jobs[j]["status"] in FINISHED]
        for jid in done[:max(0, len(self.order) - keep)]:
            self.order.remove(jid)
            self.jobs.pop(jid, None)

    def cancel(self, jid: str) -> bool:
        with self.lock:
            j = self.jobs.get(jid)
            if not j or j["status"] in FINISHED:
                return False
            j["cancel"].set()
            if j["status"] == "queued":
                j.update(status="cancelled", finished_at=time.time())
                j["progress"]["stage"] = "ยกเลิกแล้ว"
                self._save_locked()
            return True

    def cancel_all(self) -> int:
        with self.lock:
            ids = [j for j in self.order if self.jobs[j]["status"] not in FINISHED]
        return sum(self.cancel(j) for j in ids)

    def busy(self) -> int:
        with self.lock:
            return sum(1 for j in self.jobs.values() if j["status"] in ("queued", "running"))

    def clear_finished(self, workspace: Optional[str] = None) -> int:
        with self.lock:
            done = [j for j in self.order if self.jobs[j]["status"] in FINISHED
                    and (workspace is None or self.jobs[j].get("workspace") == workspace)]
            for jid in done:
                self.order.remove(jid)
                self.jobs.pop(jid, None)
            self._save_locked()          # ล้างจากรายการเท่านั้น — ผลตรวจยังอยู่ในแท็บประวัติ
            return len(done)

    @staticmethod
    def _public(j: Dict[str, Any]) -> Dict[str, Any]:
        return {k: j.get(k) for k in PUBLIC_KEYS}

    def list(self, workspace: Optional[str] = None) -> List[Dict[str, Any]]:
        """workspace=None = ทุก Workspace (คิวรวมของเครื่อง)"""
        with self.lock:
            return [self._public(self.jobs[j]) for j in reversed(self.order)
                    if workspace is None or self.jobs[j].get("workspace") == workspace]

    def pending_paths(self, workspace: str) -> set:
        """path ที่รอคิว / กำลังตรวจใน Workspace นี้ (ไม่เพิ่มซ้ำ)"""
        with self.lock:
            return {j["path"] for j in self.jobs.values()
                    if j["status"] in ("queued", "running") and j.get("workspace") == workspace}

    def busy_by_workspace(self) -> Dict[str, int]:
        with self.lock:
            out: Dict[str, int] = {}
            for j in self.jobs.values():
                if j["status"] in ("queued", "running"):
                    out[j.get("workspace") or "default"] = out.get(j.get("workspace") or "default", 0) + 1
            return out

    def get(self, jid: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            j = self.jobs.get(jid)
            return dict(self._public(j), logs=list(j["logs"][-200:])) if j else None

    # ------------------------------------------------------------------ worker
    def _running_locked(self) -> int:
        return sum(1 for j in self.jobs.values() if j["status"] == "running")

    def _next_locked(self) -> Optional[str]:
        """งานถัดไป: ไฟล์เล็กก่อน (queue_order = size_asc) หรือตามลำดับที่เพิ่ม — คิดใหม่ทุกครั้ง
        (เพิ่มไฟล์เล็กระหว่างตรวจ = ได้คิวก่อนไฟล์ใหญ่ที่ยังไม่เริ่ม)"""
        queued = [jid for jid in self.order if self.jobs[jid]["status"] == "queued"]
        if not queued:
            return None
        if self.store.local_settings()["queue_order"] == "size_asc":
            queued.sort(key=lambda jid: (self.jobs[jid].get("size") or 0, self.order.index(jid)))
        return queued[0]

    def _worker(self) -> None:
        me = threading.current_thread()
        while True:
            with self.lock:
                while True:
                    if me not in self._threads or self._threads.index(me) >= self.workers():
                        self._threads = [t for t in self._threads if t is not me]   # ลดจำนวน -> thread นี้หยุด
                        return
                    jid = self._next_locked()
                    if jid:
                        self.jobs[jid].update(status="running", started_at=time.time())
                        self._save_locked()
                        threads = max(2, (os.cpu_count() or 4) // max(1, self._running_locked()))
                        break
                    self._wake.wait(1.0)
            try:
                self._run(jid, threads)
            except Exception:          # ไม่ให้ thread ตาย
                log.exception("standalone worker")

    def _run(self, jid: str, decode_threads: Optional[int] = None) -> None:
        with self.lock:
            j = self.jobs[jid]
        def log_cb(level, msg):
            with self.lock:
                j["logs"].append({"t": round(time.time(), 3), "level": level, "message": str(msg)})
                del j["logs"][:-500]

        def prog(p):
            with self.lock:
                j["progress"] = dict(p)
        report: Dict[str, Any]
        try:
            if not os.path.isfile(j["path"]):
                raise FileNotFoundError(f"ไม่พบไฟล์: {j['path']}")
            results = run_pipeline(j["path"], j["settings"], j["rules"], prog, log_cb, j["cancel"], j.get("scope"),
                                   decode_threads)
            res = outcome(results)
            status = "completed"
        except InterruptedError:
            with self.lock:
                j.update(status="cancelled", finished_at=time.time())
                j["progress"]["stage"] = "ยกเลิกแล้ว"
                self._save_locked()
            return
        except Exception as e:
            log.warning("ตรวจไม่สำเร็จ %s: %s", j["path"], e)
            results = {"summary_status": {"verdict": "ERROR", "error": str(e)}, "settings_used": j["settings"]}
            res = {"status": "error", "alerts": [{"key": "error", "level": "fail", "text": f"ตรวจไม่สำเร็จ: {e}"}],
                   "events": []}
            status = "error"
        finished = time.time()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(finished))
        name = f"{stamp}_{jid}_{os.path.splitext(j['filename'])[0][:80]}.json"
        report = dict(results)
        report.pop("loudness_timeline", None)           # กราฟละเอียด — ไม่ใช้ในแอป Standalone
        report["standalone"] = {**res, "filename": j["filename"], "path": j["path"],
                                "started_at": j.get("started_at"), "finished_at": finished,
                                "format_version": j["format_version"], "adjusted": j["adjusted"],
                                "scope": j.get("scope"), "scope_text": j.get("scope_text"),
                                "partial": not sc.is_full(j.get("scope") or sc.DEFAULT),
                                "user": (j.get("user") or {}).get("email"),
                                "workspace": j.get("workspace") or "default", "size": j.get("size"),
                                "mtime": j.get("mtime")}
        try:
            self.store.save_report(name, report)
        except OSError as e:
            log.error("บันทึกผลตรวจไม่ได้: %s", e)
            name = None
        fails = sum(1 for a in res["alerts"] if a["level"] == "fail")
        with self.lock:
            j.update(status=status, finished_at=finished, result_status=res["status"], report=name,
                     alert_count=len(res["alerts"]), fail_count=fails,
                     error=res["alerts"][0]["text"] if status == "error" else None)
            j["progress"] = {"stage": "เสร็จสิ้น" if status == "completed" else "ตรวจไม่สำเร็จ", "progress": 100}
            self._save_locked()
        if self.notifier and res["status"] != "conform":
            body = " · ".join(a["text"] for a in res["alerts"] if a["level"] == "fail")[:300]
            self.notifier(f"{'ไม่ตรงมาตรฐาน' if status == 'completed' else 'ตรวจไม่สำเร็จ'}: {j['filename']}", body)
