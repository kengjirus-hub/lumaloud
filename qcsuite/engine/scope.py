"""
ขอบเขตการตรวจ — ผู้ใช้เลือกได้ว่าจะตรวจอะไร (แอป Standalone และ Manual ของ Server ใช้ร่วมกัน)

  video          ตรวจภาพ (จอดำ) — ปิด = ไม่ถอดรหัสภาพเลย (เร็วขึ้น)
  audio          ตรวจเสียง — ปิด = ไม่ถอดรหัสเสียง
  audio_tracks   "all" หรือรายการ Audio Track ที่ตรวจ เช่น [1, 2] (A1, A2 = ลำดับ audio stream ของไฟล์)
                 track ที่ไม่ได้เลือกไม่ถูกถอดรหัส
  audio_checks   หัวข้อเสียงที่ตรวจ: loudness / silence / phase / layout
  metadata       ตรวจ Tier 1 Metadata Rule

ใช้งาน: apply(settings, rules_cfg, scope) -> ค่าที่ส่งให้ engine
  - หัวข้อที่ไม่ตรวจ = ตั้งระดับเป็น ignore (ไม่นับเป็นปัญหา ไม่แสดง ไม่ตัด Error Shot)
  - เกณฑ์ของหัวข้อที่ยังตรวจไม่เปลี่ยน (ยังเป็นไปตาม QC Format)
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from qcsuite.engine import qc_rules

AUDIO_CHECKS = {
    # key: (ป้าย, rule ที่อยู่ในกลุ่มนี้, ชนิดของ Error Shot)
    "loudness": ("Loudness / True Peak", ("loudness", "true_peak", "too_loud", "too_low", "mono_clip"),
                 ("TRUE_PEAK", "TOO_LOUD", "TOO_LOW")),
    "silence": ("เสียงเงียบ / Track ว่าง", ("silence", "silent_track", "silent_channel"), ("SILENCE",)),
    "phase": ("Phase / Polarity", ("phase_inverted", "phase_out"), ("PHASE",)),
    "layout": ("จำนวน Track / Channel", ("track_mismatch",), ()),
}
DEFAULT: Dict[str, Any] = {"video": True, "audio": True, "audio_tracks": "all",
                           "audio_checks": list(AUDIO_CHECKS), "metadata": True}
MAX_TRACK = 64


class ScopeError(ValueError):
    pass


def parse_tracks(value: Any) -> Any:
    """"all" / "" / None -> "all" · "1,2" "1-4, 7" [1, 3] -> [1, 2, …] (เรียง ไม่ซ้ำ) · ผิดรูปแบบ = ScopeError"""
    if value in (None, "", "all", "ทั้งหมด"):
        return "all"
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,\s]+", str(value).strip())
    out = set()
    for it in items:
        it = str(it).strip().upper().lstrip("A")
        if not it:
            continue
        m = re.fullmatch(r"(\d+)(?:\s*-\s*A?(\d+))?", it)
        if not m:
            raise ScopeError(f"Audio Track “{it}” ไม่ถูกต้อง — ใส่เป็นเลข เช่น 1,2 หรือ 1-4")
        a, b = int(m[1]), int(m[2] or m[1])
        if b < a:
            raise ScopeError(f"ช่วง Audio Track “{it}” ต้องเรียงจากน้อยไปมาก เช่น {b}-{a}")
        if a < 1 or b > MAX_TRACK:
            raise ScopeError(f"Audio Track ต้องอยู่ในช่วง 1–{MAX_TRACK}")
        out.update(range(a, b + 1))
    if not out:
        raise ScopeError("เลือก Audio Track อย่างน้อย 1 track หรือเลือก “ทุก Track”")
    return sorted(out)


def clean(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """ตรวจ + เติมค่าที่ขาด (ค่าที่ผิดรูปแบบ -> ScopeError)"""
    d = dict(DEFAULT)
    for k in ("video", "audio", "metadata"):
        if k in (data or {}):
            d[k] = bool(data[k])
    if "audio_tracks" in (data or {}):
        d["audio_tracks"] = parse_tracks(data["audio_tracks"])
    if "audio_checks" in (data or {}):
        checks = [c for c in (data["audio_checks"] or []) if c in AUDIO_CHECKS]
        d["audio_checks"] = [c for c in AUDIO_CHECKS if c in checks]
    if d["audio"] and not d["audio_checks"]:
        raise ScopeError("ตรวจเสียงต้องเลือกหัวข้ออย่างน้อย 1 หัวข้อ (หรือปิดการตรวจเสียง)")
    if not (d["video"] or d["audio"] or d["metadata"]):
        raise ScopeError("เลือกอย่างน้อย 1 อย่างที่จะตรวจ (ภาพ / เสียง / Metadata)")
    return d


def is_full(scope: Dict[str, Any]) -> bool:
    return scope == DEFAULT


def apply(settings: Dict[str, Any], rules_cfg: Dict[str, Any],
          scope: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any], List[str], bool]:
    """-> (settings สำหรับ engine, metadata rules, ชนิด Error Shot ที่ตัด, ต้องถอดรหัสภาพ/เสียงหรือไม่)"""
    s, r = dict(settings), dict(rules_cfg)
    off: List[str] = []
    kinds: List[str] = []
    if scope["video"]:
        kinds.append("BLACK")
    else:
        off.append("black")
    audio_on = scope["audio"]
    for key, (_label, rules, shot_kinds) in AUDIO_CHECKS.items():
        if audio_on and key in scope["audio_checks"]:
            kinds += shot_kinds
        else:
            off += rules
    if not (audio_on and "phase" in scope["audio_checks"]):
        s["phase_check_enabled"] = False           # ไม่คำนวณ correlation (เร็วขึ้น)
    if not scope["metadata"]:
        off.append("metadata")
        r["enabled"] = False
    for k in off:
        s[qc_rules.param_key(k)] = "ignore"
    s["_scope_video"] = bool(scope["video"])
    s["_scope_audio_tracks"] = ([] if not audio_on else
                                None if scope["audio_tracks"] == "all" else list(scope["audio_tracks"]))
    decode = bool(scope["video"] or audio_on)
    return s, r, kinds, decode


def describe(scope: Optional[Dict[str, Any]]) -> str:
    """ข้อความสั้นสำหรับผลตรวจ เช่น "ภาพ · เสียง A1, A2 (Loudness / True Peak) · Metadata" """
    if not scope:
        return "ตรวจทั้งหมด"
    parts = []
    if scope.get("video"):
        parts.append("ภาพ")
    if scope.get("audio"):
        tr = scope.get("audio_tracks")
        t = "ทุก Track" if tr == "all" else ", ".join(f"A{n}" for n in tr)
        checks = scope.get("audio_checks") or []
        c = "" if len(checks) == len(AUDIO_CHECKS) else " (" + ", ".join(AUDIO_CHECKS[k][0] for k in checks) + ")"
        parts.append(f"เสียง {t}{c}")
    if scope.get("metadata"):
        parts.append("Metadata")
    return " · ".join(parts)
