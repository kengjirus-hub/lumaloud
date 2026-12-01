# การเชื่อมต่อกับระบบอื่น (Integration)

## 1) ส่งไฟล์เข้าตรวจแบบไม่ต้องเขียนโค้ด (Watch folder)

1. ตั้ง `input_dir` ให้ชี้ไปที่โฟลเดอร์ที่ระบบต้นทางวางไฟล์ เช่น `/Volumes/NAS/qc_in` (Settings → Paths → Browse)
2. เปิดโหมด **Auto** ที่หน้า Monitoring
3. ระบบปลายทางอ่านผลจากโฟลเดอร์:
   - `passed_dir` คือไฟล์ที่พร้อมออกอากาศ
   - `failed_dir` คือไฟล์ที่ต้องแก้
   - `output_dir/<ชื่อไฟล์>_<YYYYmmdd_HHMMSS>_qc_report.json` คือรายงาน

ข้อควรรู้:
- ระบบตรวจเฉพาะไฟล์ที่ตรง `loop_file_pattern` (ค่าเริ่มต้น `*.mxf`, ไม่สนตัวพิมพ์ใหญ่/เล็ก, หลายแบบคั่นด้วย `,` เช่น `*.mxf, *.mp4`, `*.*` = วิดีโอทุกชนิด) · `GET /api/monitor/mode` → `loop.scan` บอกผลสแกนรอบล่าสุด (`found`, `queued`, `waiting[]`, `done`, `unmatched[]`)
- ระบบรอให้ขนาดไฟล์นิ่งก่อนเริ่มตรวจ จึงคัดลอกไฟล์ใหญ่ผ่าน SMB/NFS ได้ตรงๆ
- ถ้าวางไฟล์ชื่อเดิมซ้ำ (แก้แล้ว) ระบบตรวจใหม่ให้อัตโนมัติ รุ่นเก่าใน failed ถูกย้ายไป `failed/_replaced/`
- **sidecar** `<ไฟล์>.xmp` ถูกย้ายตามไฟล์วิดีโอ
- **ไฟล์ล็อกค่า**: ใช้ env `QC_INPUT_DIR` ฯลฯ ล็อก path ไว้ไม่ให้แก้จากหน้าเว็บ

## 2) REST API

Base URL: `http://<host>:<port>` · ใช้ session cookie (`qcsuite_session`) · request ที่เปลี่ยนข้อมูลต้องมี header `X-Requested-With: QCSuite`
ควรสร้างบัญชีเฉพาะสำหรับระบบอัตโนมัติ (เช่นกลุ่ม operator) แทนการใช้บัญชี Administrator

ตั้งตัวแปร แล้ว login (เก็บ cookie ไว้ในไฟล์ `jar`):
```bash
B=http://127.0.0.1:8080; H='X-Requested-With: QCSuite'
curl -s -c jar -H "$H" -H 'Content-Type: application/json' -d '{"email":"bot@corp.com","password":"..."}' $B/auth/login
```

สั่งตรวจไฟล์ใน Input:
```bash
curl -s -b jar -H "$H" -H 'Content-Type: application/json' -d '{"filenames":["A001.mxf"]}' $B/api/qc/start
```

ดูสถานะไฟล์ (`state`: passed / failed / requeued / unsorted, `active_job`) และรายงานเต็ม:
```bash
curl -s -b jar "$B/api/task?file=A001.mxf"
curl -s -b jar "$B/api/qc/result?id=<job_id>"
```

แก้ไฟล์แล้วตรวจใหม่ / Force (Administrator):
```bash
curl -s -b jar -H "$H" -H 'Content-Type: application/json' -d '{"filename":"A001.mxf"}' $B/api/task/update
curl -s -b jar -H "$H" -H 'Content-Type: application/json' -d '{"filename":"A001.mxf","note":"approved by PD"}' $B/api/task/force
```

สถิติ:
```bash
curl -s -b jar "$B/api/analytics?days=7"
```

### Endpoint ที่ใช้บ่อย

| Method | Path | ใช้ทำอะไร |
|---|---|---|
| POST | `/api/qc/start` `{filenames:[...], settings?:{...}}` | เข้าคิวตรวจ (`settings` = ค่าเฉพาะงาน ต้องมี `settings.edit`) |
| GET | `/api/qc/jobs` | งานในคิว + ความคืบหน้า |
| GET | `/api/qc/events` | Server-Sent Events: สถานะงานแบบสด (+ log ถ้ามี `logs.view`) |
| GET | `/api/monitor/feed?limit=100&since=&until=&mine=1` | รายการตรวจ (งานสด + รายงานบนดิสก์) · `since` / `until` = epoch วินาที · `mine=1` = เฉพาะงานที่ผู้ใช้นี้สั่งตรวจ · แต่ละรายการมี `issues[]` + `issue_levels[]` (fail / warn), `dispo`, `forced_by`, `superseded` |
| GET | `/api/task?file=` | สถานะไฟล์ + `can_update` / `can_force` |
| POST | `/api/task/update` / `/api/task/force` | ตรวจใหม่ / ส่งเข้า passed |
| GET | `/api/reports/<file>` (`?download=true`) | รายงาน JSON |
| GET | `/error-shots/<path>` (`?download=1`) | คลิป MP4 (รองรับ Range) |
| GET/POST | `/api/settings` | อ่าน/แก้ค่ากลาง (`{key: value}`) |
| GET/POST | `/api/me/prefs` | ค่าส่วนตัว (`{key: null}` = กลับไปใช้ค่ากลาง) |
| GET/POST | `/api/metadata-rules` · POST `/api/metadata-rules/test` | Metadata Rule (Tier 1) — `level`: `error` / `warning` / `ignore` |
| GET | `/api/file-info?file=` | metadata ที่ ffprobe อ่านได้ (ใช้ดู field / ค่าจริงก่อนเขียน Rule) |
| GET/POST | `/api/monitor/mode` `{mode:"auto"\|"manual"}` | สลับโหมด |
| GET | `/api/analytics?days=30` | สถิติ |

รายการ endpoint ครบพร้อมสิทธิ์ที่ต้องใช้ดูได้ที่ [CONFIG.md → API routes](CONFIG.md#api-routes)

### รหัสตอบกลับ
| รหัส | ความหมาย |
|---|---|
| 200 / 201 | สำเร็จ |
| 207 | สำเร็จบางส่วน (`applied` / `rejected`) |
| 400 | ข้อมูลไม่ถูกต้อง หรือไม่มี header CSRF |
| 401 | ยังไม่ login หรือ session หมดอายุ |
| 403 | ไม่มีสิทธิ์ |
| 404 | ไม่พบไฟล์หรือรายงาน |
| 409 | สถานะไม่ถูกต้อง เช่น Update ไฟล์ที่ผ่านแล้ว หรือไฟล์กำลังตรวจ |
| 429 | บัญชีถูกล็อกชั่วคราว (login ผิด 5 ครั้ง) |

## 3) รูปแบบรายงาน (`*_qc_report.json`)

| Key | เนื้อหา |
|---|---|
| `metadata` | `filename`, `duration`, `fps`, `total_frames` |
| `summary_status` | `verdict` (PASSED / WARNING / FAILED / ERROR), flag ของแต่ละหัวข้อ: `has_black_frames`, `has_loudness_out_of_spec`, `has_true_peak_over`, `has_silence`, `silent_tracks` / `silent_channels` (ลำดับ channel รวม = `track_index + 1` ของ channel ที่อยู่ใน Audio Track ที่เงียบทั้งเส้น / channel ที่ว่างใน track ที่ยังมีเสียง), `silence_groups[]` (`stream_no` = Audio Track ที่ (A1…), `stream_index` = ffprobe stream #, `channels`, `silent_channels`, `tracks`, `whole`, `digital`, `max_peak_dbfs`, `verify_cmd`), `has_audio_track_mismatch`, `has_high_volume_alert`, `has_low_volume_alert`, `mono_sum_peak_dbfs` / `mono_sum_would_clip`, `has_phase_inverted` / `phase_inverted_pairs`, `has_out_of_phase` / `out_of_phase_pairs`, `metadata_only` |
| `summary_status` (กฎ) | `rules` (ระดับของทุกหัวข้อที่ใช้ตรวจไฟล์นี้), `rule_failed[]` / `rule_warned[]` / `rule_ignored[]` = หัวข้อที่พบแยกตามระดับ — ใช้ตัดสินว่าทำไม FAILED / WARNING |
| `metadata_check` | ผล Pre-check: `passed`, `errors`, `warnings`, `violations[]` (`rule`, `field`, `actual`, `expected`, `level`, `message`) |
| `audio_tracks_stats[]` | ต่อ **channel** (ชื่อคีย์คงเดิมเพื่อความเข้ากันได้) · `label` เช่น `A1 Ch3` · `stream_index` (ffprobe stream #) + `channel_index` บอกตำแหน่งจริง: `integrated_lufs`, `max_short_term_lufs`, `max_momentary_lufs`, `true_peak_dbtp`, `lra_lu`, `volume_alerts[]`, `silence_periods[]` |
| `black_periods[]` | `start`, `end`, `duration`, `type` |
| `loudness_timeline` | ค่า Short-term / Momentary ตามเวลา (ใช้วาดกราฟ) |
| `audio_track_alert` | ถ้าจำนวนไม่ตรง: `actual_tracks` / `expected_tracks`, `actual_channels` / `expected_channels`, `layout[]` (ch ต่อ track), `message` · คีย์เดิม `actual` / `expected` = ค่าที่ไม่ตรงตัวแรก |
| `phase_check` | `pairs[]`: `label` (เช่น `A1 Ch1/Ch2`, `A1/A2`), `where[]`, `correlation` (−1…+1), `min_correlation`, `status` (normal / mono / out_of_phase / inverted / no_signal), `polarity_inverted`, `out_of_phase_periods[]`, `timeline` |
| `error_shots` | `pre_roll`, `post_roll`, `shots[]` (`file`, `clip_start`, `incidents[]`) |
| `settings_used` | เกณฑ์ทุกค่าที่ใช้ตรวจไฟล์นี้จริง |
| `technical_metadata` | ข้อมูลจาก ffprobe |
| `processing` | `elapsed_sec`, `queue_wait_sec`, `size_bytes`, `bytes_per_sec`, `realtime_factor` |
| `submitted_by`, `qc_mode` | ผู้สั่งตรวจ และ `full` / `metadata_only` / `error` |

ไฟล์ `.log` ชื่อเดียวกันคือรายงานแบบข้อความสำหรับคนอ่าน (มีบรรทัด Phase ต่อคู่ และสรุป Fail / Warning / Ignored)
ค่าที่วัดไม่ได้ (NaN / Infinity) ถูกบันทึกและส่งเป็น `null` เสมอ — ฝั่งที่อ่านรายงานควรรองรับ `null` ในอนุกรมตัวเลข

## 4) Google Sign-In

1. Google Cloud Console → APIs & Services → Credentials → OAuth client ID (Web application)
2. Authorized redirect URI: `http(s)://<host>:<port>/auth/google/callback`
3. ตั้ง env `QC_GOOGLE_CLIENT_ID`, `QC_GOOGLE_CLIENT_SECRET` และ `QC_PUBLIC_URL` (ถ้าเข้าผ่าน proxy) แล้วรันระบบใหม่

บัญชี Google ที่อีเมลตรงกับบัญชีเดิมจะถูกผูกเข้าบัญชีนั้น และใช้นโยบายสมัครสมาชิก / โดเมนเดียวกับการสมัครด้วยรหัสผ่าน

## 5) ทดสอบระบบ

```bash
.venv/bin/python -m pytest tests/ -q \
  --ignore=tests/test_e2e_api.py --ignore=tests/test_lufs_shots.py --ignore=tests/test_presets_real.py
```
- **`tests/test_*.py` ที่เหลือ**: ทดสอบทุก endpoint × ทุก role, ค่า Settings ทุกตัวว่าถูกใช้จริง, Metadata Rule, Update / Force, Analytics, Cache และ Browse
- **`tests/test_rules_phase.py`**: กฎ Pass / Fail, นโยบาย Tier 1, Phase / Polarity (สร้างไฟล์กลับเฟสด้วย ffmpeg), ตัวกรอง Monitoring, Force → Success, Analytics ตามกฎ และ JSON ไม่มี NaN
- **ไฟล์ทดสอบ**: สร้างไฟล์ MXF ด้วย ffmpeg ในโฟลเดอร์ชั่วคราว ไม่แตะ `data/` จริง
- **สคริปต์ที่ต้องใช้ไฟล์จริง**:
  - `tests/test_e2e_api.py <url>` (ต้องมีเซิร์ฟเวอร์ที่รันอยู่ และไฟล์ `data/input/E2E_*.mxf`)
  - `tests/test_lufs_shots.py <file>`
  - `tests/test_presets_real.py <file>`
- **ผู้ใช้ทดสอบ**: `tools/seed_role_users.py <url>` สร้างบัญชีทดสอบ 1 บัญชีต่อ role
