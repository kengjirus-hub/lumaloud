"""Generate docs/CONFIG.md จากโค้ดจริง (parameter registry, presets, permissions, API routes)

  .venv/bin/python tools/gen_docs.py

แก้ค่า/สิทธิ์/route ในโค้ดแล้วรันสคริปต์นี้ — เอกสารตรงกับระบบเสมอ (ไม่ต้องเขียนตารางเอง)
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qcsuite.auth.permissions import DEFAULT_GROUPS, PERMISSIONS  # noqa: E402
from qcsuite.settings.parameters import GROUPS, LEVEL_LABELS, PARAMS  # noqa: E402
from qcsuite.settings.presets import PRESET_MAP  # noqa: E402
from qcsuite.settings.config import LOCAL_KEYS  # noqa: E402

WHO = {"personal": "ทุกคน (ค่าของตัวเอง)", "basic": "settings.edit", "advanced": "settings.advanced"}


def fmt(v):
    if v is None:
        return "Auto"
    if isinstance(v, bool):
        return "true" if v else "false"
    if v == "":
        return "(ว่าง)"
    return f"`{v}`"


def params_md():
    out = []
    for key, label, *_ in GROUPS:
        ps = [p for p in PARAMS if p.group == key]
        if not ps:
            continue
        out += [f"### {label}", "", "| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |", "|---|---|---|---|---|---|"]
        for p in ps:
            rng = " / ".join(map(str, p.choices)) if p.choices else (
                f"{p.min} – {p.max} {p.unit}".strip() if p.min is not None else (p.unit or "—"))
            out.append(f"| `{p.key}` | {p.label} | {LEVEL_LABELS[p.level]} ({WHO[p.level]}) | {fmt(p.default)} | {rng} | "
                       f"{(p.help or '—').replace('|', '/')} |")
        out.append("")
    return "\n".join(out)


def presets_md():
    keys = sorted({k for p in PRESET_MAP.values() for k in p.overrides})
    head = "| Preset | " + " | ".join(f"`{k}`" for k in keys) + " |"
    rows = [head, "|---|" + "---|" * len(keys)]
    for p in sorted(PRESET_MAP.values(), key=lambda x: getattr(x, "order", 99)):
        rows.append(f"| **{p.name}** | " + " | ".join(str(p.overrides.get(k, "·")) for k in keys) + " |")
    return "\n".join(rows) + "\n\n`·` = ใช้ค่าเริ่มต้นของระบบ"


def perms_md():
    groups = [g["name"] for g in DEFAULT_GROUPS]
    rows = ["| สิทธิ์ | คำอธิบาย | " + " | ".join(groups) + " |", "|---|---|" + ":-:|" * len(groups)]
    for p in PERMISSIONS:
        marks = ["✅" if p.code in g["permissions"] else "" for g in DEFAULT_GROUPS]
        rows.append(f"| `{p.code}` | {p.label} | " + " | ".join(marks) + " |")
    return "\n".join(rows)


ROUTE_RE = re.compile(r'@bp\.(get|post|put|patch|delete|route)\("([^"]+)"(?:,\s*methods=\[([^\]]+)\])?\)\s*\n(?:@require\(([^)]*)\))?')


TOKEN_ROUTES = {"/api/node/sync": "node token (`Authorization: Bearer`)"}   # ไม่ใช้ session


def routes_md():
    rows = ["| Method | Path | ต้องมีสิทธิ์ | ไฟล์ |", "|---|---|---|---|"]
    for f in sorted((ROOT / "qcsuite" / "web").glob("routes_*.py")):
        src = f.read_text(encoding="utf-8")
        prefix = re.search(r'Blueprint\([^)]*url_prefix="([^"]+)"', src)
        for m, path, methods, req in ROUTE_RE.findall(src):
            meth = methods.replace('"', "").replace(" ", "") if m == "route" else m.upper()
            perm = "public" if req == "" and "@require" not in src[src.find(path):src.find(path) + 120] else (
                req.replace('"', "").replace(", any_of=True", " (อย่างใดอย่างหนึ่ง)") or "login")
            perm = TOKEN_ROUTES.get(path, perm)
            rows.append(f"| {meth.replace(',', ' / ')} | `{(prefix.group(1) if prefix else '') + path}` | {perm} | {f.name} |")
    return "\n".join(rows)


doc = f"""# Configuration Reference

> สร้างอัตโนมัติจากโค้ดด้วย `python tools/gen_docs.py` — อย่าแก้ไฟล์นี้ด้วยมือ

## ลำดับการโหลดค่า (ต่ำ → สูง)

1. ค่าเริ่มต้นใน `qcsuite/settings/parameters.py`
2. `config/config.yaml` — หัวข้อ `parameters:` และ `auth:` (map เป็น `auth_*`)
3. `data/state/settings.json` — ค่าที่แก้จากหน้า Settings (บันทึกอัตโนมัติ เฉพาะค่าที่ต่างจากค่าเริ่มต้น)
4. Environment `QC_<KEY>` เช่น `QC_INPUT_DIR=/mnt/nas/in` — **ล็อกค่า** แก้จากหน้าเว็บไม่ได้
5. ค่าส่วนตัว (ระดับ "ส่วนตัว") ของผู้สั่งตรวจ — เก็บในตาราง `user_prefs` ทับค่ากลางเฉพาะงานของคนนั้น

ระดับของค่า:
- **ส่วนตัว** — ทุกคนปรับเองได้ที่ Settings → ค่าส่วนตัวของฉัน มีผลเฉพาะบัญชีตัวเอง (ค่าเริ่มต้นของทุกคน = Administrator)
- **ค่ากลาง** — ผู้มีสิทธิ์ `settings.edit` ปรับได้ มีผลกับทุกคน (เกณฑ์ตัดสิน ผ่าน/ไม่ผ่าน)
- **Administrator** — `settings.advanced` เท่านั้น (Path, ระบบ, Loop, บัญชีผู้ใช้, ค่าลึกของ engine)

ทุกค่ามีผลทันทีหลังบันทึก (ไม่ต้องรีสตาร์ท) ยกเว้น `web.host` / `web.port` ใน `config.yaml`

## พารามิเตอร์ทั้งหมด

{params_md()}
## Offline Folder / Online Folder (`online_sources`)

ตัวอย่าง Mapping Path (Settings → Online Folder · บรรทัดละ 1 รายการ `ID | macOS | Windows | Linux` · ใส่ path เดียว = ใช้กับทุก OS):

```text
QC_NAS  | /Volumes/QC_NAS      | \\\\nas01\\QC_NAS   | /mnt/qc_nas
ARCHIVE | /Volumes/Archive/qc
```

- **Offline Folder** คือ `input_dir` / `output_dir` / `passed_dir` / `failed_dir` / `error_shots_dir` ของเครื่องนั้น (เหมือนเดิม)
- **Online Folder** คือ path ที่ map ไว้ ซึ่งเป็น root ของโฟลเดอร์ย่อยมาตรฐาน `input/ output/ passed/ failed/ error_shots/`
  - ระบบสร้างโฟลเดอร์ย่อยให้เมื่อ root ถูก mount อยู่ แต่ **ไม่สร้าง root เอง** ถ้า share หลุด แหล่งนั้นจะแสดงว่า "ไม่พร้อม"
  - Web App ให้ตั้ง `input_dir` ฯลฯ ชี้ไปที่โฟลเดอร์ย่อยชุดเดียวกันนี้ ไฟล์ที่อัปโหลดจาก Web จะเข้า `<root>/input` และ Web จะเห็นรายงานที่ Desktop เขียนกลับมาใน `<root>/output`
- **Manual** เห็นไฟล์จากทุกแหล่ง โดยไฟล์ Online มีป้าย ID กำกับ และอ้างอิงด้วย `ID/ชื่อไฟล์` เช่น `POST /api/qc/start {{"filenames": ["QC_NAS/a.mxf"]}}`
- **Auto** สแกน Offline ทุก `loop_interval_seconds` และสแกน Online ทุก **60 วินาทีเสมอ** ส่งไฟล์ตรวจพร้อมกันได้สูงสุด `max_workers` ไฟล์
- **ไฟล์ Online ถูกย้าย (move) ไป `passed/` หรือ `failed/` ของ Online เสมอ** แม้ตั้ง `transfer_mode = copy` เพราะ `input/` ของ Online เป็นคิวกลางของทุกเครื่อง
- **Claim lock** กันหลายเครื่องตรวจไฟล์ซ้ำ
  - ก่อนตรวจ เครื่องจะสร้าง `<root>/input/.qc-claims/<ไฟล์>.lock` แบบ atomic เครื่องอื่นจะข้ามไฟล์นี้ และ Manual แสดงว่า "ตรวจโดย <เครื่อง>"
  - ระหว่างตรวจ lock ถูกต่ออายุทุก 30 วินาที lock ที่ไม่ถูกต่ออายุเกิน 10 นาที (เช่น เครื่องดับ) จะถูกเครื่องอื่นยึดต่อ
  - ชื่อเครื่องเก็บอยู่ที่ `data/state/node_id`

## บทบาทของเครื่อง (Desktop App = Primary · Web App = Online)

ตั้งด้วย `--role` / env `QC_ROLE` / `config.yaml` → `node: role`

| Role | ตรวจ QC | Settings | บัญชีผู้ใช้ |
|---|---|---|---|
| `standalone` (ค่าเริ่มต้น) | ได้ (เหมือนเดิม) | แก้ได้ทั้งหมด | ในเครื่อง |
| `web` | **ไม่ตรวจ** — Upload / ดูผล / Force / Update (ส่งไฟล์กลับ Input ให้ Desktop ตรวจใหม่) | ค่ากลาง (แก้ที่นี่) | ต้นทางของทุกเครื่อง |
| `desktop` | ตรวจ Offline + Online Folder (Manual / Auto) | ค่ากลางดึงจาก Web ทุก 60 วินาที (อ่านอย่างเดียว) · แก้ได้เฉพาะค่าของเครื่อง: {", ".join(f"`{k}`" for k in sorted(LOCAL_KEYS))} | login ด้วยบัญชี Web (ตรวจรหัสผ่านที่ Web) · กลุ่ม/ผู้ใช้ sync จาก Web · ระงับบน Web = ระงับบน Desktop ภายใน 1 รอบ sync |

ตั้งค่า:
1. Web App: `QC_NODE_TOKEN=<token ยาวสุ่ม>` และให้ `input_dir` / `output_dir` / `passed_dir` / `failed_dir` / `error_shots_dir` ชี้ไปที่โฟลเดอร์ย่อยของ Online Folder แล้วรัน `python -m qcsuite --role web`
2. Desktop App: `QC_WEB_URL=https://<web>` + `QC_NODE_TOKEN=<token เดียวกัน>` แล้วรัน `python -m qcsuite --role desktop` (ฟังที่ 127.0.0.1 เท่านั้น)
3. ใช้ HTTPS ระหว่าง Desktop กับ Web — token และรหัสผ่านส่งผ่านช่องทางนี้

Desktop ดึง `GET /api/node/sync` (header `Authorization: Bearer <QC_NODE_TOKEN>`): ค่ากลาง · Metadata Rules · กลุ่ม/สิทธิ์ · รายชื่อผู้ใช้ (ไม่มีรหัสผ่าน)

## Presets (Settings → เกณฑ์มาตรฐานสำเร็จรูป)

{presets_md()}

## Metadata Pre-check Rules (`config/metadata_rules.yaml`)

| Key | ค่า | ความหมาย |
|---|---|---|
| `enabled` | true / false | เปิด-ปิดทั้งระบบ |
| `on_pass` | `full_qc` / `pass` | metadata ผ่านแล้ว ตรวจภาพ/เสียงต่อ หรือ ส่งเข้า passed ทันที |
| `rules[].field` | เช่น `video.resolution`, `audio.sample_rate` | ฟิลด์จาก ffprobe (ดูค่าจริง: `GET /api/file-info?file=`) |
| `rules[].op` | eq ne in not_in gt gte lt lte between approx regex exists not_exists | เงื่อนไข |
| `rules[].value` | ค่า / list | `between` = [min,max] · `approx` = [ค่า, ±] |
| `rules[].level` | `error` / `warning` / `ignore` | หน้าเว็บแสดงเป็น Fail / Warning / Ignore · error ไม่ผ่าน = ทำตาม `rule_metadata` (fail = หยุดตรวจ แยกไป failed · warn / ignore = ตรวจภาพ/เสียงต่อ) · warning = เตือน ตรวจต่อ (PASSED → WARNING) · ignore = เก็บ rule ไว้แต่ไม่ตรวจ |
| `rules[].message` | ข้อความ | แสดงใน Alert / รายงาน |

แก้ได้ทั้งในไฟล์และหน้า Settings → กฎตัดสิน Pass / Fail → Tier 1 (Administrator) · ไฟล์ผิดรูปแบบ = ทุกไฟล์ไม่ผ่าน (กันปล่อยผ่านเงียบๆ)

## Environment variables

| ตัวแปร | ใช้ทำอะไร |
|---|---|
| `QC_<KEY>` | ล็อกพารามิเตอร์ใดก็ได้ในตารางด้านบน เช่น `QC_MAX_WORKERS=4` |
| `QC_HOST` / `PORT` | host / port ของเว็บ (ทับ `web:` ใน config.yaml) |
| `QC_HOME` | root ของข้อมูล (`config/`, `data/`) ไม่ตั้ง = โฟลเดอร์โปรเจกต์ (รันจาก source) หรือโฟลเดอร์ข้อมูลผู้ใช้ (แอปที่ build แล้ว: `~/Library/Application Support/QCSuite`, `%APPDATA%\\QCSuite`) |
| `QC_ROLE` | `standalone` / `web` / `desktop` (เหมือน `--role`) |
| `QC_WEB_URL` | Desktop: URL ของ Web App |
| `QC_NODE_TOKEN` | token ที่ Web กับ Desktop ใช้ sync กัน (ค่าเดียวกันทุกเครื่อง · ไม่ตั้งบน Web = ปิด sync) |
| `QC_FFMPEG` / `QC_FFPROBE` | path เต็มของ ffmpeg / ffprobe ไม่ตั้ง = หาใน `bin/` ที่แนบมากับแอปก่อน แล้วจึงหาใน PATH |
| `QC_SECRET_KEY` | กุญแจเข้ารหัส session (ไม่ตั้ง = สร้างเก็บที่ `data/state/secret_key`) |
| `QC_COOKIE_SECURE=1` | cookie ส่งเฉพาะ HTTPS (เปิดเมื่ออยู่หลัง reverse proxy ที่เป็น HTTPS) |
| `QC_GOOGLE_CLIENT_ID` / `QC_GOOGLE_CLIENT_SECRET` | เปิด Google Sign-In |
| `QC_PUBLIC_URL` | URL ภายนอก (ใช้สร้าง redirect URI ของ Google) |

## สิทธิ์ของกลุ่มเริ่มต้น

{perms_md()}

Administrator มีทุกสิทธิ์เสมอ · สิทธิ์ของผู้ใช้ = รวมจากทุกกลุ่ม · ปรับได้ที่ Users → กลุ่ม & สิทธิ์

## API routes

ทุก request ที่เปลี่ยนข้อมูล (POST / PUT / PATCH / DELETE) ต้องมี header `X-Requested-With: QCSuite` (CSRF)

{routes_md()}
"""
out = ROOT / "docs" / "CONFIG.md"
out.write_text(doc, encoding="utf-8")
print(out)
