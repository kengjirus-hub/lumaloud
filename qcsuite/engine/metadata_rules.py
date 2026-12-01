"""
Metadata Pre-check — ตรวจ metadata ของวิดีโอ (ffprobe) ตาม Rule ก่อนเริ่ม QC เต็มรูปแบบ

Rule อยู่ในไฟล์ YAML (ค่าเริ่มต้น config/metadata_rules.yaml) — แก้ไฟล์แล้วมีผลกับงานถัดไปทันที (ไม่ต้องรีสตาร์ท)

    enabled: true
    on_pass: full_qc        # full_qc = ผ่านแล้วตรวจภาพ/เสียงต่อ | pass = ผ่านแล้วส่งเข้า passed ทันที
    rules:
      - name: ความละเอียด Full HD
        field: video.resolution
        op: eq
        value: 1920x1080
        level: error        # error = ไม่ผ่าน (หยุด + Alert) | warning = เตือนแต่ตรวจต่อ
        message: ต้องเป็น 1920x1080

op ที่รองรับ: eq ne in not_in gt gte lt lte between approx regex exists not_exists
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import yaml

OPS = ("eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "between", "approx", "regex", "exists", "not_exists")
ON_PASS = ("full_qc", "pass")
LEVELS = ("error", "warning", "ignore")   # error = Fail · warning = Warning · ignore = เก็บไว้แต่ไม่ตรวจ
_MISSING = object()


class RuleError(ValueError):
    pass


def get_field(meta: Dict[str, Any], path: str) -> Any:
    cur: Any = meta
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return _MISSING
    return cur


def _num(v: Any) -> float:
    if isinstance(v, bool):
        raise ValueError("bool is not a number")
    return float(str(v).strip())


def _eq(a: Any, b: Any) -> bool:
    try:
        return _num(a) == _num(b)
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def _validate_rule(i: int, r: Any) -> Dict[str, Any]:
    if not isinstance(r, dict):
        raise RuleError(f"rule #{i + 1}: ต้องเป็น mapping")
    field, op = r.get("field"), str(r.get("op", "eq")).lower()
    if not field or not isinstance(field, str):
        raise RuleError(f"rule #{i + 1}: ต้องมี field")
    if op not in OPS:
        raise RuleError(f"rule #{i + 1}: op '{op}' ไม่รองรับ (ใช้ได้: {', '.join(OPS)})")
    level = str(r.get("level", "error")).lower()
    if level not in LEVELS:
        raise RuleError(f"rule #{i + 1}: level ต้องเป็น error, warning หรือ ignore")
    value = r.get("value")
    if op in ("in", "not_in") and not isinstance(value, list):
        raise RuleError(f"rule #{i + 1}: op {op} ต้องใช้ value เป็น list")
    if op == "between" and not (isinstance(value, list) and len(value) == 2):
        raise RuleError(f"rule #{i + 1}: op between ต้องใช้ value เป็น [min, max]")
    if op == "approx" and not (isinstance(value, list) and len(value) == 2):
        raise RuleError(f"rule #{i + 1}: op approx ต้องใช้ value เป็น [ค่า, ค่าคลาดเคลื่อน]")
    if op == "regex":
        try:
            re.compile(str(value))
        except re.error as e:
            raise RuleError(f"rule #{i + 1}: regex ไม่ถูกต้อง ({e})")
    if op in ("gt", "gte", "lt", "lte"):
        try:
            _num(value)
        except (TypeError, ValueError):
            raise RuleError(f"rule #{i + 1}: op {op} ต้องใช้ value เป็นตัวเลข")
    return {"name": str(r.get("name") or f"{field} {op} {value}"), "field": field, "op": op, "value": value,
            "level": level, "message": str(r.get("message") or "")}


def validate(data: Any) -> Dict[str, Any]:
    """ตรวจรูปแบบไฟล์ rule -> dict ที่ normalize แล้ว (โยน RuleError ถ้าผิด)"""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise RuleError("ไฟล์ rule ต้องเป็น mapping (enabled / on_pass / rules)")
    on_pass = str(data.get("on_pass", "full_qc")).lower()
    if on_pass not in ON_PASS:
        raise RuleError("on_pass ต้องเป็น full_qc หรือ pass")
    rules = data.get("rules") or []
    if not isinstance(rules, list):
        raise RuleError("rules ต้องเป็น list")
    return {"enabled": bool(data.get("enabled", True)), "on_pass": on_pass,
            "rules": [_validate_rule(i, r) for i, r in enumerate(rules)]}


def check_rule(rule: Dict[str, Any], meta: Dict[str, Any]) -> Tuple[bool, Any]:
    actual = get_field(meta, rule["field"])
    op, v = rule["op"], rule["value"]
    if op == "exists":
        return actual is not _MISSING and actual not in (None, ""), None if actual is _MISSING else actual
    if op == "not_exists":
        return actual is _MISSING or actual in (None, ""), None if actual is _MISSING else actual
    if actual is _MISSING or actual is None:
        return False, None
    try:
        if op == "eq":
            return _eq(actual, v), actual
        if op == "ne":
            return not _eq(actual, v), actual
        if op == "in":
            return any(_eq(actual, x) for x in v), actual
        if op == "not_in":
            return not any(_eq(actual, x) for x in v), actual
        if op == "regex":
            return re.search(str(v), str(actual)) is not None, actual
        a = _num(actual)
        if op == "gt":
            return a > _num(v), actual
        if op == "gte":
            return a >= _num(v), actual
        if op == "lt":
            return a < _num(v), actual
        if op == "lte":
            return a <= _num(v), actual
        if op == "between":
            return _num(v[0]) <= a <= _num(v[1]), actual
        if op == "approx":
            return abs(a - _num(v[0])) <= abs(_num(v[1])), actual
    except (TypeError, ValueError):
        return False, actual
    return False, actual


def _expected_text(rule: Dict[str, Any]) -> str:
    op, v = rule["op"], rule["value"]
    return {"eq": f"= {v}", "ne": f"≠ {v}", "in": f"หนึ่งใน {v}", "not_in": f"ไม่อยู่ใน {v}", "gt": f"> {v}",
            "gte": f"≥ {v}", "lt": f"< {v}", "lte": f"≤ {v}",
            "between": f"{v[0]}–{v[1]}" if isinstance(v, list) else str(v),
            "approx": f"{v[0]} ±{v[1]}" if isinstance(v, list) else str(v),
            "regex": f"ตรงรูปแบบ {v}", "exists": "ต้องมีค่า", "not_exists": "ต้องไม่มีค่า"}[op]


def evaluate(cfg: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
    """คืน {passed, enabled, on_pass, rules_count, errors, warnings, violations: [...]}"""
    active = [r for r in cfg["rules"] if r["level"] != "ignore"]
    out = {"enabled": cfg["enabled"], "on_pass": cfg["on_pass"], "rules_count": len(active),
           "violations": [], "errors": 0, "warnings": 0, "passed": True}
    if not cfg["enabled"]:
        return out
    if not isinstance(meta, dict) or meta.get("error"):
        out["violations"].append({"rule": "อ่าน metadata", "field": "-", "actual": None, "expected": "ffprobe อ่านไฟล์ได้",
                                  "level": "error",
                                  "message": f"อ่าน metadata ไม่ได้: {(meta or {}).get('error', 'unknown')}"})
    else:
        for r in active:
            ok, actual = check_rule(r, meta)
            if not ok:
                exp = _expected_text(r)
                out["violations"].append({
                    "rule": r["name"], "field": r["field"], "actual": actual, "expected": exp, "level": r["level"],
                    "message": r["message"] or f"{r['name']}: ได้ {actual if actual is not None else 'ไม่มีค่า'} (ต้อง {exp})",
                })
    out["errors"] = sum(1 for v in out["violations"] if v["level"] == "error")
    out["warnings"] = len(out["violations"]) - out["errors"]
    out["passed"] = out["errors"] == 0
    return out


class MetadataRules:
    """โหลด rule จากไฟล์ (cache ตาม mtime) — ไฟล์เสีย = ใช้ไม่ได้ และรายงาน error ให้เห็น"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._mtime: Optional[float] = None
        self._cfg: Dict[str, Any] = validate({})
        self._error: Optional[str] = None

    def load(self) -> Dict[str, Any]:
        with self._lock:
            try:
                mtime = os.path.getmtime(self.path)
            except OSError:
                self._mtime, self._cfg, self._error = None, validate({}), None
                return self._cfg
            if mtime != self._mtime:
                self._mtime = mtime
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        self._cfg, self._error = validate(yaml.safe_load(f)), None
                except (yaml.YAMLError, RuleError, OSError) as e:
                    self._error = f"ไฟล์ rule ผิดรูปแบบ: {e}"
            return self._cfg

    @property
    def error(self) -> Optional[str]:
        self.load()
        return self._error

    def check(self, meta: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.load()
        res = evaluate(cfg, meta)
        if self._error:   # ไฟล์ rule เสีย -> ห้ามปล่อยผ่านเงียบๆ
            res["violations"].insert(0, {"rule": "metadata_rules.yaml", "field": "-", "actual": None,
                                         "expected": "ไฟล์ rule ถูกต้อง", "level": "error", "message": self._error})
            res["errors"] += 1
            res["passed"] = False
        return res

    def describe(self) -> Dict[str, Any]:
        cfg = self.load()
        return {"file": self.path.name, "exists": self.path.exists(), "error": self._error, **cfg,
                "ops": list(OPS)}

    def save(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """บันทึก rule ใหม่ (validate ก่อน) — ใช้จากหน้า Settings"""
        cfg = validate(data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        body = {"enabled": cfg["enabled"], "on_pass": cfg["on_pass"],
                "rules": [{k: r[k] for k in ("name", "field", "op", "value", "level", "message") if r[k] not in ("", None)
                           or k == "value" and r["op"] not in ("exists", "not_exists")} for r in cfg["rules"]]}
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(HEADER)
            yaml.safe_dump(body, f, allow_unicode=True, sort_keys=False)
        os.replace(tmp, self.path)
        with self._lock:
            self._mtime = None
        return self.describe()


HEADER = """\
# Metadata Pre-check Rules — ตรวจ metadata (ffprobe) ก่อนเริ่ม QC ภาพ/เสียง
#
# enabled : true/false — ปิดทั้งระบบได้
# on_pass : full_qc = metadata ผ่านแล้วตรวจภาพ/เสียงต่อ
#           pass    = metadata ผ่านแล้วส่งเข้าโฟลเดอร์ passed ทันที (ไม่ตรวจภาพ/เสียง — เร็วสุด)
# rules   : level=error   (หน้าเว็บ = Fail)    ไม่ผ่าน -> ทำตาม "นโยบาย Tier 1" (Settings → กฎตัดสิน Pass / Fail
#                                                 → เมื่อ Rule ระดับ Fail ไม่ผ่าน, คีย์ rule_metadata):
#                                                 fail = หยุดตรวจ ไฟล์ไป failed + Alert · warn = เตือนแล้วตรวจภาพ/เสียงต่อ
#                                                 ignore = ไม่นำมาตัดสิน แล้วตรวจภาพ/เสียงต่อ
#           level=warning (หน้าเว็บ = Warning) ไม่ผ่าน -> บันทึกเป็นข้อเตือน (WARNING) แล้วทำงานต่อ
#           level=ignore  (หน้าเว็บ = Ignore)  เก็บ rule ไว้แต่ไม่ตรวจ (ปิดชั่วคราว)
#
# field ที่ใช้ได้ (ดูค่าจริงของไฟล์ได้ที่ GET /api/file-info?file=<ชื่อไฟล์>):
#   format                          เช่น mxf, mov,mp4,m4a,3gp,3g2,mj2
#   duration_sec                    ความยาว (วินาที)
#   file_info.extension / file_info.size_mb
#   video.codec  video.profile  video.width  video.height  video.resolution (1920x1080)
#   video.fps  video.frame_rate_fps  video.field_order (tt/bb/progressive)  video.scan_type (Interlaced/Progressive)
#   video.pixel_format  video.definition
#   technology_definition.broadcast_format   เช่น "1080i50 (h264)"
#   audio.codec  audio.sample_rate  audio.channels (รวมทุก stream)  audio.stream_count  audio.layout
#
# op: eq ne in not_in gt gte lt lte between [min,max] approx [ค่า,คลาดเคลื่อน] regex exists not_exists
#
# ตัวอย่าง (ลบ # ออกเพื่อใช้งาน):
#   - name: Full HD
#     field: video.resolution
#     op: eq
#     value: 1920x1080
#     level: error
#   - name: Interlaced 25fps (1080i50)
#     field: video.fps
#     op: approx
#     value: [25, 0.01]
#     level: error
#   - name: เสียง 48kHz
#     field: audio.sample_rate
#     op: eq
#     value: 48000
#     level: error
#   - name: เสียงอย่างน้อย 2 ช่อง
#     field: audio.channels
#     op: gte
#     value: 2
#     level: error
#   - name: ความยาวไม่ต่ำกว่า 5 วินาที
#     field: duration_sec
#     op: gte
#     value: 5
#     level: warning
"""
