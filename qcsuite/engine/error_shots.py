"""
Error Shot extractor — ตัดคลิปภาพ+เสียง (sync) รอบจุดที่ตรวจพบปัญหา

- ช่วงตัด = [start - pre_roll, end + post_roll]  (ตั้งค่าได้)
- incident ที่ช่วงตัดซ้อนกันจะรวมเป็นคลิปเดียว
- ใช้ ffmpeg: -ss ก่อน -i (seek เร็ว) + re-encode = frame-accurate และเสียงตรงกับภาพ
- ไฟล์ interlaced (1080i50) จะถูก deinterlace (yadif) เพื่อดูบนเว็บได้
- เสียง preview = Track 1+2 (stereo) หรือ track ที่กำหนด
"""
import json
import os
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from .loudness import audio_layout

from .binaries import ffmpeg as _ffmpeg, ffprobe as _ffprobe

FFMPEG = _ffmpeg()
FFPROBE = _ffprobe()

KIND_LABEL = {
    "BLACK": "จอดำ",
    "TRUE_PEAK": "True Peak เกิน",
    "TOO_LOUD": "เสียงดังเกิน",
    "TOO_LOW": "เสียงเบาเกิน",
    "SILENCE": "เสียงเงียบ",
    "PHASE": "เฟสกลับ (Out of Phase)",
}


def _probe(path: str) -> Dict[str, Any]:
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries",
         "stream=index,codec_type,channels,field_order:format=duration", "-of", "json", path],
        capture_output=True, text=True, timeout=60)
    data = json.loads(out.stdout or "{}")
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    return {
        "duration": float((data.get("format") or {}).get("duration") or 0.0),
        "interlaced": bool(v and v.get("field_order") not in (None, "progressive", "unknown")),
        "has_video": v is not None,
        "audio_channels": [int(a.get("channels") or 1) for a in audio],
    }


KIND_PRIORITY = {"BLACK": 0, "TRUE_PEAK": 1, "PHASE": 2, "TOO_LOUD": 3, "SILENCE": 4, "TOO_LOW": 5}


def _merge_runs(inc: List[Dict[str, Any]], gap: float) -> List[Dict[str, Any]]:
    """รวม incident ชนิดเดียวกัน/track เดียวกันที่ห่างกันไม่เกิน gap วินาที
    (รายงานเก่าแบบ dBFS มี alert สั้นๆ เป็นร้อยรายการ — ถ้าไม่รวมจะกินโควต้าคลิปหมด)"""
    out: List[Dict[str, Any]] = []
    last: Dict[Any, Dict[str, Any]] = {}
    for i in sorted(inc, key=lambda x: (x["start"], x["end"])):
        key = (i["kind"], i["track"])
        p = last.get(key)
        if p is not None and i["start"] - p["end"] <= gap:
            p["end"] = max(p["end"], i["end"])
            p["count"] = p.get("count", 1) + 1
        else:
            n = dict(i)
            out.append(n)
            last[key] = n
    return out


def collect_incidents(results: Dict[str, Any], kinds: Optional[List[str]] = None,
                      merge_gap: float = 2.0) -> List[Dict[str, Any]]:
    kinds = kinds or ["BLACK", "TRUE_PEAK", "TOO_LOUD", "TOO_LOW", "SILENCE", "PHASE"]
    inc = []
    lay = audio_layout(results.get("audio_tracks_stats", []))
    where = lambda ti: (lay.get(ti) or {}).get("label")       # "A1 Ch3" — ตำแหน่งจริงในไฟล์
    if "BLACK" in kinds:
        for b in results.get("black_periods", []):
            inc.append({"kind": "BLACK", "start": b["start"], "end": b["end"], "track": None})
    for t in results.get("audio_tracks_stats", []):
        if t.get("is_silent_track"):
            continue  # ทั้ง track เงียบ = ปัญหาระดับไฟล์ ไม่ต้องตัดคลิปทั้งเรื่อง
        for a in t.get("volume_alerts", []):
            if a.get("type") in kinds:
                inc.append({"kind": a["type"], "start": a["start"], "end": a["end"], "track": t["track_index"],
                            "where": where(t["track_index"])})
        if "SILENCE" in kinds:
            for s in t.get("silence_periods", []):
                inc.append({"kind": "SILENCE", "start": s["start"], "end": s["end"], "track": t["track_index"],
                            "where": where(t["track_index"])})
    if "PHASE" in kinds:   # ช่วงเฟสกลับ (กลับขั้วทั้ง track = ปัญหาระดับไฟล์ ไม่ตัดคลิป)
        for p in (results.get("phase_check") or {}).get("pairs", []):
            for r in p.get("out_of_phase_periods", []):
                inc.append({"kind": "PHASE", "start": r["start"], "end": r["end"], "track": p["pair"][0] - 1,
                            "where": p.get("label")})
    inc = _merge_runs(inc, merge_gap)
    inc.sort(key=lambda x: (x["start"], x["end"]))
    return inc


def plan_shots(incidents: List[Dict[str, Any]], pre: float, post: float, duration: float,
               max_shots: int = 30, max_incident_len: float = 20.0) -> List[Dict[str, Any]]:
    """incident ยาวมาก (เช่น เงียบ 3 นาที) ตัดเฉพาะช่วงต้น max_incident_len วินาที + post-roll
    ถ้าเกินโควต้า เก็บคลิปที่สำคัญก่อน (จอดำ > True Peak > ดังเกิน > เงียบ > เบาเกิน) แล้วเรียงตามเวลา"""
    shots: List[Dict[str, Any]] = []
    for i in incidents:
        a = max(0.0, i["start"] - pre)
        b = min(i["end"], i["start"] + max_incident_len) + post
        if duration > 0:
            b = min(duration, b)
        if shots and a <= shots[-1]["clip_end"]:
            s = shots[-1]
            s["clip_end"] = max(s["clip_end"], b)
            s["incidents"].append(i)
        else:
            shots.append({"clip_start": a, "clip_end": b, "incidents": [i]})
    if len(shots) > max_shots:
        rank = lambda s: (min(KIND_PRIORITY.get(i["kind"], 9) for i in s["incidents"]), s["clip_start"])
        shots = sorted(sorted(shots, key=rank)[:max_shots], key=lambda s: s["clip_start"])
    return shots


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")[:60] or "clip"


def _tc(sec: float) -> str:
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"{h:02d}-{m:02d}-{s:02d}"


def _audio_args(channels: List[int], tracks: List[int]) -> List[str]:
    """Build -filter_complex + maps for a stereo preview of the requested tracks (1-based)."""
    if not channels:
        return ["-an"]
    total = sum(channels)
    pick = [t - 1 for t in tracks if 0 < t <= total] or [0]
    l = pick[0]
    r = pick[1] if len(pick) > 1 else pick[0]
    if len(channels) == 1:
        merged = "[0:a:0]"
    else:
        merged_in = "".join(f"[0:a:{i}]" for i in range(len(channels)))
        merged = f"{merged_in}amerge=inputs={len(channels)}"
    if len(channels) == 1:
        fc = f"{merged}pan=stereo|c0=c{l}|c1=c{r}[aout]"
    else:
        fc = f"{merged}[am];[am]pan=stereo|c0=c{l}|c1=c{r}[aout]"
    return ["-filter_complex", fc, "-map", "[aout]", "-c:a", "aac", "-b:a", "128k", "-ar", "48000"]


def audio_options(src_path: str) -> List[Dict[str, Any]]:
    """ทุก channel ของไฟล์ต้นฉบับ สำหรับเลือกฟังใน Preview — [{ch: ลำดับ channel รวม (1-based), stream, channel, label}]
    label เหมือนในผลตรวจ: "A1 Ch3" (track หลาย channel) / "A3" (mono track)"""
    counts = _probe(src_path)["audio_channels"]
    out, ch = [], 0
    for k, n in enumerate(counts):
        for c in range(n):
            ch += 1
            out.append({"ch": ch, "stream": k, "channel": c, "label": f"A{k + 1} Ch{c + 1}" if n > 1 else f"A{k + 1}"})
    return out


def preview_label(src_channels: List[int], tracks: Optional[List[int]] = None) -> str:
    """ชื่อเสียงของคลิปตั้งต้น (ซ้าย / ขวา ตาม _audio_args) เช่น "A1 Ch1 / A1 Ch2" """
    labels = []
    for k, n in enumerate(src_channels):
        labels += [f"A{k + 1} Ch{c + 1}" if n > 1 else f"A{k + 1}" for c in range(n)]
    if not labels:
        return "ไม่มีเสียง"
    pick = [t - 1 for t in (tracks or [1, 2]) if 0 < t <= len(labels)] or [0]
    l, r = labels[pick[0]], labels[pick[1] if len(pick) > 1 else pick[0]]
    return l if l == r else f"{l} / {r}"


def audio_variant(src_path: str, clip_path: str, clip_start: float, duration: Optional[float], ch: int,
                  out_path: str) -> str:
    """คลิปเดิม + เสียงเฉพาะ channel ที่เลือก (ลำดับรวม 1-based) แบบ dual-mono ทั้งสองข้าง
    ภาพ = copy จากคลิปเดิม (ไม่ encode ใหม่) · เสียง = ตัดจากไฟล์ต้นฉบับที่ clip_start เดียวกัน -> ตรงกับภาพ"""
    opts = {o["ch"]: o for o in audio_options(src_path)}
    o = opts.get(int(ch))
    if not o:
        raise ValueError(f"ไฟล์ต้นฉบับไม่มี channel ที่ {ch}")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".part.mp4"
    cmd = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-i", clip_path, "-ss", f"{clip_start:.3f}",
           *([] if duration is None else ["-t", f"{max(0.04, duration):.3f}"]), "-i", src_path,
           "-filter_complex", f"[1:a:{o['stream']}]pan=stereo|c0=c{o['channel']}|c1=c{o['channel']}[aout]",
           "-map", "0:v:0?", "-c:v", "copy", "-map", "[aout]", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
           "-dn", "-movflags", "+faststart", tmp]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=None if duration is None else 120,
                       stdin=subprocess.DEVNULL)
    if p.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RuntimeError((p.stderr.strip().splitlines() or ["ffmpeg failed"])[-1])
    os.replace(tmp, out_path)
    return out_path


def plan_segments(results: Dict[str, Any], pre: float = 2.0, post: float = 2.0,
                  kinds: Optional[List[str]] = None, duration: Optional[float] = None,
                  max_shots: int = 10 ** 6) -> List[Dict[str, Any]]:
    """ช่วงปัญหา (รวมช่วงที่ซ้อนกัน + ก่อน/หลัง) โดยไม่ตัดไฟล์ — โครงเดียวกับ shots ในรายงาน (ไม่มี file)
    ใช้เป็นรายการ "Error Shot" ให้กระโดดไปดู และเลือก export ภายหลัง"""
    incidents = collect_incidents(results, kinds) if kinds is None or kinds else []
    if duration is None:
        duration = float((results.get("metadata") or {}).get("duration") or 0)
    out = []
    for n, s in enumerate(plan_shots(incidents, pre, post, duration, max_shots=max_shots), 1):
        kinds_ = sorted({i["kind"] for i in s["incidents"]})
        out.append({
            "index": n,
            "clip_start": round(s["clip_start"], 3),
            "clip_end": round(s["clip_end"], 3),
            "duration": round(max(0.04, s["clip_end"] - s["clip_start"]), 3),
            "kinds": kinds_,
            "labels": [KIND_LABEL.get(k, k) for k in kinds_],
            "incidents": [{"kind": i["kind"], "start": i["start"], "end": i["end"],
                           "track": None if i["track"] is None else i["track"] + 1,
                           "where": i.get("where"),
                           "offset_in_clip": round(i["start"] - s["clip_start"], 3)}
                          for i in s["incidents"]],
        })
    return out


def cut_segment(src_path: str, seg: Dict[str, Any], out_dir: str, folder_name: str, height: int = 540,
                meta: Optional[Dict[str, Any]] = None, preview_tracks: Optional[List[int]] = None) -> str:
    """ตัด 1 ช่วงเป็น .mp4 (ภาพ+เสียง sync) ลง out_dir -> ชื่อไฟล์ · ไม่สำเร็จ = RuntimeError"""
    meta = meta or _probe(src_path)
    preview_tracks = preview_tracks or [1, 2]
    os.makedirs(out_dir, exist_ok=True)
    fname = f"{folder_name}_E{seg['index']:02d}_{'+'.join(seg['kinds'])}_{_tc(seg['incidents'][0]['start'])}.mp4"
    out = os.path.join(out_dir, fname)
    vf = (["yadif=mode=0"] if meta["interlaced"] else []) + [f"scale=-2:{height}", "format=yuv420p"]
    cmd = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",   # -nostdin: ไม่แตะ terminal (กันโปรเซสเบื้องหลังค้าง)
           "-ss", f"{seg['clip_start']:.3f}", "-i", src_path, "-t", f"{seg['duration']:.3f}"]
    if meta["has_video"]:
        cmd += ["-map", "0:v:0", "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
    cmd += _audio_args(meta["audio_channels"], preview_tracks)
    cmd += ["-dn", "-write_tmcd", "0", "-movflags", "+faststart", out]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise RuntimeError("ffmpeg timeout")
    if p.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        raise RuntimeError((p.stderr.strip().splitlines() or ["ffmpeg failed"])[-1])
    return fname


def make_proxy(src_path: str, out_path: str, height: int = 360, progress=None, cancel=None) -> str:
    """Preview ทั้งไฟล์ที่ browser เล่นได้ (H.264 + AAC stereo = channel 1 ซ้าย / 2 ขวา) — เวลาตรงกับไฟล์ต้นฉบับ
    progress(fraction 0..1) · cancel = threading.Event (ยกเลิก = RuntimeError)"""
    meta = _probe(src_path)
    dur = meta["duration"] or 0.0
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".part.mp4"
    vf = (["yadif=mode=0"] if meta["interlaced"] else []) + [f"scale=-2:{height}", "format=yuv420p"]
    cmd = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src_path]
    if meta["has_video"]:
        cmd += ["-map", "0:v:0", "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                "-g", "25"]                        # keyframe ถี่ -> กระโดดไปจุด Error ได้เร็ว
    cmd += _audio_args(meta["audio_channels"], [1, 2])
    cmd += ["-dn", "-write_tmcd", "0", "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", tmp]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
    try:
        for line in p.stdout:
            if cancel is not None and cancel.is_set():
                p.kill()
                break
            if line.startswith("out_time_us=") and dur > 0 and progress:
                try:
                    progress(min(0.99, int(line.split("=", 1)[1]) / 1e6 / dur))
                except ValueError:
                    pass
        err = p.stderr.read()
        p.wait()
    finally:
        if p.poll() is None:
            p.kill()
    if cancel is not None and cancel.is_set():
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RuntimeError("ยกเลิกแล้ว")
    if p.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RuntimeError((err.strip().splitlines() or ["ffmpeg failed"])[-1])
    os.replace(tmp, out_path)
    if progress:
        progress(1.0)
    return out_path


def extract_error_shots(src_path: str, results: Dict[str, Any], out_root: str,
                        pre: float = 2.0, post: float = 2.0, preview_tracks: Optional[List[int]] = None,
                        max_shots: int = 30, height: int = 540,
                        log=None, kinds: Optional[List[str]] = None) -> Dict[str, Any]:
    """ตัด Error Shots อัตโนมัติ (Server / Desktop) — kinds = ชนิดปัญหาที่ตัดคลิป (None = ทุกชนิด)"""
    log = log or (lambda lvl, msg: None)
    stem = os.path.splitext(os.path.basename(src_path))[0]
    folder_name = _safe(stem)
    out_dir = os.path.join(out_root, folder_name)

    incidents = collect_incidents(results, kinds) if kinds is None or kinds else []
    info = {"pre_roll": pre, "post_roll": post, "folder": folder_name, "shots": [],
            "incident_count": len(incidents), "error": None}
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)
    if not incidents:
        return info
    if not os.path.exists(src_path):
        info["error"] = f"ไม่พบไฟล์ต้นฉบับ: {src_path}"
        return info

    meta = _probe(src_path)
    duration = meta["duration"] or float(results.get("metadata", {}).get("duration") or 0)
    shots = plan_segments(results, pre, post, kinds, duration, max_shots=max_shots)
    full = plan_shots(incidents, pre, post, duration, max_shots=10 ** 6)
    info["planned_total"] = len(full)
    if len(full) > max_shots:
        log("WARN", f"Error Shots: พบ {len(full)} ช่วง — เก็บ {max_shots} คลิปที่สำคัญที่สุด (จอดำก่อน)")
    for seg in shots:
        try:
            fname, err = cut_segment(src_path, seg, out_dir, folder_name, height, meta, preview_tracks), None
        except RuntimeError as e:
            fname, err = None, str(e)
        shot = dict(seg, file=f"{folder_name}/{fname}" if fname else None, error=err)
        info["shots"].append(shot)
        if err:
            log("ERROR", f"ตัด Error Shot #{seg['index']} ไม่สำเร็จ: {err}")
    good = sum(1 for s in info["shots"] if s["file"])
    log("SUCCESS" if good else "WARN", f"สร้าง Error Shots {good}/{len(shots)} คลิป (pre {pre}s / post {post}s)")
    return info
