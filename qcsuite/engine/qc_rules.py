"""
Pass/Fail Rules — กำหนดความรุนแรงของผลตรวจแต่ละหัวข้อ (ที่เดียวที่ตัดสิน Verdict)

ระดับของแต่ละหัวข้อ (ตั้งได้ที่ Settings → "กฎตัดสิน Pass / Fail"):
  fail   = Focus Value: ถ้าพบ -> ไฟล์ FAILED ทันที
  warn   = แจ้งเตือนใน Monitoring (WARNING) แต่ไฟล์ยังถือว่าผ่าน
  ignore = ไม่นำมาตัดสิน / ไม่แสดงเป็นปัญหา (ยังวัดค่าและเก็บในรายงานตามปกติ)

พารามิเตอร์ใน registry = "rule_<key>" (scope qc -> snapshot ไปกับแต่ละงาน และบันทึกใน settings_used ของรายงาน)
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

LEVELS = ("fail", "warn", "ignore")
PREFIX = "rule_"

# key, ป้าย, ค่าเริ่มต้น (= พฤติกรรมเดิมของระบบ), คำอธิบาย
RULES: List[Tuple[str, str, str, str]] = [
    ("black", "จอดำ (Black Frames)", "fail", "พบจอดำยาวเกินระยะเวลาขั้นต่ำ"),
    ("loudness", "Integrated Loudness นอกเป้า", "fail", "Integrated LUFS ไม่อยู่ในช่วง เป้า ± Tolerance"),
    ("true_peak", "True Peak เกิน", "fail", "True Peak สูงกว่า Max True Peak"),
    ("mono_clip", "Mono Sum Clipping", "fail",
     "รวมทุก Track เป็น mono แล้ว peak ≥ 0 dBFS (บวกตรงๆ ไม่ลดระดับ — ไฟล์หลาย track ที่เสียงซ้ำกันอาจโดนบ่อย)"),
    ("silent_track", "Audio Track ไม่มีเสียง", "fail",
     "มี Audio Track ที่ทุก channel เงียบ (ต่ำกว่า -70 LUFS ตลอดรายการ) — เช่น MXF mono track A3 ว่างทั้งเส้น"),
    ("silent_channel", "Channel ว่างใน Audio Track", "fail",
     "บาง channel ใน Audio Track ที่ยังมีเสียงเงียบตลอดรายการ — เช่น 1 track 8 ch ใช้จริงแค่ Ch 1–2 (Ch 3–8 ว่าง)"),
    ("track_mismatch", "จำนวน Audio Track / Channel ไม่ตรง", "fail",
     "จำนวน Audio Track หรือ Channel รวม ไม่ตรงกับ “จำนวน Audio Track / Channel ที่ต้องมี”"),
    ("too_loud", "ดังเกิน (Short-term / Momentary)", "warn", "มีช่วงที่ Short-term หรือ Momentary ดังเกินเกณฑ์"),
    ("too_low", "เบาเกิน (Short-term)", "warn", "มีช่วงที่ Short-term เบากว่าเกณฑ์ (แต่ยังไม่เงียบ)"),
    ("silence", "ช่วงเสียงเงียบ", "warn", "มีช่วงเงียบยาวเกินระยะเวลาขั้นต่ำ (ใน track ที่มีเสียง)"),
    ("phase_inverted", "Polarity กลับเฟส (Inverted)", "fail",
     "คู่ channel มี Phase Correlation ทั้งรายการ ≤ เกณฑ์ Inverted (ขั้วกลับ — รวม mono แล้วเสียงหาย)"),
    ("phase_out", "ช่วงเฟสกลับ (Out of Phase)", "warn",
     "มีช่วงที่ Phase Correlation ต่ำกว่าเกณฑ์ต่อเนื่องเกินระยะเวลาขั้นต่ำ"),
    ("metadata", "นโยบาย Tier 1: เมื่อ Metadata Rule ระดับ Fail ไม่ผ่าน", "fail",
     "fail = หยุดตรวจทันที ไฟล์ไม่ผ่าน (ไม่ถอดรหัสภาพ/เสียง) · warn = เตือน แล้วตรวจ Tier 2 ต่อ · "
     "ignore = ไม่นำมาตัดสิน แล้วตรวจ Tier 2 ต่อ — Rule ระดับ Warning เป็นเตือนเสมอ เว้นแต่ตั้งนโยบายเป็น ignore"),
]
RULE_KEYS = [r[0] for r in RULES]
DEFAULTS: Dict[str, str] = {r[0]: r[2] for r in RULES}
LABELS: Dict[str, str] = {r[0]: r[1] for r in RULES}


def param_key(rule: str) -> str:
    return PREFIX + rule


def rules_from(cfg: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """ระดับของทุกหัวข้อจาก settings (ค่าที่ไม่มี/ไม่ถูกต้อง -> ค่าเริ่มต้น เช่น รายงานเก่าก่อนมีฟีเจอร์นี้)"""
    cfg = cfg or {}
    out = {}
    for k in RULE_KEYS:
        v = cfg.get(param_key(k))
        out[k] = v if v in LEVELS else DEFAULTS[k]
    return out


def detected(summary: Dict[str, Any]) -> Dict[str, bool]:
    """หัวข้อที่พบปัญหาจาก summary_status (ไม่รวม metadata)"""
    s = summary or {}
    return {
        "black": bool(s.get("has_black_frames")),
        "loudness": bool(s.get("has_loudness_out_of_spec")),
        "true_peak": bool(s.get("has_true_peak_over")),
        "mono_clip": bool(s.get("mono_sum_would_clip")),
        "silent_track": bool(s.get("silent_tracks")),
        "silent_channel": bool(s.get("silent_channels")),
        "track_mismatch": bool(s.get("has_audio_track_mismatch")),
        "too_loud": bool(s.get("has_high_volume_alert")),
        "too_low": bool(s.get("has_low_volume_alert")),
        "silence": bool(s.get("has_silence")),
        "phase_inverted": bool(s.get("has_phase_inverted")),
        "phase_out": bool(s.get("has_out_of_phase")),
    }


def metadata_stops_qc(mc: Optional[Dict[str, Any]], rules: Dict[str, str]) -> bool:
    """Metadata error หยุดการตรวจภาพ/เสียงหรือไม่ (เฉพาะเมื่อ rule metadata = fail)"""
    return bool(mc and mc.get("enabled") and not mc.get("passed", True) and rules["metadata"] == "fail")


def findings(summary: Dict[str, Any], mc: Optional[Dict[str, Any]] = None) -> List[str]:
    """key ของทุกหัวข้อที่พบปัญหา (Tier 2 จาก summary_status + Tier 1 จาก metadata_check)"""
    keys = [k for k, hit in detected(summary).items() if hit]
    if mc and mc.get("enabled", True):
        if mc.get("errors") or not mc.get("passed", True):
            keys.append("metadata")
        if mc.get("warnings"):
            keys.append("metadata_warning")
    return keys


def _level(key: str, rules: Dict[str, str]) -> str:
    if key == "metadata_warning":      # rule ระดับ warning ของ Metadata = เตือนเสมอ เว้นแต่ปิดทั้ง Tier 1 (ignore)
        return "ignore" if rules.get("metadata") == "ignore" else "warn"
    if key == "silent_channel" and key not in rules and "silent_track" in rules:
        return rules["silent_track"]   # รายงานก่อนแยก channel/stream: เดิมตัดสินด้วยกฎ silent_track
    return rules.get(key, DEFAULTS.get(key, "fail"))


def evaluate(summary: Dict[str, Any], rules: Dict[str, str],
             mc: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """คืน {verdict, failed: [key], warned: [key], ignored: [key]}
    - มีหัวข้อระดับ fail ที่พบ -> FAILED
    - มีแต่ระดับ warn -> WARNING (ถือว่าผ่าน — แยกไฟล์เข้า passed)
    - ไม่มี / ignore ทั้งหมด -> PASSED"""
    out: Dict[str, List[str]] = {"fail": [], "warn": [], "ignore": []}
    for k in findings(summary, mc if mc and mc.get("enabled") else None):
        out[_level(k, rules)].append(k)
    verdict = "FAILED" if out["fail"] else ("WARNING" if out["warn"] else "PASSED")
    return {"verdict": verdict, "failed": out["fail"], "warned": out["warn"], "ignored": out["ignore"]}


def apply(summary: Dict[str, Any], rules: Dict[str, str], mc: Optional[Dict[str, Any]] = None) -> str:
    """ตัดสินแล้วเขียนผลลง summary_status (verdict + rule_* fields); คืน verdict"""
    ev = evaluate(summary, rules, mc)
    summary["verdict"] = ev["verdict"]
    summary["rule_failed"] = ev["failed"]
    summary["rule_warned"] = ev["warned"]
    summary["rule_ignored"] = ev["ignored"]
    summary["rules"] = dict(rules)
    return ev["verdict"]


def level_of(summary: Dict[str, Any], key: str) -> str:
    """ระดับของหัวข้อในรายงาน: ใช้ผลที่บันทึกไว้ (rule_failed/warned/ignored) ถ้ามี,
    ไม่งั้นใช้กฎที่บันทึก / ค่าเริ่มต้น (รายงานเก่าก่อนมีกฎ Pass/Fail)"""
    s = summary or {}
    for lv, field in (("fail", "rule_failed"), ("warn", "rule_warned"), ("ignore", "rule_ignored")):
        if key in s.get(field, []):
            return lv
    return _level(key, s.get("rules") or {})


def levels_of(summary: Dict[str, Any], mc: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """{key: fail|warn} ของทุกหัวข้อที่พบ (ไม่รวม ignore) — ใช้กับ Monitoring / Analytics"""
    out = {}
    for k in findings(summary, mc):
        lv = level_of(summary, k)
        if lv != "ignore":
            out[k] = lv
    return out
