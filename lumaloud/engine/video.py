"""
วิเคราะห์สัญญาณภาพ — ถอดรหัสทุกเฟรมด้วย ffmpeg 1 รอบ แล้วอ่านค่าต่อเฟรมจากฟิลเตอร์
  signalstats  : ความสว่าง (YAVG/YMIN/YMAX), ความต่างจากเฟรมก่อน (YDIF), พิกเซลนอกช่วง 16–235 / 16–240 (BRNG),
                 temporal outlier (TOUT = ภาพแตก / noise / dropout)
  blackdetect  : จอดำ (สัดส่วนพิกเซลดำต่อภาพ)
  freezedetect : ภาพค้าง
  timestamp    : เฟรมหาย / เวลากระโดด / ย้อนกลับ
  idet (แยก)   : ตรวจ field order จริงเทียบกับที่ไฟล์ประกาศ (สุ่มช่วงกลางไฟล์ 300 เฟรม)
ผลที่ได้: เหตุการณ์ที่พบ (findings) + ค่าที่วัดได้ (summary) + timeline สำหรับวาดกราฟ
"""
from __future__ import annotations

import statistics
import subprocess
from array import array
from typing import Any, Dict, List, Optional, Tuple

from . import binaries
from .checks import clip_window, finding, overlaps, runs
from .framelog import fnum, iter_frames
from .proc import NO_WINDOW

SS = "lavfi.signalstats."
BRNG_PCT = 1.0          # นับช่วงที่พิกเซลนอกช่วง legal เกิน 1% ของภาพ …
BRNG_MIN_SEC = 0.2      # … ต่อเนื่องอย่างน้อย 0.2 วินาที (ใช้ใน compat.py)


def filter_chain(settings: Dict[str, Any], video: Dict[str, Any]) -> str:
    """ฟิลเตอร์ภาพ (ต่อจาก [0:<index>]) — ผลต่อเฟรมพิมพ์ออก stdout"""
    scale = settings.get("analysis_scale", "half")
    pre = ""
    if scale == "half" and video.get("width", 0) > 1280:
        pre = "scale=trunc(iw/4)*2:ih:flags=area,"           # ลดแนวนอนอย่างเดียว (ไม่ผสม field ของภาพ interlace)
    elif scale == "quarter" and video.get("width", 0) > 640:
        pre = "scale=trunc(iw/8)*2:trunc(ih/4)*2:flags=area,"
    pix_th = max(0.0, min(1.0, float(settings["black_pixel_threshold"])))
    pic_th = max(0.0, min(1.0, float(settings["black_picture_ratio"])))
    freeze_d = max(0.04, float(settings["freeze_min_duration"]))
    return (f"{pre}signalstats=stat=tout+brng,"
            f"blackdetect=d=0:pic_th={pic_th:.4f}:pix_th={pix_th:.4f},"
            f"freezedetect=n={float(settings['freeze_noise_db']):.1f}dB:d={freeze_d:.3f},"
            r"metadata=mode=print:file='pipe\:1'")


class VideoCollector:
    """รับค่าต่อเฟรมทีละเฟรม (stream) — เก็บเฉพาะค่าที่ต้องใช้เป็น array เล็กๆ"""

    def __init__(self, fps: Optional[float], bit_depth: int = 8):
        self.fps = fps
        self.t = array("d")
        self.yavg = array("f")
        self.ymin = array("f")
        self.ymax = array("f")
        self.ydif = array("f")
        self.brng = array("f")
        self.tout = array("f")
        self.bitdepth = int(bit_depth or 8)      # จาก pix_fmt (YBITDEPTH ของ signalstats = จำนวนบิตที่ใช้จริง ไม่ใช่ของ format)
        self.black: List[Tuple[float, Optional[float]]] = []
        self.freeze: List[Tuple[float, Optional[float]]] = []
        self.backwards: List[float] = []
        self.last_t = 0.0
        self._fd: Optional[float] = None

    def feed(self, t: float, md: Dict[str, str]) -> None:
        if t != t:            # nan
            t = self.t[-1] + (1 / self.fps if self.fps else 0.04) if self.t else 0.0
        if self.t and t <= self.t[-1]:
            self.backwards.append(t)
            if t < self.t[-1]:
                return
        if SS + "YAVG" in md:
            self.t.append(t)
            self.yavg.append(fnum(md.get(SS + "YAVG"), 0.0))
            self.ymin.append(fnum(md.get(SS + "YMIN"), 0.0))
            self.ymax.append(fnum(md.get(SS + "YMAX"), 0.0))
            self.ydif.append(fnum(md.get(SS + "YDIF"), 0.0))
            self.brng.append(fnum(md.get(SS + "BRNG"), 0.0))
            self.tout.append(fnum(md.get(SS + "TOUT"), 0.0))
        self.last_t = t
        if "lavfi.black_start" in md:
            self.black.append((fnum(md["lavfi.black_start"], t), None))
        if "lavfi.black_end" in md and self.black and self.black[-1][1] is None:
            self.black[-1] = (self.black[-1][0], fnum(md["lavfi.black_end"], t))
        if "lavfi.freezedetect.freeze_start" in md:
            self.freeze.append((fnum(md["lavfi.freezedetect.freeze_start"], t), None))
        if "lavfi.freezedetect.freeze_end" in md and self.freeze and self.freeze[-1][1] is None:
            self.freeze[-1] = (self.freeze[-1][0], fnum(md["lavfi.freezedetect.freeze_end"], t))

    # ------------------------------------------------------------------ helpers
    def frame_dur(self) -> float:
        """ระยะห่างของเฟรมจาก timestamp จริง (median) — ไม่มีข้อมูลพอ = ใช้ frame rate ที่ไฟล์ประกาศ"""
        if self._fd is None and len(self.t) > 10:
            d = [b - a for a, b in zip(self.t[:5000], self.t[1:5001]) if b > a]
            if d:
                self._fd = statistics.median(d)
        if self._fd:
            return self._fd
        return 1.0 / self.fps if self.fps else 0.04

    def _scale(self) -> float:
        return float(1 << max(0, self.bitdepth - 8))

    def luma_norm(self, v: float) -> float:
        """ค่า Y (ตาม bit depth) -> 0..1 ของช่วง legal 16–235"""
        s = self._scale()
        return (v / s - 16.0) / 219.0

    # ------------------------------------------------------------------ analysis
    def finalize(self, st: Dict[str, Any], duration: float, window: Tuple[float, float],
                 enabled) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
        fd = self.frame_dur()
        n = len(self.t)
        end_t = (self.t[-1] + fd) if n else duration
        lo, hi = window
        out: List[Dict[str, Any]] = []
        black_spans: List[Tuple[float, float]] = []
        freeze_spans: List[Tuple[float, float]] = []

        # ---- จอดำ
        black_total = 0.0
        for s, e in self.black:
            e = end_t if e is None else e
            black_spans.append((s, e))
            black_total += max(0.0, e - s)
            w = clip_window(s, e, lo, hi)
            if w and w[1] - w[0] >= st["black_min_duration"] - 1e-6 and enabled("black"):
                out.append(finding("black", w[0], w[1], f"จอดำ {w[1] - w[0]:.2f} วินาที", value=round(w[1] - w[0], 3)))

        # ---- ภาพค้าง (ไม่นับช่วงที่เป็นจอดำอยู่แล้ว)
        freeze_total = 0.0
        for s, e in self.freeze:
            e = end_t if e is None else e
            freeze_spans.append((s, e))
            if st["freeze_ignore_black"] and overlaps((s, e), black_spans, 0.5):
                continue
            freeze_total += max(0.0, e - s)
            w = clip_window(s, e, lo, hi)
            if w and w[1] - w[0] >= st["freeze_min_duration"] - 1e-6 and enabled("freeze"):
                out.append(finding("freeze", w[0], w[1], f"ภาพค้าง {w[1] - w[0]:.2f} วินาที", value=round(w[1] - w[0], 3)))

        # ---- เฟรมหาย / timestamp
        gaps = 0
        if enabled("frame_gap") and n > 1:
            tol = max(1.05, float(st["frame_gap_tolerance"])) * fd
            for i in range(1, n):
                d = self.t[i] - self.t[i - 1]
                if d > tol:
                    missing = max(1, int(round(d / fd)) - 1)
                    gaps += missing
                    if lo <= self.t[i - 1] <= hi:
                        out.append(finding("frame_gap", self.t[i - 1] + fd, self.t[i],
                                           f"เวลาเฟรมกระโดด {d * 1000:.0f} ms (หายประมาณ {missing} เฟรม)", value=missing))
            for t in self.backwards[:50]:
                if lo <= t <= hi:
                    out.append(finding("frame_gap", t, t + fd, "เวลาเฟรมซ้ำ / ย้อนกลับ (timestamp ไม่เรียงลำดับ)"))

        # ---- ภาพกะพริบถี่ (คำนวณก่อน: ช่วงกะพริบไม่นับเป็นเฟรมกระตุก)
        flash_spans = self._flash(st, fd, out, lo, hi, enabled("flash")) if n else []

        # ---- เฟรมกระตุก (เฟรมซ้ำสั้นๆ ระหว่างภาพที่เคลื่อนไหว) + จังหวะเฟรมซ้ำ (pulldown)
        stutter_n, cadence = self._stutter(st, fd, black_spans + freeze_spans + flash_spans, out, lo, hi, enabled)

        # ---- พิกเซลนอกช่วง legal (ค่าที่วัดได้ · เทียบมาตรฐานใน compat.py)
        brng_frames, brng_spans, brng_over = 0, 0, 0.0
        if n:
            flags = [b > BRNG_PCT / 100.0 for b in self.brng]
            brng_frames = sum(flags)
            for s, e, _i0, _i1 in runs(self.t, flags, fd, max_gap=fd):
                w = clip_window(s, e, lo, hi)
                if w and w[1] - w[0] >= BRNG_MIN_SEC - 1e-6:
                    brng_spans += 1
                    brng_over += w[1] - w[0]

        # ---- ภาพแตก / noise (temporal outlier)
        gthr = float(st["glitch_threshold_pct"]) / 100.0
        if enabled("glitch") and n:
            flags = [x > gthr for x in self.tout]
            for s, e, i0, i1 in runs(self.t, flags, fd):
                if i1 - i0 + 1 < int(st["glitch_min_frames"]):
                    continue
                w = clip_window(s, e, lo, hi)
                if w:
                    peak = max(self.tout[i0:i1 + 1]) * 100
                    out.append(finding("glitch", w[0], w[1], f"{i1 - i0 + 1} เฟรม · outlier สูงสุด {peak:.2f}%",
                                       value=round(peak, 3)))

        luma = [self.luma_norm(v) for v in self.yavg]
        summary = {
            "frames": n, "fps_measured": round(1.0 / fd, 3) if fd else None, "bit_depth": self.bitdepth,
            "luma_min": round(min(self.ymin), 1) if n else None, "luma_max": round(max(self.ymax), 1) if n else None,
            "luma_avg_pct": round(statistics.fmean(luma) * 100, 1) if n else None,
            "black_total": round(black_total, 3), "freeze_total": round(freeze_total, 3),
            "dropped_frames": gaps, "stutter_events": stutter_n, "cadence": cadence,
            "brng_frames": brng_frames, "brng_spans": brng_spans, "brng_over_sec": round(brng_over, 3),
            "brng_max_pct": round(max(self.brng) * 100, 2) if n else None,
            "tout_max_pct": round(max(self.tout) * 100, 3) if n else None, "flash_events": len(flash_spans),
        }
        return out, summary, self._timeline(luma, duration or end_t)

    def _stutter(self, st, fd, skip_spans, out, lo, hi, enabled) -> Tuple[int, Optional[Dict[str, Any]]]:
        n = len(self.t)
        if n < 15 or not (enabled("stutter") or enabled("cadence")):
            return 0, None
        k = 1.0 / self._scale()
        yd = [v * k for v in self.ydif]
        ratio = float(st["stutter_sensitivity"])
        motion_min = float(st["stutter_motion_min"])
        maxf = int(st["stutter_max_frames"])
        dup = [False] * n
        motion = 0
        r = 6
        for i in range(1, n):
            a, b = max(1, i - r), min(n, i + r + 1)
            local = sorted(yd[a:b])
            med = local[len(local) // 2]
            if med >= motion_min:
                motion += 1
                if yd[i] <= ratio * med:
                    dup[i] = True
        groups = []        # (i_first, i_last)
        i = 1
        while i < n:
            if dup[i]:
                j = i
                while j + 1 < n and dup[j + 1]:
                    j += 1
                groups.append((i, j))
                i = j + 1
            else:
                i += 1
        short = [g for g in groups if g[1] - g[0] + 1 <= maxf]
        # จังหวะเฟรมซ้ำสม่ำเสมอ = pulldown / แปลง frame rate (ไม่ใช่กระตุกแบบสุ่ม)
        cadence = None
        period = None
        if motion > 50 and len(short) >= 10:
            starts = [g[0] for g in short]
            diffs = [b - a for a, b in zip(starts, starts[1:])]
            mode = max(set(diffs), key=diffs.count)
            share = diffs.count(mode) / len(diffs)
            rate = sum(g[1] - g[0] + 1 for g in short) / motion
            if share >= 0.6 and rate >= 0.05 and mode <= 12:
                period = mode
                cadence = {"period": mode, "share": round(share, 2), "dup_rate_pct": round(rate * 100, 1)}
                if enabled("cadence"):
                    out.append(finding("cadence", None, None,
                                       f"มีเฟรมซ้ำ 1 ใน {mode} เฟรมสม่ำเสมอ ({rate * 100:.0f}% ของช่วงที่ภาพเคลื่อนไหว)"
                                       " — มักเกิดจาก pulldown หรือแปลง frame rate", value=mode))
        count = 0
        prev_start = None
        for a, b in short:
            regular = period is not None and prev_start is not None and abs((a - prev_start) - period) <= 1
            prev_start = a
            if regular:
                continue
            s, e = self.t[a], self.t[b] + fd
            if overlaps((s, e), skip_spans, 0.01):
                continue
            w = clip_window(s, e, lo, hi)
            if not w:
                continue
            count += 1
            if enabled("stutter"):
                nf = b - a + 1
                out.append(finding("stutter", w[0], w[1], f"เฟรมซ้ำ {nf} เฟรมกลางภาพที่กำลังเคลื่อนไหว", value=nf))
        return count, cadence

    def _flash(self, st, fd, out, lo, hi, report: bool) -> List[Tuple[float, float]]:
        """นับการเปลี่ยนความสว่างกลับไปกลับมา (≥ delta) — เกินกี่ครั้งต่อวินาที = กะพริบถี่ (แนวทาง ITU-R BT.1702)"""
        delta = float(st["flash_luma_delta_pct"]) / 100.0
        limit = int(st["flash_max_per_sec"])
        trans: List[float] = []
        hi_ext = lo_ext = self.luma_norm(self.yavg[0])     # ค่าสว่างสุด / มืดสุดนับจากการเปลี่ยนครั้งล่าสุด
        direction = 0
        for t, v in zip(self.t, self.yavg):
            l = self.luma_norm(v)
            hi_ext, lo_ext = max(hi_ext, l), min(lo_ext, l)
            if direction >= 0 and hi_ext - l >= delta:
                trans.append(t)
                direction, hi_ext, lo_ext = -1, l, l
            elif direction <= 0 and l - lo_ext >= delta:
                trans.append(t)
                direction, hi_ext, lo_ext = 1, l, l
        # flash = การเปลี่ยน 2 ครั้งที่สวนทางกัน · เกิน limit flash ใน 1 วินาที = เกินเกณฑ์
        need = 2 * limit + 1
        bad: List[Tuple[float, float]] = []
        j = 0
        for i in range(len(trans)):
            while trans[i] - trans[j] > 1.0:
                j += 1
            if i - j + 1 >= need:
                s, e = trans[j], trans[i] + fd
                if bad and s <= bad[-1][1]:
                    bad[-1] = (bad[-1][0], e)
                else:
                    bad.append((s, e))
        for s, e in bad:
            w = clip_window(s, e, lo, hi)
            if w and report:
                cnt = sum(1 for t in trans if w[0] <= t <= w[1])
                out.append(finding("flash", w[0], w[1],
                                   f"ความสว่างเปลี่ยนกลับไปกลับมา {cnt} ครั้ง (เกิน {limit} flash ต่อวินาที)", value=cnt))
        return bad

    def _timeline(self, luma: List[float], duration: float, points: int = 1200) -> Dict[str, Any]:
        n = len(self.t)
        if not n:
            return {}
        step = max(self.frame_dur(), (duration or self.t[-1]) / points)
        buckets: Dict[int, List[int]] = {}
        for i, t in enumerate(self.t):
            buckets.setdefault(int(t / step), []).append(i)
        keys = sorted(buckets)
        k = 1.0 / self._scale()
        return {
            "step": round(step, 4),
            "t": [round(b * step, 3) for b in keys],
            "luma": [round(statistics.fmean(luma[i] for i in buckets[b]) * 100, 1) for b in keys],
            "motion": [round(max(self.ydif[i] for i in buckets[b]) * k, 2) for b in keys],
            "brng": [round(max(self.brng[i] for i in buckets[b]) * 100, 2) for b in keys],
        }


def detect_field_order(path: str, video: Dict[str, Any], duration: float, cancel=None) -> Optional[Dict[str, Any]]:
    """idet 300 เฟรมจากช่วง 30% ของไฟล์ -> {"detected": tff|bff|progressive|unknown, "counts": {...}}"""
    start = max(0.0, duration * 0.3) if duration > 30 else 0.0
    cmd = [binaries.ffmpeg(), "-nostdin", "-hide_banner", "-v", "error", "-ss", f"{start:.2f}", "-i", path,
           "-map", f"0:{video['index']}", "-frames:v", "300",
           "-vf", r"idet,metadata=mode=print:file='pipe\:1'", "-f", "null", "-"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL,
                           encoding="utf-8", errors="replace", **NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError):
        return None
    last: Dict[str, str] = {}
    for _t, md in iter_frames(p.stdout.splitlines()):
        if "lavfi.idet.multiple.tff" in md:
            last = md
    if not last:
        return None
    c = {k: fnum(last.get(f"lavfi.idet.multiple.{k}"), 0.0) for k in ("tff", "bff", "progressive", "undetermined")}
    total = sum(c.values()) or 1.0
    inter = c["tff"] + c["bff"]
    if c["progressive"] / total >= 0.6:
        detected = "progressive"
    elif inter / total >= 0.75 and max(c["tff"], c["bff"]) >= 3 * max(1.0, min(c["tff"], c["bff"])):
        detected = "tff" if c["tff"] > c["bff"] else "bff"      # ต้องชัดเจน (ภาพเคลื่อนไหวเร็วทำให้ idet สับสนได้)
    else:
        detected = "unknown"
    return {"detected": detected, "counts": {k: int(v) for k, v in c.items()}}


def field_order_finding(declared: str, info: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """field order ที่ไฟล์ประกาศ vs ที่ตรวจพบจริง · ไฟล์ interlace ที่เนื้อหาเป็น progressive (PsF) ถือว่าปกติ"""
    if not info or info["detected"] == "unknown":
        return None
    det = info["detected"]
    names = {"tff": "Top field first", "bff": "Bottom field first", "progressive": "Progressive", "unknown": "ไม่ระบุ"}
    if declared in ("tff", "bff") and det in ("tff", "bff") and det != declared:
        return finding("field_order", None, None,
                       f"ไฟล์ระบุ {names[declared]} แต่ภาพจริงเป็น {names[det]} (ภาพจะสั่น/กระตุกเมื่อเล่นแบบ interlace)")
    if declared == "progressive" and det in ("tff", "bff"):
        return finding("field_order", None, None,
                       f"ไฟล์ระบุ Progressive แต่ภาพจริงเป็น interlace ({names[det]}) — จะเห็นเส้นหวี (combing)")
    if declared == "unknown" and det in ("tff", "bff"):
        return finding("field_order", None, None, f"ไฟล์ไม่ระบุ field order แต่ภาพจริงเป็น {names[det]}")
    return None
