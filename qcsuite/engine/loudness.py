"""
EBU R128 / ITU-R BS.1770 loudness metering (LUFS) per audio track.

ใช้ฟิลเตอร์ ebur128 ของ FFmpeg ผ่าน PyAV (K-weighting + gating ตามมาตรฐานจริง)
แต่ละ "track" = 1 channel ของ audio stream (MXF ส่วนใหญ่เป็น mono stream ต่อ track)

ผลลัพธ์ต่อ track
  - Momentary (M, 400ms) / Short-term (S, 3s) ทุก 100ms  -> ใช้วาดกราฟและหา alert
  - Integrated (I), Loudness Range (LRA), True Peak (dBTP)
"""
import math
from typing import Dict, List, Any, Optional, Tuple

import av

SILENT_FLOOR = -120.0   # ค่าที่ ebur128 รายงานเมื่อไม่มีสัญญาณ
NO_GATE_I = -70.0       # Integrated = -70 แปลว่าไม่มีช่วงไหนผ่าน absolute gate (ทั้ง track เงียบ)


def lin_to_db(v: float) -> float:
    return 20.0 * math.log10(v) if v and v > 0 else SILENT_FLOOR


class TrackLoudnessMeter:
    """ebur128 สำหรับ 1 channel ของ 1 audio stream"""

    def __init__(self, stream, channel: int, track_index: int):
        self.track_index = track_index
        self.stream_index = stream.index
        self.channel = channel
        self.points: List[Tuple[float, float, float]] = []   # (t_end, M, S)
        self.integrated = NO_GATE_I
        self.lra = 0.0
        self.tp_lin = 0.0
        self.tp_events: List[Tuple[float, float]] = []      # (t, dBTP) when the running true-peak max rose
        self.ok = True
        self.error: Optional[str] = None
        try:
            g = av.filter.Graph()
            src = g.add_abuffer(template=stream)
            pan = g.add("pan", f"mono|c0=c{channel}")
            meter = g.add("ebur128", "metadata=1:peak=true")
            sink = g.add("abuffersink")
            src.link_to(pan)
            pan.link_to(meter)
            meter.link_to(sink)
            g.configure()
            self.graph = g
        except Exception as e:  # pragma: no cover - depends on FFmpeg build
            self.ok = False
            self.error = str(e)
            self.graph = None

    def _drain(self) -> None:
        while True:
            try:
                out = self.graph.pull()
            except (av.BlockingIOError, av.EOFError):
                return
            except Exception:
                return
            md = out.metadata
            try:
                t0 = float(out.pts * out.time_base) if out.pts is not None else (len(self.points) * 0.1)
            except Exception:
                t0 = len(self.points) * 0.1
            dur = (out.samples / out.sample_rate) if out.sample_rate else 0.1
            t_end = t0 + dur
            m = float(md.get("lavfi.r128.M", SILENT_FLOOR))
            s = float(md.get("lavfi.r128.S", SILENT_FLOOR))
            self.points.append((round(t_end, 3), m, s))
            if "lavfi.r128.I" in md:
                self.integrated = float(md["lavfi.r128.I"])
            if "lavfi.r128.LRA" in md:
                self.lra = float(md["lavfi.r128.LRA"])
            tp = md.get("lavfi.r128.true_peaks_ch0", md.get("lavfi.r128.true_peak"))
            if tp is not None:
                tp = float(tp)
                if tp > self.tp_lin + 1e-9:
                    self.tp_lin = tp
                    self.tp_events.append((round(t_end, 3), lin_to_db(tp)))

    def push(self, frame) -> None:
        if not self.ok:
            return
        try:
            self.graph.push(frame)
        except Exception as e:
            self.ok = False
            self.error = str(e)
            return
        self._drain()

    def flush(self) -> None:
        if not self.ok:
            return
        try:
            self.graph.push(None)
        except Exception:
            pass
        self._drain()

    @property
    def last(self) -> Optional[Tuple[float, float, float]]:
        return self.points[-1] if self.points else None


def _runs(points, predicate, min_duration: float, step: float = 0.1):
    """Contiguous runs of points that satisfy predicate -> [(start, end, values)]"""
    out, cur = [], None
    for t, m, s in points:
        if predicate(m, s):
            if cur is None:
                cur = [t - step, t, []]
            cur[1] = t
            cur[2].append((m, s))
        else:
            if cur is not None:
                out.append(cur)
                cur = None
    if cur is not None:
        out.append(cur)
    return [(round(a, 3), round(b, 3), v) for a, b, v in out if (b - a) >= min_duration - 1e-6]


def build_alerts(meter: TrackLoudnessMeter, cfg: Dict[str, Any],
                 sample_peak_overs: List[Tuple[float, float]]) -> Dict[str, Any]:
    """
    cfg keys: loudness_target_lufs, loudness_tolerance_lu, true_peak_max_dbtp,
              short_term_high_lufs, short_term_low_lufs, silence_threshold_lufs,
              loudness_alert_min_duration, min_silence_duration
    """
    pts = meter.points
    silence_thr = cfg["silence_threshold_lufs"]
    min_alert = cfg["loudness_alert_min_duration"]

    # Silence: momentary loudness (400ms window) under the silence threshold
    silences = []
    for a, b, _ in _runs(pts, lambda m, s: m <= silence_thr, cfg["min_silence_duration"]):
        a = max(0.0, a - 0.3)  # M looks back 400ms -> pull the start back
        if silences and a < silences[-1]["end"]:
            a = silences[-1]["end"]  # never overlap the previous period
        if b - a < cfg["min_silence_duration"] - 1e-6:
            continue
        silences.append({"start": round(a, 3), "end": b, "duration": round(b - a, 3)})

    alerts = []
    for a, b, vals in _runs(pts, lambda m, s: s > cfg["short_term_high_lufs"], min_alert):
        alerts.append({"type": "TOO_LOUD", "start": a, "end": b, "duration": round(b - a, 3),
                       "level": round(max(v[1] for v in vals), 1), "unit": "LUFS", "meter": "S"})
    # Momentary max (EBU R128 s1: M ≤ -15 LUFS) — 0/None = ปิดการตรวจ; แจ้งทันทีที่เกิน (ไม่รอ min_alert)
    m_max = cfg.get("momentary_max_lufs")
    if m_max:
        for a, b, vals in _runs(pts, lambda m, s: m > m_max, 0.0):
            alerts.append({"type": "TOO_LOUD", "start": a, "end": b, "duration": round(b - a, 3),
                           "level": round(max(v[0] for v in vals), 1), "unit": "LUFS", "meter": "M"})
    for a, b, vals in _runs(pts, lambda m, s: (m > silence_thr) and (s < cfg["short_term_low_lufs"])
                            and s > SILENT_FLOOR + 1, min_alert):
        alerts.append({"type": "TOO_LOW", "start": a, "end": b, "duration": round(b - a, 3),
                       "level": round(min(v[1] for v in vals), 1), "unit": "LUFS"})

    # True-peak overs: running-max increases from ebur128 + per-frame sample peaks (TP >= SP)
    tp_max = cfg["true_peak_max_dbtp"]
    events = sorted([e for e in meter.tp_events if e[1] > tp_max] +
                    [e for e in sample_peak_overs if e[1] > tp_max])
    merged: List[List[float]] = []
    for t, v in events:
        if merged and t - merged[-1][1] <= 0.5:
            merged[-1][1] = t
            merged[-1][2] = max(merged[-1][2], v)
        else:
            merged.append([max(0.0, t - 0.1), t, v])
    for a, b, v in merged:
        alerts.append({"type": "TRUE_PEAK", "start": round(a, 3), "end": round(b, 3),
                       "duration": round(b - a, 3), "level": round(v, 2), "unit": "dBTP"})
    alerts.sort(key=lambda x: x["start"])

    integrated = meter.integrated
    silent_track = integrated <= NO_GATE_I + 0.05
    tp_db = lin_to_db(meter.tp_lin)
    target, tol = cfg["loudness_target_lufs"], cfg["loudness_tolerance_lu"]
    deviation = None if silent_track else round(integrated - target, 1)
    return {
        "integrated_lufs": None if silent_track else round(integrated, 1),
        "loudness_deviation_lu": deviation,
        "loudness_ok": silent_track or abs(integrated - target) <= tol + 1e-9,
        "lra_lu": round(meter.lra, 1),
        "true_peak_dbtp": round(tp_db, 2) if meter.tp_lin > 0 else None,
        "true_peak_over": meter.tp_lin > 0 and tp_db > tp_max,
        "max_momentary_lufs": round(max((p[1] for p in pts), default=SILENT_FLOOR), 1),
        "max_short_term_lufs": round(max((p[2] for p in pts), default=SILENT_FLOOR), 1),
        "is_silent_track": silent_track,
        "silence_periods": silences,
        "volume_alerts": alerts,
        "meter_error": meter.error,
    }


DIGITAL_SILENCE_DBFS = -119.9   # sample peak ต่ำกว่านี้ = ทุก sample เป็น 0 (digital silence)


def _span(nums: List[int], p: str = "") -> str:
    """([5, 6, 7, 8, 10], "T") -> "T5–T8, T10" """
    out, run = [], []

    def close():
        if run:
            out.append(f"{p}{run[0]}–{p}{run[-1]}" if len(run) > 2 else ", ".join(f"{p}{n}" for n in run))

    for n in sorted(nums):
        if run and n == run[-1] + 1:
            run.append(n)
        else:
            close()
            run = [n]
    close()
    return ", ".join(out)


def audio_layout(tracks: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """track_index (ลำดับ channel รวมของ engine) -> ตำแหน่งจริงในไฟล์
    {track_no: Audio Track ที่ (A1, A2 … = ลำดับ audio stream), channel_no, channels (ในแทร็กนั้น),
     stream_index (ffprobe stream #), label เช่น "A1 Ch3" (track ที่มี channel เดียว = "A3")}
    ใช้ได้กับรายงานเก่า (คำนวณจาก stream_index / channel_index)"""
    order = sorted({t.get("stream_index", 0) for t in tracks})
    size = {k: sum(1 for t in tracks if t.get("stream_index", 0) == k) for k in order}
    out = {}
    for t in tracks:
        k = t.get("stream_index", 0)
        tn, ch, n = order.index(k) + 1, t.get("channel_index", 0) + 1, size[k]
        out[t["track_index"]] = {"track_no": tn, "channel_no": ch, "channels": n, "stream_index": k,
                                 "label": f"A{tn} Ch{ch}" if n > 1 else f"A{tn}"}
    return out


def layout_text(tracks: List[Dict[str, Any]]) -> str:
    """"1 Audio Track (8 ch)" / "4 Audio Track (1+1+1+1 ch)" """
    order = sorted({t.get("stream_index", 0) for t in tracks})
    if not order:
        return "ไม่มี Audio Track"
    sizes = [sum(1 for t in tracks if t.get("stream_index", 0) == k) for k in order]
    return f"{len(order)} Audio Track ({'+'.join(map(str, sizes))} ch)"


def silence_groups(tracks: List[Dict[str, Any]], source: str = "") -> List[Dict[str, Any]]:
    """จัดกลุ่ม channel ที่เงียบตลอดรายการตาม Audio Track จริงของไฟล์ (ตรวจย้อนได้ด้วย ffprobe / ffmpeg)

    Audio Track = audio stream ของไฟล์ (A1, A2 …) · Channel = ช่องภายใน track นั้น (Ch1 …)
    คืนต่อ track ที่มี channel เงียบ:
      whole = True  -> ทั้ง track ไม่มีเสียง (rule silent_track)
      whole = False -> บาง channel ว่างใน track ที่ยังมีเสียง (rule silent_channel)"""
    order = sorted({t.get("stream_index", 0) for t in tracks})
    out = []
    for tn, sidx in enumerate(order, start=1):
        g = sorted((t for t in tracks if t.get("stream_index", 0) == sidx), key=lambda t: t.get("channel_index", 0))
        sil = [t for t in g if t.get("is_silent_track")]
        if not sil:
            continue
        peaks = [t.get("max_peak_dbfs", -120.0) for t in sil]
        chs = [t.get("channel_index", 0) + 1 for t in sil]
        first = sil[0].get("channel_index", 0)
        out.append({
            "stream_no": tn,                      # = Audio Track ที่ (ffmpeg: -map 0:a:<stream_no-1>)
            "stream_index": sidx,                 # index ของ stream ในไฟล์ (ffprobe: stream #<index>)
            "channels": len(g),
            "silent_channels": chs,               # Ch ภายใน track นี้
            "tracks": [t["track_index"] + 1 for t in sil],   # ลำดับ channel รวมของ engine (คีย์ track_index ในรายงาน)
            "whole": len(sil) == len(g),
            "digital": all(p <= DIGITAL_SILENCE_DBFS for p in peaks),   # True = ทุก sample เป็น 0
            "max_peak_dbfs": round(max(peaks), 2),
            "label": f"A{tn}" + ("" if len(sil) == len(g) else f" Ch {_span(chs)}"),
            "verify_cmd": (f'ffmpeg -hide_banner -i "{source or "<ไฟล์>"}" -map 0:a:{tn - 1} '
                           f'-af "pan=mono|c0=c{first},astats=metadata=0" -f null -'),
        })
    return out


def _kind(g: Dict[str, Any]) -> str:
    return "digital silence (ทุก sample = 0)" if g["digital"] else f"สัญญาณต่ำกว่า -70 LUFS (peak {g['max_peak_dbfs']} dBFS)"


def describe_silence(g: Dict[str, Any]) -> str:
    """ข้อความที่ตรวจย้อนได้: Audio Track ไหน (stream #), channel ไหน, ค่าที่วัดได้"""
    where = f"Audio Track A{g['stream_no']} (stream #{g['stream_index']} · {g['channels']} ch)"
    if g["whole"]:
        return f"ไม่มีเสียงทั้ง {where} · {_kind(g)}"
    return f"Channel ว่างใน {where}: Ch {_span(g['silent_channels'])} · {_kind(g)}"


def silence_issues(groups: List[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """[(rule_key, ข้อความ)] — track ที่เงียบทั้งเส้นหลายเส้น (เช่น mono A3–A8) รวมเป็นบรรทัดเดียว"""
    whole = [g for g in groups if g["whole"]]
    out: List[Tuple[str, str]] = []
    if len(whole) == 1:
        out.append(("silent_track", describe_silence(whole[0])))
    elif whole:
        kinds = {"digital silence" if g["digital"] else "< -70 LUFS" for g in whole}
        out.append(("silent_track", f"ไม่มีเสียงทั้ง Audio Track {_span([g['stream_no'] for g in whole], 'A')} "
                                    f"({len(whole)} track) · {' / '.join(sorted(kinds))}"))
    out += [("silent_channel", describe_silence(g)) for g in groups if not g["whole"]]
    return out


def downsample_timeline(points, max_points: int = 1500) -> Dict[str, List[float]]:
    """Bucket the 10 Hz series: keep max M (spikes) and mean S per bucket."""
    n = len(points)
    if n == 0:
        return {"t": [], "m": [], "s": []}
    step = max(1, math.ceil(n / max_points))
    t, m, s = [], [], []
    for i in range(0, n, step):
        chunk = points[i:i + step]
        t.append(chunk[-1][0])
        m.append(round(max(p[1] for p in chunk), 1))
        s.append(round(sum(p[2] for p in chunk) / len(chunk), 1))
    return {"t": t, "m": m, "s": s}
