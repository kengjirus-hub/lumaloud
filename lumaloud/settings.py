"""
ค่าตั้งทั้งหมดของแอป — หน้า Settings สร้างฟอร์มจาก schema ในไฟล์นี้ (เพิ่มค่าใหม่ = เพิ่ม Param 1 บรรทัด)

แบ่งเป็น 2 ส่วน
  Profile  = ค่าการวิเคราะห์ (ทุกหัวข้อการตรวจจับ: เปิด/ปิด + ความไว / ระยะเวลาขั้นต่ำ)
             มีหลาย Profile สลับได้ · Import / Export เป็นไฟล์ .json
             ไม่มีเกณฑ์ผ่าน / ไม่ผ่าน — มาตรฐานปลายทาง (Loudness ฯลฯ) อยู่ใน engine/compat.py และแสดงทุกมาตรฐานพร้อมกัน
  App      = ค่าของโปรแกรม (โฟลเดอร์ Auto check, ความเร็ว, การแจ้งเตือน, Export, หน้าตา)

ไม่มีระบบผู้ใช้ / สิทธิ์ — ทุกค่าแก้ได้จากหน้า Settings
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .engine.checks import CHECKS, on_key


@dataclass
class Param:
    key: str
    group: str
    label: str
    kind: str                     # number | int | bool | check (= bool ของหัวข้อตรวจจับ) | select | text | path
    default: Any
    help: str = ""
    unit: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    step: Optional[float] = None
    options: List[Tuple[str, str]] = field(default_factory=list)
    advanced: bool = False

    def coerce(self, v: Any) -> Any:
        if self.kind in ("number", "int"):
            if isinstance(v, bool):
                raise ValueError("ต้องเป็นตัวเลข")
            x = float(v)
            if x != x:
                raise ValueError("ต้องเป็นตัวเลข")
            if self.min is not None:
                x = max(self.min, x)
            if self.max is not None:
                x = min(self.max, x)
            return int(round(x)) if self.kind == "int" else round(x, 4)
        if self.kind in ("bool", "check"):
            if isinstance(v, str):
                return v.strip().lower() in ("1", "true", "yes", "on")
            return bool(v)
        if self.kind == "select":
            opts = [o[0] for o in self.options]
            v = str(v)
            if v not in opts:
                raise ValueError(f"ต้องเป็นหนึ่งใน {', '.join(opts)}")
            return v
        s = str(v if v is not None else "").strip()
        if len(s) > 1000:
            raise ValueError("ยาวเกินไป")
        if self.kind == "path" and s:
            s = os.path.expanduser(s)
            if not os.path.isabs(s):
                raise ValueError("ต้องเป็น path เต็ม")
        return s

    def public(self) -> Dict[str, Any]:
        d = {k: getattr(self, k) for k in ("key", "group", "label", "kind", "default", "help", "unit", "min", "max",
                                           "step", "advanced")}
        d["options"] = [{"value": a, "label": b} for a, b in self.options]
        return d


def L(check: str, help: str = "", default: bool = True) -> Param:
    """เปิด / ปิด การตรวจจับหัวข้อนี้"""
    return Param(on_key(check), "", CHECKS[check][1], "check", default, help)


# ---------------------------------------------------------------------- กลุ่มของ Profile (ค่าการวิเคราะห์)
PROFILE_GROUPS: List[Tuple[str, str, str, str]] = [
    # (id, ชื่อ, ไอคอน phosphor, คำอธิบาย)
    ("general", "ทั่วไป", "sliders-horizontal", "ช่วงที่ไม่นับ และความละเอียดการวิเคราะห์ภาพ"),
    ("black", "จอดำ", "monitor", "ภาพดำทั้งจอ (หรือเกือบทั้งจอ) ต่อเนื่อง"),
    ("freeze", "ภาพค้าง", "pause-circle", "ภาพนิ่งไม่ขยับต่อเนื่อง"),
    ("stutter", "เฟรมกระตุก / เฟรมหาย", "film-strip", "เฟรมซ้ำสั้นๆ ระหว่างภาพเคลื่อนไหว · timestamp กระโดด · ไฟล์เสีย"),
    ("picture", "สัญญาณภาพอื่นๆ", "aperture", "ภาพแตก · กะพริบถี่ · Field order"),
    ("audio", "สัญญาณเสียง", "waveform", "เงียบ · เสียงขาด · เสียงแตก · เฟส · DC offset"),
]

PROFILE_PARAMS: List[Param] = [
    # general
    Param("ignore_head_sec", "general", "ไม่นับช่วงต้นไฟล์", "number", 0.0,
          "ปัญหาที่อยู่ในช่วงนี้ไม่ถูกนับ (เช่น จอดำ / เงียบ ตอนเริ่ม) · ไม่มีผลกับ Integrated", "วินาที", 0, 3600, 0.5),
    Param("ignore_tail_sec", "general", "ไม่นับช่วงท้ายไฟล์", "number", 0.0, "", "วินาที", 0, 3600, 0.5),
    Param("analysis_scale", "general", "ความละเอียดที่ใช้วิเคราะห์ภาพ", "select", "half",
          "เต็ม = แม่นที่สุด (ช้า) · ครึ่ง = ลดแนวนอนครึ่งหนึ่ง เร็วขึ้น ~2-3 เท่า (ภาพเกิน 1280 px) · เล็ก = เร็วที่สุด",
          options=[("full", "เต็ม (แม่นที่สุด)"), ("half", "ครึ่ง (แนะนำ)"), ("quarter", "เล็ก (เร็วที่สุด)")]),
    Param("audio_grouping", "general", "การจัดแทร็กเสียงที่วัด Loudness", "select", "auto",
          "อัตโนมัติ: stream หลาย channel วัดรวม · stream mono ที่ติดกันจับคู่เป็น stereo (A1+A2, A3+A4 …)",
          options=[("auto", "อัตโนมัติ"), ("stream", "1 stream = 1 ชุด"), ("pair", "จับคู่ทีละ 2 channel"),
                   ("mono", "แยกทุก channel")]),
    Param("mono_as_dual_mono", "general", "วัดเสียง mono แบบ dual-mono", "bool", True,
          "ค่า Loudness ของ track mono = เล่นออกทั้งซ้าย/ขวา (+3 dB) ตามวิธีวัดของ ITU-R BS.1770"),
    # black
    L("black"),
    Param("black_min_duration", "black", "นานอย่างน้อย", "number", 1.0, "", "วินาที", 0.04, 600, 0.04),
    Param("black_pixel_threshold", "black", "ความสว่างที่ถือว่า “ดำ”", "number", 0.10,
          "สัดส่วนของช่วงความสว่าง (0 = ดำสนิท · 0.10 = ไม่เกิน 10%)", "", 0, 1, 0.01, advanced=True),
    Param("black_picture_ratio", "black", "สัดส่วนพิกเซลดำต่อภาพ", "number", 0.98,
          "พิกเซลที่ดำต้องมีอย่างน้อยเท่านี้ของภาพ", "", 0.5, 1, 0.01, advanced=True),
    # freeze
    L("freeze"),
    Param("freeze_min_duration", "freeze", "นานอย่างน้อย", "number", 2.0, "", "วินาที", 0.1, 600, 0.1),
    Param("freeze_noise_db", "freeze", "ความไว (noise tolerance)", "number", -60.0,
          "ค่าน้อย = ต้องนิ่งสนิทจริง · ค่ามาก = ภาพที่มี noise เล็กน้อยก็นับเป็นค้าง", "dB", -90, -20, 1, advanced=True),
    Param("freeze_ignore_black", "freeze", "ไม่นับภาพค้างที่เป็นจอดำ", "bool", True),
    # stutter / frame timing
    L("stutter", "เฟรมซ้ำ 1–3 เฟรมกลางภาพที่กำลังเคลื่อนไหว = ภาพกระตุก"),
    Param("stutter_max_frames", "stutter", "เฟรมซ้ำติดกันไม่เกิน", "int", 3,
          "ซ้ำนานกว่านี้จะเข้าข่าย “ภาพค้าง” แทน", "เฟรม", 1, 12, 1),
    Param("stutter_sensitivity", "stutter", "ความไว", "number", 0.15,
          "เฟรมที่ต่างจากเฟรมก่อนน้อยกว่าสัดส่วนนี้ของการเคลื่อนไหวรอบๆ = เฟรมซ้ำ (มาก = ไวขึ้น)", "", 0.01, 0.6, 0.01,
          advanced=True),
    Param("stutter_motion_min", "stutter", "การเคลื่อนไหวขั้นต่ำ", "number", 1.0,
          "ภาพที่เคลื่อนไหวน้อยกว่านี้จะไม่นับเฟรมซ้ำ (ไม่ให้ภาพที่เกือบนิ่งถูกนับ)", "YDIF", 0.1, 20, 0.1, advanced=True),
    L("cadence", "เฟรมซ้ำเป็นจังหวะสม่ำเสมอ (เช่น 1 ใน 5 เฟรม) มักเกิดจากแปลง frame rate"),
    L("frame_gap", "เวลาระหว่างเฟรมกระโดด = เฟรมหาย หรือ timestamp ผิด"),
    Param("frame_gap_tolerance", "stutter", "ยอมให้ห่างได้", "number", 1.5,
          "ช่วงห่างระหว่างเฟรมเกินกี่เท่าของ 1 เฟรม = เฟรมหาย", "เท่า", 1.05, 10, 0.05, advanced=True),
    L("decode_error", "ffmpeg แจ้งข้อมูลเสีย / ถอดรหัสไม่ได้ระหว่างอ่านไฟล์ (ภาพแตก / เสียงแตก)"),
    # picture
    L("glitch", "Temporal outlier สูงผิดปกติ = ภาพแตก / dropout / noise / ภาพเป็นเส้น"),
    Param("glitch_threshold_pct", "picture", "Temporal outlier เกิน", "number", 2.0, "", "% ของภาพ", 0.01, 100, 0.1,
          advanced=True),
    Param("glitch_min_frames", "picture", "ติดกันอย่างน้อย", "int", 1, "", "เฟรม", 1, 100, 1, advanced=True),
    L("flash", "ความสว่างเปลี่ยนกลับไปกลับมาถี่ (Photosensitive / PSE ตามแนวทาง ITU-R BT.1702)"),
    Param("flash_luma_delta_pct", "picture", "ความสว่างเปลี่ยนอย่างน้อย", "number", 20.0, "", "%", 2, 100, 1),
    Param("flash_max_per_sec", "picture", "Flash ได้ไม่เกิน", "int", 3, "", "ครั้ง/วินาที", 1, 25, 1),
    L("field_order", "Field order ที่ไฟล์ประกาศ เทียบกับภาพจริง (สุ่ม 300 เฟรม)"),
    # audio
    L("silence"),
    Param("silence_threshold_db", "audio", "ระดับที่ถือว่าเงียบ", "number", -60.0, "RMS ต่อช่วง 100 ms", "dBFS", -120, -20, 1),
    Param("silence_min_duration", "audio", "เงียบนานอย่างน้อย", "number", 2.0, "", "วินาที", 0.1, 600, 0.1),
    L("silent_program"),
    L("silent_channel", "บาง channel ในแทร็กเสียงไม่มีสัญญาณเลยทั้งไฟล์"),
    L("dropout", "เสียงหายเป็น digital silence สั้นๆ กลางไฟล์ (สั้นกว่าค่า “เสียงเงียบ”)"),
    Param("dropout_threshold_db", "audio", "ระดับของเสียงขาด", "number", -90.0, "", "dBFS", -140, -40, 1, advanced=True),
    Param("dropout_min_ms", "audio", "ขาดนานอย่างน้อย", "number", 20.0, "", "ms", 5, 2000, 5),
    L("clipping"),
    Param("clip_threshold_dbfs", "audio", "Sample peak ถึง", "number", -0.1, "", "dBFS", -6, 0, 0.01),
    L("phase"),
    Param("phase_threshold", "audio", "Correlation ต่ำกว่า", "number", -0.5, "-1 = เฟสกลับสนิท · 0 = ไม่สัมพันธ์", "", -1, 0.5, 0.05),
    Param("phase_min_duration", "audio", "นานอย่างน้อย", "number", 1.0, "", "วินาที", 0.1, 600, 0.1),
    L("dc_offset"),
    Param("dc_threshold_pct", "audio", "DC offset เกิน", "number", 1.0, "", "%", 0.01, 50, 0.01, advanced=True),
    L("duration_mismatch", "ความยาวของ Audio stream ไม่เท่ากับภาพ"),
    Param("duration_mismatch_tolerance", "audio", "ต่างกันได้ไม่เกิน", "number", 0.5, "", "วินาที", 0, 600, 0.04,
          advanced=True),
]

# กลุ่มของสวิตช์หัวข้อ (L) = กลุ่มที่หัวข้อนั้นอยู่
_CHECK_GROUP = {"black": "black", "freeze": "freeze", "stutter": "stutter", "cadence": "stutter", "frame_gap": "stutter",
                "decode_error": "stutter", "glitch": "picture", "flash": "picture", "field_order": "picture",
                "silence": "audio", "silent_program": "audio", "silent_channel": "audio", "dropout": "audio",
                "clipping": "audio", "phase": "audio", "dc_offset": "audio", "duration_mismatch": "audio"}
for _p in PROFILE_PARAMS:
    if _p.kind == "check":
        _p.group = _CHECK_GROUP[_p.key[:-3]]
assert all(on_key(c) in {p.key for p in PROFILE_PARAMS} for c in CHECKS), "ทุกหัวข้อตรวจจับต้องมีสวิตช์เปิด/ปิด"

# ---------------------------------------------------------------------- ค่าของโปรแกรม
APP_GROUPS: List[Tuple[str, str, str, str]] = [
    ("watch", "Auto check (โฟลเดอร์)", "folder-simple-star", "วิเคราะห์ไฟล์ใหม่อัตโนมัติ เฉพาะโฟลเดอร์ที่กด Add folder"),
    ("queue", "การวิเคราะห์", "lightning", "จำนวนไฟล์ที่วิเคราะห์พร้อมกัน และลำดับคิว"),
    ("output", "Export / Report", "export", "คลิป Error shot และการบันทึกรายงานอัตโนมัติ"),
    ("notify", "การแจ้งเตือน", "bell-ringing", "แจ้งเตือนของระบบ (Notification)"),
    ("look", "หน้าตา", "palette", "ธีม สี และขนาดตัวอักษร"),
]

APP_PARAMS: List[Param] = [
    Param("watch_interval", "watch", "สแกนโฟลเดอร์ทุก", "int", 10, "", "วินาที", 2, 3600, 1),
    Param("watch_recursive", "watch", "รวมโฟลเดอร์ย่อย", "bool", True),
    Param("watch_check_existing", "watch", "วิเคราะห์ไฟล์ที่มีอยู่แล้วตอน Add folder", "bool", True,
          "ปิด = วิเคราะห์เฉพาะไฟล์ที่เพิ่มเข้ามาหลังจากนี้"),
    Param("watch_stable_sec", "watch", "รอให้ copy ไฟล์เสร็จก่อน", "int", 5,
          "ขนาดไฟล์ต้องไม่เปลี่ยนนานเท่านี้ ก่อนเริ่มวิเคราะห์", "วินาที", 0, 3600, 1),
    Param("watch_recheck_modified", "watch", "วิเคราะห์ใหม่เมื่อไฟล์ถูกแก้ไข", "bool", True),
    Param("file_extensions", "watch", "นามสกุลไฟล์ที่วิเคราะห์", "text",
          "mxf,mov,mp4,m4v,mkv,avi,ts,m2ts,mts,mpg,mpeg,webm,wav,aif,aiff,mp3,m4a,aac,flac",
          "ใช้ทั้ง Drag & drop และ Auto check · คั่นด้วยจุลภาค"),
    Param("ignore_patterns", "watch", "ข้ามไฟล์ที่ชื่อมีคำว่า", "text", "_proxy,.part,.tmp,~$",
          "คั่นด้วยจุลภาค (ไม่สนตัวพิมพ์เล็ก/ใหญ่)"),
    Param("workers", "queue", "วิเคราะห์พร้อมกัน", "int", 0, "0 = อัตโนมัติตามจำนวน CPU", "ไฟล์", 0, 8, 1),
    Param("queue_order", "queue", "ลำดับคิว", "select", "added",
          options=[("added", "ตามลำดับที่เพิ่ม"), ("size_asc", "ไฟล์เล็กก่อน"), ("size_desc", "ไฟล์ใหญ่ก่อน")]),
    Param("history_keep", "queue", "เก็บประวัติสูงสุด", "int", 1000, "เก่าสุดถูกลบอัตโนมัติ", "รายการ", 50, 100000, 50),
    Param("clip_dir", "output", "โฟลเดอร์ Export คลิป / รายงาน", "path", "", "ว่าง = ~/Movies/Lumaloud (Windows: Videos)"),
    Param("clip_pre_roll", "output", "คลิปเริ่มก่อนจุดที่พบ", "number", 2.0, "", "วินาที", 0, 60, 0.5),
    Param("clip_post_roll", "output", "คลิปจบหลังจุดที่พบ", "number", 2.0, "", "วินาที", 0, 60, 0.5),
    Param("clip_height", "output", "ความสูงของคลิป", "select", "540",
          options=[("360", "360p"), ("540", "540p"), ("720", "720p"), ("1080", "1080p")]),
    Param("auto_report", "output", "บันทึกรายงานอัตโนมัติเมื่อวิเคราะห์เสร็จ", "select", "none",
          options=[("none", "ไม่บันทึก"), ("html", "HTML"), ("csv", "CSV"), ("json", "JSON")]),
    Param("auto_report_place", "output", "ที่เก็บรายงานอัตโนมัติ", "select", "beside",
          options=[("beside", "โฟลเดอร์เดียวกับไฟล์ต้นฉบับ"), ("clip_dir", "โฟลเดอร์ Export")]),
    Param("notify_on", "notify", "แจ้งเตือนเมื่อ", "select", "events",
          options=[("events", "มีจุดที่พบ หรือวิเคราะห์ไม่สำเร็จ"), ("error", "เฉพาะวิเคราะห์ไม่สำเร็จ"),
                   ("all", "ทุกไฟล์"), ("none", "ไม่แจ้งเตือน")]),
    Param("notify_batch_done", "notify", "แจ้งเมื่อคิวว่าง (วิเคราะห์ครบทุกไฟล์)", "bool", True),
    Param("theme", "look", "ธีม", "select", "dark",
          options=[("dark", "มืด"), ("light", "สว่าง"), ("auto", "ตามระบบ")]),
    Param("accent", "look", "สีหลัก", "select", "lime",
          options=[("lime", "Lime"), ("violet", "Violet"), ("pink", "Pink"), ("cyan", "Cyan"), ("orange", "Orange")]),
    Param("font_scale", "look", "ขนาดตัวอักษร", "select", "100",
          options=[("90", "เล็ก"), ("100", "ปกติ"), ("112", "ใหญ่"), ("125", "ใหญ่มาก")]),
    Param("timecode_mode", "look", "แสดงเวลาเป็น", "select", "tc",
          options=[("tc", "Timecode (HH:MM:SS:FF)"), ("ms", "HH:MM:SS.mmm")]),
    Param("compact_list", "look", "รายการแบบกะทัดรัด", "bool", False),
]

P_MAP = {p.key: p for p in PROFILE_PARAMS}
A_MAP = {p.key: p for p in APP_PARAMS}
PROFILE_DEFAULTS = {p.key: p.default for p in PROFILE_PARAMS}
APP_DEFAULTS = {p.key: p.default for p in APP_PARAMS}

DEFAULT_PROFILE_NAME = "ค่าเริ่มต้น"
_OLD_DEFAULT_NAME = "EBU R128 · Broadcast"        # ชื่อ Profile แรกของเวอร์ชันที่ยังมีผลผ่าน / ไม่ผ่าน
_OLD_NOTIFY = {"problem": "events", "fail": "error"}


def migrate_profile_values(values: Dict[str, Any]) -> Dict[str, Any]:
    """ค่าจากเวอร์ชันเก่า: <check>_level (fail / warn / off) -> <check>_on (เปิด / ปิด)"""
    out = dict(values or {})
    for c in CHECKS:
        old = out.pop(f"{c}_level", None)
        if old is not None and on_key(c) not in out:
            out[on_key(c)] = old != "off"
    return out


def clean(values: Dict[str, Any], schema: Dict[str, Param], base: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """รวมค่าที่ส่งมาเข้ากับ base -> (ค่าใหม่, error ต่อ key) · key ที่ไม่รู้จักถูกทิ้ง"""
    out = dict(base)
    errors: Dict[str, str] = {}
    for k, v in (values or {}).items():
        p = schema.get(k)
        if not p:
            continue
        try:
            out[k] = p.coerce(v)
        except (TypeError, ValueError) as e:
            errors[k] = str(e) or "ค่าไม่ถูกต้อง"
    return out, errors


def slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", name.strip().lower(), flags=re.UNICODE).strip("-")
    return s[:40] or "profile"


def default_clip_dir() -> Path:
    return Path.home() / ("Movies" if sys.platform == "darwin" else "Videos") / "Lumaloud"


def auto_workers() -> int:
    n = os.cpu_count() or 4
    return 1 if n <= 4 else 2 if n <= 10 else 3


class Settings:
    """settings.json = {"active": id, "profiles": {id: {name, values}}, "app": {...}}"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.data = self._load()
        self.listeners: List[Any] = []

    def _load(self) -> Dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        profiles = {}
        for pid, p in (raw.get("profiles") or {}).items():
            if isinstance(p, dict) and isinstance(p.get("values"), dict):
                vals, _ = clean(migrate_profile_values(p["values"]), P_MAP, PROFILE_DEFAULTS)
                name = str(p.get("name") or pid)[:60]
                if name == _OLD_DEFAULT_NAME:
                    name = DEFAULT_PROFILE_NAME
                profiles[str(pid)] = {"name": name, "values": vals}
        if not profiles:
            profiles = {"default": {"name": DEFAULT_PROFILE_NAME, "values": dict(PROFILE_DEFAULTS)}}
        active = raw.get("active") if raw.get("active") in profiles else next(iter(profiles))
        app_raw = dict(raw.get("app") or {})
        if app_raw.get("notify_on") in _OLD_NOTIFY:
            app_raw["notify_on"] = _OLD_NOTIFY[app_raw["notify_on"]]
        app, _ = clean(app_raw, A_MAP, APP_DEFAULTS)
        return {"active": active, "profiles": profiles, "app": app}

    def save(self) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        for fn in list(self.listeners):
            try:
                fn()
            except Exception:
                pass

    # ---- อ่าน
    def profile(self, pid: Optional[str] = None) -> Dict[str, Any]:
        with self.lock:
            pid = pid if pid in self.data["profiles"] else self.data["active"]
            p = self.data["profiles"][pid]
            return {"id": pid, "name": p["name"], "values": dict(p["values"])}

    def app(self) -> Dict[str, Any]:
        with self.lock:
            return dict(self.data["app"])

    def public(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "active": self.data["active"],
                "profiles": [{"id": k, "name": v["name"],
                              "changed": sorted(k2 for k2, v2 in v["values"].items() if PROFILE_DEFAULTS.get(k2) != v2)}
                             for k, v in self.data["profiles"].items()],
                "values": dict(self.data["profiles"][self.data["active"]]["values"]),
                "app": dict(self.data["app"]),
                "schema": {"profile": [p.public() for p in PROFILE_PARAMS], "app": [p.public() for p in APP_PARAMS],
                           "profile_groups": [dict(zip(("id", "label", "icon", "desc"), g)) for g in PROFILE_GROUPS],
                           "app_groups": [dict(zip(("id", "label", "icon", "desc"), g)) for g in APP_GROUPS],
                           "checks": [{"key": k, "category": c, "title": t} for k, (c, t) in CHECKS.items()]},
                "auto_workers": auto_workers(),
                "default_clip_dir": str(default_clip_dir()),
            }

    # ---- เขียน
    def update_profile(self, values: Dict[str, Any], pid: Optional[str] = None) -> Dict[str, str]:
        with self.lock:
            pid = pid if pid in self.data["profiles"] else self.data["active"]
            p = self.data["profiles"][pid]
            p["values"], errors = clean(values, P_MAP, p["values"])
        self.save()
        return errors

    def update_app(self, values: Dict[str, Any]) -> Dict[str, str]:
        with self.lock:
            self.data["app"], errors = clean(values, A_MAP, self.data["app"])
        self.save()
        return errors

    def create_profile(self, name: str, copy_from: Optional[str] = None,
                       values: Optional[Dict[str, Any]] = None) -> str:
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError("ตั้งชื่อ Profile")
        with self.lock:
            if len(self.data["profiles"]) >= 100:
                raise ValueError("มี Profile ได้สูงสุด 100 ชุด")
            base_id = slug(name)
            pid, n = base_id, 2
            while pid in self.data["profiles"]:
                pid, n = f"{base_id}-{n}", n + 1
            if copy_from in self.data["profiles"]:
                src = self.data["profiles"][copy_from]
                prof = {"name": name, "values": copy.deepcopy(src["values"])}
            else:
                prof = {"name": name, "values": dict(PROFILE_DEFAULTS)}
            if values:
                prof["values"], _ = clean(migrate_profile_values(values), P_MAP, prof["values"])
            self.data["profiles"][pid] = prof
            self.data["active"] = pid
        self.save()
        return pid

    def rename_profile(self, pid: str, name: str) -> None:
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError("ตั้งชื่อ Profile")
        with self.lock:
            if pid not in self.data["profiles"]:
                raise KeyError("ไม่พบ Profile")
            self.data["profiles"][pid]["name"] = name
        self.save()

    def delete_profile(self, pid: str) -> None:
        with self.lock:
            if pid not in self.data["profiles"]:
                raise KeyError("ไม่พบ Profile")
            if len(self.data["profiles"]) == 1:
                raise ValueError("ต้องมีอย่างน้อย 1 Profile")
            del self.data["profiles"][pid]
            if self.data["active"] == pid:
                self.data["active"] = next(iter(self.data["profiles"]))
        self.save()

    def activate(self, pid: str) -> None:
        with self.lock:
            if pid not in self.data["profiles"]:
                raise KeyError("ไม่พบ Profile")
            self.data["active"] = pid
        self.save()

    def reset_profile(self, pid: str) -> None:
        with self.lock:
            if pid not in self.data["profiles"]:
                raise KeyError("ไม่พบ Profile")
            self.data["profiles"][pid]["values"] = dict(PROFILE_DEFAULTS)
        self.save()

    def reset_app(self) -> None:
        with self.lock:
            self.data["app"] = dict(APP_DEFAULTS)
        self.save()

    def export_profile(self, pid: str) -> Dict[str, Any]:
        p = self.profile(pid)
        return {"lumaloud_profile": 2, "name": p["name"], "values": p["values"]}

    def import_profile(self, data: Any) -> str:
        """รับได้ทั้งไฟล์ Profile เวอร์ชันเก่า (มี <check>_level) และใหม่ · key ที่ไม่รู้จัก (เช่น target_lufs) ถูกทิ้ง"""
        if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
            raise ValueError("ไฟล์นี้ไม่ใช่ Profile ของ Lumaloud")
        return self.create_profile(str(data.get("name") or "Imported"), values=data["values"])
