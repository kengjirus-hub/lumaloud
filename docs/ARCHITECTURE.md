# สถาปัตยกรรม

## ภาพรวม

```mermaid
flowchart LR
  subgraph Browser
    UI["index.html<br/>app.js · extras.js · session.js · admin.js"]
  end
  subgraph Flask["qcsuite.web (Flask)"]
    SEC["security.py<br/>@require · CSRF · path redaction"]
    RQC["routes_qc.py<br/>QC · Monitor · Settings · Rules"]
    RA["routes_auth.py<br/>login · ค่าส่วนตัว · alerts"]
    RAD["routes_admin.py<br/>users · groups · audit"]
    RS["routes_system.py<br/>analytics · browse · cache"]
  end
  subgraph Services["qcsuite.services"]
    QM["QCManager<br/>คิว · แยกไฟล์ · Update/Force"]
    LM["LoopMonitor<br/>(โหมด Auto)"]
    AN[Analytics]
    MT[Maintenance]
    UP["UploadStore<br/>(อัปโหลดเข้า Input)"]
  end
  subgraph Engine["qcsuite.engine"]
    MR["metadata_rules<br/>(Pre-check)"]
    MD["metadata<br/>(ffprobe)"]
    AZ["analyzer + loudness + phase<br/>(PyAV, EBU R128, Correlation)"]
    QR["qc_rules<br/>(Verdict: Fail / Warning / Ignore)"]
    ES["error_shots<br/>(ffmpeg)"]
  end
  subgraph Store["Storage"]
    CFG[("config/config.yaml<br/>config/metadata_rules.yaml")]
    ST[("data/state<br/>qcsuite.db · settings.json · disposition.json · loop_state.json")]
    FS[("data/input · output · passed · failed · error_shots")]
  end
  SETTINGS["qcsuite.settings<br/>Param registry · AppConfig · Presets"]
  AUTH["qcsuite.auth<br/>AuthService · SQLite · Google OAuth"]

  UI -- "fetch / SSE" --> SEC
  SEC --> RQC & RA & RAD & RS
  RQC --> QM & LM & UP
  RS --> AN & MT
  RA & RAD --> AUTH
  LM --> QM
  QM --> MD --> MR
  QM --> AZ & ES
  AZ --> QR
  QM & AN --> QR
  QM & AN & MT --> FS
  SETTINGS --> QM & AUTH
  SETTINGS <--> CFG & ST
  AUTH <--> ST
```

| โมดูล | หน้าที่ |
|---|---|
| `settings/parameters.py` | **ที่เดียว**ที่ประกาศพารามิเตอร์ (ชนิด, ค่าเริ่มต้น, ช่วง, ระดับ personal/basic/advanced, คำอธิบาย) — หน้า Settings, การตรวจสิทธิ์, การ validate และ [CONFIG.md](CONFIG.md) สร้างจากที่นี่ |
| `settings/config.py` | `AppConfig` โหลด/บันทึกค่า, validator, listener (ค่าใหม่มีผลทันที) |
| `engine/qc_rules.py` | **ที่เดียว**ที่ตัดสิน Verdict: รายชื่อหัวข้อตรวจ (`RULES`), ค่าเริ่มต้นของแต่ละหัวข้อ, `apply()` เขียน `verdict` + `rule_failed/warned/ignored` ลงรายงาน, `levels_of()` ให้ Monitoring / Analytics ใช้ |
| `engine/phase.py` | Phase Correlation ของคู่ channel แบบ streaming (จับคู่ auto / กำหนดเอง), หา Polarity Inverted และช่วง Out of Phase |
| `engine/metadata_rules.py` | อ่าน/ตรวจ `config/metadata_rules.yaml` (Tier 1), level `error` / `warning` / `ignore` |
| `engine/jsonsafe.py` | NaN / Infinity → `null` ก่อนเขียนรายงานและก่อนส่งทุก response (browser อ่าน NaN ไม่ได้) |
| `services/qc_manager.py` | คิวงาน (`max_workers`), Tier 1 → Tier 2 → Error Shots → รายงาน → แยก passed/failed, Update/Force, feed หน้า Monitoring (กรองวันเวลา / ผู้สั่งตรวจ) |
| `services/uploads.py` | รับไฟล์อัปโหลดเข้า Input แบบ stream (ไฟล์ชั่วคราวซ่อน → rename เมื่อครบ) |
| `services/loop_monitor.py` | โหมด Auto: สแกน Input, รอไฟล์นิ่ง, จำไฟล์ที่ตรวจแล้ว (ขนาด+เวลาแก้ไข) |
| `services/analytics.py` | สรุปสถิติจากรายงานบนดิสก์ (cache ตาม mtime) — นับปัญหาตามระดับที่บันทึกในรายงาน (ignore ไม่นับ), Force นับเฉพาะเมื่อเป็นการตัดสินล่าสุดของรายงานล่าสุด |
| `services/maintenance.py` | สแกน/ล้างไฟล์ cache |
| `auth/*` | ผู้ใช้, กลุ่ม, สิทธิ์ (RBAC), ค่าส่วนตัว (`user_prefs`), Alert, Audit Log |
| `web/security.py` | ตรวจ login + สิทธิ์ทุก request, CSRF header, ซ่อน path จริงจากผู้ที่ไม่มี `settings.advanced` |

## Lifecycle ของงานตรวจ

```mermaid
stateDiagram-v2
  [*] --> queued: Manual / Auto / Update
  queued --> running: worker ว่าง
  queued --> cancelled: ยกเลิก
  running --> cancelled: ยกเลิก
  state running {
    [*] --> MetadataCheck
    MetadataCheck --> FullQC: ไม่หยุด + on_pass=full_qc
    MetadataCheck --> Report: Rule Fail ไม่ผ่าน + นโยบาย=fail / ผ่าน + on_pass=pass
    FullQC --> ErrorShots: verdict ≠ PASSED
    FullQC --> Report: PASSED
    ErrorShots --> Report
  }
  running --> passed: PASSED / WARNING
  running --> failed: FAILED / ERROR
  failed --> queued: Update (qc.run)
  failed --> passed: Force (qc.force)
  passed --> [*]
```

## ลำดับการทำงานเมื่อสั่งตรวจ

```mermaid
sequenceDiagram
  actor U as ผู้ใช้ / Loop
  participant W as Flask
  participant M as QCManager
  participant E as Engine
  participant D as data/
  U->>W: POST /api/qc/start {filenames}
  W->>W: @require("qc.run") · กรองค่าเฉพาะงานตามสิทธิ์
  W->>M: enqueue(ไฟล์, ค่าเฉพาะงาน, ผู้สั่ง)
  M->>M: ค่ากลาง + ค่าส่วนตัวของผู้สั่ง (user_prefs)
  M-->>U: job (SSE /api/qc/events แจ้งความคืบหน้า)
  M->>E: Tier 1: ffprobe + metadata rules
  alt Rule Fail ไม่ผ่าน และ rule_metadata = fail
    M->>D: report (metadata_only) → failed/
  else ตรวจต่อ
    M->>E: Tier 2: PyAV decode — จอดำ + EBU R128 + Mono Sum + Phase
    M->>M: qc_rules.apply(summary, กฎของงานนี้, metadata_check) → verdict
    M->>E: ตัด Error Shots (ถ้าไม่ผ่าน)
    M->>D: report JSON + LOG (+processing stats)
    M->>D: ย้ายไฟล์ → passed/ หรือ failed/
  end
  M->>W: notifier → Alert ผู้สั่ง (+ ผู้มี qc.force ถ้าไม่ผ่าน)
```

## การตัดสิน Verdict (qc_rules)

```mermaid
flowchart LR
  S["summary_status<br/>has_black_frames · has_true_peak_over · mono_sum_would_clip<br/>has_phase_inverted · has_out_of_phase …"] --> F["findings()<br/>หัวข้อที่พบ"]
  MC["metadata_check<br/>errors · warnings"] --> F
  R["กฎของงาน (job.settings → rule_*)"] --> L{"ระดับของแต่ละหัวข้อ"}
  F --> L
  L -- "มี fail" --> FAILED
  L -- "มีแต่ warn" --> WARNING
  L -- "ไม่มี / ignore ทั้งหมด" --> PASSED
```

- กฎถูก snapshot ไปกับงานตอนเข้าคิว (`job["settings"]`) เปลี่ยนกฎกลางทางไม่กระทบงานที่กำลังตรวจ
- รายงานบันทึก `rules`, `rule_failed`, `rule_warned`, `rule_ignored` — Monitoring / Analytics / `.log` อ่านจากตรงนี้ จึงแสดงตามกฎที่ใช้ตอนตรวจจริง (รายงานเก่าก่อนมีฟีเจอร์ใช้ค่าเริ่มต้น)
- ค่าเริ่มต้นของ `rule_*` = พฤติกรรมเดิมของระบบ (จอดำ / Loudness / True Peak / Mono Sum / Track-Channel เงียบ / จำนวน Track-Channel = fail, ดัง-เบาเกิน / เงียบเป็นช่วง = warn)
- **Audio Track = audio stream ของไฟล์ · Channel = ช่องในแทร็ก** — engine วัดทีละ channel (`audio_tracks_stats[]`, `track_index` = ลำดับ channel รวม) และ `loudness.audio_layout()` แปลงเป็นชื่อจริง `A1 Ch3` ให้ทุกจุดที่แสดงผล
- ความเงียบทั้งรายการจัดกลุ่มตาม Audio Track จริง (`loudness.silence_groups()`): ทั้ง track = `silent_track`, บาง channel = `silent_channel` — รายงานเก่าที่ยังไม่แยกใช้ระดับของ `silent_track` กับทั้งสองกรณี
- Preset ไม่แตะ `rule_*` (เป็นนโยบายขององค์กร ไม่ใช่เกณฑ์วัด)
- `rule_metadata` = นโยบายของ Tier 1: `fail` หยุดก่อน Tier 2 · `warn` / `ignore` ตรวจ Tier 2 ต่อ

## Workflow (Excalidraw)

![Workflow](QC_WORKFLOW.svg)

- `docs/QC_WORKFLOW.excalidraw` — เปิด/แก้ที่ <https://excalidraw.com> (Open → เลือกไฟล์)
- สร้างใหม่จากโค้ด: `.venv/bin/python tools/gen_workflow_excalidraw.py` (ได้ทั้ง `.excalidraw` และ `.svg`)

## เพิ่มค่า Setting ใหม่ (แก้หลังบ้านน้อยที่สุด)

1. เพิ่ม `Param(...)` หนึ่งบรรทัดใน `qcsuite/settings/parameters.py` (เลือก `level` = personal / basic / advanced)
2. ใช้ค่าในโค้ดด้วย `config["key"]` (หรือได้จาก `job["settings"]` ถ้า `scope="qc"`)
3. รัน `python tools/gen_docs.py`

ไม่ต้องแก้ HTML / JS ระบบจะสร้างให้อัตโนมัติ:
- **ช่องในหน้า Settings**: slider + ช่องตัวเลข, toggle, dropdown, หรือช่อง path + Browse ตามชนิดของค่า
- **คำอธิบาย**: tooltip จาก `help`
- **การตรวจค่า**: สิทธิ์ตาม `level`, การ validate (`config.add_validator()` ถ้าต้องตรวจรูปแบบเพิ่ม เช่น `phase_pairs`), การบันทึก และค่าส่วนตัว

## เพิ่มหัวข้อตรวจใหม่ (Focus Value)

1. วัดค่าใน `StreamableQCAnalyzer.run_qc_stream` (qc_manager.py) แล้วใส่ flag ลง `summary_status` เช่น `has_xxx`
2. `engine/qc_rules.py`: เพิ่มแถวใน `RULES` (key, ป้าย, ค่าเริ่มต้น, คำอธิบาย) และ map flag ใน `detected()` — ได้พารามิเตอร์ `rule_<key>` ในการ์ด "กฎตัดสิน Pass / Fail" อัตโนมัติ
3. ข้อความปัญหา: `QCManager._collect_issue_items()` · ป้ายใน Analytics: `ISSUE_LABELS` (analytics.py)
4. หน้าเว็บ: ป้ายในรายละเอียด (`displayQCResult` → `rp(...)`), แถวในตาราง Standards (extras.js), เกณฑ์ที่แสดงใน Tier 2 (`RulesUI.criteria`) และคำแปลใน i18n-en.js
5. ถ้ามีช่วงเวลา (start/end) ให้ Error Shot ตัดคลิปได้: เพิ่มชนิดใน `error_shots.collect_incidents()`

## ธีม / ภาษา (ฝั่งหน้าเว็บอย่างเดียว)

| ไฟล์ | หน้าที่ |
|---|---|
| `static/js/i18n.js` | ตั้ง `data-theme` / `lang` ก่อนวาดหน้า, แปลข้อความทั้งหน้า (รวมข้อความที่ JS/Server สร้างภายหลังผ่าน MutationObserver), ปุ่ม TH/EN และเมนูธีม, sync กับค่าส่วนตัว `ui_lang` / `ui_theme` |
| `static/js/i18n-en.js` | พจนานุกรม ไทย → English (วลี แทนในประโยคได้ ยาวก่อน · `EXACT` ทั้งก้อน · `RULES` regex) — เพิ่มคำแปลที่นี่ที่เดียว |
| `static/css/themes.css` | ตัวแปรสีของแต่ละธีม (`--acc-rgb`, `--surface-rgb`, `--ink-rgb`, `--hud-*` …) — CSS อื่นใช้ `var(...)` |
| `static/css/analytics.css` | หน้า Analytics แบบ HUD |

เพิ่มธีม: เพิ่มบล็อก `:root[data-theme="ชื่อ"]` ใน themes.css + ชื่อใน `THEMES` (i18n.js), `ui_theme.choices` (parameters.py) และปุ่มใน index.html / login.html
เพิ่มคำแปล: เพิ่มคู่ `["ไทย", "English"]` ใน i18n-en.js — `tests/test_theme_i18n.py` ตรวจว่าข้อความใน HTML แปลครบ

## Data & state

| ไฟล์ | เนื้อหา |
|---|---|
| `data/state/qcsuite.db` | SQLite: users, groups, permissions, user_groups, group_permissions, user_prefs, alerts, audit_log |
| `data/state/settings.json` | ค่าที่ต่างจากค่าเริ่มต้น |
| `data/state/disposition.json` | ประวัติการแยกไฟล์ (auto_passed / auto_failed / update / force_passed) |
| `data/state/loop_state.json` | ไฟล์ที่โหมด Auto ตรวจแล้ว (ชื่อ → ขนาด:เวลาแก้ไข) |
| `data/state/secret_key` | กุญแจ session (ถ้าไม่ตั้ง `QC_SECRET_KEY`) |
