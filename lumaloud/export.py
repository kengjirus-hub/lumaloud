"""รายงานผลตรวจเป็นไฟล์: HTML (เปิด/พิมพ์เป็น PDF ได้) · CSV (รายการที่พบ) · JSON (ข้อมูลเต็ม)"""
from __future__ import annotations

import csv
import html
import io
import json
import time
from typing import Any, Dict

from . import APP_TITLE, __version__
from .engine.checks import tc

VERDICT = {"pass": "ผ่าน", "warn": "ผ่าน (มีข้อเตือน)", "fail": "ไม่ผ่าน", "error": "ตรวจไม่สำเร็จ"}
LEVEL = {"fail": "ไม่ผ่าน", "warn": "เตือน"}


def _fps(r: Dict[str, Any]):
    return ((r.get("info") or {}).get("video") or {}).get("fps")


def to_csv(r: Dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    fps = _fps(r)
    w.writerow(["file", "verdict", "level", "category", "check", "start_tc", "end_tc", "start_sec", "end_sec",
                "duration_sec", "where", "detail"])
    for f in r.get("findings") or []:
        dur = round(f["end"] - f["start"], 3) if f.get("start") is not None and f.get("end") is not None else ""
        w.writerow([r.get("name"), r.get("verdict"), f["level"], f["category"], f["title"],
                    tc(f["start"], fps) if f.get("start") is not None else "",
                    tc(f["end"], fps) if f.get("end") is not None else "",
                    f.get("start") if f.get("start") is not None else "", f.get("end") if f.get("end") is not None else "",
                    dur, f.get("where") or "", f.get("detail") or ""])
    return "\ufeff" + buf.getvalue()      # BOM = Excel อ่านภาษาไทยถูก


def to_json(r: Dict[str, Any]) -> str:
    return json.dumps(r, ensure_ascii=False, indent=1, default=str)


def to_html(r: Dict[str, Any]) -> str:
    e = lambda x: html.escape("" if x is None else str(x))
    info = r.get("info") or {}
    v = info.get("video") or {}
    fps = v.get("fps")
    verdict = r.get("verdict") or "error"
    rows = []
    for f in r.get("findings") or []:
        rows.append(f"<tr class='{e(f['level'])}'><td>{e(LEVEL.get(f['level'], f['level']))}</td><td>{e(f['title'])}</td>"
                    f"<td class='mono'>{e(tc(f['start'], fps) if f.get('start') is not None else 'ทั้งไฟล์')}</td>"
                    f"<td class='mono'>{e(tc(f['end'], fps) if f.get('end') is not None else '')}</td>"
                    f"<td>{e(f.get('where'))}</td><td>{e(f.get('detail'))}</td></tr>")
    progs = []
    for p in (r.get("audio") or {}).get("programs") or []:
        fmt = lambda x, u="": "-" if x is None else f"{x}{u}"
        progs.append(f"<tr><td>{e(p['label'])}</td><td>{fmt(p.get('integrated'), ' LUFS')}</td>"
                     f"<td>{fmt(p.get('short_term_max'), ' LUFS')}</td><td>{fmt(p.get('momentary_max'), ' LUFS')}</td>"
                     f"<td>{fmt(p.get('true_peak'), ' dBTP')}</td><td>{fmt(p.get('lra'), ' LU')}</td>"
                     f"<td>{fmt(p.get('phase_avg'))}</td></tr>")
    spec = "".join(f"<tr class='{'ok' if s['ok'] else 'fail'}'><td>{e(s['label'])}</td><td>{e(s['expected'])}</td>"
                   f"<td>{e(s['actual'])}</td><td>{'✓' if s['ok'] else '✗'}</td></tr>" for s in r.get("spec") or [])
    a = info.get("audio") or []
    facts = [("ไฟล์", r.get("path")), ("ความยาว", tc(info.get("duration"), fps)), ("Container", info.get("container")),
             ("ภาพ", f"{v.get('codec')} {v.get('width')}×{v.get('height')} {v.get('fps')} fps {v.get('scan')} "
                     f"{v.get('pix_fmt')}" if v else "ไม่มี"),
             ("เสียง", f"{len(a)} stream / {info.get('audio_channels_total')} ch · "
                      + ", ".join(sorted({f"{x['codec']} {x['sample_rate']} Hz" for x in a})) if a else "ไม่มี"),
             ("Timecode", info.get("timecode") or "-"), ("Profile", r.get("profile_name")),
             ("ตรวจเมื่อ", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r.get("checked_at") or time.time())))]
    if r.get("error"):
        facts.append(("ข้อผิดพลาด", r["error"]))
    return f"""<!doctype html><html lang="th"><head><meta charset="utf-8"><title>QC Report · {e(r.get('name'))}</title>
<style>
body{{font-family:"Anuphan","Sukhumvit Set","Leelawadee UI",system-ui,sans-serif;margin:32px;color:#16161d;background:#fff}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}}
.badge{{display:inline-block;padding:6px 14px;border-radius:999px;font-weight:700;color:#fff}}
.pass{{background:#1f9d55}} .warn{{background:#d98a00}} .fail{{background:#d6334a}} .error{{background:#6b6b7a}}
table{{border-collapse:collapse;width:100%;font-size:13px}} td,th{{border-bottom:1px solid #e6e6ee;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f5f5fa}} tr.fail td:first-child{{color:#d6334a;font-weight:700}} tr.warn td:first-child{{color:#b87400;font-weight:700}}
tr.ok td:last-child{{color:#1f9d55}} .mono{{font-family:"JetBrains Mono",ui-monospace,monospace;white-space:nowrap}}
.facts td:first-child{{width:120px;color:#666}} footer{{margin-top:32px;color:#999;font-size:12px}}
</style></head><body>
<h1>{e(r.get('name'))}</h1>
<p><span class="badge {e(verdict)}">{e(VERDICT.get(verdict, verdict))}</span></p>
<table class="facts">{''.join(f'<tr><td>{e(k)}</td><td>{e(val)}</td></tr>' for k, val in facts)}</table>
<h2>รายการที่พบ ({len(r.get('findings') or [])})</h2>
<table><tr><th>ระดับ</th><th>หัวข้อ</th><th>เริ่ม</th><th>จบ</th><th>ตำแหน่ง</th><th>รายละเอียด</th></tr>{''.join(rows) or '<tr><td colspan=6>ไม่พบปัญหา</td></tr>'}</table>
<h2>Loudness</h2>
<table><tr><th>ชุดเสียง</th><th>Integrated</th><th>Short-term สูงสุด</th><th>Momentary สูงสุด</th><th>True Peak</th><th>LRA</th><th>Phase เฉลี่ย</th></tr>{''.join(progs) or '<tr><td colspan=7>ไม่มีเสียง</td></tr>'}</table>
{f'<h2>สเปกไฟล์</h2><table><tr><th>หัวข้อ</th><th>ต้องการ</th><th>ได้</th><th></th></tr>{spec}</table>' if spec else ''}
<footer>{e(APP_TITLE)} {e(__version__)}</footer>
</body></html>"""


def render(r: Dict[str, Any], fmt: str):
    """-> (เนื้อหา, mimetype, นามสกุล)"""
    if fmt == "csv":
        return to_csv(r), "text/csv; charset=utf-8", "csv"
    if fmt == "json":
        return to_json(r), "application/json; charset=utf-8", "json"
    return to_html(r), "text/html; charset=utf-8", "html"
