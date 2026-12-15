"""
ตรวจไฟล์ 1 ไฟล์ = ffprobe -> ffmpeg 1 รอบ (ภาพ + เสียงทุก Program พร้อมกัน) -> สรุปผล
ไม่แก้ / ย้ายไฟล์ต้นฉบับ (เปิดอ่านอย่างเดียว)

    report = analyze(path, settings, progress=lambda f, stage: ..., cancel=threading.Event())

ผลตัดสิน (verdict):  pass = ไม่พบอะไร · warn = พบเฉพาะระดับเตือน · fail = พบระดับไม่ผ่าน ≥ 1 · error = ตรวจไม่สำเร็จ
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from . import audio as au
from . import binaries, spec, video as vd
from .checks import CHECKS, MAX_PER_CHECK, finding, level_key
from .framelog import iter_frames
from .probe import probe
from .proc import Cancelled, drain, popen, watch_cancel

REPORT_VERSION = 1
DECODE_MARKERS = ("error", "corrupt", "conceal", "invalid", "missing", "damaged", "overread", "out of range",
                  "non-existing", "illegal")
IGNORE_STDERR = ("deprecated", "guessed channel layout", "estimating duration", "-fps_mode", "configuration",
                 "non monotonically increasing dts", "non monotonous dts", "to muxer in stream")   # มาจาก output null ของเราเอง


def analyze(path: str, settings: Dict[str, Any], progress: Callable[[float, str], None] = lambda f, s: None,
            cancel: Optional[threading.Event] = None) -> Dict[str, Any]:
    st = settings
    cancel = cancel or threading.Event()
    t0 = time.time()
    progress(0.0, "อ่านข้อมูลไฟล์")
    info = probe(path)
    v = info["video"]
    audio = info["audio"]
    if not v and not audio:
        raise RuntimeError("ไฟล์นี้ไม่มีทั้งภาพและเสียง")
    duration = float(info["duration"] or 0.0)
    head, tail = max(0.0, float(st["ignore_head_sec"])), max(0.0, float(st["ignore_tail_sec"]))
    window = (head, max(head, (duration or 10 ** 9) - tail))
    enabled = lambda check: st.get(level_key(check), "off") != "off"

    progs = au.plan_programs(audio, st["audio_grouping"]) if audio else []
    work = tempfile.mkdtemp(prefix="lumaloud-")
    try:
        collector, errors = _run_ffmpeg(path, info, progs, st, work, duration, progress, cancel)
        findings: List[Dict[str, Any]] = []
        video_part: Optional[Dict[str, Any]] = None
        if v:
            progress(0.96, "สรุปผลภาพ")
            vf, vsum, vtl = collector.finalize(st, duration, window, enabled)
            findings += vf
            fo = None
            if enabled("field_order"):
                if cancel.is_set():
                    raise Cancelled()
                progress(0.97, "ตรวจ Field order")
                fo = vd.detect_field_order(path, v, duration)
                f = vd.field_order_finding(v["scan"], fo)
                if f:
                    findings.append(f)
            vsum["field_detect"] = fo
            video_part = {"summary": vsum, "timeline": vtl}
        programs = []
        for p in progs:
            progress(0.98, "สรุปผลเสียง")
            af, stats = au.analyze_program(p, work, st, duration, window, enabled)
            findings += af
            programs.append(stats)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    # ---- ถอดรหัสผิดพลาด
    if enabled("decode_error"):
        for e in errors:
            findings.append(finding("decode_error", e["start"], e["end"], f"{e['count']} ข้อความ · {e['sample']}",
                                    value=e["count"]))
    # ---- ความยาวภาพ/เสียง
    if enabled("duration_mismatch") and v and audio:
        vdur = v.get("duration") or (collector.t[-1] + collector.frame_dur() if len(collector.t) else None)
        tol = float(st["duration_mismatch_tolerance"])
        for a in audio:
            if vdur and a.get("duration") and abs(a["duration"] - vdur) > tol:
                findings.append(finding("duration_mismatch", None, None,
                                        f"A{a['order'] + 1} ยาว {a['duration']:.2f} s · ภาพยาว {vdur:.2f} s "
                                        f"(ต่างกัน {abs(a['duration'] - vdur):.2f} s)", where=f"A{a['order'] + 1}",
                                        value=round(a["duration"] - vdur, 3)))
    sp = spec.check(info, st)
    if enabled("spec"):
        findings += sp["findings"]

    for f in findings:
        f["level"] = st.get(level_key(f["check"]), "warn")
    findings = [f for f in findings if f["level"] != "off"]
    findings.sort(key=lambda f: (f["start"] is not None, f["start"] or 0.0))
    counts: Dict[str, int] = {}
    kept: List[Dict[str, Any]] = []
    for f in findings:
        counts[f["check"]] = counts.get(f["check"], 0) + 1
        if counts[f["check"]] <= MAX_PER_CHECK:
            kept.append(f)
    verdict = "fail" if any(f["level"] == "fail" for f in findings) else "warn" if findings else "pass"
    progress(1.0, "เสร็จสิ้น")
    return {
        "report_version": REPORT_VERSION,
        "verdict": verdict,
        "info": info,
        "findings": kept,
        "counts": counts,
        "summary": _summary(findings),
        "video": video_part,
        "audio": {"grouping": st["audio_grouping"], "programs": programs},
        "spec": sp["rows"],
        "window": {"head": head, "tail": tail},
        "elapsed": round(time.time() - t0, 2),
    }


def _summary(findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """สรุปต่อหัวข้อ: จำนวน · ระดับ · ความยาวรวม (เรียง fail ก่อน)"""
    by: Dict[str, Dict[str, Any]] = {}
    for f in findings:
        s = by.setdefault(f["check"], {"check": f["check"], "title": f["title"], "category": f["category"],
                                       "level": f["level"], "count": 0, "total": 0.0})
        s["count"] += 1
        if f["start"] is not None and f["end"] is not None:
            s["total"] = round(s["total"] + (f["end"] - f["start"]), 3)
    order = list(CHECKS)
    return sorted(by.values(), key=lambda s: (s["level"] != "fail", order.index(s["check"])))


def _run_ffmpeg(path, info, progs, st, work, duration, progress, cancel):
    v = info["video"]
    parts: List[str] = []
    maps: List[str] = []
    if v:
        parts.append(f"[0:{v['index']}]{vd.filter_chain(st, v)}[vout]")
        maps.append("vout")
    if progs:
        ap, ao = au.filter_chains(progs, info["audio"], st)
        parts += ap
        maps += ao
    graph_file = os.path.join(work, "graph.txt")
    with open(graph_file, "w", encoding="utf-8") as fh:
        fh.write(";\n".join(parts))
    cmd = [binaries.ffmpeg(), "-nostdin", "-hide_banner", "-v", "error", "-i", path,
           "-/filter_complex", "graph.txt"]
    for m in maps:
        cmd += ["-map", f"[{m}]"]
    if v:
        cmd += ["-fps_mode", "passthrough"]
    cmd += ["-progress", "progress.txt", "-stats_period", "0.5", "-f", "null", "-"]

    collector = vd.VideoCollector(v.get("fps") if v else None, v.get("bit_depth", 8) if v else 8)
    err_lines: List[tuple] = []
    now = {"t": 0.0}

    def on_err(line: str):
        low = line.lower()
        if any(x in low for x in IGNORE_STDERR):
            return
        if len(err_lines) < 20000:
            err_lines.append((now["t"], line))

    p = popen(cmd, cwd=work)
    drain_t = drain(p.stderr, on_err)
    watch_cancel(p, cancel)
    stage = "วิเคราะห์ภาพ + เสียง" if v and progs else "วิเคราะห์ภาพ" if v else "วิเคราะห์เสียง"
    last_report = 0.0
    prog_file = os.path.join(work, "progress.txt")

    def report(t):
        nonlocal last_report
        if time.time() - last_report >= 0.4:
            last_report = time.time()
            progress(min(0.95, (t / duration) * 0.95) if duration else 0.5, stage)

    if v:
        for t, md in iter_frames(p.stdout):
            collector.feed(t, md)
            now["t"] = collector.last_t
            report(collector.last_t)
    else:
        while p.poll() is None:
            if cancel.wait(0.4):
                break
            t = _progress_time(prog_file)
            if t is not None:
                now["t"] = t
                report(t)
        p.stdout.read()
    p.wait()
    drain_t.join(timeout=5)
    if cancel.is_set():
        raise Cancelled()
    if p.returncode != 0:
        noise = ("terminating thread", "task finished", "could not open encoder", "nothing was written",
                 "error reinitializing", "consider inserting")
        real = [ln for _t, ln in err_lines if not any(x in ln.lower() for x in noise)]
        msg = (real or [ln for _t, ln in err_lines] or [f"ffmpeg exit {p.returncode}"])[0].split("] ", 1)[-1]
        if not (v and len(collector.t)):
            raise RuntimeError(f"ถอดรหัสไฟล์ไม่สำเร็จ: {msg}")
    return collector, _group_errors(err_lines, collector.frame_dur() if v else 0.1)


def _progress_time(prog_file: str) -> Optional[float]:
    try:
        with open(prog_file, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 2048))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    vals = [ln.split("=", 1)[1] for ln in tail.splitlines() if ln.startswith("out_time_us=")]
    try:
        return int(vals[-1]) / 1e6 if vals else None
    except ValueError:
        return None


def _group_errors(lines, fd: float) -> List[Dict[str, Any]]:
    """ข้อความ error จาก decoder -> ช่วงเวลา (ข้อความห่างกันไม่เกิน 1 วินาที = ช่วงเดียวกัน)"""
    out: List[Dict[str, Any]] = []
    for t, line in lines:
        low = line.lower()
        if not any(m in low for m in DECODE_MARKERS):
            continue
        msg = line.split("] ", 1)[-1][:160]
        if out and t - out[-1]["end"] <= 1.0:
            out[-1]["end"] = max(out[-1]["end"], t + fd)
            out[-1]["count"] += 1
        else:
            out.append({"start": t, "end": t + fd, "count": 1, "sample": msg})
    return out
