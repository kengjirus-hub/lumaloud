"""หัวข้อตรวจทั้งหมด + ตัวช่วยสร้างรายการที่พบ (finding)

finding = {check, category, title, level, start, end, where, detail, value}
  level  : fail (ไม่ผ่าน) · warn (เตือน) — ตั้งได้ต่อหัวข้อใน Settings (off = ไม่ตรวจ / ไม่นับ)
  start / end : วินาทีจากต้นไฟล์ (None = ทั้งไฟล์)
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

# key -> (หมวด, ชื่อที่แสดง)
CHECKS: Dict[str, Tuple[str, str]] = {
    "black": ("video", "จอดำ (Black)"),
    "freeze": ("video", "ภาพค้าง (Freeze)"),
    "stutter": ("video", "เฟรมกระตุก (เฟรมซ้ำ)"),
    "cadence": ("video", "เฟรมซ้ำเป็นจังหวะ (Cadence / Pulldown)"),
    "frame_gap": ("video", "เฟรมหาย (Timestamp gap)"),
    "brng": ("video", "สัญญาณเกินช่วง Broadcast"),
    "flash": ("video", "ภาพกะพริบถี่ (Flash)"),
    "glitch": ("video", "ภาพแตก / Noise"),
    "field_order": ("video", "Field order ไม่ตรง"),
    "integrated": ("audio", "Integrated Loudness"),
    "true_peak": ("audio", "True Peak เกิน"),
    "short_term": ("audio", "Short-term เกิน"),
    "momentary": ("audio", "Momentary เกิน"),
    "lra": ("audio", "Loudness Range (LRA)"),
    "silence": ("audio", "เสียงเงียบ"),
    "silent_program": ("audio", "ทั้ง Track ไม่มีเสียง"),
    "silent_channel": ("audio", "Channel ไม่มีเสียง"),
    "dropout": ("audio", "เสียงขาด (Dropout)"),
    "clipping": ("audio", "เสียงแตก (Clipping)"),
    "phase": ("audio", "เฟสกลับ (Out of phase)"),
    "dc_offset": ("audio", "DC Offset"),
    "decode_error": ("file", "ถอดรหัสผิดพลาด (ไฟล์เสีย)"),
    "duration_mismatch": ("file", "ความยาวภาพ/เสียงไม่เท่ากัน"),
    "spec": ("file", "สเปกไฟล์ไม่ตรง"),
}

LEVELS = ("fail", "warn", "off")
MAX_PER_CHECK = 300          # เก็บรายการต่อหัวข้อสูงสุดเท่านี้ (นับจำนวนจริงไว้ใน summary)


def level_key(check: str) -> str:
    return f"{check}_level"


def finding(check: str, start: Optional[float] = None, end: Optional[float] = None, detail: str = "",
            where: str = "", value: Any = None) -> Dict[str, Any]:
    cat, title = CHECKS[check]
    return {"check": check, "category": cat, "title": title, "level": None,
            "start": None if start is None else round(float(start), 3),
            "end": None if end is None else round(float(end), 3),
            "where": where, "detail": detail, "value": value}


def runs(times: List[float], flags: Iterable[bool], step: float, max_gap: float = 0.0) -> List[Tuple[float, float, int, int]]:
    """ช่วงต่อเนื่องที่ flag เป็นจริง -> [(start, end, i_first, i_last)] · end = เวลาของตัวสุดท้าย + step
    max_gap = ยอมให้ขาดช่วงได้ไม่เกินกี่วินาทีโดยยังนับเป็นช่วงเดียวกัน"""
    out: List[Tuple[float, float, int, int]] = []
    cur = None
    for i, (t, f) in enumerate(zip(times, flags)):
        if not f:
            continue
        if cur is not None and t - cur[1] <= max_gap + step * 0.5:
            cur[1] = t + step
            cur[3] = i
        else:
            if cur is not None:
                out.append(tuple(cur))
            cur = [t, t + step, i, i]
    if cur is not None:
        out.append(tuple(cur))
    return out


def clip_window(start: float, end: float, lo: float, hi: float) -> Optional[Tuple[float, float]]:
    """ตัดช่วงให้อยู่ใน [lo, hi] (ไม่นับช่วงต้น/ท้ายไฟล์) — หลุดทั้งช่วง = None"""
    s, e = max(start, lo), min(end, hi)
    return (s, e) if e > s else None


def overlaps(a: Tuple[float, float], spans: List[Tuple[float, float]], ratio: float = 0.5) -> bool:
    """ช่วง a ซ้อนกับช่วงใดใน spans เกิน ratio ของความยาว a หรือไม่"""
    la = max(1e-6, a[1] - a[0])
    for s, e in spans:
        ov = min(a[1], e) - max(a[0], s)
        if ov > 0 and ov / la >= ratio:
            return True
    return False


def tc(sec: Optional[float], fps: Optional[float] = None) -> str:
    """วินาที -> HH:MM:SS:FF (มี fps) หรือ HH:MM:SS.mmm"""
    if sec is None:
        return "-"
    sec = max(0.0, float(sec))
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    if fps:
        f = int(round((sec - int(sec)) * fps))
        if f >= round(fps):
            f = int(round(fps)) - 1
        return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"
    return f"{h:02d}:{m:02d}:{s:02d}.{int(round((sec - int(sec)) * 1000)):03d}"
