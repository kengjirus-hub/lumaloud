"""
Phase / Polarity Checker — วัด Phase Correlation ของคู่ channel (L/R) แบบ streaming

Correlation (Pearson, ไม่ลบค่าเฉลี่ย = แบบเดียวกับ phase meter ของ broadcast):
    r = Σ(L·R) / sqrt(Σ(L²) · Σ(R²))      ช่วง -1 … +1
    +1      = เฟสตรงกัน (dual mono)
     0      = ไม่สัมพันธ์กัน (stereo กว้างมาก)
    -1      = เฟสกลับ (Polarity inverted) -> รวมเป็น mono แล้วเสียงหักล้างกันหาย

ผลต่อคู่:
  - correlation ทั้งรายการ (ถ่วงด้วยพลังงานของทุกหน้าต่างที่มีเสียง)
    ≤ phase_invert_threshold  -> polarity_inverted (กลับเฟสทั้ง track — มักต่อสายกลับขั้ว / ตั้ง invert ผิด)
  - ช่วงที่ correlation ต่อหน้าต่าง < phase_out_threshold ต่อเนื่อง ≥ phase_min_duration -> out_of_phase_periods
  - หน้าต่างที่ channel ใด channel หนึ่งเบากว่า phase_min_level_dbfs ไม่ถูกนับ (ค่า correlation ของเสียงเงียบไม่มีความหมาย)

RAM: เก็บเฉพาะ sample ที่ยังไม่ครบหน้าต่าง (≈ วินาที) + ค่า correlation ต่อหน้าต่าง
"""
from __future__ import annotations

import math
import re
from collections import deque
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

MAX_PENDING_SEC = 60.0      # channel หนึ่งมาก่อนอีกข้างเกินนี้ (อีกข้างหมด/หาย) -> ทิ้ง sample เก่า กัน RAM บวม


_SIDE = r"(?:A(\d+)(?:\s*(?:Ch|:|\.)\s*(\d+))?|(\d+))"
_PAIR = re.compile(rf"{_SIDE}\s*[-/]\s*{_SIDE}", re.I)


def _side(m, k: int, streams: Optional[Sequence[Sequence[int]]]) -> Optional[int]:
    """ส่วนหนึ่งของคู่ -> index channel รวม (0-based) · None = ไฟล์นี้ไม่มี (ข้าม)
    "A1Ch2" / "A1:2" = Audio Track 1 ช่อง 2 · "A3" = Audio Track 3 ช่อง 1 · "5" = channel รวมลำดับที่ 5"""
    trk, ch, flat = m.group(k), m.group(k + 1), m.group(k + 2)
    if flat is not None:
        n = int(flat) - 1
        if n < 0:
            raise ValueError("เลข channel เริ่มที่ 1")
        return n if streams is None or n < sum(len(x) for x in streams) else None
    t, c = int(trk) - 1, int(ch or 1) - 1
    if t < 0 or c < 0:
        raise ValueError("เลข Track / Ch เริ่มที่ 1")
    if streams is None:
        return t * 1000 + c                      # ใช้ตอน validate เท่านั้น (ไม่รู้ layout)
    return streams[t][c] if t < len(streams) and c < len(streams[t]) else None


def parse_pairs(spec: str, streams: Optional[Sequence[Sequence[int]]] = None) -> List[Tuple[int, int]]:
    """"A1Ch1-A1Ch2, A2-A3" หรือ "1-2, 3-4" (ลำดับ channel รวม) -> [(index, index)] · ValueError ถ้ารูปแบบผิด
    คู่ที่ไฟล์นี้ไม่มี (track / channel ไม่ถึง) ถูกข้าม"""
    if isinstance(streams, int):                 # รูปแบบเดิม parse_pairs(spec, total)
        streams = [[i] for i in range(streams)] if streams else None
    out = []
    for part in [p.strip() for p in re.split(r"[,;]+", (spec or "").strip())]:
        if not part:
            continue
        m = _PAIR.fullmatch(part.replace(" ", ""))
        if not m:
            raise ValueError(f"รูปแบบคู่ channel ไม่ถูกต้อง: '{part}' (ตัวอย่าง: A1Ch1-A1Ch2, A1-A2 หรือ 1-2)")
        a, b = _side(m, 1, streams), _side(m, 4, streams)
        if a is not None and a == b:
            raise ValueError(f"คู่ channel ซ้ำกัน: '{part}'")
        if a is None or b is None:
            continue
        out.append((a, b))
    return out


def validate_pairs_spec(spec: str) -> None:
    """ใช้ตอนบันทึก Settings: "auto" หรือ "A1Ch1-A1Ch2, A2-A3" / "1-2, 3-4" """
    if str(spec).strip().lower() in ("", "auto"):
        return
    if not parse_pairs(str(spec), None):
        raise ValueError("ต้องเป็น auto หรือคู่ channel เช่น A1Ch1-A1Ch2, A1-A2 หรือ 1-2")


# layout ที่รู้ตำแหน่งลำโพงแน่นอน -> คู่ L/R ตามมาตรฐาน (ข้าม C / LFE)
_KNOWN = {"5.1": [(0, 1), (4, 5)], "5.1(side)": [(0, 1), (4, 5)], "7.1": [(0, 1), (4, 5), (6, 7)],
          "7.1(wide)": [(0, 1), (4, 5), (6, 7)], "7.1(wide-side)": [(0, 1), (4, 5), (6, 7)]}


def auto_pairs(streams: Sequence[Sequence[int]], layouts: Optional[Sequence[str]] = None) -> List[Tuple[int, int]]:
    """จับคู่อัตโนมัติจากโครงสร้าง Audio Track (ค่าใน list = index channel รวมของแต่ละ channel)
    - track หลาย channel ที่ระบุ layout 5.1 / 7.1: L/R, Ls/Rs (, Lb/Rb)
    - track หลาย channel ที่ไม่รู้ layout (เช่น MXF 8 ch "unknown"): จับคู่เรียง Ch1/Ch2, Ch3/Ch4 …
    - mono track เรียงกัน (MXF 1 channel ต่อ track): จับคู่ทีละ 2 ตามลำดับ (A1/A2, A3/A4 …)"""
    pairs: List[Tuple[int, int]] = []
    mono_run: List[int] = []
    layouts = list(layouts or [])

    def flush_mono():
        for i in range(0, len(mono_run) - 1, 2):
            pairs.append((mono_run[i], mono_run[i + 1]))
        mono_run.clear()

    for n, chs in enumerate(streams):
        chs = list(chs)
        if len(chs) == 1:
            mono_run.append(chs[0])
            continue
        flush_mono()
        name = str(layouts[n] if n < len(layouts) else "").lower()
        idx = _KNOWN.get(name) if name in _KNOWN and len(chs) == {"5": 6, "7": 8}[name[0]] else None
        idx = idx or [(i, i + 1) for i in range(0, len(chs) - 1, 2)]
        pairs += [(chs[a], chs[b]) for a, b in idx]
    flush_mono()
    return pairs


def resolve_pairs(spec: str, streams: Sequence[Sequence[int]],
                  layouts: Optional[Sequence[str]] = None) -> Tuple[List[Tuple[int, int]], Optional[str]]:
    """คืน (pairs, warning) — spec ผิดรูปแบบ -> ใช้ auto พร้อมข้อความเตือน"""
    s = str(spec or "auto").strip()
    if s.lower() in ("", "auto"):
        return auto_pairs(streams, layouts), None
    try:
        return parse_pairs(s, streams), None
    except ValueError as e:
        return auto_pairs(streams, layouts), f"{e} — ใช้ auto แทน"


def pair_label(a: str, b: str) -> str:
    """("A1 Ch1", "A1 Ch2") -> "A1 Ch1/Ch2" · ("A1", "A2") -> "A1/A2" """
    ta, tb = a.split(" ")[0], b.split(" ")[0]
    if ta == tb and " " in a and " " in b:
        return f"{a}/{b.split(' ', 1)[1]}"
    return f"{a}/{b}"


def _take(buf: deque, n: int) -> np.ndarray:
    parts, need = [], n
    while need > 0:
        a = buf[0]
        if a.size <= need:
            parts.append(a)
            buf.popleft()
            need -= a.size
        else:
            parts.append(a[:need])
            buf[0] = a[need:]
            need = 0
    return parts[0] if len(parts) == 1 else np.concatenate(parts)


class _Pair:
    def __init__(self, a: int, b: int):
        self.a, self.b = a, b
        self.buf = (deque(), deque())
        self.avail = [0, 0]
        self.dropped = 0
        self.windows: List[Tuple[float, Optional[float]]] = []   # (t_end, corr | None = เบาเกิน/เงียบ)
        self.s_lr = self.s_ll = self.s_rr = 0.0                   # รวมเฉพาะหน้าต่างที่มีเสียง
        self.samples = 0


class PhaseAccumulator:
    def __init__(self, pairs: Sequence[Tuple[int, int]], window_sec: float = 0.4, min_level_dbfs: float = -45.0,
                 labels: Optional[Dict[int, str]] = None):
        self.labels = labels or {}
        self.pairs = [_Pair(a, b) for a, b in pairs]
        self.by_track: Dict[int, List[Tuple[_Pair, int]]] = {}
        for p in self.pairs:
            self.by_track.setdefault(p.a, []).append((p, 0))
            self.by_track.setdefault(p.b, []).append((p, 1))
        self.window_sec = max(0.05, float(window_sec))
        self.min_lin = 10 ** (float(min_level_dbfs) / 20.0)
        self.sr: Optional[int] = None

    @property
    def enabled(self) -> bool:
        return bool(self.pairs)

    def add(self, track: int, arr: np.ndarray, sample_rate: int) -> None:
        targets = self.by_track.get(track)
        if not targets or arr.size == 0:
            return
        if self.sr is None and sample_rate:
            self.sr = int(sample_rate)
        for p, side in targets:
            p.buf[side].append(arr)
            p.avail[side] += arr.size
            self._process(p)

    def _process(self, p: _Pair, final: bool = False) -> None:
        sr = self.sr or 48000
        w = max(16, int(round(self.window_sec * sr)))
        while min(p.avail) >= w or (final and min(p.avail) >= w // 4):
            n = min(w, min(p.avail))
            l = _take(p.buf[0], n).astype(np.float64)
            r = _take(p.buf[1], n).astype(np.float64)
            p.avail[0] -= n
            p.avail[1] -= n
            p.samples += n
            ll, rr, lr = float(l @ l), float(r @ r), float(l @ r)
            t_end = round(p.samples / sr, 3)
            floor = self.min_lin * self.min_lin * n
            if ll < floor or rr < floor:
                p.windows.append((t_end, None))
                continue
            p.windows.append((t_end, max(-1.0, min(1.0, lr / math.sqrt(ll * rr)))))
            p.s_ll += ll
            p.s_rr += rr
            p.s_lr += lr
        # อีกข้างหาย/หมดก่อน -> อย่าเก็บ sample ข้างเดียวไว้ไม่จำกัด
        limit = int(MAX_PENDING_SEC * sr)
        for side in (0, 1):
            while p.avail[side] > limit and p.avail[1 - side] == 0:
                a = p.buf[side].popleft()
                p.avail[side] -= a.size
                p.dropped += a.size

    def finalize(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        inv_thr = float(cfg.get("phase_invert_threshold", -0.5))
        out_thr = float(cfg.get("phase_out_threshold", -0.3))
        min_dur = float(cfg.get("phase_min_duration", 1.0))
        res = []
        for p in self.pairs:
            self._process(p, final=True)
            active = [c for _, c in p.windows if c is not None]
            corr = p.s_lr / math.sqrt(p.s_ll * p.s_rr) if p.s_ll > 0 and p.s_rr > 0 else None
            inverted = corr is not None and corr <= inv_thr
            periods = [] if inverted else self._runs(p.windows, out_thr, min_dur)
            if corr is None:
                status = "no_signal"
            elif inverted:
                status = "inverted"
            elif periods:
                status = "out_of_phase"
            elif corr >= 0.98:
                status = "mono"        # dual mono / เสียงเหมือนกันทั้งสองข้าง (ปกติ)
            else:
                status = "normal"
            res.append({
                "pair": [p.a + 1, p.b + 1],
                "label": pair_label(self.labels.get(p.a, f"Ch{p.a + 1}"), self.labels.get(p.b, f"Ch{p.b + 1}")),
                "where": [self.labels.get(p.a, f"Ch{p.a + 1}"), self.labels.get(p.b, f"Ch{p.b + 1}")],
                "correlation": None if corr is None else round(corr, 3),
                "min_correlation": round(min(active), 3) if active else None,
                "active_ratio": round(len(active) / len(p.windows), 3) if p.windows else 0.0,
                "status": status,
                "polarity_inverted": inverted,
                "out_of_phase_periods": periods,
                "timeline": self._timeline(p.windows),
            })
        return {"enabled": True, "window_sec": self.window_sec, "invert_threshold": inv_thr,
                "out_threshold": out_thr, "min_duration": min_dur, "pairs": res}

    def _runs(self, windows, thr: float, min_dur: float) -> List[Dict[str, Any]]:
        out, cur = [], None
        step = self.window_sec
        for t, c in windows:
            if c is not None and c < thr:
                if cur is None:
                    cur = {"start": round(max(0.0, t - step), 3), "end": t, "min_correlation": c}
                cur["end"] = t
                cur["min_correlation"] = min(cur["min_correlation"], c)
            elif cur is not None:
                out.append(cur)
                cur = None
        if cur is not None:
            out.append(cur)
        res = []
        for r in out:
            d = round(r["end"] - r["start"], 3)
            if d >= min_dur - 1e-6:
                res.append({"start": r["start"], "end": r["end"], "duration": d,
                            "min_correlation": round(r["min_correlation"], 3)})
        return res

    @staticmethod
    def _timeline(windows, max_points: int = 600) -> Dict[str, List[Any]]:
        """ลดจำนวนจุด: เก็บค่าต่ำสุดของแต่ละช่วง (เห็นจุดที่เฟสกลับชัด)"""
        n = len(windows)
        if not n:
            return {"t": [], "c": []}
        step = max(1, math.ceil(n / max_points))
        t, c = [], []
        for i in range(0, n, step):
            chunk = windows[i:i + step]
            vals = [x for _, x in chunk if x is not None]
            t.append(chunk[-1][0])
            c.append(round(min(vals), 2) if vals else None)
        return {"t": t, "c": c}
