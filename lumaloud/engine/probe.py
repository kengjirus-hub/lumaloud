"""
อ่านข้อมูลไฟล์ด้วย ffprobe -> โครงสร้างที่ engine ใช้ (ไม่ถอดรหัสภาพ/เสียง ใช้เวลาไม่ถึง 1 วินาที)
"""
from __future__ import annotations

import json
import re
import subprocess
from fractions import Fraction
from typing import Any, Dict, List, Optional

from . import binaries
from .proc import NO_WINDOW


COMMON_FPS = (23.976, 24.0, 25.0, 29.97, 30.0, 47.952, 48.0, 50.0, 59.94, 60.0, 100.0, 119.88, 120.0)


class ProbeError(RuntimeError):
    pass


def _num(v: Any, cast=float) -> Optional[float]:
    try:
        return cast(v)
    except (TypeError, ValueError):
        return None


def _rate(v: Optional[str]) -> Optional[float]:
    """'30000/1001' -> 29.97"""
    if not v or v in ("0/0", "0"):
        return None
    try:
        f = float(Fraction(v))
    except (ValueError, ZeroDivisionError):
        return None
    return round(f, 3) if f > 0 else None


def bit_depth_of(pix_fmt: str, raw: Any = None) -> int:
    if raw and str(raw).isdigit() and int(raw) > 0:
        return int(raw)
    m = re.search(r"p(\d{2})(le|be)?$", pix_fmt or "")
    if m:
        return int(m.group(1))
    return 8


def scan_of(field_order: Optional[str]) -> str:
    """field_order ของ ffprobe -> progressive / tff / bff / unknown (ตามลำดับการแสดงผล)"""
    fo = (field_order or "").lower()
    if fo == "progressive":
        return "progressive"
    if fo in ("tt", "bt"):
        return "tff"
    if fo in ("bb", "tb"):
        return "bff"
    return "unknown"


def chroma_of(pix_fmt: str) -> str:
    p = pix_fmt or ""
    for k, v in (("444", "4:4:4"), ("422", "4:2:2"), ("420", "4:2:0"), ("411", "4:1:1"), ("gray", "4:0:0")):
        if k in p:
            return v
    return ""


def probe(path: str) -> Dict[str, Any]:
    cmd = [binaries.ffprobe(), "-v", "error", "-show_format", "-show_streams", "-of", "json", path]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                             encoding="utf-8", errors="replace", **NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise ProbeError("ffprobe ใช้เวลานานเกินไป (ไฟล์อาจเสีย หรือ Drive ช้า)")
    except OSError as e:
        raise ProbeError(f"เรียก ffprobe ไม่ได้: {e}")
    if out.returncode != 0:
        msg = (out.stderr or "").strip().splitlines()
        raise ProbeError(f"อ่านไฟล์ไม่ได้: {msg[-1] if msg else 'ffprobe error'}")
    try:
        data = json.loads(out.stdout or "{}")
    except ValueError:
        raise ProbeError("ffprobe ตอบกลับไม่ถูกต้อง")
    return summarize(data)


def summarize(data: Dict[str, Any]) -> Dict[str, Any]:
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    timecode = tags.get("timecode")
    video = None
    audio: List[Dict[str, Any]] = []
    for s in streams:
        st_tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        timecode = timecode or st_tags.get("timecode")
        kind = s.get("codec_type")
        disp = s.get("disposition") or {}
        if kind == "video" and video is None and not disp.get("attached_pic"):
            pix = s.get("pix_fmt") or ""
            r_fps, a_fps = _rate(s.get("r_frame_rate")), _rate(s.get("avg_frame_rate"))
            fps = r_fps if r_fps in COMMON_FPS else (a_fps or r_fps)
            video = {
                "index": s.get("index"), "codec": s.get("codec_name") or "", "codec_long": s.get("codec_long_name") or "",
                "profile": s.get("profile") or "", "width": int(s.get("width") or 0), "height": int(s.get("height") or 0),
                "fps": fps, "r_fps": r_fps, "avg_fps": a_fps, "pix_fmt": pix, "chroma": chroma_of(pix),
                "bit_depth": bit_depth_of(pix, s.get("bits_per_raw_sample")),
                "scan": scan_of(s.get("field_order")), "field_order": s.get("field_order") or "",
                "dar": s.get("display_aspect_ratio") or "", "sar": s.get("sample_aspect_ratio") or "",
                "color_range": s.get("color_range") or "", "color_space": s.get("color_space") or "",
                "color_primaries": s.get("color_primaries") or "", "color_transfer": s.get("color_transfer") or "",
                "bit_rate": _num(s.get("bit_rate"), int), "duration": _num(s.get("duration")),
                "nb_frames": _num(s.get("nb_frames"), int), "start_time": _num(s.get("start_time")) or 0.0,
            }
        elif kind == "audio":
            audio.append({
                "index": s.get("index"), "order": len(audio), "codec": s.get("codec_name") or "",
                "sample_rate": int(s.get("sample_rate") or 0), "channels": int(s.get("channels") or 0),
                "layout": s.get("channel_layout") or "",
                "bit_depth": int(s.get("bits_per_raw_sample") or s.get("bits_per_sample") or 0),
                "bit_rate": _num(s.get("bit_rate"), int), "duration": _num(s.get("duration")),
                "language": st_tags.get("language") or "", "start_time": _num(s.get("start_time")) or 0.0,
            })
    duration = _num(fmt.get("duration"))
    if not duration:
        duration = max([x for x in [video and video.get("duration")] + [a.get("duration") for a in audio] if x] or [0.0])
    return {
        "container": fmt.get("format_name") or "", "container_long": fmt.get("format_long_name") or "",
        "duration": round(duration or 0.0, 3), "size": _num(fmt.get("size"), int), "bit_rate": _num(fmt.get("bit_rate"), int),
        "start_time": _num(fmt.get("start_time")) or 0.0, "timecode": timecode or "",
        "video": video, "audio": audio,
        "audio_channels_total": sum(a["channels"] for a in audio),
        "streams": len(streams),
    }
