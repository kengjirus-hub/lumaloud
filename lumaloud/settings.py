"""
ค่าตั้งทั้งหมดของแอป — หน้า Settings สร้างฟอร์มจาก schema ในไฟล์นี้ (เพิ่มค่าใหม่ = เพิ่ม Param 1 บรรทัด)

แบ่งเป็น 2 ส่วน
  Profile  = เกณฑ์ตรวจ (ทุกหัวข้อ: เปิด/ปิด + ระดับ Fail / Warn + ค่า threshold ทุกตัว)
             มีหลาย Profile สลับได้ · สร้างจาก Preset มาตรฐาน · Import / Export เป็นไฟล์ .json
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

from .engine.checks import CHECKS, LEVELS


@dataclass
class Param:
    key: str
    group: str
    label: str
    kind: str                     # number | int | bool | select | level | text | path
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
        if self.kind == "bool":
            if isinstance(v, str):
                return v.strip().lower() in ("1", "true", "yes", "on")
            return bool(v)
        if self.kind in ("select", "level"):
            opts = [o[0] for o in self.options] if self.kind == "select" else list(LEVELS)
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


def L(check: str, default: str, help: str = "") -> Param:
    """ระดับของหัวข้อตรวจ: fail / warn / off"""
    return Param(f"{check}_level", "", CHECKS[check][1], "level", default, help)


# ---------------------------------------------------------------------- กลุ่มของ Profile (เกณฑ์ตรวจ)
PROFILE_GROUPS: List[Tuple[str, str, str, str]] = [
    # (id, ชื่อ, ไอคอน phosphor, คำอธิบาย)
    ("general", "ทั่วไป", "sliders-horizontal", "ช่วงที่ไม่นับ และความละเอียดการวิเคราะห์ภาพ"),
    ("black", "จอดำ", "monitor", "ภาพดำทั้งจอ (หรือเกือบทั้งจอ) ต่อเนื่อง"),
    ("freeze", "ภาพค้าง", "pause-circle", "ภาพนิ่งไม่ขยับต่อเนื่อง"),
    ("stutter", "เฟรมกระตุก / เฟรมหาย", "film-strip", "เฟรมซ้ำสั้นๆ ระหว่างภาพเคลื่อนไหว · timestamp กระโดด · ไฟล์เสีย"),
    ("picture", "คุณภาพสัญญาณภาพ", "aperture", "เกินช่วง Broadcast · ภาพแตก · กะพริบถี่ · Field order"),
    ("loudness", "Loudness", "speaker-high", "Integrated · Short-term · Momentary · True Peak · LRA"),
    ("audio", "สัญญาณเสียงอื่นๆ", "waveform", "เงียบ · เสียงขาด · เสียงแตก · เฟส · DC offset"),
    ("spec", "สเปกไฟล์", "file-video", "เทียบสเปกที่ต้องการ (เว้นว่าง / 0 = ไม่ตรวจ)"),
]

PROFILE_PARAMS: List[Param] = [
    # general
    Param("ignore_head_sec", "general", "ไม่นับช่วงต้นไฟล์", "number", 0.0,
          "ปัญหาที่อยู่ในช่วงนี้ไม่ถูกนับ (เช่น จอดำ / เงียบ ตอนเริ่ม) · ไม่มีผลกับ Integrated", "วินาที", 0, 3600, 0.5),
    Param("ignore_tail_sec", "general", "ไม่นับช่วงท้ายไฟล์", "number", 0.0, "", "วินาที", 0, 3600, 0.5),
    Param("analysis_scale", "general", "ความละเอียดที่ใช้วิเคราะห์ภาพ", "select", "half",
          "เต็ม = แม่นที่สุด (ช้า) · ครึ่ง = ลดแนวนอนครึ่งหนึ่ง เร็วขึ้น ~2-3 เท่า (ภาพเกิน 1280 px) · เล็ก = เร็วที่สุด",
          options=[("full", "เต็ม (แม่นที่สุด)"), ("half", "ครึ่ง (แนะนำ)"), ("quarter", "เล็ก (เร็วที่สุด)")]),
    Param("audio_grouping", "general", "จัดกลุ่มเสียงที่วัด Loudness", "select", "auto",
          "อัตโนมัติ: stream หลาย channel วัดรวม · stream mono ที่ติดกันจับคู่เป็น stereo (A1+A2, A3+A4 …)",
          options=[("auto", "อัตโนมัติ"), ("stream", "1 stream = 1 ชุด"), ("pair", "จับคู่ทีละ 2 channel"),
                   ("mono", "แยกทุก channel")]),
    Param("mono_as_dual_mono", "general", "วัดเสียง mono แบบ dual-mono", "bool", True,
          "ค่า Loudness ของ track mono = เล่นออกทั้งซ้าย/ขวา (+3 dB) ตามที่ใช้ในงานออกอากาศ"),
    # black
    L("black", "fail"),
    Param("black_min_duration", "black", "นานอย่างน้อย", "number", 1.0, "", "วินาที", 0.04, 600, 0.04),
    Param("black_pixel_threshold", "black", "ความสว่างที่ถือว่า “ดำ”", "number", 0.10,
          "สัดส่วนของช่วงความสว่าง (0 = ดำสนิท · 0.10 = ไม่เกิน 10%)", "", 0, 1, 0.01, advanced=True),
    Param("black_picture_ratio", "black", "สัดส่วนพิกเซลดำต่อภาพ", "number", 0.98,
          "พิกเซลที่ดำต้องมีอย่างน้อยเท่านี้ของภาพ", "", 0.5, 1, 0.01, advanced=True),
    # freeze
    L("freeze", "fail"),
    Param("freeze_min_duration", "freeze", "นานอย่างน้อย", "number", 2.0, "", "วินาที", 0.1, 600, 0.1),
    Param("freeze_noise_db", "freeze", "ความไว (noise tolerance)", "number", -60.0,
          "ค่าน้อย = ต้องนิ่งสนิทจริง · ค่ามาก = ภาพที่มี noise เล็กน้อยก็นับเป็นค้าง", "dB", -90, -20, 1, advanced=True),
    Param("freeze_ignore_black", "freeze", "ไม่นับภาพค้างที่เป็นจอดำ", "bool", True),
    # stutter / frame timing
    L("stutter", "warn", "เฟรมซ้ำ 1–3 เฟรมกลางภาพที่กำลังเคลื่อนไหว = ภาพกระตุก"),
    Param("stutter_max_frames", "stutter", "เฟรมซ้ำติดกันไม่เกิน", "int", 3,
          "ซ้ำนานกว่านี้จะเข้าข่าย “ภาพค้าง” แทน", "เฟรม", 1, 12, 1),
    Param("stutter_sensitivity", "stutter", "ความไว", "number", 0.15,
          "เฟรมที่ต่างจากเฟรมก่อนน้อยกว่าสัดส่วนนี้ของการเคลื่อนไหวรอบๆ = เฟรมซ้ำ (มาก = ไวขึ้น)", "", 0.01, 0.6, 0.01,
          advanced=True),
    Param("stutter_motion_min", "stutter", "การเคลื่อนไหวขั้นต่ำของช่วงที่ตรวจ", "number", 1.0,
          "ภาพที่เคลื่อนไหวน้อยกว่านี้ไม่ตรวจเฟรมซ้ำ (กันภาพนิ่งเกือบสนิทถูกนับ)", "YDIF", 0.1, 20, 0.1, advanced=True),
    L("cadence", "warn", "เฟรมซ้ำเป็นจังหวะสม่ำเสมอ (เช่น 1 ใน 5 เฟรม) มักเกิดจากแปลง frame rate"),
    L("frame_gap", "fail", "เวลาระหว่างเฟรมกระโดด = เฟรมหาย หรือ timestamp ผิด"),
    Param("frame_gap_tolerance", "stutter", "ยอมให้ห่างได้", "number", 1.5,
          "ช่วงห่างระหว่างเฟรมเกินกี่เท่าของ 1 เฟรม = เฟรมหาย", "เท่า", 1.05, 10, 0.05, advanced=True),
    L("decode_error", "fail", "ffmpeg แจ้งข้อมูลเสีย / ถอดรหัสไม่ได้ระหว่างอ่านไฟล์ (ภาพแตก / เสียงแตก)"),
    # picture quality
    L("brng", "warn", "พิกเซลที่ Luma/Chroma เกินช่วง 16–235 / 16–240 (8-bit) — สัญญาณไม่ legal สำหรับออกอากาศ"),
    Param("brng_threshold_pct", "picture", "พิกเซลเกินช่วงได้ไม่เกิน", "number", 1.0, "", "% ของภาพ", 0, 100, 0.1),
    Param("brng_min_duration", "picture", "นานอย่างน้อย", "number", 0.2, "", "วินาที", 0, 60, 0.04),
    L("glitch", "warn", "Temporal outlier สูงผิดปกติ = ภาพแตก / dropout / noise / ภาพเป็นเส้น"),
    Param("glitch_threshold_pct", "picture", "Temporal outlier เกิน", "number", 2.0, "", "% ของภาพ", 0.01, 100, 0.1,
          advanced=True),
    Param("glitch_min_frames", "picture", "ติดกันอย่างน้อย", "int", 1, "", "เฟรม", 1, 100, 1, advanced=True),
    L("flash", "warn", "ความสว่างเปลี่ยนกลับไปกลับมาถี่ (Photosensitive / PSE ตามแนวทาง ITU-R BT.1702)"),
    Param("flash_luma_delta_pct", "picture", "ความสว่างเปลี่ยนอย่างน้อย", "number", 20.0, "", "%", 2, 100, 1),
    Param("flash_max_per_sec", "picture", "Flash ได้ไม่เกิน", "int", 3, "", "ครั้ง/วินาที", 1, 25, 1),
    L("field_order", "warn", "Field order ที่ไฟล์ประกาศ เทียบกับภาพจริง (สุ่ม 300 เฟรม)"),
    # loudness
    L("integrated", "fail"),
    Param("target_lufs", "loudness", "Integrated เป้าหมาย", "number", -23.0, "", "LUFS", -60, 0, 0.5),
    Param("tolerance_lu", "loudness", "คลาดเคลื่อนได้ ±", "number", 1.0, "", "LU", 0, 20, 0.1),
    L("true_peak", "fail"),
    Param("true_peak_max", "loudness", "True Peak สูงสุด", "number", -1.0, "", "dBTP", -30, 3, 0.1),
    L("short_term", "warn"),
    Param("short_term_max", "loudness", "Short-term สูงสุด", "number", -18.0, "หน้าต่าง 3 วินาที", "LUFS", -60, 0, 0.5),
    Param("short_term_min_duration", "loudness", "Short-term เกินนานอย่างน้อย", "number", 0.0, "", "วินาที", 0, 60, 0.1,
          advanced=True),
    L("momentary", "warn"),
    Param("momentary_max", "loudness", "Momentary สูงสุด", "number", -13.0, "หน้าต่าง 400 ms", "LUFS", -60, 0, 0.5),
    Param("momentary_min_duration", "loudness", "Momentary เกินนานอย่างน้อย", "number", 0.0, "", "วินาที", 0, 60, 0.1,
          advanced=True),
    L("lra", "off"),
    Param("lra_max", "loudness", "LRA สูงสุด", "number", 20.0, "", "LU", 1, 50, 0.5),
    # audio other
    L("silence", "warn"),
    Param("silence_threshold_db", "audio", "ระดับที่ถือว่าเงียบ", "number", -60.0, "RMS ต่อช่วง 100 ms", "dBFS", -120, -20, 1),
    Param("silence_min_duration", "audio", "เงียบนานอย่างน้อย", "number", 2.0, "", "วินาที", 0.1, 600, 0.1),
    L("silent_program", "fail"),
    L("silent_channel", "warn", "channel ใด channel หนึ่งในชุดเสียงไม่มีสัญญาณเลยทั้งไฟล์"),
    L("dropout", "warn", "เสียงหายเป็น digital silence สั้นๆ กลางไฟล์ (สั้นกว่าเกณฑ์ “เงียบ”)"),
    Param("dropout_threshold_db", "audio", "ระดับของเสียงขาด", "number", -90.0, "", "dBFS", -140, -40, 1, advanced=True),
    Param("dropout_min_ms", "audio", "ขาดนานอย่างน้อย", "number", 20.0, "", "ms", 5, 2000, 5),
    L("clipping", "warn"),
    Param("clip_threshold_dbfs", "audio", "Sample peak ถึง", "number", -0.1, "", "dBFS", -6, 0, 0.01),
    L("phase", "warn"),
    Param("phase_threshold", "audio", "Correlation ต่ำกว่า", "number", -0.5, "-1 = เฟสกลับสนิท · 0 = ไม่สัมพันธ์", "", -1, 0.5, 0.05),
    Param("phase_min_duration", "audio", "นานอย่างน้อย", "number", 1.0, "", "วินาที", 0.1, 600, 0.1),
    L("dc_offset", "warn"),
    Param("dc_threshold_pct", "audio", "DC offset เกิน", "number", 1.0, "", "%", 0.01, 50, 0.01, advanced=True),
    L("duration_mismatch", "warn", "ความยาวของ Audio stream ไม่เท่ากับภาพ"),
    Param("duration_mismatch_tolerance", "audio", "ต่างกันได้ไม่เกิน", "number", 0.5, "", "วินาที", 0, 600, 0.04,
          advanced=True),
    # spec
    L("spec", "fail"),
    Param("spec_container", "spec", "Container", "text", "", "เช่น mxf หรือ mov,mp4 (ชื่อตาม ffprobe)"),
    Param("spec_video_codec", "spec", "Video codec", "text", "", "เช่น h264, prores, mpeg2video, dnxhd"),
    Param("spec_width", "spec", "ความกว้าง", "text", "", "เช่น 1920 หรือ 1920,3840", "px"),
    Param("spec_height", "spec", "ความสูง", "text", "", "เช่น 1080", "px"),
    Param("spec_fps", "spec", "Frame rate", "text", "", "เช่น 25 หรือ 29.97,30", "fps"),
    Param("spec_scan", "spec", "Scan type", "select", "any",
          options=[("any", "ไม่ตรวจ"), ("progressive", "Progressive"), ("interlaced", "Interlaced (ใดก็ได้)"),
                   ("tff", "Interlaced TFF"), ("bff", "Interlaced BFF")]),
    Param("spec_pix_fmt", "spec", "Pixel format", "text", "", "เช่น yuv422p10le"),
    Param("spec_bit_depth", "spec", "Video bit depth", "text", "", "เช่น 10", "bit"),
    Param("spec_audio_codec", "spec", "Audio codec", "text", "", "เช่น pcm_s24le"),
    Param("spec_sample_rate", "spec", "Sample rate", "text", "", "เช่น 48000", "Hz"),
    Param("spec_audio_bit_depth", "spec", "Audio bit depth", "text", "", "เช่น 24", "bit"),
    Param("spec_audio_streams", "spec", "จำนวน Audio stream", "text", "", "เช่น 8"),
    Param("spec_audio_channels", "spec", "จำนวน Audio channel รวม", "text", "", "เช่น 8"),
    Param("spec_min_duration", "spec", "ความยาวขั้นต่ำ", "number", 0, "0 = ไม่ตรวจ", "วินาที", 0, 86400, 1),
    Param("spec_max_duration", "spec", "ความยาวสูงสุด", "number", 0, "0 = ไม่ตรวจ", "วินาที", 0, 86400, 1),
    Param("spec_require_video", "spec", "ต้องมีภาพ", "bool", False),
    Param("spec_require_audio", "spec", "ต้องมีเสียง", "bool", False),
]

# กลุ่มของค่าระดับ (L) = กลุ่มที่หัวข้อนั้นอยู่
_LEVEL_GROUP = {"black": "black", "freeze": "freeze", "stutter": "stutter", "cadence": "stutter", "frame_gap": "stutter",
                "decode_error": "stutter", "brng": "picture", "glitch": "picture", "flash": "picture",
                "field_order": "picture", "integrated": "loudness", "true_peak": "loudness", "short_term": "loudness",
                "momentary": "loudness", "lra": "loudness", "silence": "audio", "silent_program": "audio",
                "silent_channel": "audio", "dropout": "audio", "clipping": "audio", "phase": "audio",
                "dc_offset": "audio", "duration_mismatch": "audio", "spec": "spec"}
for _p in PROFILE_PARAMS:
    if _p.kind == "level":
        _p.group = _LEVEL_GROUP[_p.key[:-6]]
assert all(f"{c}_level" in {p.key for p in PROFILE_PARAMS} for c in CHECKS), "ทุกหัวข้อตรวจต้องมีค่าระดับ"

# ---------------------------------------------------------------------- ค่าของโปรแกรม
APP_GROUPS: List[Tuple[str, str, str, str]] = [
    ("watch", "Auto check (โฟลเดอร์)", "folder-simple-star", "ตรวจไฟล์ใหม่อัตโนมัติ เฉพาะโฟลเดอร์ที่กด Add folder"),
    ("queue", "การตรวจ", "lightning", "จำนวนไฟล์ที่ตรวจพร้อมกัน และลำดับคิว"),
    ("output", "Export / Report", "export", "คลิป Error shot และการบันทึกรายงานอัตโนมัติ"),
    ("notify", "การแจ้งเตือน", "bell-ringing", "แจ้งเตือนของระบบ (Notification)"),
    ("look", "หน้าตา", "palette", "ธีม สี และขนาดตัวอักษร"),
]

APP_PARAMS: List[Param] = [
    Param("watch_interval", "watch", "สแกนโฟลเดอร์ทุก", "int", 10, "", "วินาที", 2, 3600, 1),
    Param("watch_recursive", "watch", "รวมโฟลเดอร์ย่อย", "bool", True),
    Param("watch_check_existing", "watch", "ตรวจไฟล์ที่มีอยู่แล้วตอน Add folder", "bool", True,
          "ปิด = ตรวจเฉพาะไฟล์ที่เพิ่มเข้ามาหลังจากนี้"),
    Param("watch_stable_sec", "watch", "รอไฟล์นิ่งก่อนตรวจ", "int", 5,
          "ขนาดไฟล์ต้องไม่เปลี่ยนนานเท่านี้ (กันตรวจไฟล์ที่ยัง copy ไม่เสร็จ)", "วินาที", 0, 3600, 1),
    Param("watch_recheck_modified", "watch", "ตรวจใหม่เมื่อไฟล์ถูกแก้ไข", "bool", True),
    Param("file_extensions", "watch", "นามสกุลไฟล์ที่ตรวจ", "text",
          "mxf,mov,mp4,m4v,mkv,avi,ts,m2ts,mts,mpg,mpeg,webm,wav,aif,aiff,mp3,m4a,aac,flac",
          "ใช้ทั้ง Drag & drop และ Auto check · คั่นด้วยจุลภาค"),
    Param("ignore_patterns", "watch", "ไม่ตรวจไฟล์ที่ชื่อมีคำว่า", "text", "_proxy,.part,.tmp,~$",
          "คั่นด้วยจุลภาค (ไม่สนตัวพิมพ์เล็ก/ใหญ่)"),
    Param("workers", "queue", "ตรวจพร้อมกัน", "int", 0, "0 = อัตโนมัติตามจำนวน CPU", "ไฟล์", 0, 8, 1),
    Param("queue_order", "queue", "ลำดับคิว", "select", "added",
          options=[("added", "ตามลำดับที่เพิ่ม"), ("size_asc", "ไฟล์เล็กก่อน"), ("size_desc", "ไฟล์ใหญ่ก่อน")]),
    Param("history_keep", "queue", "เก็บประวัติสูงสุด", "int", 1000, "เก่าสุดถูกลบอัตโนมัติ", "รายการ", 50, 100000, 50),
    Param("clip_dir", "output", "โฟลเดอร์ Export คลิป / รายงาน", "path", "", "ว่าง = ~/Movies/Lumaloud (Windows: Videos)"),
    Param("clip_pre_roll", "output", "คลิปเริ่มก่อนจุดที่พบ", "number", 2.0, "", "วินาที", 0, 60, 0.5),
    Param("clip_post_roll", "output", "คลิปจบหลังจุดที่พบ", "number", 2.0, "", "วินาที", 0, 60, 0.5),
    Param("clip_height", "output", "ความสูงของคลิป", "select", "540",
          options=[("360", "360p"), ("540", "540p"), ("720", "720p"), ("1080", "1080p")]),
    Param("auto_report", "output", "บันทึกรายงานอัตโนมัติเมื่อตรวจเสร็จ", "select", "none",
          options=[("none", "ไม่บันทึก"), ("html", "HTML"), ("csv", "CSV"), ("json", "JSON")]),
    Param("auto_report_place", "output", "ที่เก็บรายงานอัตโนมัติ", "select", "beside",
          options=[("beside", "โฟลเดอร์เดียวกับไฟล์ที่ตรวจ"), ("clip_dir", "โฟลเดอร์ Export")]),
    Param("notify_on", "notify", "แจ้งเตือนเมื่อ", "select", "problem",
          options=[("problem", "ไม่ผ่าน / เตือน / ตรวจไม่สำเร็จ"), ("fail", "เฉพาะไม่ผ่าน"), ("all", "ทุกไฟล์"),
                   ("none", "ไม่แจ้งเตือน")]),
    Param("notify_batch_done", "notify", "แจ้งเมื่อคิวว่าง (ตรวจครบทุกไฟล์)", "bool", True),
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

# ---------------------------------------------------------------------- Preset มาตรฐาน (ทับบนค่าเริ่มต้น)
PRESETS: Dict[str, Dict[str, Any]] = {
    "ebu_r128": {"name": "EBU R128 · Broadcast", "desc": "-23 LUFS ±1 · True Peak -1 dBTP", "values": {}},
    "ebu_r128_s1": {"name": "EBU R128 s1 · โฆษณา / สั้น", "desc": "-23 LUFS · Short-term ≤ -18 · TP -1",
                    "values": {"short_term_level": "fail", "short_term_max": -18.0, "tolerance_lu": 1.0}},
    "atsc_a85": {"name": "ATSC A/85 (US)", "desc": "-24 LKFS ±2 · True Peak -2 dBTP",
                 "values": {"target_lufs": -24.0, "tolerance_lu": 2.0, "true_peak_max": -2.0, "short_term_max": -16.0,
                            "momentary_max": -12.0}},
    "arib_trb32": {"name": "ARIB TR-B32 (Japan)", "desc": "-24 LKFS ±1 · True Peak -1 dBTP",
                   "values": {"target_lufs": -24.0, "tolerance_lu": 1.0, "true_peak_max": -1.0, "short_term_max": -17.0}},
    "streaming": {"name": "Streaming / Social", "desc": "-14 LUFS ±1 · True Peak -1 dBTP (YouTube, Spotify …)",
                  "values": {"target_lufs": -14.0, "tolerance_lu": 1.0, "true_peak_max": -1.0, "short_term_max": -8.0,
                             "momentary_max": -5.0, "short_term_level": "off", "brng_level": "off",
                             "field_order_level": "off", "black_level": "warn", "silence_level": "warn"}},
    "podcast": {"name": "Podcast / Audio", "desc": "-16 LUFS ±1 · True Peak -1 dBTP",
                "values": {"target_lufs": -16.0, "tolerance_lu": 1.0, "true_peak_max": -1.0, "short_term_level": "off",
                           "momentary_level": "off"}},
    "strict": {"name": "เข้มงวด (ทุกหัวข้อ = Fail)", "desc": "ทุกหัวข้อที่เปิดอยู่นับเป็นไม่ผ่าน",
               "values": {f"{c}_level": "fail" for c in CHECKS if c not in ("lra", "cadence")}},
}


def preset_values(preset: str) -> Dict[str, Any]:
    d = dict(PROFILE_DEFAULTS)
    d.update(PRESETS.get(preset, PRESETS["ebu_r128"])["values"])
    return d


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
    """settings.json = {"active": id, "profiles": {id: {name, preset, values}}, "app": {...}}"""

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
                vals, _ = clean(p["values"], P_MAP, preset_values(p.get("preset") or "ebu_r128"))
                profiles[str(pid)] = {"name": str(p.get("name") or pid)[:60], "preset": p.get("preset") or "ebu_r128",
                                      "values": vals}
        if not profiles:
            profiles = {"ebu-r128": {"name": "EBU R128 · Broadcast", "preset": "ebu_r128", "values": preset_values("ebu_r128")}}
        active = raw.get("active") if raw.get("active") in profiles else next(iter(profiles))
        app, _ = clean(raw.get("app") or {}, A_MAP, APP_DEFAULTS)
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
            return {"id": pid, "name": p["name"], "preset": p["preset"], "values": dict(p["values"])}

    def app(self) -> Dict[str, Any]:
        with self.lock:
            return dict(self.data["app"])

    def public(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "active": self.data["active"],
                "profiles": [{"id": k, "name": v["name"], "preset": v["preset"],
                              "changed": sorted(k2 for k2, v2 in v["values"].items()
                                                if preset_values(v["preset"]).get(k2) != v2)}
                             for k, v in self.data["profiles"].items()],
                "values": dict(self.data["profiles"][self.data["active"]]["values"]),
                "app": dict(self.data["app"]),
                "schema": {"profile": [p.public() for p in PROFILE_PARAMS], "app": [p.public() for p in APP_PARAMS],
                           "profile_groups": [dict(zip(("id", "label", "icon", "desc"), g)) for g in PROFILE_GROUPS],
                           "app_groups": [dict(zip(("id", "label", "icon", "desc"), g)) for g in APP_GROUPS],
                           "checks": [{"key": k, "category": c, "title": t} for k, (c, t) in CHECKS.items()]},
                "presets": [{"id": k, "name": v["name"], "desc": v["desc"]} for k, v in PRESETS.items()],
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

    def create_profile(self, name: str, preset: Optional[str] = None, copy_from: Optional[str] = None,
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
                prof = {"name": name, "preset": src["preset"], "values": copy.deepcopy(src["values"])}
            else:
                pr = preset if preset in PRESETS else "ebu_r128"
                prof = {"name": name, "preset": pr, "values": preset_values(pr)}
            if values:
                prof["values"], _ = clean(values, P_MAP, prof["values"])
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

    def reset_profile(self, pid: str, preset: Optional[str] = None) -> None:
        with self.lock:
            if pid not in self.data["profiles"]:
                raise KeyError("ไม่พบ Profile")
            p = self.data["profiles"][pid]
            if preset in PRESETS:
                p["preset"] = preset
            p["values"] = preset_values(p["preset"])
        self.save()

    def reset_app(self) -> None:
        with self.lock:
            self.data["app"] = dict(APP_DEFAULTS)
        self.save()

    def export_profile(self, pid: str) -> Dict[str, Any]:
        p = self.profile(pid)
        return {"lumaloud_profile": 1, "name": p["name"], "preset": p["preset"], "values": p["values"]}

    def import_profile(self, data: Any) -> str:
        if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
            raise ValueError("ไฟล์นี้ไม่ใช่ Profile ของ Lumaloud")
        return self.create_profile(str(data.get("name") or "Imported"), data.get("preset"), values=data["values"])
