"""
QC Presets — ชุดค่าพารามิเตอร์สำเร็จรูป (อ้างอิงคีย์จาก parameters.py เท่านั้น)

แต่ละ preset = defaults ของ registry + ค่าที่ override  → ไม่มีค่า hardcode ซ้ำหลายที่
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from .parameters import PARAM_MAP, defaults


@dataclass
class Preset:
    key: str
    name: str
    description: str
    overrides: Dict[str, Any] = field(default_factory=dict)
    reference: str = ""
    highlights: List[str] = field(default_factory=list)

    def settings(self) -> Dict[str, Any]:
        # กฎตัดสิน Pass/Fail (rule_*) เป็นนโยบายขององค์กร — preset (เกณฑ์วัด) ไม่ไปทับ
        s = {k: v for k, v in defaults("qc").items() if PARAM_MAP[k].group != "rules"}
        for k, v in self.overrides.items():
            if k not in PARAM_MAP or PARAM_MAP[k].scope != "qc":
                raise KeyError(f"preset {self.key}: unknown QC parameter '{k}'")
            s[k] = PARAM_MAP[k].coerce(v)
        return s

    def public(self) -> Dict[str, Any]:
        return {"name": self.name, "description": self.description, "reference": self.reference,
                "highlights": self.highlights, "settings": self.settings()}


PRESETS: List[Preset] = [
    # ── EBU R128 (2020) ตามตัวอักษรของมาตรฐาน
    Preset(
        "ebu_r128", "EBU R128 (2020)",
        "Loudness ตามมาตรฐาน EBU R 128: Integrated -23.0 LUFS ±0.5 LU (ไฟล์), True Peak ≤ -1 dBTP "
        "+ R128 s1 สำหรับรายการสั้น: Short-term ≤ -18 LUFS, Momentary ≤ -15 LUFS",
        {
            "loudness_target_lufs": -23.0,
            "loudness_tolerance_lu": 0.5,        # R128: ±0.5 LU สำหรับรายการที่ normalise แบบ file-based
            "true_peak_max_dbtp": -1.0,          # R128 max permitted true peak
            "short_term_high_lufs": -18.0,       # R128 s1 (short-form): max S = -18 LUFS
            "momentary_max_lufs": -15.0,         # R128 s1: max M = -15 LUFS
            "loudness_alert_min_duration": 0.5,
            "short_term_low_lufs": -40.0,
            "silence_threshold_lufs": -60.0,
            "min_silence_duration": 1.0,
            "min_black_duration": 0.04,
        },
        reference="EBU R 128 (2020), EBU R 128 s1, EBU Tech 3341/3342",
        highlights=["-23 LUFS ±0.5", "TP ≤ -1 dBTP", "S ≤ -18", "M ≤ -15"],
    ),
    # ── Baton Standard — โปรไฟล์ Test plan ของ Interra BATON (Broadcast Delivery / EBU)
    Preset(
        "baton_standard", "Baton Standard",
        "เทียบเท่า Test Plan มาตรฐานของ Interra BATON สำหรับส่งออกอากาศ: Loudness EBU (-23 ±1 LU, TP ≤ -1 dBTP), "
        "Black frame ≥ 98% ของพิกเซล ต่อเนื่อง ≥ 2 วินาที, Silence ≤ -60 LUFS ต่อเนื่อง ≥ 2 วินาที",
        {
            "loudness_target_lufs": -23.0,
            "loudness_tolerance_lu": 1.0,
            "true_peak_max_dbtp": -1.0,
            "short_term_high_lufs": -15.0,
            "momentary_max_lufs": 0.0,           # Baton EBU test plan ไม่ตรวจ Momentary แยก
            "short_term_low_lufs": -38.0,
            "loudness_alert_min_duration": 1.0,
            "silence_threshold_lufs": -60.0,
            "min_silence_duration": 2.0,
            "luma_black_threshold": 25.0,        # ≈ ระดับ black 16 (video range) + noise margin ~ 10% ของช่วง 16-235
            "min_black_pixel_ratio": 0.98,
            "min_black_duration": 2.0,
        },
        reference="Interra BATON test plan: Black Frames / Silence / Loudness (EBU) — ค่าปรับให้ตรงกับ test plan ขององค์กรได้",
        highlights=["Black ≥ 98% · ≥ 2 s", "Silence ≥ 2 s", "-23 LUFS ±1", "TP ≤ -1 dBTP"],
    ),
    Preset(
        "atsc_a85", "ATSC A/85 (-24 LKFS)", "มาตรฐานอเมริกา: -24 ±2 LKFS, True Peak ≤ -2 dBTP",
        {"loudness_target_lufs": -24.0, "loudness_tolerance_lu": 2.0, "true_peak_max_dbtp": -2.0},
        reference="ATSC A/85:2013", highlights=["-24 LKFS ±2", "TP ≤ -2 dBTP"],
    ),
    Preset(
        "strict_qc", "Strict Master Archive QC", "เข้มงวด: -23 ±0.5 LUFS, จับจอดำทุกเฟรม, เงียบ ≥ 0.5 s",
        {"luma_black_threshold": 50.0, "min_black_pixel_ratio": 0.85, "temporal_drop_ratio": 0.30,
         "loudness_tolerance_lu": 0.5, "short_term_high_lufs": -17.0, "min_silence_duration": 0.5,
         "loudness_alert_min_duration": 0.5},
        highlights=["จอดำ 1 เฟรม", "±0.5 LU"],
    ),
    Preset(
        "fast_screen", "Fast Screening (Relaxed)", "คัดกรองเบื้องต้น: จอดำ ≥ 0.5 s, Loudness ±3 LU, เงียบ ≥ 2 s",
        {"luma_black_threshold": 35.0, "min_black_pixel_ratio": 0.95, "temporal_drop_ratio": 0.50,
         "min_black_duration": 0.5, "loudness_tolerance_lu": 3.0, "min_silence_duration": 2.0,
         "loudness_alert_min_duration": 3.0},
        highlights=["±3 LU", "จอดำ ≥ 0.5 s"],
    ),
]

PRESET_MAP: Dict[str, Preset] = {p.key: p for p in PRESETS}


def all_presets() -> Dict[str, Dict[str, Any]]:
    out = {}
    for i, p in enumerate(PRESETS):
        d = p.public()
        d["order"] = i          # Flask jsonify เรียง key ตามตัวอักษร -> ให้ UI เรียงตาม order
        out[p.key] = d
    return out
