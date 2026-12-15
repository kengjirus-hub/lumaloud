"""อ่านผลของฟิลเตอร์ metadata / ametadata (mode=print) ของ ffmpeg

    frame:12   pts:6144    pts_time:0.48
    lavfi.signalstats.YAVG=125.0
    ...
-> (pts_time, {"lavfi.signalstats.YAVG": "125.0", ...}) ทีละเฟรม
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, Iterator, Optional, Tuple


def iter_frames(lines: Iterable[str]) -> Iterator[Tuple[float, Dict[str, str]]]:
    t: Optional[float] = None
    cur: Dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith("frame:"):
            if t is not None:
                yield t, cur
            cur = {}
            t = None
            for part in line.split():
                if part.startswith("pts_time:"):
                    try:
                        t = float(part[9:])
                    except ValueError:
                        t = None
            if t is None:
                t = float("nan")
            continue
        k, sep, v = line.partition("=")
        if sep:
            cur[k] = v
    if t is not None:
        yield t, cur


def read_file(path) -> Iterator[Tuple[float, Dict[str, str]]]:
    try:
        f = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return iter(())
    def gen():
        with f:
            yield from iter_frames(f)
    return gen()


def fnum(v: Optional[str], default: float = float("nan")) -> float:
    """ค่าตัวเลขจาก metadata ('-inf' / 'nan' / ไม่มี -> default)"""
    if v is None:
        return default
    try:
        x = float(v)
    except ValueError:
        return default
    if math.isnan(x):
        return default
    return x
