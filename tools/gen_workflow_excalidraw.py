"""Generate the QC Suite workflow diagram from the real code paths.

  .venv/bin/python tools/gen_workflow_excalidraw.py
  -> docs/QC_WORKFLOW.excalidraw  (เปิด/แก้ได้ที่ https://excalidraw.com → Open)
  -> docs/QC_WORKFLOW.svg         (ภาพสำหรับเอกสาร / GitHub)
"""
import json, random, os

random.seed(7)
E = []
_n = 0


def nid(p="el"):
    global _n
    _n += 1
    return f"{p}{_n}"


def base(t, x, y, w, h, **kw):
    d = {"id": nid(t[:3]), "type": t, "x": x, "y": y, "width": w, "height": h, "angle": 0,
         "strokeColor": kw.get("stroke", "#1e1e1e"), "backgroundColor": kw.get("bg", "transparent"),
         "fillStyle": "solid", "strokeWidth": kw.get("sw", 2), "strokeStyle": kw.get("style", "solid"),
         "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None,
         "roundness": kw.get("roundness", {"type": 3}), "seed": random.randint(1, 2**31),
         "version": 1, "versionNonce": random.randint(1, 2**31), "isDeleted": False,
         "boundElements": [], "updated": 1, "link": None, "locked": False}
    E.append(d)
    return d


def text(s, x, y, w, h, size=18, container=None, align="center", color="#1e1e1e"):
    t = base("text", x, y, w, h, stroke=color, roundness=None)
    t.update({"text": s, "fontSize": size, "fontFamily": 5, "textAlign": align,
              "verticalAlign": "middle" if container else "top", "containerId": container,
              "originalText": s, "autoResize": True, "lineHeight": 1.4, "baseline": size})
    return t


PAL = {
    "src": ("#1971c2", "#a5d8ff"), "proc": ("#2f9e44", "#b2f2bb"), "dec": ("#f08c00", "#ffec99"),
    "err": ("#e03131", "#ffc9c9"), "dir": ("#495057", "#e9ecef"), "user": ("#6741d9", "#d0bfff"),
    "note": ("#868e96", "#f8f9fa"),
}


def box(label, x, y, w=320, h=90, kind="proc", shape="rectangle", size=18, style="solid"):
    s, b = PAL[kind]
    r = base(shape, x, y, w, h, stroke=s, bg=b, style=style,
             roundness={"type": 2} if shape == "diamond" else {"type": 3})
    lines = label.count("\n") + 1
    th = lines * size * 1.4
    t = text(label, x + 10, y + (h - th) / 2, w - 20, th, size=size, container=r["id"])
    r["boundElements"].append({"type": "text", "id": t["id"]})
    return r


def anchor(el, side):
    x, y, w, h = el["x"], el["y"], el["width"], el["height"]
    return {"top": (x + w / 2, y), "bottom": (x + w / 2, y + h),
            "left": (x, y + h / 2), "right": (x + w, y + h / 2)}[side]


def arrow(a, b, sa="bottom", sb="top", label=None, color="#1e1e1e", style="solid", via=None, bdx=0, bdy=0):
    x1, y1 = anchor(a, sa)
    x2, y2 = anchor(b, sb)
    x2, y2 = x2 + bdx, y2 + bdy
    pts = [[0, 0]] + ([[vx - x1, vy - y1] for vx, vy in via] if via else []) + [[x2 - x1, y2 - y1]]
    ar = base("arrow", x1, y1, abs(x2 - x1) or 1, abs(y2 - y1) or 1, stroke=color, style=style,
              roundness={"type": 2})
    ar.update({"points": pts, "lastCommittedPoint": None, "startArrowhead": None, "endArrowhead": "arrow",
               "startBinding": {"elementId": a["id"], "focus": 0, "gap": 6},
               "endBinding": {"elementId": b["id"], "focus": 0, "gap": 6}, "elbowed": False})
    a["boundElements"].append({"type": "arrow", "id": ar["id"]})
    b["boundElements"].append({"type": "arrow", "id": ar["id"]})
    if label:
        # label at the midpoint of the middle segment
        mid = len(pts) // 2
        px = x1 + (pts[mid - 1][0] + pts[mid][0]) / 2
        py = y1 + (pts[mid - 1][1] + pts[mid][1]) / 2
        w = max(len(label) * 9, 60)
        t = text(label, px - w / 2, py - 12, w, 24, size=15, container=ar["id"], color=color)
        ar["boundElements"].append({"type": "text", "id": t["id"]})
    return ar


# ---------------------------------------------------------------- layout
text("Broadcast Media QC Suite — Workflow (v3)", 330, 10, 760, 45, size=34, align="center")
text("Manual / Auto · Tier 1 Metadata · Tier 2 Focus Value · กฎ Fail / Warning / Ignore · Error Shot · Update / Force", 330, 58, 760, 25,
     size=16, color="#868e96")

src = box("📥 วิดีโอเข้าโฟลเดอร์ Input\n(Video Server / Copy / Mount)", 470, 110, 400, 90, "dir")
man = box("👤 Manual\nกด “เลือกไฟล์ตรวจ” (qc.run)", 120, 260, 340, 100, "user")
loop = box("🔄 Auto (Loop Monitor)\nสแกนทุก N วินาที · ไฟล์ใหม่ หรือ\nไฟล์ชื่อเดิมที่เนื้อหาเปลี่ยน", 880, 250, 380, 120, "src")
queue = box("📋 Job Queue — ตรวจพร้อมกัน max_workers ไฟล์\nค่ากลาง + ค่าส่วนตัวของผู้สั่ง (ความยาว Error Shot)", 380, 430, 580, 90, "proc", size=17)

meta = box("🧾 Tier 1 — Metadata Pre-check\nffprobe + config/metadata_rules.yaml", 470, 580, 400, 90, "proc")
mdec = box("Rule Fail\nไม่ผ่าน +\nนโยบาย=fail?", 570, 720, 200, 120, "dec", shape="diamond", size=16)
pdec = box("on_pass\n= pass?", 570, 900, 200, 120, "dec", shape="diamond", size=19)

qc = box("⚙️ Tier 2 — Full QC (PyAV decode ทีละเฟรม)", 420, 1080, 500, 70, "proc")
vid = box("🎞️ Video — จอดำ\nLuma · Pixel ratio · ระยะเวลาขั้นต่ำ", 180, 1210, 380, 110, "proc", size=17)
aud = box("🔊 Audio — EBU R128\nIntegrated / Short-term / Momentary · True Peak\nเงียบ · Track · Mono Sum · Phase / Polarity", 780, 1200, 420, 130, "proc", size=16)
settings = box("🛠️ Settings\nค่ากลาง / Preset = เกณฑ์ตัวเลข\nกฎตัดสิน = Fail / Warning / Ignore", 1260, 1060, 360, 110, "note", style="dashed", size=16)

shots = box("✂️ Sync Error Shots (ถ้าไม่ผ่าน)\n→ error_shots/<ไฟล์>/", 470, 1390, 400, 90, "err", size=17)
rep = box("📄 Report JSON + Log → output/\n(+ สถิติเวลา / bytes/s สำหรับ Analytics)", 440, 1530, 460, 90, "dir", size=17)
ver = box("Verdict\n(qc_rules)", 570, 1670, 200, 120, "dec", shape="diamond", size=19)

ok = box("✅ Success (PASSED / WARNING)\n→ passed/ อัตโนมัติ · Alert ผู้สั่ง", 60, 1860, 400, 100, "proc")
bad = box("❌ Failed (FAILED / ERROR / Metadata)\n→ failed/ ทันที\nAlert ผู้สั่ง + ผู้ที่ Force ได้", 820, 1850, 420, 120, "err")
mon = box("🖥️ Monitoring — รายการตรวจ + รายละเอียด\nStandard & ค่าที่วัด · Error Shots · กราฟ LUFS", 780, 2040, 500, 100, "user", size=17)
upd = box("🔁 Update (qc.run)\nแก้ไฟล์ / ส่งไฟล์ชื่อเดิมเข้า Input\n→ ตรวจใหม่ (รุ่นเก่า → failed/_replaced)", 1340, 1850, 400, 120, "user", size=16)
force = box("⚡ Force (qc.force — Admin)\n→ passed/ โดยไม่ตรวจใหม่ (การ์ด = Success)\nบันทึก Audit + Alert", 820, 2210, 420, 110, "user", size=16)
passed = box("📁 passed/ → พร้อมออกอากาศ", 60, 2380, 400, 70, "dir")
an = box("📊 Analytics\nSuccess / Failed · Traffic · bytes/s", 1340, 2380, 400, 90, "note", style="dashed", size=16)

# ---------------------------------------------------------------- arrows
arrow(src, man, "bottom", "top")
arrow(src, loop, "bottom", "top")
arrow(man, queue, "bottom", "top")
arrow(loop, queue, "bottom", "top")
arrow(queue, meta, "bottom", "top")
arrow(meta, mdec, "bottom", "top")
arrow(mdec, pdec, "bottom", "top", "ไม่หยุด", color="#2f9e44")
arrow(mdec, bad, "right", "top", "หยุด (FAILED)", color="#e03131", via=[(1220, 780), (1220, 1810), (1030, 1810)])
arrow(pdec, qc, "bottom", "top", "full_qc")
arrow(pdec, ok, "left", "top", "pass (เร็วสุด)", color="#2f9e44", via=[(120, 960), (120, 1820), (260, 1820)])
arrow(settings, qc, "left", "right", "เกณฑ์", color="#868e96", style="dashed")
arrow(qc, vid, "bottom", "top")
arrow(qc, aud, "bottom", "top")
arrow(vid, shots, "bottom", "top")
arrow(aud, shots, "bottom", "top")
arrow(shots, rep, "bottom", "top")
arrow(rep, ver, "bottom", "top")
arrow(ver, ok, "left", "top", "ไม่มี Fail", color="#2f9e44", via=[(260, 1730)])
arrow(ver, bad, "right", "top", "มี Fail", color="#e03131", via=[(1030, 1730)])
arrow(ok, passed, "bottom", "top")
arrow(bad, mon, "bottom", "top")
arrow(bad, upd, "right", "left", color="#6741d9")
arrow(upd, queue, "top", "right", "ตรวจใหม่", color="#6741d9", style="dashed", via=[(1540, 1810), (1780, 1810), (1780, 475)])
arrow(mon, force, "bottom", "top", color="#6741d9")
arrow(force, passed, "left", "right", color="#2f9e44", via=[(640, 2265), (640, 2415)])
arrow(rep, an, "right", "top", color="#868e96", style="dashed", via=[(1860, 1575), (1860, 2340), (1540, 2340)])

# legend
lx, ly = 1300, 110
text("Legend", lx, ly, 200, 25, size=18, align="left")
for i, (k, name) in enumerate([("src", "อัตโนมัติ"), ("user", "ผู้ใช้กด / หน้าจอ"), ("proc", "ประมวลผล / ผ่าน"),
                               ("err", "พบปัญหา / Failed"), ("dec", "จุดตัดสินใจ"), ("dir", "โฟลเดอร์ / ไฟล์")]):
    s, b = PAL[k]
    base("rectangle", lx, ly + 35 + i * 34, 26, 22, stroke=s, bg=b)
    text(name, lx + 38, ly + 35 + i * 34, 260, 22, size=16, align="left")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
doc = {"type": "excalidraw", "version": 2, "source": "https://excalidraw.com", "elements": E,
       "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {}}
out = os.path.join(ROOT, "docs", "QC_WORKFLOW.excalidraw")
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- SVG (same elements)
def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def svg():
    W = max(e["x"] + e["width"] for e in E) + 60
    H = max(e["y"] + e["height"] for e in E) + 60
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" width="{W:.0f}" height="{H:.0f}" '
         'font-family="Sarabun, Noto Sans Thai, Helvetica, Arial, sans-serif">',
         '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
         '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>',
         f'<rect width="{W:.0f}" height="{H:.0f}" fill="#ffffff"/>']
    for e in E:
        st, bg = e["strokeColor"], e["backgroundColor"]
        dash = ' stroke-dasharray="8 6"' if e["strokeStyle"] == "dashed" else ""
        x, y, w, h = e["x"], e["y"], e["width"], e["height"]
        if e["type"] == "rectangle":
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{bg}" stroke="{st}" stroke-width="2"{dash}/>')
        elif e["type"] == "diamond":
            o.append(f'<polygon points="{x + w / 2},{y} {x + w},{y + h / 2} {x + w / 2},{y + h} {x},{y + h / 2}" fill="{bg}" stroke="{st}" stroke-width="2"/>')
        elif e["type"] == "arrow":
            pts = " ".join(f"{x + px},{y + py}" for px, py in e["points"])
            o.append(f'<polyline points="{pts}" fill="none" stroke="{st}" stroke-width="2"{dash} marker-end="url(#ah)"/>')
    for e in E:
        if e["type"] != "text":
            continue
        lines, size = e["text"].split("\n"), e["fontSize"]
        cont = next((c for c in E if c["id"] == e.get("containerId")), None)
        if cont is not None and cont["type"] != "arrow":
            cx, cy, anchor_ = cont["x"] + cont["width"] / 2, cont["y"] + cont["height"] / 2, "middle"
            y0 = cy - (len(lines) - 1) * size * 1.35 / 2
        elif cont is not None:   # arrow label: กลางเส้น (คำนวณไว้แล้วตอนสร้าง)
            cx, anchor_ = e["x"] + e["width"] / 2, "middle"
            y0 = e["y"] + e["height"] / 2
        else:
            cx = e["x"] + (e["width"] / 2 if e["textAlign"] == "center" else 0)
            anchor_ = "middle" if e["textAlign"] == "center" else "start"
            y0 = e["y"] + size
        bgpad = '' if cont is None or cont["type"] != "arrow" else \
            f'<rect x="{cx - e["width"] / 2}" y="{y0 - size}" width="{e["width"]}" height="{size * 1.4}" fill="#ffffff" opacity=".9"/>'
        o.append(bgpad + f'<text x="{cx}" y="{y0}" font-size="{size}" fill="{e["strokeColor"]}" text-anchor="{anchor_}" dominant-baseline="middle">'
                 + "".join(f'<tspan x="{cx}" dy="{0 if i == 0 else size * 1.35}">{esc(l)}</tspan>' for i, l in enumerate(lines))
                 + "</text>")
    o.append("</svg>")
    return "\n".join(o)


svg_out = os.path.join(ROOT, "docs", "QC_WORKFLOW.svg")
open(svg_out, "w", encoding="utf-8").write(svg())
print(out, svg_out, len(E), "elements")
