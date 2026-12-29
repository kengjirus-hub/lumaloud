"""
ความเข้ากันได้กับระบบปลายทาง — เทียบค่าที่วัดได้กับเกณฑ์ของแต่ละมาตรฐาน / แพลตฟอร์ม
เป็นข้อมูลประกอบว่าไฟล์นี้นำไปใช้กับระบบไหนได้เลย ไม่ใช่ผลตัดสินไฟล์ (ไฟล์เดียวรองรับบางระบบ ไม่รองรับบางระบบได้)

    entries = evaluate(report)   # ใช้ได้กับรายงานเก่าด้วย (ใช้เฉพาะค่าที่วัดได้ใน report["audio"] / report["video"])

entry = {id, name, use, kind, status, rows: [{label, need, got, ok}], note}
  status : ok = รองรับ · no = ไม่รองรับ · na = ไม่มีข้อมูล (เช่น ไม่มีเสียง / ไม่มีภาพ)
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .video import BRNG_MIN_SEC, BRNG_PCT

# Loudness: Integrated ค่ามาตรฐาน ± ค่าคลาดเคลื่อน · True Peak สูงสุด · Short-term สูงสุด (ถ้ามี)
LOUDNESS: List[Dict[str, Any]] = [
    {"id": "ebu_r128", "name": "EBU R128", "use": "ออกอากาศ (ยุโรป / สากล)", "i": -23.0, "tol": 1.0, "tp": -1.0},
    {"id": "ebu_r128_s1", "name": "EBU R128 s1", "use": "โฆษณา / รายการสั้น", "i": -23.0, "tol": 1.0, "tp": -1.0,
     "st": -18.0},
    {"id": "atsc_a85", "name": "ATSC A/85", "use": "ออกอากาศ (สหรัฐฯ)", "i": -24.0, "tol": 2.0, "tp": -2.0},
    {"id": "arib_trb32", "name": "ARIB TR-B32", "use": "ออกอากาศ (ญี่ปุ่น)", "i": -24.0, "tol": 1.0, "tp": -1.0},
    {"id": "streaming", "name": "Streaming -14", "use": "YouTube · Spotify · Social", "i": -14.0, "tol": 1.0, "tp": -1.0},
    {"id": "podcast", "name": "Podcast -16", "use": "Podcast / Audio", "i": -16.0, "tol": 1.0, "tp": -1.0},
]


def _f(v: float) -> str:
    return f"{v:g}"


def _loudness(std: Dict[str, Any], programs: List[Dict[str, Any]]) -> Dict[str, Any]:
    base = {"id": std["id"], "name": std["name"], "use": std["use"], "kind": "audio", "rows": [], "note": ""}
    progs = [p for p in programs if p.get("integrated") is not None and not p.get("silent")]
    if not progs:
        return {**base, "status": "na", "note": "ไม่มีเสียงให้วัด Loudness"}
    multi = len(progs) > 1
    lbl = lambda p, txt: f"{p['label']}: {txt}" if multi else txt
    rows = []

    got, ok = [], True
    for p in progs:
        d = p["integrated"] - std["i"]
        fine = abs(d) <= std["tol"] + 1e-9
        ok &= fine
        extra = "" if fine else f" ({'ดังกว่า' if d > 0 else 'เบากว่า'}ค่ามาตรฐาน {abs(d):.1f} LU)"
        got.append(lbl(p, f"{p['integrated']:.1f} LUFS{extra}"))
    rows.append({"label": "Integrated", "need": f"{_f(std['i'])} ±{_f(std['tol'])} LUFS", "got": " · ".join(got), "ok": ok})

    tps = [p for p in progs if p.get("true_peak") is not None]
    if tps:
        ok = all(p["true_peak"] <= std["tp"] + 1e-9 for p in tps)
        rows.append({"label": "True Peak", "need": f"≤ {_f(std['tp'])} dBTP",
                     "got": " · ".join(lbl(p, f"{p['true_peak']:+.1f} dBTP") for p in tps), "ok": ok})
    if "st" in std:
        sts = [p for p in progs if p.get("short_term_max") is not None]
        if sts:
            ok = all(p["short_term_max"] <= std["st"] + 1e-9 for p in sts)
            rows.append({"label": "Short-term สูงสุด", "need": f"≤ {_f(std['st'])} LUFS",
                         "got": " · ".join(lbl(p, f"{p['short_term_max']:.1f} LUFS") for p in sts), "ok": ok})
    return {**base, "rows": rows, "status": "ok" if all(r["ok"] for r in rows) else "no"}


def _video_range(video: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    base = {"id": "legal_range", "name": "Broadcast Safe", "use": "ออกอากาศ (ระดับสัญญาณภาพ 16–235 / 16–240)",
            "kind": "video", "rows": [], "note": ""}
    s = (video or {}).get("summary")
    if not s:
        return {**base, "status": "na", "note": "ไม่มีภาพ"}
    if "brng_over_sec" not in s:
        return {**base, "status": "na", "note": "ผลวิเคราะห์จากเวอร์ชันเก่า กด “วิเคราะห์อีกครั้ง” เพื่อดูหัวข้อนี้"}
    spans, over = s.get("brng_spans") or 0, s.get("brng_over_sec") or 0.0
    got = "ไม่พบ" if not spans else f"พบ {spans} ช่วง รวม {over:.2f} วินาที"
    if s.get("brng_max_pct") is not None:
        got += f" (สูงสุด {s['brng_max_pct']:g}% ของภาพ)"
    row = {"label": "สัญญาณภาพเกินช่วง", "need": f"ไม่มีช่วงที่เกิน {_f(BRNG_PCT)}% ของภาพ นาน ≥ {_f(BRNG_MIN_SEC)} วินาที",
           "got": got, "ok": not spans}
    return {**base, "rows": [row], "status": "ok" if row["ok"] else "no"}


def evaluate(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    programs = (report.get("audio") or {}).get("programs") or []
    return [_loudness(s, programs) for s in LOUDNESS] + [_video_range(report.get("video"))]


def supported(entries: List[Dict[str, Any]]) -> List[str]:
    """ชื่อระบบที่รองรับ (status = ok)"""
    return [e["name"] for e in entries or [] if e.get("status") == "ok"]
