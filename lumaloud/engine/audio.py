"""
วิเคราะห์สัญญาณเสียง — ทุก "Program" (ชุดเสียงที่วัดร่วมกัน เช่น stereo 1 คู่) วัดพร้อมกันใน ffmpeg รอบเดียวกับภาพ
  ebur128 (ITU-R BS.1770-4 / EBU R128) : Momentary (400 ms) · Short-term (3 s) ทุก 100 ms · Integrated · LRA · True Peak
  astats ทุก 100 ms                     : Sample peak · RMS · DC offset ต่อ channel
  astats หลัง oversample 4 เท่า          : True Peak ต่อช่วง 100 ms (หาตำแหน่งที่เกิน)
  aphasemeter (2 channel)                : ค่า correlation L/R (-1 = เฟสกลับ)
  silencedetect ต่อ channel             : เสียงขาดสั้นๆ (digital dropout)

การจัด Program (Settings: audio_grouping)
  auto   : stream ที่มีหลาย channel = 1 Program · stream mono ที่ติดกันจับคู่เป็น stereo (A1+A2, A3+A4 ...)
  stream : 1 stream = 1 Program
  pair   : ทุก channel เรียงต่อกันแล้วจับคู่ทีละ 2
  mono   : ทุก channel แยกเป็น Program ของตัวเอง
"""
from __future__ import annotations

import math
import os
import statistics
from typing import Any, Dict, List, Optional, Tuple

from .checks import clip_window, finding, runs
from .framelog import fnum, read_file

STEP = 0.1          # ความละเอียดของค่าที่วัด (วินาที)
FLOOR = -120.0      # ค่าที่ ebur128 รายงานเมื่อไม่มีเสียง
NO_GATE = -70.0


def _lbl(stream: int, ch: int, n: int) -> str:
    return f"A{stream + 1} Ch{ch + 1}" if n > 1 else f"A{stream + 1}"


def plan_programs(audio: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
    """-> [{id, label, sources: [(order, index, channel)], whole: index|None, channels}]"""
    progs: List[Dict[str, Any]] = []

    def add(sources, whole=None):
        labels = [_lbl(o, c, audio[o]["channels"]) for o, _i, c in sources]
        if whole is not None:
            a = audio[sources[0][0]]
            label = f"A{a['order'] + 1}" + (f" ({a['channels']} ch)" if a["channels"] > 1 else "")
        else:
            label = " + ".join(labels)
        progs.append({"id": len(progs), "label": label, "sources": sources, "whole": whole,
                      "channels": len(sources), "channel_labels": labels})

    flat = [(a["order"], a["index"], c) for a in audio for c in range(max(1, a["channels"]))]
    if mode == "mono":
        for s in flat:
            add([s])
    elif mode == "pair":
        for i in range(0, len(flat), 2):
            add(flat[i:i + 2])
    elif mode == "stream":
        for a in audio:
            add([(a["order"], a["index"], c) for c in range(max(1, a["channels"]))], a["index"])
    else:     # auto
        pending: Optional[Dict[str, Any]] = None
        for a in audio:
            if a["channels"] == 1:
                if pending is None:
                    pending = a
                else:
                    add([(pending["order"], pending["index"], 0), (a["order"], a["index"], 0)])
                    pending = None
                continue
            if pending is not None:
                add([(pending["order"], pending["index"], 0)])
                pending = None
            add([(a["order"], a["index"], c) for c in range(max(1, a["channels"]))], a["index"])
        if pending is not None:
            add([(pending["order"], pending["index"], 0)])
    return progs


def filter_chains(progs: List[Dict[str, Any]], audio: List[Dict[str, Any]], st: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """-> (ส่วนของ filter_complex, label ของ output ที่ต้อง -map)"""
    parts: List[str] = []
    outs: List[str] = []
    rates = {a["index"]: a["sample_rate"] or 48000 for a in audio}
    dual = "1" if st.get("mono_as_dual_mono", True) else "0"
    drop_db = float(st["dropout_threshold_db"])
    drop_d = max(0.005, float(st["dropout_min_ms"]) / 1000.0)
    for p in progs:
        k = p["id"]
        sr = rates[p["sources"][0][1]]
        if p["whole"] is not None:
            src = f"[0:{p['whole']}]"
            parts.append(f"{src}anull[p{k}]")
        else:
            labels = []
            for j, (_o, idx, ch) in enumerate(p["sources"]):
                parts.append(f"[0:{idx}]pan=mono|c0=c{ch},aresample={sr},aformat=sample_fmts=flt:channel_layouts=mono[p{k}s{j}]")
                labels.append(f"[p{k}s{j}]")
            if len(labels) == 1:
                parts.append(f"{labels[0]}anull[p{k}]")
            elif len(labels) == 2:
                parts.append(f"{''.join(labels)}amerge=inputs=2,pan=stereo|c0=c0|c1=c1[p{k}]")
            else:
                parts.append(f"{''.join(labels)}amerge=inputs={len(labels)}[p{k}]")
        branches = ["r128", "stats", "tp", "drop"] + (["phase"] if p["channels"] == 2 else [])
        parts.append(f"[p{k}]asplit={len(branches)}" + "".join(f"[p{k}{b}]" for b in branches))
        n100 = max(1, int(round(sr * STEP)))
        meta = lambda name: f"ametadata=mode=print:file=a{k}_{name}.txt"
        parts.append(f"[p{k}r128]ebur128=metadata=1:peak=true:dualmono={dual},{meta('r128')}[o{k}r128]")
        parts.append(f"[p{k}stats]asetnsamples=n={n100}:p=0,astats=metadata=1:reset=1:"
                     f"measure_perchannel=Peak_level+RMS_level+DC_offset:measure_overall=none,{meta('stats')}[o{k}stats]")
        parts.append(f"[p{k}tp]aformat=sample_fmts=fltp,aresample={sr * 4},asetnsamples=n={n100 * 4}:p=0,astats=metadata=1:reset=1:"
                     f"measure_perchannel=Peak_level:measure_overall=none,{meta('tp')}[o{k}tp]")
        parts.append(f"[p{k}drop]silencedetect=n={drop_db:.1f}dB:d={drop_d:.3f}:mono=1,{meta('drop')}[o{k}drop]")
        if p["channels"] == 2:
            parts.append(f"[p{k}phase]aphasemeter=video=0,{meta('phase')}[o{k}phase]")
        outs += [f"o{k}{b}" for b in branches]
    return parts, outs


def _db(lin: float) -> float:
    return 20 * math.log10(lin) if lin > 0 else FLOOR


def analyze_program(p: Dict[str, Any], workdir: str, st: Dict[str, Any], duration: float,
                    window: Tuple[float, float], enabled) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    k = p["id"]
    nch = p["channels"]
    where = p["label"]
    f = lambda name: os.path.join(workdir, f"a{k}_{name}.txt")
    lo, hi = window
    out: List[Dict[str, Any]] = []

    # ---- loudness
    tl: List[float] = []
    mm: List[float] = []
    ss: List[float] = []
    integrated, lra, tp_lin, lra_low, lra_high = NO_GATE, 0.0, 0.0, None, None
    for t, md in read_file(f("r128")):
        tl.append(t)
        mm.append(fnum(md.get("lavfi.r128.M"), FLOOR))
        ss.append(fnum(md.get("lavfi.r128.S"), FLOOR))
        integrated = fnum(md.get("lavfi.r128.I"), integrated)
        lra = fnum(md.get("lavfi.r128.LRA"), lra)
        lra_low = fnum(md.get("lavfi.r128.LRA.low"), lra_low or 0.0)
        lra_high = fnum(md.get("lavfi.r128.LRA.high"), lra_high or 0.0)
        tp_lin = max(tp_lin, fnum(md.get("lavfi.r128.true_peak"), 0.0))

    # ---- per-channel 100 ms stats
    st_t: List[float] = []
    peak: List[List[float]] = [[] for _ in range(nch)]
    rms: List[List[float]] = [[] for _ in range(nch)]
    dc: List[List[float]] = [[] for _ in range(nch)]
    for t, md in read_file(f("stats")):
        st_t.append(t)
        for c in range(nch):
            peak[c].append(fnum(md.get(f"lavfi.astats.{c + 1}.Peak_level"), FLOOR))
            rms[c].append(fnum(md.get(f"lavfi.astats.{c + 1}.RMS_level"), FLOOR))
            dc[c].append(fnum(md.get(f"lavfi.astats.{c + 1}.DC_offset"), 0.0))
    tp_t: List[float] = []
    tp_w: List[float] = []
    for t, md in read_file(f("tp")):
        tp_t.append(t)
        tp_w.append(max(fnum(md.get(f"lavfi.astats.{c + 1}.Peak_level"), FLOOR) for c in range(nch)))

    i_val = round(integrated, 1) if integrated > NO_GATE + 0.05 else None
    # True Peak รวม = ค่าของ ebur128 (ตามมาตรฐาน) · ไม่มีค่า = ใช้ค่าสูงสุดของช่วง 100 ms (oversample 4×)
    tp_db = round(_db(tp_lin), 1) if tp_lin > 0 else round(max(tp_w), 1) if tp_w else FLOOR
    valid_s = [s for t, s in zip(tl, ss) if t >= 2.9 and s > FLOOR + 1]
    valid_m = [m for t, m in zip(tl, mm) if t >= 0.3 and m > FLOOR + 1]
    sample_peak = max((max(x) for x in peak if x), default=FLOOR)

    # ---- เงียบ (ทุก channel ต่ำกว่าเกณฑ์)
    sil_thr = float(st["silence_threshold_db"])
    prog_rms = [max(rms[c][i] for c in range(nch)) for i in range(len(st_t))] if nch else []
    silent_flags = [v <= sil_thr for v in prog_rms]
    whole_silent = bool(prog_rms) and all(silent_flags)
    if whole_silent:
        if enabled("silent_program"):
            out.append(finding("silent_program", None, None, f"{where}: ไม่มีสัญญาณเสียงทั้งไฟล์ (ต่ำกว่า {sil_thr:g} dBFS)",
                               where=where))
    else:
        if enabled("silence"):
            for s, e, _a, _b in runs(st_t, silent_flags, STEP):
                w = clip_window(s, e, lo, hi)
                if w and w[1] - w[0] >= float(st["silence_min_duration"]) - 1e-6:
                    out.append(finding("silence", w[0], w[1], f"เงียบ {w[1] - w[0]:.1f} วินาที", where=where,
                                       value=round(w[1] - w[0], 2)))
        if nch > 1 and enabled("silent_channel"):
            for c in range(nch):
                if rms[c] and max(rms[c]) <= sil_thr:
                    out.append(finding("silent_channel", None, None, f"{p['channel_labels'][c]} ไม่มีเสียงทั้งไฟล์",
                                       where=p["channel_labels"][c]))

    # ---- loudness
    tgt, tol = float(st["target_lufs"]), float(st["tolerance_lu"])
    if i_val is not None and enabled("integrated") and abs(i_val - tgt) > tol + 1e-9:
        diff = i_val - tgt
        out.append(finding("integrated", None, None,
                           f"Integrated {i_val:.1f} LUFS ({'ดังกว่า' if diff > 0 else 'เบากว่า'}เป้า {tgt:g} ±{tol:g} อยู่ {abs(diff):.1f} LU)",
                           where=where, value=i_val))
    tp_max = float(st["true_peak_max"])
    if enabled("true_peak") and not whole_silent:
        flags = [v > tp_max for v in tp_w]
        found = False
        for s, e, a, b in runs(tp_t, flags, STEP, max_gap=0.5):
            w = clip_window(s, e, lo, hi)
            if w:
                found = True
                pk = max(tp_w[a:b + 1])
                out.append(finding("true_peak", w[0], w[1], f"True Peak {pk:+.1f} dBTP (สูงสุดที่ยอมรับ {tp_max:+g})",
                                   where=where, value=round(pk, 1)))
        if not found and tp_db > tp_max:
            out.append(finding("true_peak", None, None, f"True Peak {tp_db:+.1f} dBTP (สูงสุดที่ยอมรับ {tp_max:+g})",
                               where=where, value=tp_db))
    for key, series, limit_key, dur_key, start_after, name in (
            ("short_term", ss, "short_term_max", "short_term_min_duration", 2.9, "Short-term"),
            ("momentary", mm, "momentary_max", "momentary_min_duration", 0.3, "Momentary")):
        if not enabled(key):
            continue
        limit = float(st[limit_key])
        flags = [t >= start_after and v > limit for t, v in zip(tl, series)]
        for s, e, a, b in runs(tl, flags, STEP, max_gap=0.2):
            w = clip_window(s, e, lo, hi)
            if w and w[1] - w[0] >= float(st[dur_key]) - 1e-6:
                pk = max(series[a:b + 1])
                out.append(finding(key, w[0], w[1], f"{name} สูงสุด {pk:.1f} LUFS (เกณฑ์ {limit:g})", where=where,
                                   value=round(pk, 1)))
    if enabled("lra") and i_val is not None and lra > float(st["lra_max"]):
        out.append(finding("lra", None, None, f"LRA {lra:.1f} LU (สูงสุดที่ยอมรับ {float(st['lra_max']):g} LU)",
                           where=where, value=round(lra, 1)))

    # ---- เสียงแตก
    clip_thr = float(st["clip_threshold_dbfs"])
    if enabled("clipping") and nch:
        win_pk = [max(peak[c][i] for c in range(nch)) for i in range(len(st_t))]
        for s, e, a, b in runs(st_t, [v >= clip_thr for v in win_pk], STEP, max_gap=0.3):
            w = clip_window(s, e, lo, hi)
            if w:
                chans = [p["channel_labels"][c] for c in range(nch) if max(peak[c][a:b + 1]) >= clip_thr]
                out.append(finding("clipping", w[0], w[1], f"Sample peak ถึง {max(win_pk[a:b + 1]):+.2f} dBFS ({', '.join(chans)})",
                                   where=where, value=round(max(win_pk[a:b + 1]), 2)))

    # ---- DC offset
    dc_avg = [statistics.fmean(x) if x else 0.0 for x in dc]
    if enabled("dc_offset"):
        lim = float(st["dc_threshold_pct"]) / 100.0
        for c, v in enumerate(dc_avg):
            if abs(v) > lim:
                out.append(finding("dc_offset", None, None, f"{p['channel_labels'][c]}: DC offset {v * 100:+.2f}%",
                                   where=p["channel_labels"][c], value=round(v * 100, 3)))

    # ---- เสียงขาดสั้นๆ (ไม่นับช่วงที่เป็น "เงียบ" ยาวอยู่แล้ว และช่วงต้น/ท้ายไฟล์)
    if enabled("dropout") and not whole_silent:
        sil_min = float(st["silence_min_duration"])
        opened: Dict[int, float] = {}
        drops: List[Tuple[float, float, int]] = []
        for t, md in read_file(f("drop")):
            for c in range(nch):
                s_ = md.get(f"lavfi.silence_start.{c + 1}")
                if s_ is not None:
                    opened[c] = fnum(s_, t)
                e_ = md.get(f"lavfi.silence_end.{c + 1}")
                if e_ is not None and c in opened:
                    drops.append((opened.pop(c), fnum(e_, t), c))
        merged: List[List[Any]] = []
        for s, e, c in sorted(drops):
            if e - s >= sil_min or s < 0.05 or (duration and e > duration - 0.05):
                continue
            if merged and s <= merged[-1][1] + 0.01:
                merged[-1][1] = max(merged[-1][1], e)
                merged[-1][2].add(c)
            else:
                merged.append([s, e, {c}])
        for s, e, cs in merged:
            w = clip_window(s, e, lo, hi)
            if w:
                names = ", ".join(p["channel_labels"][c] for c in sorted(cs))
                out.append(finding("dropout", w[0], w[1], f"เสียงหายไป {(e - s) * 1000:.0f} ms ({names})", where=where,
                                   value=round((e - s) * 1000)))

    # ---- เฟส
    phase_avg = None
    if nch == 2:
        bins: Dict[int, List[float]] = {}
        for t, md in read_file(f("phase")):
            v = fnum(md.get("lavfi.aphasemeter.phase"))
            if v == v:
                bins.setdefault(int(t / STEP), []).append(v)
        if bins:
            keys = sorted(bins)
            ph_t = [b * STEP for b in keys]
            ph_v = [statistics.fmean(bins[b]) for b in keys]
            loud = {int(t / STEP) for t, sl in zip(st_t, silent_flags) if not sl}
            active = [v for b, v in zip(keys, ph_v) if b in loud]
            phase_avg = round(statistics.fmean(active), 3) if active else None
            if enabled("phase") and not whole_silent:
                thr = float(st["phase_threshold"])
                flags = [v <= thr and b in loud for b, v in zip(keys, ph_v)]
                for s, e, a, b in runs(ph_t, flags, STEP, max_gap=0.3):
                    w = clip_window(s, e, lo, hi)
                    if w and w[1] - w[0] >= float(st["phase_min_duration"]) - 1e-6:
                        out.append(finding("phase", w[0], w[1],
                                           f"Correlation เฉลี่ย {statistics.fmean(ph_v[a:b + 1]):+.2f} (เฟสกลับ / กลับขั้ว)",
                                           where=where, value=round(min(ph_v[a:b + 1]), 2)))

    stats = {
        "id": k, "label": where, "channels": nch, "channel_labels": p["channel_labels"],
        "integrated": i_val, "lra": round(lra, 1) if i_val is not None else None,
        "lra_low": lra_low, "lra_high": lra_high,
        "true_peak": tp_db if tp_db > FLOOR + 1 else None,
        "sample_peak": round(sample_peak, 2) if sample_peak > FLOOR + 1 else None,
        "momentary_max": round(max(valid_m), 1) if valid_m else None,
        "short_term_max": round(max(valid_s), 1) if valid_s else None,
        "short_term_min": round(min(valid_s), 1) if valid_s else None,
        "phase_avg": phase_avg, "silent": whole_silent,
        "channels_detail": [{"label": p["channel_labels"][c],
                             "peak": round(max(peak[c]), 2) if peak[c] and max(peak[c]) > FLOOR + 1 else None,
                             "rms": _rms_avg(rms[c]), "dc_pct": round(dc_avg[c] * 100, 3)} for c in range(nch)],
        "timeline": _timeline(tl, mm, ss, tp_t, tp_w, duration),
    }
    return out, stats


def _rms_avg(vals: List[float]) -> Optional[float]:
    p = [10 ** (v / 10) for v in vals if v > FLOOR + 1]
    if not p:
        return None
    return round(10 * math.log10(sum(p) / len(vals)), 1)


def _timeline(tl, mm, ss, tp_t, tp_w, duration, points: int = 1500) -> Dict[str, Any]:
    if not tl:
        return {}
    step = max(STEP, (duration or tl[-1]) / points)
    agg: Dict[int, List[float]] = {}
    for t, m, s in zip(tl, mm, ss):
        b = agg.setdefault(int(t / step), [FLOOR, FLOOR, FLOOR])
        b[0], b[1] = max(b[0], m), max(b[1], s)
    for t, v in zip(tp_t, tp_w):
        b = agg.get(int(t / step))
        if b is not None:
            b[2] = max(b[2], v)
    keys = sorted(agg)
    clamp = lambda v: round(max(-70.0, v), 1)
    return {"step": round(step, 3), "t": [round(b * step, 2) for b in keys],
            "m": [clamp(agg[b][0]) for b in keys], "s": [clamp(agg[b][1]) for b in keys],
            "tp": [clamp(agg[b][2]) for b in keys]}
