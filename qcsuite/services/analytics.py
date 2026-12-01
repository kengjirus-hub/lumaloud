"""
Analytics — สถิติจากรายงาน QC บนดิสก์ (data/output) + ประวัติการแยกไฟล์

อ่านรายงานครั้งเดียวต่อไฟล์ (cache ตาม mtime) แล้วสรุป:
  ยอดรวม Success / Failed / Error, อัตราผ่าน, ปัญหาที่พบบ่อย, Traffic รายชั่วโมง/รายวัน,
  ความเร็วประมวลผล (เวลาเฉลี่ย, bytes/s, bytes/min, เร็วกว่าเวลาจริงกี่เท่า), ผู้สั่งตรวจ, Update / Force
"""
from __future__ import annotations

import json
import os
import re
import statistics
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from qcsuite.engine import qc_rules

TS_RE = re.compile(r"_(\d{8}_\d{6})_qc_report\.json$")
ISSUE_LABELS = {
    "black": "จอดำ", "loudness": "Loudness นอกเป้า", "true_peak": "True Peak เกิน", "silence": "ช่วงเสียงเงียบ",
    "silent_track": "Audio Track ไม่มีเสียง", "track_mismatch": "จำนวน Track / Channel ไม่ตรง", "too_loud": "ดังเกิน (Short-term)",
    "too_low": "เบาเกิน (Short-term)", "mono_clip": "Mono Sum Clipping", "metadata": "Metadata ไม่ผ่าน",
    "error": "ตรวจไม่สำเร็จ (ไฟล์เสีย)", "phase_inverted": "Polarity กลับเฟส", "silent_channel": "Channel ว่างใน Audio Track", "phase_out": "ช่วงเฟสกลับ",
    "metadata_warning": "Metadata เตือน",
}
OK = ("PASSED", "WARNING")


def _num(v: Any) -> float:
    """ตัวเลขจากค่าในรายงาน (รายงานเก่าบางไฟล์เก็บเป็นข้อความ เช่น "40.17 MB")"""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or ""))
    return float(m.group()) if m else 0.0


def _summarize(path: str, mtime: float) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        if not isinstance(rep, dict):
            return None
    except (OSError, ValueError):
        return None
    name = os.path.basename(path)
    m = TS_RE.search(name)
    try:
        ts = datetime.strptime(m.group(1), "%Y%m%d_%H%M%S").timestamp() if m else mtime
    except ValueError:
        ts = mtime
    if rep.get("scope"):          # ตรวจบางส่วน (เลือกหัวข้อเอง) ไม่นับในสถิติ — ไม่ได้ตัดสินไฟล์
        return None
    s = rep.get("summary_status") or {}
    verdict = s.get("verdict") or "?"
    mc = rep.get("metadata_check") or {}
    # ปัญหาที่พบ + ระดับตามกฎ Pass/Fail ที่ใช้ตอนตรวจ (บันทึกใน summary_status) — ignore ไม่นับ
    levels = qc_rules.levels_of(s, mc)
    if verdict == "ERROR":
        levels["error"] = "fail"
    issues = list(levels)
    proc = rep.get("processing") or {}
    size = proc.get("size_bytes")
    if not size:
        mb = ((rep.get("technical_metadata") or {}).get("file_info") or {}).get("size_mb")
        size = int(_num(mb) * 1024 * 1024) if _num(mb) else None
    who = (rep.get("submitted_by") or {}).get("name") or "—"
    return {"report": name, "time": ts, "filename": (rep.get("metadata") or {}).get("filename") or name,
            "verdict": verdict, "qc_mode": rep.get("qc_mode") or "full", "issues": issues, "levels": levels,
            "size_bytes": size, "media_sec": _num((rep.get("metadata") or {}).get("duration")) or None,
            "elapsed_sec": proc.get("elapsed_sec"), "queue_wait_sec": proc.get("queue_wait_sec"),
            "submitted_by": who, "auto": who.startswith("Loop")}


def _pct(vals: List[float], p: float) -> Optional[float]:
    if not vals:
        return None
    vals = sorted(vals)
    k = min(len(vals) - 1, max(0, int(round((len(vals) - 1) * p))))
    return vals[k]


class Analytics:
    def __init__(self, manager):
        self.m = manager
        self._cache: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}
        self._lock = threading.Lock()

    def _rows(self) -> List[Dict[str, Any]]:
        rows, seen = [], set()
        for out_dir in self.m.report_dirs():        # Offline + Online ทุกแหล่ง
            try:
                entries = list(os.scandir(out_dir))
            except OSError:
                continue
            for e in entries:
                if not (e.is_file() and e.name.endswith("_qc_report.json")):
                    continue
                seen.add(e.path)
                mt = e.stat().st_mtime
                with self._lock:
                    hit = self._cache.get(e.path)
                if not hit or hit[0] != mt:
                    hit = (mt, _summarize(e.path, mt))
                    with self._lock:
                        self._cache[e.path] = hit
                if hit[1]:
                    rows.append(hit[1])
        with self._lock:
            for k in [k for k in self._cache if k not in seen]:
                self._cache.pop(k, None)
        return rows

    def summary(self, days: int = 30) -> Dict[str, Any]:
        days = max(1, min(3650, int(days)))
        now = time.time()
        since = now - days * 86400
        rows = sorted((r for r in self._rows() if r["time"] >= since), key=lambda r: r["time"])
        runs = Counter(r["verdict"] for r in rows)
        latest: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            latest[r["filename"]] = r
        files_ok = sum(1 for r in latest.values() if r["verdict"] in OK)

        with self.m.lock:
            hist = [h for h in self.m.disposition_history]
        forced = updates = 0
        for h in hist:
            try:
                t = datetime.strptime(h.get("time", ""), "%Y-%m-%d %H:%M:%S").timestamp()
            except ValueError:
                continue
            if t < since:
                continue
            forced += h.get("action") == "force_passed"
            updates += h.get("action") == "update"
        # ไฟล์ที่ถูก Force = การตัดสินล่าสุดของไฟล์คือ force_passed ของรายงานล่าสุด (Update/ตรวจใหม่หลัง Force = ไม่นับ)
        last_act: Dict[str, Dict[str, Any]] = {}
        for h in hist:
            if h.get("action") in ("force_passed", "auto_passed", "auto_failed", "update"):
                last_act[h.get("filename")] = h
        forced_files = set()
        for f, r in latest.items():
            h = last_act.get(f)
            if h and h.get("action") == "force_passed" and r["verdict"] not in OK \
                    and (not h.get("report") or h.get("report") == r["report"]):
                forced_files.add(f)
        files_ok_incl_force = sum(1 for f, r in latest.items() if r["verdict"] in OK or f in forced_files)

        # traffic
        by_hour = [{"hour": h, "ok": 0, "bad": 0} for h in range(24)]
        day0 = datetime.fromtimestamp(since).date()
        by_day = {(day0 + timedelta(days=i)).isoformat(): {"ok": 0, "bad": 0}
                  for i in range((datetime.fromtimestamp(now).date() - day0).days + 1)}
        by_weekday = [0] * 7
        for r in rows:
            d = datetime.fromtimestamp(r["time"])
            k = "ok" if r["verdict"] in OK else "bad"
            by_hour[d.hour][k] += 1
            by_day.setdefault(d.date().isoformat(), {"ok": 0, "bad": 0})[k] += 1
            by_weekday[d.weekday()] += 1
        peak = max(by_hour, key=lambda h: h["ok"] + h["bad"]) if rows else None

        # performance (เฉพาะรายงานที่มีสถิติความเร็ว — ตรวจด้วยเวอร์ชันนี้ขึ้นไป)
        perf = [r for r in rows if r.get("elapsed_sec") and r.get("size_bytes")]
        full = [r for r in perf if r["qc_mode"] == "full"]
        el = [r["elapsed_sec"] for r in perf]
        tot_b = sum(r["size_bytes"] for r in perf)
        tot_t = sum(el)
        rtf = [r["media_sec"] / r["elapsed_sec"] for r in full if r.get("media_sec")]
        waits = [r["queue_wait_sec"] for r in perf if r.get("queue_wait_sec") is not None]
        meta_only = [r["elapsed_sec"] for r in perf if r["qc_mode"] == "metadata_only"]
        performance = {
            "samples": len(perf), "avg_elapsed_sec": round(statistics.mean(el), 2) if el else None,
            "median_elapsed_sec": round(statistics.median(el), 2) if el else None,
            "p95_elapsed_sec": round(_pct(el, .95), 2) if el else None,
            "bytes_per_sec": round(tot_b / tot_t, 1) if tot_t else None,
            "bytes_per_min": round(tot_b / tot_t * 60, 1) if tot_t else None,
            "full_qc_bytes_per_sec": round(sum(r["size_bytes"] for r in full) / sum(r["elapsed_sec"] for r in full), 1)
            if full else None,
            "avg_realtime_factor": round(statistics.mean(rtf), 2) if rtf else None,
            "avg_queue_wait_sec": round(statistics.mean(waits), 2) if waits else None,
            "avg_metadata_only_sec": round(statistics.mean(meta_only), 3) if meta_only else None,
            "total_bytes": sum(r["size_bytes"] or 0 for r in rows),
            "total_media_sec": round(sum(r["media_sec"] or 0 for r in rows), 1),
            "avg_file_bytes": round(statistics.mean([r["size_bytes"] for r in rows if r["size_bytes"]]), 1)
            if any(r["size_bytes"] for r in rows) else None,
        }

        issues = Counter(i for r in rows for i in r["issues"])
        issue_fail = Counter(i for r in rows for i, lv in r.get("levels", {}).items() if lv == "fail")
        who = Counter(r["submitted_by"] for r in rows)
        with self.m.lock:
            running = sum(1 for j in self.m.jobs.values() if j["status"] == "running")
            queued = sum(1 for j in self.m.jobs.values() if j["status"] == "queued")
        total = len(rows)
        return {
            "days": days, "since": since, "generated_at": now,
            "totals": {"runs": total, "files": len(latest), "passed": runs["PASSED"], "warning": runs["WARNING"],
                       "failed": runs["FAILED"], "error": runs["ERROR"],
                       "success_runs": runs["PASSED"] + runs["WARNING"],
                       "failed_runs": runs["FAILED"] + runs["ERROR"],
                       "success_rate": round((runs["PASSED"] + runs["WARNING"]) / total * 100, 1) if total else None,
                       "files_success": files_ok_incl_force, "files_failed": len(latest) - files_ok_incl_force,
                       "first_pass_files": files_ok,
                       "metadata_only": sum(1 for r in rows if r["qc_mode"] == "metadata_only"),
                       "auto_runs": sum(1 for r in rows if r["auto"]),
                       "forced": forced, "updates": updates, "forced_files": len(forced_files),
                       "files_pending": len(latest) - files_ok_incl_force},
            "traffic": {"by_hour": by_hour, "by_day": [{"date": k, **v} for k, v in sorted(by_day.items())],
                        "by_weekday": by_weekday, "peak_hour": peak["hour"] if peak else None,
                        "per_day_avg": round(total / max(1, len(by_day)), 2)},
            "performance": performance,
            "issues": [{"key": k, "label": ISSUE_LABELS.get(k, k), "count": n, "fail": issue_fail[k], "warn": n - issue_fail[k]}
                       for k, n in sorted(issues.items(), key=lambda kv: (-issue_fail[kv[0]], -kv[1]))],
            "submitters": [{"name": k, "count": n} for k, n in who.most_common(10)],
            "live": {"running": running, "queued": queued, "max_workers": self.m.max_workers},
            # ไม่ผ่านล่าสุด: แสดงเฉพาะสาเหตุระดับ fail (Focus Value) ก่อน + บอกว่าไฟล์นั้นถูก Force / ตรวจใหม่แล้วหรือยัง
            "recent_failures": [{"filename": r["filename"], "verdict": r["verdict"], "time": r["time"],
                                 "issues": [ISSUE_LABELS.get(i, i) for i, lv in r.get("levels", {}).items() if lv == "fail"]
                                 or [ISSUE_LABELS.get(i, i) for i in r["issues"]],
                                 "report": r["report"],
                                 "forced": r["filename"] in forced_files and latest[r["filename"]]["report"] == r["report"],
                                 "superseded": latest[r["filename"]]["report"] != r["report"]}
                                for r in reversed(rows) if r["verdict"] not in OK][:10],
        }
