"""
Parameter Registry — ที่เดียวที่นิยามพารามิเตอร์ทุกตัวของระบบ

ทุกพารามิเตอร์ (ค่า QC, path, ระบบ) ถูกประกาศเป็น `Param` หนึ่งตัว:
  - ชนิดข้อมูล / ค่าเริ่มต้น / ช่วง min-max / step / หน่วย
  - หมวด (group) + ป้ายภาษาไทย + คำอธิบาย
  - `level`: "personal" = ทุกคนปรับเองได้ มีผลเฉพาะบัญชีตัวเอง (ค่ากลาง = ค่าเริ่มต้น ปรับโดย Administrator)
             "basic"    = ค่ากลาง มีผลกับทุกคน — ผู้มีสิทธิ์ settings.edit ปรับได้ (เกณฑ์ตัดสิน ผ่าน/ไม่ผ่าน)
             "advanced" = เห็น/ปรับได้เฉพาะ Administrator (path, ค่าระบบ, ค่าลึก)
  - `scope`: "qc" = ส่งให้ engine | "system" = ค่าระบบ | "ui" = การแสดงผลบนหน้าเว็บอย่างเดียว
UI หน้า Settings สร้างฟอร์มจาก schema นี้อัตโนมัติ — เพิ่มพารามิเตอร์ใหม่ได้ที่ไฟล์นี้ไฟล์เดียว
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

from ..engine import qc_rules


@dataclass(frozen=True)
class Param:
    key: str
    type: str                 # float | int | bool | str | text | path | choice | int_or_auto
    default: Any
    group: str
    label: str
    help: str = ""
    unit: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    step: Optional[float] = None
    choices: Optional[List[Any]] = None
    level: str = "basic"      # personal | basic | advanced
    scope: str = "qc"         # qc = เกณฑ์ตรวจ (อยู่ใน preset/ส่งให้ engine) | system = ค่าระบบ | ui = หน้าเว็บ

    def coerce(self, v: Any) -> Any:
        """แปลง + clamp ค่าที่รับมาจาก UI/API ให้ถูกชนิด; ValueError ถ้าแปลงไม่ได้"""
        t = self.type
        if t == "bool":
            return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on")
        if t == "int_or_auto":
            if v in (None, "", "auto", "null"):
                return None
            v = int(float(v))
        elif t == "int":
            v = int(float(v))
        elif t == "float":
            v = float(v)
        elif t == "text":          # หลายบรรทัด (เช่น Mapping Path)
            return str(v if v is not None else "").replace("\r\n", "\n").strip()
        elif t in ("str", "path"):
            v = str(v).strip()
            if t == "path" and not v:
                raise ValueError(f"{self.key}: path ว่างไม่ได้")
            return v
        elif t == "choice":
            if v not in (self.choices or []):
                raise ValueError(f"{self.key}: ต้องเป็นหนึ่งใน {self.choices}")
            return v
        if self.min is not None:
            v = max(type(v)(self.min), v)
        if self.max is not None:
            v = min(type(v)(self.max), v)
        return v

    def public(self) -> Dict[str, Any]:
        return asdict(self)


# ── กลุ่ม (ลำดับ = ลำดับที่แสดงในหน้า Settings) — (key, ป้าย, icon, แท็บย่อย)
#    แท็บย่อยของหน้า Settings: qc = เกณฑ์ตรวจ QC · files = Error Shot / ไฟล์ · system = ระบบ (ปุ่มแท็บอยู่ใน index.html)
GROUPS = [
    ("video", "เกณฑ์ภาพ (Video)", "ph-monitor", "qc"),
    ("loudness", "Loudness — EBU R128 / ITU-R BS.1770", "ph-speaker-high", "qc"),
    ("audio", "เสียงเงียบ / Track", "ph-waveform", "qc"),
    ("phase", "Phase / Polarity Checker", "ph-wave-sine", "qc"),
    ("rules", "กฎตัดสิน Pass / Fail (Focus Value)", "ph-gavel", "qc"),
    ("error_shot", "Sync Error Shot", "ph-film-slate", "files"),
    ("output", "การแยกไฟล์ผลลัพธ์", "ph-arrows-split", "files"),
    ("paths", "Paths (โฟลเดอร์)", "ph-folder", "files"),
    ("online", "Online Folder (Mapping Path)", "ph-cloud", "files"),
    ("distribution", "Standalone / หน้าดาวน์โหลด", "ph-download-simple", "files"),
    ("engine", "Engine / ระบบ", "ph-cpu", "system"),
    ("loop", "Loop Monitor", "ph-arrows-clockwise", "system"),
    ("auth", "การเข้าใช้งาน / สมัครสมาชิก", "ph-shield-check", "system"),
    ("display", "การแสดงผล", "ph-layout", "system"),
]

PARAMS: List[Param] = [
    # ── video (basic)
    Param("luma_black_threshold", "float", 45.0, "video", "Luma Black Threshold",
          "ค่าความสว่าง (0-255) ที่พิกเซลถือว่าเป็นสีดำ", "Y", 0, 100, 1),
    Param("min_black_pixel_ratio", "float", 0.90, "video", "Min Black Pixel Ratio",
          "สัดส่วนพิกเซลดำในเฟรมที่ถือว่าทั้งเฟรมเป็นจอดำ", "", 0.5, 1.0, 0.01),
    Param("min_black_duration", "float", 0.04, "video", "ระยะเวลาจอดำขั้นต่ำ",
          "จอดำต้องยาวอย่างน้อยเท่านี้จึงนับเป็นปัญหา (0.04 s = 1 เฟรม @25fps)", "s", 0, 10, 0.04),
    Param("temporal_drop_ratio", "float", 0.40, "video", "Temporal Drop Ratio (1-Frame Drop)",
          "ความสว่างดิ่งลงเทียบเฟรมข้างเคียง ≥ ค่านี้ = ภาพหลุด 1 เฟรม", "", 0.1, 0.9, 0.05, level="advanced"),
    # ── loudness (basic)
    Param("loudness_target_lufs", "float", -23.0, "loudness", "Integrated Target",
          "ค่า Integrated Loudness เป้าหมายของทั้งรายการ", "LUFS", -31, -14, 0.5),
    Param("loudness_tolerance_lu", "float", 1.0, "loudness", "Tolerance",
          "ช่วงที่ยอมให้ Integrated คลาดจากเป้าได้ (บวก/ลบ)", "LU", 0.1, 5, 0.1),
    Param("true_peak_max_dbtp", "float", -1.0, "loudness", "Max True Peak",
          "True Peak สูงสุดที่ยอมรับ (oversampled 4×)", "dBTP", -6, 0, 0.5),
    Param("short_term_high_lufs", "float", -15.0, "loudness", "Short-term สูงสุด",
          "Short-term (3 s) เกินค่านี้ = ดังเกิน", "LUFS", -30, -5, 0.5),
    Param("short_term_low_lufs", "float", -38.0, "loudness", "Short-term ต่ำสุด",
          "Short-term ต่ำกว่าค่านี้ (แต่ยังไม่เงียบ) = เบาเกิน", "LUFS", -60, -20, 0.5),
    Param("momentary_max_lufs", "float", 0.0, "loudness", "Momentary สูงสุด",
          "Momentary (400 ms) เกินค่านี้ = ดังเกิน (0 = ปิดการตรวจ)", "LUFS", -30, 0, 0.5, level="advanced"),
    Param("loudness_alert_min_duration", "float", 1.0, "loudness", "ระยะเวลา Alert ขั้นต่ำ",
          "ดัง/เบาเกินต้องต่อเนื่องอย่างน้อยเท่านี้จึงแจ้งเตือน", "s", 0.1, 10, 0.1, level="advanced"),
    # ── audio
    Param("silence_threshold_lufs", "float", -60.0, "audio", "เกณฑ์เงียบ",
          "Momentary ต่ำกว่านี้ = เงียบ", "LUFS", -90, -40, 1),
    Param("min_silence_duration", "float", 1.0, "audio", "ระยะเวลาเงียบขั้นต่ำ",
          "ช่วงเงียบต้องยาวอย่างน้อยเท่านี้จึงบันทึก", "s", 0.1, 30, 0.1),
    Param("expected_audio_tracks", "int_or_auto", None, "audio", "จำนวน Audio Track ที่ต้องมี",
          "นับ Audio Track (stream) ของไฟล์ — เช่น MXF 1 track × 8 ch = 1, MXF mono 8 track = 8 · Auto = ไม่บังคับ",
          "track", 1, 32, 1),
    Param("expected_audio_channels", "int_or_auto", None, "audio", "จำนวน Channel ที่ต้องมี (รวมทุก Track)",
          "นับ channel รวมทุก Audio Track — เช่น 1 track × 8 ch = 8, 4 track × 2 ch = 8 · Auto = ไม่บังคับ",
          "ch", 1, 64, 1),
    # ── phase / polarity (qcsuite/engine/phase.py)
    Param("phase_check_enabled", "bool", True, "phase", "ตรวจ Phase / Polarity",
          "วัด Phase Correlation ของคู่ channel (L/R) — หา track ที่กลับขั้ว (Inverted) และช่วงที่เฟสกลับ"),
    Param("phase_pairs", "str", "auto", "phase", "คู่ Channel ที่ตรวจ",
          "auto = Audio Track หลาย channel จับคู่ Ch1/Ch2, Ch3/Ch4 … (layout 5.1 / 7.1 = L/R + Ls/Rs), "
          "mono track เรียงกันจับคู่ A1/A2, A3/A4 … · หรือกำหนดเอง เช่น A1Ch1-A1Ch2, A2-A3 "
          "(หรือเลข channel รวม 1-2, 3-4)"),
    Param("phase_invert_threshold", "float", -0.5, "phase", "เกณฑ์ Inverted (ทั้งรายการ)",
          "Correlation ทั้งรายการ ≤ ค่านี้ = Polarity กลับเฟส (-1 = กลับขั้วสมบูรณ์)", "corr", -1.0, 0.0, 0.05),
    Param("phase_out_threshold", "float", -0.3, "phase", "เกณฑ์ช่วงเฟสกลับ",
          "Correlation ต่อหน้าต่าง ต่ำกว่าค่านี้ = ช่วง Out of Phase", "corr", -1.0, 0.5, 0.05),
    Param("phase_min_duration", "float", 1.0, "phase", "ระยะเวลาเฟสกลับขั้นต่ำ",
          "ช่วงเฟสกลับต้องต่อเนื่องอย่างน้อยเท่านี้จึงนับเป็นปัญหา", "s", 0.1, 30, 0.1),
    Param("phase_window_sec", "float", 0.4, "phase", "หน้าต่างวัด Correlation",
          "ความยาวหน้าต่างที่ใช้คำนวณ correlation แต่ละจุด (phase meter ทั่วไป ≈ 0.3–0.4 s)", "s", 0.1, 3.0, 0.1,
          level="advanced"),
    Param("phase_min_level_dbfs", "float", -45.0, "phase", "ระดับเสียงขั้นต่ำที่นับ",
          "หน้าต่างที่ channel ใดเบากว่านี้ (RMS) ไม่นำมาคิด correlation", "dBFS", -90, -20, 1, level="advanced"),
    # ── rules: ระดับความรุนแรงของแต่ละหัวข้อ (fail = Focus Value -> FAILED, warn = เตือน แต่ผ่าน, ignore = ไม่ตัดสิน)
    *[Param(qc_rules.param_key(k), "choice", default, "rules", label,
            desc if k == "metadata" else
            f"{desc} — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน",
            choices=list(qc_rules.LEVELS))
      for k, label, default, desc in qc_rules.RULES],
    # ── error shot
    Param("error_shot_enabled", "bool", True, "error_shot", "สร้าง Sync Error Shot อัตโนมัติ",
          "ตัดคลิปภาพ+เสียงรอบจุดที่พบปัญหาทุกครั้งที่ไฟล์ไม่ผ่าน"),
    Param("error_shot_pre_roll", "float", 2.0, "error_shot", "ตัดก่อนจุดปัญหา",
          "ความยาวคลิปก่อนจุดปัญหา — ใช้กับงานที่คุณสั่งตรวจ / Update / Auto ที่คุณเปิด", "s", 0, 60, 0.5,
          level="personal"),
    Param("error_shot_post_roll", "float", 2.0, "error_shot", "ตัดหลังจุดปัญหา",
          "ความยาวคลิปหลังจุดปัญหา — ใช้กับงานที่คุณสั่งตรวจ / Update / Auto ที่คุณเปิด", "s", 0, 60, 0.5,
          level="personal"),
    Param("error_shot_max_clips", "int", 30, "error_shot", "จำนวนคลิปสูงสุดต่อไฟล์",
          "ถ้าเกิน เลือกจุดสำคัญก่อน (จอดำ > True Peak > ดังเกิน > เงียบ > เบาเกิน)", "คลิป", 1, 200, 1,
          level="advanced"),
    Param("error_shot_height", "int", 540, "error_shot", "ความสูงคลิป (px)", "ความละเอียดคลิปพรีวิว",
          "px", 240, 1080, 2, level="advanced"),

    # ── paths (admin only, system)
    Param("input_dir", "path", "data/input", "paths", "Input / Watch Folder",
          "โฟลเดอร์ไฟล์ที่รอตรวจ (relative = นับจากโฟลเดอร์โปรเจกต์)", level="advanced", scope="system"),
    Param("output_dir", "path", "data/output", "paths", "Report Output", "รายงาน JSON/Log",
          level="advanced", scope="system"),
    Param("passed_dir", "path", "data/passed", "paths", "โฟลเดอร์ไฟล์ผ่าน", level="advanced", scope="system"),
    Param("failed_dir", "path", "data/failed", "paths", "โฟลเดอร์ไฟล์ Error", level="advanced", scope="system"),
    Param("error_shots_dir", "path", "data/error_shots", "paths", "โฟลเดอร์ Error Shots",
          level="advanced", scope="system"),
    Param("upload_max_gb", "int", 50, "paths", "ขนาดไฟล์อัปโหลดสูงสุด",
          "ไฟล์ที่ผู้ใช้อัปโหลดจากเครื่องตัวเองเข้า Input (Monitoring → เลือกไฟล์ตรวจ) ต้องไม่ใหญ่กว่านี้", "GB", 1, 2000, 1,
          level="advanced", scope="system"),
    # ── online folder (admin only, system) — รายละเอียด: qcsuite/services/sources.py
    Param("online_sources", "text", "", "online", "Mapping Path ของ Online Folder",
          "บรรทัดละ 1 รายการ: ID | path บน macOS | path บน Windows | path บน Linux "
          "(ใส่ path เดียว = ใช้กับทุก OS · บรรทัดที่ขึ้นต้นด้วย # = หมายเหตุ) "
          "เช่น QC_NAS | /Volumes/QC_NAS | \\\\nas01\\QC_NAS — path คือ root ที่มี input/ output/ passed/ failed/ "
          "error_shots/ · Manual เห็นไฟล์ทั้ง Offline และ Online · Auto เช็ค Online ทุก 60 วินาทีเสมอ · "
          "ไฟล์ Online ถูกย้าย (move) ไป passed/failed ของ Online เสมอ และมี claim lock กันหลายเครื่องตรวจซ้ำ",
          level="advanced", scope="system"),
    # ── distribution: ตัวติดตั้ง Standalone (หน้า /download เปิดได้โดยไม่ต้อง login) — qcsuite/services/distribution.py
    Param("standalone_dist_dir", "path", "Snapshot", "distribution", "โฟลเดอร์ Snapshot ของ Standalone",
          "โฟลเดอร์ (หรือ Map Drive / SMB) ที่เก็บตัวติดตั้งแยกตามเวอร์ชัน: <เวอร์ชัน>/QCSuite-Standalone-<เวอร์ชัน>-"
          "<macOS|Windows>-<arm64|x64>.dmg / -Setup.exe (build.py --publish สร้างให้) — หน้า /download และปุ่มอัปเดต"
          "ในแอป Standalone ใช้ไฟล์จากที่นี่ (ไฟล์ชื่ออื่นไม่แสดง)",
          level="advanced", scope="system"),
    Param("standalone_share_path", "str", "", "distribution", "Path ของ Share ที่แสดงบนหน้าดาวน์โหลด",
          "path ที่เครื่องผู้ใช้เปิดเองได้ เช่น \\\\nas01\\QC_Dist\\Standalone หรือ smb://nas01/QC_Dist/Standalone "
          "— เว้นว่าง = ไม่แสดง", level="advanced", scope="system"),
    Param("standalone_signin_days", "int", 7, "distribution", "อายุการ Sign in ของ Standalone",
          "แอป Standalone ตรวจไฟล์ได้โดยไม่ต้อง Sign in — Sign in ใช้เฉพาะบริการที่ติดต่อ Server (อัปเดต) "
          "และใช้ได้นานเท่านี้ก่อนต้อง Sign in ใหม่", "วัน", 1, 90, 1,
          level="advanced", scope="system"),
    # ── output sorting
    Param("auto_sort", "bool", True, "output", "แยกไฟล์อัตโนมัติ",
          "ไฟล์ผ่าน → passed อัตโนมัติ, ไม่ผ่าน → รอผู้ใช้ Approve/Eject", level="advanced", scope="system"),
    Param("transfer_mode", "choice", "move", "output", "วิธีแยกไฟล์", "move = ย้าย / copy = คัดลอก",
          choices=["move", "copy"], level="advanced", scope="system"),
    # ── engine
    Param("max_workers", "int", 2, "engine", "ตรวจพร้อมกัน (ไฟล์)", "", "ไฟล์", 1, 8, 1,
          level="advanced", scope="system"),
    Param("max_log_entries", "int", 2000, "engine", "จำนวน Log ในหน่วยความจำ", "", "รายการ", 200, 20000, 100,
          level="advanced", scope="system"),
    # ── loop
    Param("loop_interval_seconds", "int", 5, "loop", "สแกน Offline Folder ทุก",
          "ความถี่ที่โหมด Auto สแกนโฟลเดอร์ Input ในเครื่อง (Online Folder สแกนทุก 60 วินาทีเสมอ)",
          "s", 1, 3600, 1, level="advanced", scope="system"),
    Param("loop_file_pattern", "str", "*.mxf", "loop", "รูปแบบไฟล์",
          "ไฟล์ที่โหมด Auto จะตรวจ — ไม่สนตัวพิมพ์ใหญ่/เล็ก (A.MXF ตรง *.mxf) · หลายแบบคั่นด้วย , เช่น *.mxf, *.mp4 · "
          "*.* = วิดีโอทุกชนิดที่รองรับ (mxf mp4 mov mkv avi ts)",
          level="advanced", scope="system"),
    Param("loop_auto_start", "bool", False, "loop", "เริ่ม Loop อัตโนมัติตอนเปิดระบบ", level="advanced", scope="system"),

    # ── auth (admin only, system) — ค่าเริ่มต้นอ่านจาก config.yaml หัวข้อ auth: · มีผลทันทีไม่ต้องรีสตาร์ท
    Param("auth_registration", "choice", "approval", "auth", "การสมัครสมาชิกเอง",
          "open = สมัครแล้วใช้ได้ทันที · approval = รอ Administrator อนุมัติ · closed = Administrator สร้างบัญชีให้เท่านั้น",
          choices=["open", "approval", "closed"], level="advanced", scope="system"),
    Param("auth_default_group", "str", "viewer", "auth", "กลุ่มของผู้สมัครใหม่",
          "ชื่อกลุ่ม (เช่น viewer) ที่ผู้สมัครเองได้รับ — ต้องเป็นกลุ่มที่มีอยู่", level="advanced", scope="system"),
    Param("auth_allowed_email_domains", "str", "", "auth", "โดเมนอีเมลที่อนุญาต",
          "คั่นด้วยจุลภาค เช่น thairath.co.th, example.com — เว้นว่าง = ทุกโดเมน", level="advanced", scope="system"),
    Param("auth_password_min_length", "int", 8, "auth", "รหัสผ่านยาวอย่างน้อย",
          "จำนวนตัวอักษรขั้นต่ำ (ต้องมีทั้งตัวอักษรและตัวเลข)", "ตัว", 6, 64, 1, level="advanced", scope="system"),
    Param("auth_session_hours", "float", 12.0, "auth", "อายุ Session",
          "login ค้างไว้ได้นานเท่านี้ก่อนต้อง login ใหม่ (มีผลกับการ login ครั้งถัดไป)", "ชม.", 1, 720, 1,
          level="advanced", scope="system"),

    # ── display (personal, ui) — มีผลเฉพาะหน้าจอของผู้ใช้แต่ละคน
    Param("ui_theme", "choice", "dark", "display", "ธีม",
          "dark = มืด (ค่าเริ่มต้น) · neon = Sci-Fi นีออน · amber = Terminal สีอำพัน · light = สว่าง",
          choices=["dark", "neon", "amber", "light"], level="personal", scope="ui"),
    Param("ui_lang", "choice", "th", "display", "ภาษา", "th = ไทย · en = English",
          choices=["th", "en"], level="personal", scope="ui"),
    Param("ui_loud_series", "choice", "s", "display", "กราฟ Loudness เริ่มต้น",
          "ชุดข้อมูลที่แสดงเมื่อเปิดผลตรวจ", choices=["s", "m"], level="personal", scope="ui"),
    Param("ui_feed_filter", "choice", "all", "display", "ตัวกรองรายการตรวจเริ่มต้น",
          "ตัวกรองที่ใช้เมื่อเปิดหน้า Monitoring",
          choices=["all", "active", "bad", "ok", "old"], level="personal", scope="ui"),
    Param("ui_log_autoscroll", "bool", True, "display", "Log เลื่อนอัตโนมัติ", "เลื่อนไปบรรทัดล่าสุดเมื่อมี Log ใหม่",
          level="personal", scope="ui"),
    Param("ui_toast_seconds", "float", 3.5, "display", "แสดงข้อความแจ้ง (Toast) นาน", "", "s", 1.5, 15, 0.5,
          level="personal", scope="ui"),
]

PARAM_MAP: Dict[str, Param] = {p.key: p for p in PARAMS}
QC_KEYS = [p.key for p in PARAMS if p.scope == "qc"]
SYSTEM_KEYS = [p.key for p in PARAMS if p.scope == "system"]
PERSONAL_KEYS = [p.key for p in PARAMS if p.level == "personal"]
LEVEL_LABELS = {"personal": "ส่วนตัว", "basic": "ค่ากลาง", "advanced": "Administrator"}


def defaults(scope: Optional[str] = None) -> Dict[str, Any]:
    return {p.key: p.default for p in PARAMS if scope is None or p.scope == scope}


def schema(include_advanced: bool, levels: Optional[List[str]] = None) -> Dict[str, Any]:
    """schema สำหรับ UI — ไม่ส่งพารามิเตอร์ advanced ให้ผู้ใช้ที่ไม่ใช่ admin เลย
    ค่ากลาง: basic (+ advanced และค่าเริ่มต้นของ personal สำหรับ admin) | levels=["personal"]: ฟอร์มค่าส่วนตัว"""
    if levels is None:
        levels = ["basic", "advanced", "personal"] if include_advanced else ["basic"]
    ps = [p.public() for p in PARAMS if p.level in levels]
    used = {p["group"] for p in ps}
    return {"groups": [{"key": k, "label": l, "icon": i, "section": s} for k, l, i, s in GROUPS if k in used],
            "params": ps}
