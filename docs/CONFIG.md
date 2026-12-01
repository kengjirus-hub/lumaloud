# Configuration Reference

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

### เกณฑ์ภาพ (Video)

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `luma_black_threshold` | Luma Black Threshold | ค่ากลาง (settings.edit) | `45.0` | 0 – 100 Y | ค่าความสว่าง (0-255) ที่พิกเซลถือว่าเป็นสีดำ |
| `min_black_pixel_ratio` | Min Black Pixel Ratio | ค่ากลาง (settings.edit) | `0.9` | 0.5 – 1.0 | สัดส่วนพิกเซลดำในเฟรมที่ถือว่าทั้งเฟรมเป็นจอดำ |
| `min_black_duration` | ระยะเวลาจอดำขั้นต่ำ | ค่ากลาง (settings.edit) | `0.04` | 0 – 10 s | จอดำต้องยาวอย่างน้อยเท่านี้จึงนับเป็นปัญหา (0.04 s = 1 เฟรม @25fps) |
| `temporal_drop_ratio` | Temporal Drop Ratio (1-Frame Drop) | Administrator (settings.advanced) | `0.4` | 0.1 – 0.9 | ความสว่างดิ่งลงเทียบเฟรมข้างเคียง ≥ ค่านี้ = ภาพหลุด 1 เฟรม |

### Loudness — EBU R128 / ITU-R BS.1770

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `loudness_target_lufs` | Integrated Target | ค่ากลาง (settings.edit) | `-23.0` | -31 – -14 LUFS | ค่า Integrated Loudness เป้าหมายของทั้งรายการ |
| `loudness_tolerance_lu` | Tolerance | ค่ากลาง (settings.edit) | `1.0` | 0.1 – 5 LU | ช่วงที่ยอมให้ Integrated คลาดจากเป้าได้ (บวก/ลบ) |
| `true_peak_max_dbtp` | Max True Peak | ค่ากลาง (settings.edit) | `-1.0` | -6 – 0 dBTP | True Peak สูงสุดที่ยอมรับ (oversampled 4×) |
| `short_term_high_lufs` | Short-term สูงสุด | ค่ากลาง (settings.edit) | `-15.0` | -30 – -5 LUFS | Short-term (3 s) เกินค่านี้ = ดังเกิน |
| `short_term_low_lufs` | Short-term ต่ำสุด | ค่ากลาง (settings.edit) | `-38.0` | -60 – -20 LUFS | Short-term ต่ำกว่าค่านี้ (แต่ยังไม่เงียบ) = เบาเกิน |
| `momentary_max_lufs` | Momentary สูงสุด | Administrator (settings.advanced) | `0.0` | -30 – 0 LUFS | Momentary (400 ms) เกินค่านี้ = ดังเกิน (0 = ปิดการตรวจ) |
| `loudness_alert_min_duration` | ระยะเวลา Alert ขั้นต่ำ | Administrator (settings.advanced) | `1.0` | 0.1 – 10 s | ดัง/เบาเกินต้องต่อเนื่องอย่างน้อยเท่านี้จึงแจ้งเตือน |

### เสียงเงียบ / Track

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `silence_threshold_lufs` | เกณฑ์เงียบ | ค่ากลาง (settings.edit) | `-60.0` | -90 – -40 LUFS | Momentary ต่ำกว่านี้ = เงียบ |
| `min_silence_duration` | ระยะเวลาเงียบขั้นต่ำ | ค่ากลาง (settings.edit) | `1.0` | 0.1 – 30 s | ช่วงเงียบต้องยาวอย่างน้อยเท่านี้จึงบันทึก |
| `expected_audio_tracks` | จำนวน Audio Track ที่ต้องมี | ค่ากลาง (settings.edit) | Auto | 1 – 32 track | นับ Audio Track (stream) ของไฟล์ — เช่น MXF 1 track × 8 ch = 1, MXF mono 8 track = 8 · Auto = ไม่บังคับ |
| `expected_audio_channels` | จำนวน Channel ที่ต้องมี (รวมทุก Track) | ค่ากลาง (settings.edit) | Auto | 1 – 64 ch | นับ channel รวมทุก Audio Track — เช่น 1 track × 8 ch = 8, 4 track × 2 ch = 8 · Auto = ไม่บังคับ |

### Phase / Polarity Checker

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `phase_check_enabled` | ตรวจ Phase / Polarity | ค่ากลาง (settings.edit) | true | — | วัด Phase Correlation ของคู่ channel (L/R) — หา track ที่กลับขั้ว (Inverted) และช่วงที่เฟสกลับ |
| `phase_pairs` | คู่ Channel ที่ตรวจ | ค่ากลาง (settings.edit) | `auto` | — | auto = Audio Track หลาย channel จับคู่ Ch1/Ch2, Ch3/Ch4 … (layout 5.1 / 7.1 = L/R + Ls/Rs), mono track เรียงกันจับคู่ A1/A2, A3/A4 … · หรือกำหนดเอง เช่น A1Ch1-A1Ch2, A2-A3 (หรือเลข channel รวม 1-2, 3-4) |
| `phase_invert_threshold` | เกณฑ์ Inverted (ทั้งรายการ) | ค่ากลาง (settings.edit) | `-0.5` | -1.0 – 0.0 corr | Correlation ทั้งรายการ ≤ ค่านี้ = Polarity กลับเฟส (-1 = กลับขั้วสมบูรณ์) |
| `phase_out_threshold` | เกณฑ์ช่วงเฟสกลับ | ค่ากลาง (settings.edit) | `-0.3` | -1.0 – 0.5 corr | Correlation ต่อหน้าต่าง ต่ำกว่าค่านี้ = ช่วง Out of Phase |
| `phase_min_duration` | ระยะเวลาเฟสกลับขั้นต่ำ | ค่ากลาง (settings.edit) | `1.0` | 0.1 – 30 s | ช่วงเฟสกลับต้องต่อเนื่องอย่างน้อยเท่านี้จึงนับเป็นปัญหา |
| `phase_window_sec` | หน้าต่างวัด Correlation | Administrator (settings.advanced) | `0.4` | 0.1 – 3.0 s | ความยาวหน้าต่างที่ใช้คำนวณ correlation แต่ละจุด (phase meter ทั่วไป ≈ 0.3–0.4 s) |
| `phase_min_level_dbfs` | ระดับเสียงขั้นต่ำที่นับ | Administrator (settings.advanced) | `-45.0` | -90 – -20 dBFS | หน้าต่างที่ channel ใดเบากว่านี้ (RMS) ไม่นำมาคิด correlation |

### กฎตัดสิน Pass / Fail (Focus Value)

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `rule_black` | จอดำ (Black Frames) | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | พบจอดำยาวเกินระยะเวลาขั้นต่ำ — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_loudness` | Integrated Loudness นอกเป้า | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | Integrated LUFS ไม่อยู่ในช่วง เป้า ± Tolerance — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_true_peak` | True Peak เกิน | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | True Peak สูงกว่า Max True Peak — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_mono_clip` | Mono Sum Clipping | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | รวมทุก Track เป็น mono แล้ว peak ≥ 0 dBFS (บวกตรงๆ ไม่ลดระดับ — ไฟล์หลาย track ที่เสียงซ้ำกันอาจโดนบ่อย) — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_silent_track` | Audio Track ไม่มีเสียง | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | มี Audio Track ที่ทุก channel เงียบ (ต่ำกว่า -70 LUFS ตลอดรายการ) — เช่น MXF mono track A3 ว่างทั้งเส้น — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_silent_channel` | Channel ว่างใน Audio Track | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | บาง channel ใน Audio Track ที่ยังมีเสียงเงียบตลอดรายการ — เช่น 1 track 8 ch ใช้จริงแค่ Ch 1–2 (Ch 3–8 ว่าง) — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_track_mismatch` | จำนวน Audio Track / Channel ไม่ตรง | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | จำนวน Audio Track หรือ Channel รวม ไม่ตรงกับ “จำนวน Audio Track / Channel ที่ต้องมี” — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_too_loud` | ดังเกิน (Short-term / Momentary) | ค่ากลาง (settings.edit) | `warn` | fail / warn / ignore | มีช่วงที่ Short-term หรือ Momentary ดังเกินเกณฑ์ — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_too_low` | เบาเกิน (Short-term) | ค่ากลาง (settings.edit) | `warn` | fail / warn / ignore | มีช่วงที่ Short-term เบากว่าเกณฑ์ (แต่ยังไม่เงียบ) — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_silence` | ช่วงเสียงเงียบ | ค่ากลาง (settings.edit) | `warn` | fail / warn / ignore | มีช่วงเงียบยาวเกินระยะเวลาขั้นต่ำ (ใน track ที่มีเสียง) — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_phase_inverted` | Polarity กลับเฟส (Inverted) | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | คู่ channel มี Phase Correlation ทั้งรายการ ≤ เกณฑ์ Inverted (ขั้วกลับ — รวม mono แล้วเสียงหาย) — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_phase_out` | ช่วงเฟสกลับ (Out of Phase) | ค่ากลาง (settings.edit) | `warn` | fail / warn / ignore | มีช่วงที่ Phase Correlation ต่ำกว่าเกณฑ์ต่อเนื่องเกินระยะเวลาขั้นต่ำ — fail = พบแล้วไม่ผ่าน (Focus Value) · warn = เตือนใน Monitoring แต่ไฟล์ผ่าน · ignore = ไม่นำมาตัดสิน |
| `rule_metadata` | นโยบาย Tier 1: เมื่อ Metadata Rule ระดับ Fail ไม่ผ่าน | ค่ากลาง (settings.edit) | `fail` | fail / warn / ignore | fail = หยุดตรวจทันที ไฟล์ไม่ผ่าน (ไม่ถอดรหัสภาพ/เสียง) · warn = เตือน แล้วตรวจ Tier 2 ต่อ · ignore = ไม่นำมาตัดสิน แล้วตรวจ Tier 2 ต่อ — Rule ระดับ Warning เป็นเตือนเสมอ เว้นแต่ตั้งนโยบายเป็น ignore |

### Sync Error Shot

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `error_shot_enabled` | สร้าง Sync Error Shot อัตโนมัติ | ค่ากลาง (settings.edit) | true | — | ตัดคลิปภาพ+เสียงรอบจุดที่พบปัญหาทุกครั้งที่ไฟล์ไม่ผ่าน |
| `error_shot_pre_roll` | ตัดก่อนจุดปัญหา | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `2.0` | 0 – 60 s | ความยาวคลิปก่อนจุดปัญหา — ใช้กับงานที่คุณสั่งตรวจ / Update / Auto ที่คุณเปิด |
| `error_shot_post_roll` | ตัดหลังจุดปัญหา | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `2.0` | 0 – 60 s | ความยาวคลิปหลังจุดปัญหา — ใช้กับงานที่คุณสั่งตรวจ / Update / Auto ที่คุณเปิด |
| `error_shot_max_clips` | จำนวนคลิปสูงสุดต่อไฟล์ | Administrator (settings.advanced) | `30` | 1 – 200 คลิป | ถ้าเกิน เลือกจุดสำคัญก่อน (จอดำ > True Peak > ดังเกิน > เงียบ > เบาเกิน) |
| `error_shot_height` | ความสูงคลิป (px) | Administrator (settings.advanced) | `540` | 240 – 1080 px | ความละเอียดคลิปพรีวิว |

### การแยกไฟล์ผลลัพธ์

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `auto_sort` | แยกไฟล์อัตโนมัติ | Administrator (settings.advanced) | true | — | ไฟล์ผ่าน → passed อัตโนมัติ, ไม่ผ่าน → รอผู้ใช้ Approve/Eject |
| `transfer_mode` | วิธีแยกไฟล์ | Administrator (settings.advanced) | `move` | move / copy | move = ย้าย / copy = คัดลอก |

### Paths (โฟลเดอร์)

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `input_dir` | Input / Watch Folder | Administrator (settings.advanced) | `data/input` | — | โฟลเดอร์ไฟล์ที่รอตรวจ (relative = นับจากโฟลเดอร์โปรเจกต์) |
| `output_dir` | Report Output | Administrator (settings.advanced) | `data/output` | — | รายงาน JSON/Log |
| `passed_dir` | โฟลเดอร์ไฟล์ผ่าน | Administrator (settings.advanced) | `data/passed` | — | — |
| `failed_dir` | โฟลเดอร์ไฟล์ Error | Administrator (settings.advanced) | `data/failed` | — | — |
| `error_shots_dir` | โฟลเดอร์ Error Shots | Administrator (settings.advanced) | `data/error_shots` | — | — |
| `upload_max_gb` | ขนาดไฟล์อัปโหลดสูงสุด | Administrator (settings.advanced) | `50` | 1 – 2000 GB | ไฟล์ที่ผู้ใช้อัปโหลดจากเครื่องตัวเองเข้า Input (Monitoring → เลือกไฟล์ตรวจ) ต้องไม่ใหญ่กว่านี้ |

### Online Folder (Mapping Path)

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `online_sources` | Mapping Path ของ Online Folder | Administrator (settings.advanced) | (ว่าง) | — | บรรทัดละ 1 รายการ: ID / path บน macOS / path บน Windows / path บน Linux (ใส่ path เดียว = ใช้กับทุก OS · บรรทัดที่ขึ้นต้นด้วย # = หมายเหตุ) เช่น QC_NAS / /Volumes/QC_NAS / \\nas01\QC_NAS — path คือ root ที่มี input/ output/ passed/ failed/ error_shots/ · Manual เห็นไฟล์ทั้ง Offline และ Online · Auto เช็ค Online ทุก 60 วินาทีเสมอ · ไฟล์ Online ถูกย้าย (move) ไป passed/failed ของ Online เสมอ และมี claim lock กันหลายเครื่องตรวจซ้ำ |

### Standalone / หน้าดาวน์โหลด

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `standalone_dist_dir` | โฟลเดอร์ Snapshot ของ Standalone | Administrator (settings.advanced) | `Snapshot` | — | โฟลเดอร์ (หรือ Map Drive / SMB) ที่เก็บตัวติดตั้งแยกตามเวอร์ชัน: <เวอร์ชัน>/QCSuite-Standalone-<เวอร์ชัน>-<macOS/Windows>-<arm64/x64>.dmg / -Setup.exe (build.py --publish สร้างให้) — หน้า /download และปุ่มอัปเดตในแอป Standalone ใช้ไฟล์จากที่นี่ (ไฟล์ชื่ออื่นไม่แสดง) |
| `standalone_share_path` | Path ของ Share ที่แสดงบนหน้าดาวน์โหลด | Administrator (settings.advanced) | (ว่าง) | — | path ที่เครื่องผู้ใช้เปิดเองได้ เช่น \\nas01\QC_Dist\Standalone หรือ smb://nas01/QC_Dist/Standalone — เว้นว่าง = ไม่แสดง |
| `standalone_signin_days` | อายุการ Sign in ของ Standalone | Administrator (settings.advanced) | `7` | 1 – 90 วัน | แอป Standalone ตรวจไฟล์ได้โดยไม่ต้อง Sign in — Sign in ใช้เฉพาะบริการที่ติดต่อ Server (อัปเดต) และใช้ได้นานเท่านี้ก่อนต้อง Sign in ใหม่ |

### Engine / ระบบ

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `max_workers` | ตรวจพร้อมกัน (ไฟล์) | Administrator (settings.advanced) | `2` | 1 – 8 ไฟล์ | — |
| `max_log_entries` | จำนวน Log ในหน่วยความจำ | Administrator (settings.advanced) | `2000` | 200 – 20000 รายการ | — |

### Loop Monitor

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `loop_interval_seconds` | สแกน Offline Folder ทุก | Administrator (settings.advanced) | `5` | 1 – 3600 s | ความถี่ที่โหมด Auto สแกนโฟลเดอร์ Input ในเครื่อง (Online Folder สแกนทุก 60 วินาทีเสมอ) |
| `loop_file_pattern` | รูปแบบไฟล์ | Administrator (settings.advanced) | `*.mxf` | — | ไฟล์ที่โหมด Auto จะตรวจ — ไม่สนตัวพิมพ์ใหญ่/เล็ก (A.MXF ตรง *.mxf) · หลายแบบคั่นด้วย , เช่น *.mxf, *.mp4 · *.* = วิดีโอทุกชนิดที่รองรับ (mxf mp4 mov mkv avi ts) |
| `loop_auto_start` | เริ่ม Loop อัตโนมัติตอนเปิดระบบ | Administrator (settings.advanced) | false | — | — |

### การเข้าใช้งาน / สมัครสมาชิก

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `auth_registration` | การสมัครสมาชิกเอง | Administrator (settings.advanced) | `approval` | open / approval / closed | open = สมัครแล้วใช้ได้ทันที · approval = รอ Administrator อนุมัติ · closed = Administrator สร้างบัญชีให้เท่านั้น |
| `auth_default_group` | กลุ่มของผู้สมัครใหม่ | Administrator (settings.advanced) | `viewer` | — | ชื่อกลุ่ม (เช่น viewer) ที่ผู้สมัครเองได้รับ — ต้องเป็นกลุ่มที่มีอยู่ |
| `auth_allowed_email_domains` | โดเมนอีเมลที่อนุญาต | Administrator (settings.advanced) | (ว่าง) | — | คั่นด้วยจุลภาค เช่น thairath.co.th, example.com — เว้นว่าง = ทุกโดเมน |
| `auth_password_min_length` | รหัสผ่านยาวอย่างน้อย | Administrator (settings.advanced) | `8` | 6 – 64 ตัว | จำนวนตัวอักษรขั้นต่ำ (ต้องมีทั้งตัวอักษรและตัวเลข) |
| `auth_session_hours` | อายุ Session | Administrator (settings.advanced) | `12.0` | 1 – 720 ชม. | login ค้างไว้ได้นานเท่านี้ก่อนต้อง login ใหม่ (มีผลกับการ login ครั้งถัดไป) |

### การแสดงผล

| Key | ชื่อ | ระดับ (ใครแก้) | ค่าเริ่มต้น | ช่วง / ตัวเลือก | คำอธิบาย |
|---|---|---|---|---|---|
| `ui_theme` | ธีม | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `dark` | dark / neon / amber / light | dark = มืด (ค่าเริ่มต้น) · neon = Sci-Fi นีออน · amber = Terminal สีอำพัน · light = สว่าง |
| `ui_lang` | ภาษา | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `th` | th / en | th = ไทย · en = English |
| `ui_loud_series` | กราฟ Loudness เริ่มต้น | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `s` | s / m | ชุดข้อมูลที่แสดงเมื่อเปิดผลตรวจ |
| `ui_feed_filter` | ตัวกรองรายการตรวจเริ่มต้น | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `all` | all / active / bad / ok / old | ตัวกรองที่ใช้เมื่อเปิดหน้า Monitoring |
| `ui_log_autoscroll` | Log เลื่อนอัตโนมัติ | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | true | — | เลื่อนไปบรรทัดล่าสุดเมื่อมี Log ใหม่ |
| `ui_toast_seconds` | แสดงข้อความแจ้ง (Toast) นาน | ส่วนตัว (ทุกคน (ค่าของตัวเอง)) | `3.5` | 1.5 – 15 s | — |

## Offline Folder / Online Folder (`online_sources`)

ตัวอย่าง Mapping Path (Settings → Online Folder · บรรทัดละ 1 รายการ `ID | macOS | Windows | Linux` · ใส่ path เดียว = ใช้กับทุก OS):

```text
QC_NAS  | /Volumes/QC_NAS      | \\nas01\QC_NAS   | /mnt/qc_nas
ARCHIVE | /Volumes/Archive/qc
```

- **Offline Folder** คือ `input_dir` / `output_dir` / `passed_dir` / `failed_dir` / `error_shots_dir` ของเครื่องนั้น (เหมือนเดิม)
- **Online Folder** คือ path ที่ map ไว้ ซึ่งเป็น root ของโฟลเดอร์ย่อยมาตรฐาน `input/ output/ passed/ failed/ error_shots/`
  - ระบบสร้างโฟลเดอร์ย่อยให้เมื่อ root ถูก mount อยู่ แต่ **ไม่สร้าง root เอง** ถ้า share หลุด แหล่งนั้นจะแสดงว่า "ไม่พร้อม"
  - Web App ให้ตั้ง `input_dir` ฯลฯ ชี้ไปที่โฟลเดอร์ย่อยชุดเดียวกันนี้ ไฟล์ที่อัปโหลดจาก Web จะเข้า `<root>/input` และ Web จะเห็นรายงานที่ Desktop เขียนกลับมาใน `<root>/output`
- **Manual** เห็นไฟล์จากทุกแหล่ง โดยไฟล์ Online มีป้าย ID กำกับ และอ้างอิงด้วย `ID/ชื่อไฟล์` เช่น `POST /api/qc/start {"filenames": ["QC_NAS/a.mxf"]}`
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
| `desktop` | ตรวจ Offline + Online Folder (Manual / Auto) | ค่ากลางดึงจาก Web ทุก 60 วินาที (อ่านอย่างเดียว) · แก้ได้เฉพาะค่าของเครื่อง: `error_shots_dir`, `failed_dir`, `input_dir`, `loop_auto_start`, `loop_interval_seconds`, `max_log_entries`, `max_workers`, `output_dir`, `passed_dir`, `upload_max_gb` | login ด้วยบัญชี Web (ตรวจรหัสผ่านที่ Web) · กลุ่ม/ผู้ใช้ sync จาก Web · ระงับบน Web = ระงับบน Desktop ภายใน 1 รอบ sync |

ตั้งค่า:
1. Web App: `QC_NODE_TOKEN=<token ยาวสุ่ม>` และให้ `input_dir` / `output_dir` / `passed_dir` / `failed_dir` / `error_shots_dir` ชี้ไปที่โฟลเดอร์ย่อยของ Online Folder แล้วรัน `python -m qcsuite --role web`
2. Desktop App: `QC_WEB_URL=https://<web>` + `QC_NODE_TOKEN=<token เดียวกัน>` แล้วรัน `python -m qcsuite --role desktop` (ฟังที่ 127.0.0.1 เท่านั้น)
3. ใช้ HTTPS ระหว่าง Desktop กับ Web — token และรหัสผ่านส่งผ่านช่องทางนี้

Desktop ดึง `GET /api/node/sync` (header `Authorization: Bearer <QC_NODE_TOKEN>`): ค่ากลาง · Metadata Rules · กลุ่ม/สิทธิ์ · รายชื่อผู้ใช้ (ไม่มีรหัสผ่าน)

## Presets (Settings → เกณฑ์มาตรฐานสำเร็จรูป)

| Preset | `loudness_alert_min_duration` | `loudness_target_lufs` | `loudness_tolerance_lu` | `luma_black_threshold` | `min_black_duration` | `min_black_pixel_ratio` | `min_silence_duration` | `momentary_max_lufs` | `short_term_high_lufs` | `short_term_low_lufs` | `silence_threshold_lufs` | `temporal_drop_ratio` | `true_peak_max_dbtp` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **EBU R128 (2020)** | 0.5 | -23.0 | 0.5 | · | 0.04 | · | 1.0 | -15.0 | -18.0 | -40.0 | -60.0 | · | -1.0 |
| **Baton Standard** | 1.0 | -23.0 | 1.0 | 25.0 | 2.0 | 0.98 | 2.0 | 0.0 | -15.0 | -38.0 | -60.0 | · | -1.0 |
| **ATSC A/85 (-24 LKFS)** | · | -24.0 | 2.0 | · | · | · | · | · | · | · | · | · | -2.0 |
| **Strict Master Archive QC** | 0.5 | · | 0.5 | 50.0 | · | 0.85 | 0.5 | · | -17.0 | · | · | 0.3 | · |
| **Fast Screening (Relaxed)** | 3.0 | · | 3.0 | 35.0 | 0.5 | 0.95 | 2.0 | · | · | · | · | 0.5 | · |

`·` = ใช้ค่าเริ่มต้นของระบบ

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
| `QC_HOME` | root ของข้อมูล (`config/`, `data/`) ไม่ตั้ง = โฟลเดอร์โปรเจกต์ (รันจาก source) หรือโฟลเดอร์ข้อมูลผู้ใช้ (แอปที่ build แล้ว: `~/Library/Application Support/QCSuite`, `%APPDATA%\QCSuite`) |
| `QC_ROLE` | `standalone` / `web` / `desktop` (เหมือน `--role`) |
| `QC_WEB_URL` | Desktop: URL ของ Web App |
| `QC_NODE_TOKEN` | token ที่ Web กับ Desktop ใช้ sync กัน (ค่าเดียวกันทุกเครื่อง · ไม่ตั้งบน Web = ปิด sync) |
| `QC_FFMPEG` / `QC_FFPROBE` | path เต็มของ ffmpeg / ffprobe ไม่ตั้ง = หาใน `bin/` ที่แนบมากับแอปก่อน แล้วจึงหาใน PATH |
| `QC_SECRET_KEY` | กุญแจเข้ารหัส session (ไม่ตั้ง = สร้างเก็บที่ `data/state/secret_key`) |
| `QC_COOKIE_SECURE=1` | cookie ส่งเฉพาะ HTTPS (เปิดเมื่ออยู่หลัง reverse proxy ที่เป็น HTTPS) |
| `QC_GOOGLE_CLIENT_ID` / `QC_GOOGLE_CLIENT_SECRET` | เปิด Google Sign-In |
| `QC_PUBLIC_URL` | URL ภายนอก (ใช้สร้าง redirect URI ของ Google) |

## สิทธิ์ของกลุ่มเริ่มต้น

| สิทธิ์ | คำอธิบาย | admin | supervisor | operator | viewer |
|---|---|:-:|:-:|:-:|:-:|
| `qc.view` | ดูผล QC / Monitor / รายงาน | ✅ | ✅ | ✅ | ✅ |
| `qc.run` | สั่งตรวจ QC | ✅ | ✅ | ✅ |  |
| `qc.cancel_any` | ยกเลิกงานของผู้อื่น | ✅ | ✅ |  |  |
| `qc.force` | Force ส่งไฟล์ที่ไม่ผ่านเข้า passed | ✅ |  |  |  |
| `shots.recut` | ตัด Error Shots ใหม่ | ✅ | ✅ | ✅ |  |
| `reports.download` | ดาวน์โหลดรายงาน / คลิป | ✅ | ✅ | ✅ |  |
| `loop.view` | ดูสถานะ Loop Monitor | ✅ | ✅ | ✅ | ✅ |
| `loop.control` | เริ่ม / หยุด Loop Monitor | ✅ | ✅ |  |  |
| `settings.view` | ดูหน้า Settings | ✅ | ✅ | ✅ |  |
| `settings.edit` | ปรับเกณฑ์ QC พื้นฐาน | ✅ | ✅ |  |  |
| `settings.advanced` | ปรับค่าขั้นสูง / Paths | ✅ |  |  |  |
| `logs.view` | ดู System Log | ✅ | ✅ | ✅ |  |
| `users.manage` | จัดการผู้ใช้ | ✅ |  |  |  |
| `groups.manage` | จัดการกลุ่มและสิทธิ์ | ✅ |  |  |  |
| `alerts.broadcast` | ส่งข้อความแจ้งเตือนถึงผู้ใช้ | ✅ |  |  |  |

Administrator มีทุกสิทธิ์เสมอ · สิทธิ์ของผู้ใช้ = รวมจากทุกกลุ่ม · ปรับได้ที่ Users → กลุ่ม & สิทธิ์

## API routes

ทุก request ที่เปลี่ยนข้อมูล (POST / PUT / PATCH / DELETE) ต้องมี header `X-Requested-With: QCSuite` (CSRF)

| Method | Path | ต้องมีสิทธิ์ | ไฟล์ |
|---|---|---|---|
| GET | `/api/admin/users` | users.manage | routes_admin.py |
| POST | `/api/admin/users` | users.manage | routes_admin.py |
| PATCH | `/api/admin/users/<int:uid>` | users.manage | routes_admin.py |
| GET | `/api/admin/users/<int:uid>` | users.manage | routes_admin.py |
| DELETE | `/api/admin/users/<int:uid>` | users.manage | routes_admin.py |
| GET | `/api/admin/groups` | users.manage, groups.manage (อย่างใดอย่างหนึ่ง) | routes_admin.py |
| POST | `/api/admin/groups` | groups.manage | routes_admin.py |
| PATCH | `/api/admin/groups/<int:gid>` | groups.manage | routes_admin.py |
| PUT | `/api/admin/groups/<int:gid>/members` | users.manage, groups.manage | routes_admin.py |
| DELETE | `/api/admin/groups/<int:gid>` | groups.manage | routes_admin.py |
| POST | `/api/admin/alerts` | alerts.broadcast | routes_admin.py |
| GET | `/api/admin/audit` | users.manage | routes_admin.py |
| GET | `/auth/config` | public | routes_auth.py |
| POST | `/auth/register` | public | routes_auth.py |
| POST | `/auth/login` | public | routes_auth.py |
| POST | `/auth/logout` | public | routes_auth.py |
| GET | `/auth/me` | public | routes_auth.py |
| POST | `/auth/password` | login | routes_auth.py |
| GET | `/auth/google/login` | public | routes_auth.py |
| GET | `/auth/google/callback` | public | routes_auth.py |
| GET | `/api/alerts` | login | routes_auth.py |
| POST | `/api/alerts/read` | login | routes_auth.py |
| GET | `/api/me/prefs` | login | routes_auth.py |
| POST | `/api/me/prefs` | login | routes_auth.py |
| GET | `/api/desktop/connection` | public | routes_desktop.py |
| POST | `/api/desktop/connection` | public | routes_desktop.py |
| POST | `/api/desktop/sync` | public | routes_desktop.py |
| GET | `/download` | public | routes_download.py |
| GET | `/api/public/downloads` | public | routes_download.py |
| GET | `/download/files/<name>` | public | routes_download.py |
| POST | `/api/standalone/signin` | public | routes_download.py |
| GET | `/api/standalone/update` | public | routes_download.py |
| GET | `/api/node` | login | routes_node.py |
| GET | `/api/node/sync` | node token (`Authorization: Bearer`) | routes_node.py |
| GET | `/api/status` | qc.view | routes_qc.py |
| GET | `/api/files` | qc.view | routes_qc.py |
| POST | `/api/files/upload` | qc.run | routes_qc.py |
| POST | `/api/files/upload/check` | qc.run | routes_qc.py |
| GET | `/api/file-info` | qc.view | routes_qc.py |
| GET | `/api/file-report` | qc.view | routes_qc.py |
| GET | `/api/settings` | qc.view | routes_qc.py |
| POST | `/api/settings` | settings.edit | routes_qc.py |
| GET | `/api/schema` | settings.view | routes_qc.py |
| POST | `/api/qc/start` | qc.run | routes_qc.py |
| GET | `/api/qc/scope-options` | qc.run | routes_qc.py |
| GET | `/api/qc/jobs` | qc.view | routes_qc.py |
| POST | `/api/qc/jobs/clear` | qc.run | routes_qc.py |
| POST | `/api/qc/workers` | settings.advanced | routes_qc.py |
| POST | `/api/qc/cancel` | qc.run | routes_qc.py |
| GET | `/api/qc/events` | qc.view | routes_qc.py |
| GET | `/api/qc/result` | qc.view | routes_qc.py |
| GET | `/api/logs` | logs.view | routes_qc.py |
| GET | `/api/reports` | qc.view | routes_qc.py |
| GET | `/api/reports/<path:filename>` | qc.view | routes_qc.py |
| GET | `/api/disposition` | qc.view | routes_qc.py |
| POST | `/api/disposition/config` | settings.advanced | routes_qc.py |
| GET | `/api/task` | qc.view | routes_qc.py |
| POST | `/api/task/update` | qc.run | routes_qc.py |
| POST | `/api/task/force` | qc.force | routes_qc.py |
| POST | `/api/error-shots/recut` | shots.recut | routes_qc.py |
| GET / POST | `/api/preview` | qc.view | routes_qc.py |
| GET | `/api/audio-options` | qc.view | routes_qc.py |
| POST | `/api/preview/audio` | qc.view | routes_qc.py |
| GET | `/preview-media/<report>` | qc.view | routes_qc.py |
| POST | `/api/error-shots/audio` | qc.view | routes_qc.py |
| GET | `/error-shots/<path:relpath>` | qc.view | routes_qc.py |
| GET | `/api/loop/status` | loop.view | routes_qc.py |
| GET | `/api/loop/config` | loop.view | routes_qc.py |
| GET | `/api/loop/queue` | loop.view | routes_qc.py |
| GET | `/api/monitor/feed` | qc.view | routes_qc.py |
| GET | `/api/monitor/mode` | loop.view | routes_qc.py |
| POST | `/api/monitor/mode` | loop.control | routes_qc.py |
| GET | `/api/metadata-rules` | settings.view | routes_qc.py |
| POST | `/api/metadata-rules` | settings.advanced | routes_qc.py |
| POST | `/api/metadata-rules/test` | settings.view | routes_qc.py |
| POST | `/api/loop/<action>` | loop.control | routes_qc.py |
| GET | `/api/analytics` | qc.view | routes_system.py |
| GET | `/api/fs/browse` | settings.advanced | routes_system.py |
| POST | `/api/fs/mkdir` | settings.advanced | routes_system.py |
| GET | `/api/maintenance/cache` | settings.advanced | routes_system.py |
| POST | `/api/maintenance/cache/clear` | settings.advanced | routes_system.py |
