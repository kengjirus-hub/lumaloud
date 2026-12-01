"""
QC Format — ชุดเกณฑ์ตรวจของ Server หลัก ที่แอป Standalone ใช้ (อ่านอย่างเดียว)

ใช้ทั้งฝั่ง Server (สร้าง snapshot ตอน build / ตอนแอปขออัปเดต) และฝั่ง Standalone (โหลด + ตรวจความถูกต้อง)
ไม่ import Flask — ไฟล์นี้ต้องใช้ได้ในแอป Standalone

รูปแบบ (JSON):
  {"format_version": "<sha256 12 ตัวของเนื้อหา>", "generated_at": <epoch>, "source": "<ชื่อ server>",
   "settings": {<ค่า scope=qc ทุกตัว รวม rule_* ยกเว้น error_shot_*>},
   "metadata_rules": {"enabled", "on_pass", "rules": [...]}}

ผู้ใช้ Standalone ปรับได้เฉพาะ ADJUSTABLE (ความละเอียดการตรวจ = ระยะเวลาขั้นต่ำ) — ค่าอื่นเปลี่ยนได้ด้วยการอัปเดตเท่านั้น
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Dict, Optional

from qcsuite.engine import metadata_rules
from qcsuite.settings.parameters import PARAM_MAP, QC_KEYS

# ค่าที่ผู้ใช้ Standalone ปรับเองได้ (ความละเอียดการตรวจ) — ค่าอื่นทั้งหมดล็อกตาม QC Format ของ Server
ADJUSTABLE = ("min_black_duration", "min_silence_duration", "loudness_alert_min_duration", "phase_min_duration")
# Standalone ไม่ตัด Error Shot -> ไม่ต้องมีในชุดเกณฑ์
EXCLUDED_PREFIXES = ("error_shot_",)


class FormatError(ValueError):
    pass


def _qc_keys():
    return [k for k in QC_KEYS if not k.startswith(EXCLUDED_PREFIXES)]


def _version(settings: Dict[str, Any], rules: Dict[str, Any]) -> str:
    body = json.dumps({"settings": settings, "metadata_rules": rules}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def build(settings: Dict[str, Any], rules_cfg: Dict[str, Any], source: str = "") -> Dict[str, Any]:
    """Server: สร้าง QC Format จากค่ากลาง + Metadata Rules ปัจจุบัน"""
    s = {k: settings.get(k, PARAM_MAP[k].default) for k in _qc_keys()}
    r = {k: rules_cfg.get(k) for k in ("enabled", "on_pass", "rules")}
    return {"format_version": _version(s, r), "generated_at": round(time.time(), 3), "source": source,
            "settings": s, "metadata_rules": r}


def from_server(config, meta_rules, source: str = "") -> Dict[str, Any]:
    """Server: QC Format จาก AppConfig + MetadataRules (ไฟล์ rule เสีย = สร้างไม่ได้ — กันส่งเกณฑ์ผิดให้ทุกเครื่อง)"""
    if meta_rules.error:
        raise FormatError(meta_rules.error)
    return build(config.qc_settings(), meta_rules.load(), source)


def validate(data: Any) -> Dict[str, Any]:
    """Standalone: ตรวจ QC Format ที่ได้จากไฟล์ในแอป / จาก Server — คืนฉบับที่ค่าถูกชนิดแล้ว"""
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        raise FormatError("QC Format ไม่ถูกต้อง (ไม่มี settings)")
    s = {}
    for k in _qc_keys():
        p = PARAM_MAP[k]
        v = data["settings"].get(k, p.default)
        try:
            s[k] = p.coerce(v)
        except (TypeError, ValueError) as e:
            raise FormatError(f"QC Format: ค่า {k} ไม่ถูกต้อง ({e})")
    try:
        rules = metadata_rules.validate(data.get("metadata_rules") or {})
    except metadata_rules.RuleError as e:
        raise FormatError(f"QC Format: Metadata Rule ไม่ถูกต้อง ({e})")
    r = {k: rules.get(k) for k in ("enabled", "on_pass", "rules")}
    ver = str(data.get("format_version") or "")
    if ver != _version(s, r):          # เนื้อหาไม่ตรงกับเวอร์ชัน = ไฟล์ถูกแก้ / เสีย
        raise FormatError("QC Format ไม่ตรงกับเวอร์ชันที่ระบุ (ไฟล์อาจถูกแก้ไข)")
    return {"format_version": ver, "generated_at": data.get("generated_at"), "source": data.get("source") or "",
            "settings": s, "metadata_rules": r}


def clean_adjustments(values: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """ค่าที่ผู้ใช้ปรับ: เฉพาะ ADJUSTABLE + แปลงชนิด / clamp ตามช่วงของพารามิเตอร์ (ค่าอื่นทิ้ง)"""
    out = {}
    for k, v in (values or {}).items():
        if k in ADJUSTABLE and v is not None:
            try:
                out[k] = PARAM_MAP[k].coerce(v)
            except (TypeError, ValueError):
                continue
    return out


def effective(fmt: Dict[str, Any], adjustments: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """ค่าที่ใช้ตรวจจริง = QC Format + ค่าที่ผู้ใช้ปรับ (เฉพาะ ADJUSTABLE)"""
    s = dict(fmt["settings"])
    s.update(clean_adjustments(adjustments))
    return s


def adjustable_schema(fmt: Dict[str, Any], adjustments: Optional[Dict[str, Any]]) -> list:
    """สำหรับหน้า Settings ของ Standalone: ค่ามาตรฐาน / ค่าที่ใช้อยู่ / ช่วงที่ตั้งได้"""
    adj = clean_adjustments(adjustments)
    out = []
    for k in ADJUSTABLE:
        p = PARAM_MAP[k]
        std = fmt["settings"][k]
        out.append({"key": k, "label": p.label, "help": p.help, "unit": p.unit, "min": p.min, "max": p.max,
                    "step": p.step, "standard": std, "value": adj.get(k, std), "adjusted": k in adj and adj[k] != std})
    return out
