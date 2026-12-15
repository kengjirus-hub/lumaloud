"""ตรวจสเปกไฟล์ (ffprobe) กับค่าที่ตั้งไว้ — ช่องที่เว้นว่าง / 0 = ไม่ตรวจ
ช่องข้อความใส่ได้หลายค่าคั่นด้วยจุลภาค เช่น "mxf,mov" หรือ "h264,prores"
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .checks import finding


def _opts(v: Any) -> List[str]:
    return [x.strip().lower() for x in str(v or "").split(",") if x.strip()]


def _match_text(actual: str, expected: Any) -> Optional[bool]:
    opts = _opts(expected)
    if not opts:
        return None
    a = (actual or "").lower()
    return any(o == a or o in a.split(",") for o in opts)


def _match_num(actual: Optional[float], expected: Any, tol: float = 0.0) -> Optional[bool]:
    opts = []
    for x in _opts(expected):
        try:
            opts.append(float(x))
        except ValueError:
            continue
    opts = [o for o in opts if o > 0]
    if not opts:
        return None
    if actual is None:
        return False
    return any(abs(actual - o) <= tol + 1e-9 for o in opts)


def check(info: Dict[str, Any], st: Dict[str, Any]) -> Dict[str, Any]:
    """-> {"rows": [{field, label, expected, actual, ok}], "findings": [...]}"""
    v = info.get("video") or {}
    audio = info.get("audio") or []
    rows: List[Dict[str, Any]] = []

    def row(field, label, expected, actual, ok):
        if ok is None:
            return
        rows.append({"field": field, "label": label, "expected": str(expected), "actual": "-" if actual in (None, "") else str(actual),
                     "ok": bool(ok)})

    row("container", "Container", st["spec_container"], info.get("container"), _match_text(info.get("container", ""), st["spec_container"]))
    if v or _opts(st["spec_video_codec"]):
        row("video_codec", "Video codec", st["spec_video_codec"], v.get("codec"), _match_text(v.get("codec", ""), st["spec_video_codec"]))
    row("width", "ความกว้าง (px)", st["spec_width"], v.get("width"), _match_num(v.get("width"), st["spec_width"]))
    row("height", "ความสูง (px)", st["spec_height"], v.get("height"), _match_num(v.get("height"), st["spec_height"]))
    row("fps", "Frame rate", st["spec_fps"], v.get("fps"), _match_num(v.get("fps"), st["spec_fps"], 0.01))
    scan = st["spec_scan"]
    if scan and scan != "any":
        actual = v.get("scan") or "-"
        ok = actual in ("tff", "bff") if scan == "interlaced" else actual == scan
        row("scan", "Scan type", scan, actual, ok)
    row("pix_fmt", "Pixel format", st["spec_pix_fmt"], v.get("pix_fmt"), _match_text(v.get("pix_fmt", ""), st["spec_pix_fmt"]))
    row("bit_depth", "Video bit depth", st["spec_bit_depth"], v.get("bit_depth"), _match_num(v.get("bit_depth"), st["spec_bit_depth"]))
    if audio or _opts(st["spec_audio_codec"]):
        codecs = ",".join(sorted({a["codec"] for a in audio})) or "-"
        ok = _match_text("", st["spec_audio_codec"])
        if ok is not None:
            ok = bool(audio) and all(_match_text(a["codec"], st["spec_audio_codec"]) for a in audio)
        row("audio_codec", "Audio codec", st["spec_audio_codec"], codecs, ok)
    rates = sorted({a["sample_rate"] for a in audio})
    ok = _match_num(None, st["spec_sample_rate"])
    if ok is not None:
        ok = bool(audio) and all(_match_num(r, st["spec_sample_rate"]) for r in rates)
    row("sample_rate", "Sample rate (Hz)", st["spec_sample_rate"], ",".join(map(str, rates)), ok)
    depths = sorted({a["bit_depth"] for a in audio if a["bit_depth"]})
    ok = _match_num(None, st["spec_audio_bit_depth"])
    if ok is not None:
        ok = bool(depths) and all(_match_num(d, st["spec_audio_bit_depth"]) for d in depths)
    row("audio_bit_depth", "Audio bit depth", st["spec_audio_bit_depth"], ",".join(map(str, depths)), ok)
    row("audio_streams", "จำนวน Audio stream", st["spec_audio_streams"], len(audio), _match_num(len(audio), st["spec_audio_streams"]))
    row("audio_channels", "จำนวน Audio channel รวม", st["spec_audio_channels"], info.get("audio_channels_total"),
        _match_num(info.get("audio_channels_total"), st["spec_audio_channels"]))
    dur = info.get("duration") or 0.0
    mn, mx = float(st["spec_min_duration"] or 0), float(st["spec_max_duration"] or 0)
    if mn > 0:
        row("min_duration", "ความยาวขั้นต่ำ (วินาที)", f"≥ {mn:g}", round(dur, 2), dur >= mn)
    if mx > 0:
        row("max_duration", "ความยาวสูงสุด (วินาที)", f"≤ {mx:g}", round(dur, 2), dur <= mx)
    if st.get("spec_require_video") and not v:
        rows.append({"field": "has_video", "label": "ต้องมีภาพ", "expected": "มี", "actual": "ไม่มี", "ok": False})
    if st.get("spec_require_audio") and not audio:
        rows.append({"field": "has_audio", "label": "ต้องมีเสียง", "expected": "มี", "actual": "ไม่มี", "ok": False})
    fs = [finding("spec", None, None, f"{r['label']}: ได้ {r['actual']} (ต้องการ {r['expected']})", value=r["field"])
          for r in rows if not r["ok"]]
    return {"rows": rows, "findings": fs}
