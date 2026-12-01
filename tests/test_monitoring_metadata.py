"""
Monitoring v3 + Metadata Pre-check — ทุก role
  - rule engine (unit)
  - pre-check flow: error -> หยุด + แยกไป failed + Alert | warning -> ตรวจต่อ | on_pass=pass -> passed ทันที
  - /api/monitor/feed, /api/monitor/mode (Manual/Auto), /api/metadata-rules
  - หน้า index ไม่มีแท็บ Loop / Queue / Output แล้ว

รัน:  .venv/bin/python -m pytest tests/test_monitoring_metadata.py -q
"""
import json
import os
import time
from pathlib import Path

import pytest

from test_system_roles import H, ROLE_PERMS, ROLES, Env, media, needs_ffmpeg  # noqa: F401  (media = fixture)

from qcsuite.engine.metadata_rules import MetadataRules, RuleError, check_rule, evaluate, validate  # noqa: E402
from qcsuite.settings import AppConfig  # noqa: E402
from qcsuite.web.app import create_app  # noqa: E402

META = {"format": "mxf", "duration_sec": 6.0, "file_info": {"extension": ".mxf", "size_mb": 1.4},
        "video": {"codec": "mpeg2video", "width": 320, "height": 180, "resolution": "320x180", "fps": 25.0,
                  "field_order": "progressive", "scan_type": "Progressive"},
        "audio": {"codec": "pcm_s16le", "sample_rate": "48000", "channels": 2, "stream_count": 1}}


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def set_rules(e, rules, on_pass="full_qc", enabled=True):
    r = e.c["admin"].post("/api/metadata-rules", json={"enabled": enabled, "on_pass": on_pass, "rules": rules}, headers=H)
    assert r.status_code == 200, r.json
    return r.json


def rule(field, op, value=None, level="error", name=None):
    return {"name": name or f"{field} {op}", "field": field, "op": op, "value": value, "level": level}


# ======================================================================= 1) rule engine
@pytest.mark.parametrize("field,op,value,ok", [
    ("video.resolution", "eq", "320x180", True),
    ("video.resolution", "eq", "1920x1080", False),
    ("video.codec", "eq", "MPEG2VIDEO", True),            # case-insensitive
    ("audio.sample_rate", "eq", 48000, True),             # "48000" (str) == 48000
    ("video.fps", "approx", [25, 0.01], True),
    ("video.fps", "approx", [29.97, 0.01], False),
    ("audio.channels", "gte", 2, True),
    ("audio.channels", "gt", 2, False),
    ("duration_sec", "between", [5, 10], True),
    ("duration_sec", "lt", 5, False),
    ("video.codec", "in", ["h264", "mpeg2video"], True),
    ("video.codec", "not_in", ["h264"], True),
    ("format", "regex", "^mx", True),
    ("video.profile", "exists", None, False),
    ("video.profile", "not_exists", None, True),
    ("video.nope", "eq", 1, False),                        # field ไม่มี = ไม่ผ่าน
    ("video.codec", "gte", 1, False),                      # ไม่ใช่ตัวเลข = ไม่ผ่าน (ไม่ crash)
    ("video.codec", "ne", "h264", True),
])
def test_rule_ops(field, op, value, ok):
    r = validate({"rules": [rule(field, op, value)]})["rules"][0]
    assert check_rule(r, META)[0] is ok


@pytest.mark.parametrize("bad", [
    {"rules": [{"op": "eq"}]},                                        # no field
    {"rules": [rule("x", "bogus", 1)]},
    {"rules": [rule("x", "in", 1)]},
    {"rules": [rule("x", "between", [1])]},
    {"rules": [rule("x", "gt", "abc")]},
    {"rules": [rule("x", "regex", "(")]},
    {"rules": [{**rule("x", "eq", 1), "level": "fatal"}]},
    {"on_pass": "skip"},
    {"rules": "nope"},
    ["not", "a", "mapping"],
])
def test_validate_rejects(bad):
    with pytest.raises(RuleError):
        validate(bad)


def test_evaluate_levels_and_disabled():
    cfg = validate({"rules": [rule("video.resolution", "eq", "1920x1080"),
                              rule("duration_sec", "gte", 60, level="warning")]})
    res = evaluate(cfg, META)
    assert not res["passed"] and res["errors"] == 1 and res["warnings"] == 1 and len(res["violations"]) == 2
    assert evaluate(validate({"enabled": False, "rules": cfg["rules"]}), META)["passed"]
    bad = evaluate(cfg, {"error": "ffprobe failed"})
    assert not bad["passed"] and "อ่าน metadata ไม่ได้" in bad["violations"][0]["message"]


def test_rules_file_reload_and_broken(tmp_path):
    p = tmp_path / "r.yaml"
    m = MetadataRules(p)
    assert m.check(META)["passed"] and m.describe()["exists"] is False      # ไม่มีไฟล์ = ไม่มี rule
    m.save({"rules": [rule("video.width", "gte", 1920)]})
    assert not m.check(META)["passed"]
    assert "Metadata Pre-check Rules" in p.read_text(encoding="utf-8")       # มีคำอธิบายในไฟล์
    p.write_text("rules: [ : broken", encoding="utf-8")
    os.utime(p, (time.time() + 5, time.time() + 5))
    res = m.check(META)
    assert not res["passed"] and "ผิดรูปแบบ" in res["violations"][0]["message"]   # ไฟล์เสีย = ไม่ปล่อยผ่านเงียบๆ
    assert m.describe()["error"]


def test_default_rules_file_is_valid():
    m = MetadataRules(Path(__file__).resolve().parents[1] / "config" / "metadata_rules.yaml")
    d = m.describe()
    assert d["error"] is None and d["enabled"] and d["on_pass"] in ("full_qc", "pass")


# ======================================================================= 2) pre-check flow
@needs_ffmpeg
@pytest.mark.parametrize("role", ("admin", "supervisor", "operator"))
def test_metadata_fail_stops_and_alerts(env, media, role):
    set_rules(env, [rule("video.resolution", "eq", "1920x1080", name="Full HD")])
    name = env.add_media(media, f"mf_{role}.mxf")
    t0 = time.time()
    job = env.run_qc(role, [name])[0]
    assert job["status"] == "completed" and job["verdict"] == "FAILED" and job["qc_mode"] == "metadata_only"
    assert job["disposition"] == "failed" and job["metadata_check"]["errors"] == 1
    assert any("Full HD" in i for i in job["issues"])
    assert time.time() - t0 < 10
    rep = env.c[role].get(f"/api/qc/result?id={job['id']}").json
    assert rep["summary_status"]["metadata_only"] and rep["black_periods"] == [] and "error_shots" not in rep
    assert rep["metadata_check"]["violations"][0]["actual"] == "320x180"
    log = (Path(env.m.output_dir) / rep["report_file"].replace(".json", ".log")).read_text(encoding="utf-8")
    assert "METADATA CHECK" in log and "Full HD" in log
    assert (Path(env.m.failed_dir) / name).exists()                     # แยกไป failed ทันที
    for r in ROLES:   # Alert: ผู้สั่ง + ผู้ที่ Force ได้
        got = any(x["title"] == f"Metadata ไม่ผ่าน: {name}" for x in env.c[r].get("/api/alerts").json["alerts"])
        assert got == (r == role or "qc.force" in ROLE_PERMS[r]), r
    # Force ได้เฉพาะ admin
    assert env.c["supervisor"].post("/api/task/force", json={"filename": name}, headers=H).status_code == 403
    assert env.c["admin"].post("/api/task/force", json={"filename": name}, headers=H).status_code == 200
    assert (Path(env.m.passed_dir) / name).exists()


@needs_ffmpeg
def test_metadata_ok_continues_full_qc(env, media):
    set_rules(env, [rule("video.resolution", "eq", "320x180"), rule("audio.sample_rate", "eq", 48000)])
    name = env.add_media(media, "mok.mxf", "good.mxf")
    job = env.run_qc("operator", [name])[0]
    assert job["qc_mode"] == "full" and job["verdict"] == "PASSED" and job["metadata_check"]["passed"]
    rep = env.c["operator"].get(f"/api/qc/result?id={job['id']}").json
    assert rep["metadata_check"]["rules_count"] == 2 and rep["audio_tracks_stats"]          # ตรวจเสียงจริงด้วย
    assert (Path(env.m.passed_dir) / name).exists()


@needs_ffmpeg
def test_metadata_warning_downgrades_pass_to_warning(env, media):
    set_rules(env, [rule("duration_sec", "gte", 60, level="warning", name="ยาว 60s")])
    name = env.add_media(media, "mw.mxf", "good.mxf")
    job = env.run_qc("admin", [name])[0]
    assert job["qc_mode"] == "full" and job["verdict"] == "WARNING"
    assert any("Metadata (เตือน)" in i for i in job["issues"])
    assert job["disposition"] == "passed"                               # WARNING ยังผ่านอัตโนมัติ


@needs_ffmpeg
def test_on_pass_pass_goes_straight_to_passed(env, media):
    set_rules(env, [rule("video.codec", "eq", "mpeg2video")], on_pass="pass")
    name = env.add_media(media, "fast.mxf")                             # ไฟล์ bad (จอดำ) แต่ไม่ตรวจภาพ
    job = env.run_qc("operator", [name])[0]
    assert job["qc_mode"] == "metadata_only" and job["verdict"] == "PASSED" and job["disposition"] == "passed"
    assert (Path(env.m.passed_dir) / name).exists()
    assert any(x["title"] == f"QC ผ่าน: {name}" for x in env.c["operator"].get("/api/alerts").json["alerts"])


@needs_ffmpeg
def test_metadata_disabled_skips_check(env, media):
    set_rules(env, [rule("video.width", "gte", 1920)], enabled=False)
    name = env.add_media(media, "off.mxf", "good.mxf")
    job = env.run_qc("admin", [name])[0]
    assert job["qc_mode"] == "full" and job["verdict"] == "PASSED"
    assert "metadata_check" not in env.c["admin"].get(f"/api/qc/result?id={job['id']}").json


@needs_ffmpeg
def test_auto_mode_rechecks_redelivered_fixed_file(env, media):
    """Auto: ไฟล์ Failed -> ส่งเวอร์ชันแก้ไขชื่อเดิมเข้า Input -> ตรวจใหม่อัตโนมัติ (ไม่ต้องกด Update)"""
    env.c["admin"].post("/api/settings", json={"loop_interval_seconds": 1}, headers=H)
    name = env.add_media(media, "redo.mxf")
    old = time.time() - 30
    os.utime(Path(env.m.input_dir) / name, (old, old))
    env.c["supervisor"].post("/api/monitor/mode", json={"mode": "auto"}, headers=H)

    def wait_processed(n):
        t0 = time.time()
        while time.time() - t0 < 60 and env.svc.loop.get_status()["processed_count"] < n:
            time.sleep(0.3)
        return env.svc.loop.get_status()["processed_count"]

    assert wait_processed(1) == 1 and (Path(env.m.failed_dir) / name).exists()
    env.add_media(media, name, "good.mxf")                # เวอร์ชันแก้ไข (ชื่อเดิม เนื้อหาใหม่)
    old = time.time() - 20
    os.utime(Path(env.m.input_dir) / name, (old, old))
    assert wait_processed(2) == 2
    t0 = time.time()
    while time.time() - t0 < 10 and not (Path(env.m.passed_dir) / name).exists():
        time.sleep(0.2)
    assert (Path(env.m.passed_dir) / name).exists() and not (Path(env.m.failed_dir) / name).exists()
    time.sleep(2.5)                                       # ไฟล์ที่ตรวจแล้วไม่ถูกส่งซ้ำ
    assert env.svc.loop.get_status()["processed_count"] == 2
    env.c["supervisor"].post("/api/monitor/mode", json={"mode": "manual"}, headers=H)


@needs_ffmpeg
def test_auto_mode_metadata_fail_end_to_end(env, media):
    """Auto: วางไฟล์ -> Loop ส่งตรวจ -> metadata ผิด -> แยกไป failed + Alert ถึงผู้เปิด Auto + admin"""
    a = env.c["admin"]
    a.post("/api/settings", json={"loop_interval_seconds": 1}, headers=H)
    set_rules(env, [rule("video.width", "gte", 1920, name="กว้าง ≥1920")])
    name = env.add_media(media, "auto.mxf")
    old = time.time() - 30
    os.utime(Path(env.m.input_dir) / name, (old, old))
    assert env.c["supervisor"].post("/api/monitor/mode", json={"mode": "auto"}, headers=H).json["mode"] == "auto"
    t0 = time.time()
    while time.time() - t0 < 60 and env.svc.loop.get_status()["processed_count"] < 1:
        time.sleep(0.3)
    feed = env.c["viewer"].get("/api/monitor/feed").json["items"]
    it = next(i for i in feed if i["filename"] == name)
    assert it["verdict"] == "FAILED" and it["qc_mode"] == "metadata_only" and it["dispo"] == "failed"
    assert any(x["title"] == f"Metadata ไม่ผ่าน: {name}" for x in env.c["supervisor"].get("/api/alerts").json["alerts"])
    assert env.c["supervisor"].post("/api/monitor/mode", json={"mode": "manual"}, headers=H).json["mode"] == "manual"


# ======================================================================= 3) feed
@needs_ffmpeg
@pytest.mark.parametrize("role", ROLES)
def test_feed_by_role(env, media, role):
    n1 = env.add_media(media, f"f1_{role}.mxf")
    n2 = env.add_media(media, f"f2_{role}.mxf", "good.mxf")
    env.run_qc("admin", [n1, n2])
    # รายงานเก่าบนดิสก์ (ไม่มี job ในหน่วยความจำ) ต้องอยู่ใน feed ด้วย
    old = {"metadata": {"filename": "old.mxf"}, "summary_status": {"verdict": "FAILED", "has_black_frames": True,
                                                                  "black_frame_count": 2}, "audio_tracks_stats": []}
    (Path(env.m.output_dir) / "old_20250101_000000_qc_report.json").write_text(json.dumps(old))
    r = env.c[role].get("/api/monitor/feed")
    assert r.status_code == 200
    items = {i["filename"]: i for i in r.json["items"]}
    assert items[n1]["verdict"] == "FAILED" and items[n1]["dispo"] == "failed" and items[n1]["job_id"]
    assert items[n2]["verdict"] == "PASSED" and items[n2]["dispo"] == "passed"
    assert items["old.mxf"]["job_id"] is None and items["old.mxf"]["issues"] == ["พบจอดำ 2 ช่วง"]
    assert all(i["report_file"] for i in r.json["items"])
    assert (str(env.root) in r.get_data(as_text=True)) == (role == "admin")      # path redaction
    # report_file ของ feed เปิดได้ทุก role
    assert env.c[role].get(f"/api/reports/{items[n1]['report_file']}").status_code == 200


@needs_ffmpeg
def test_feed_active_first_and_limit(env, media):
    env.m._dispatch_locked = lambda: None
    done = env.add_media(media, "done.mxf")
    (Path(env.m.output_dir) / "done_20250101_000000_qc_report.json").write_text(
        json.dumps({"metadata": {"filename": "done.mxf"}, "summary_status": {"verdict": "PASSED"}}))
    q = env.add_media(media, "q.mxf")
    env.c["operator"].post("/api/qc/start", json={"filenames": [q]}, headers=H)
    items = env.c["viewer"].get("/api/monitor/feed").json["items"]
    assert items[0]["filename"] == q and items[0]["status"] == "queued"
    assert len(env.c["viewer"].get("/api/monitor/feed?limit=1").json["items"]) == 1
    assert done


# ======================================================================= 4) Manual / Auto mode
@pytest.mark.parametrize("role", ROLES)
def test_mode_switch_by_role(env, role):
    c, have = env.c[role], ROLE_PERMS[role]
    d = c.get("/api/monitor/mode").json
    assert d["mode"] == "manual" and d["can_switch"] == ("loop.control" in have) and d["can_run"] == ("qc.run" in have)
    r = c.post("/api/monitor/mode", json={"mode": "auto"}, headers=H)
    if "loop.control" not in have:
        assert r.status_code == 403 and not env.svc.loop.is_running
        return
    assert r.status_code == 200 and r.json["mode"] == "auto" and env.svc.loop.is_running
    assert env.c["viewer"].get("/api/monitor/mode").json["mode"] == "auto"         # ทุกคนเห็นโหมดเดียวกัน
    assert c.post("/api/monitor/mode", json={"mode": "auto"}, headers=H).status_code == 200   # idempotent
    env.svc.loop.pause()
    assert c.post("/api/monitor/mode", json={"mode": "auto"}, headers=H).json["loop"]["is_paused"] is False
    assert c.post("/api/monitor/mode", json={"mode": "bogus"}, headers=H).status_code == 400
    assert c.post("/api/monitor/mode", json={"mode": "manual"}, headers=H).json["mode"] == "manual"
    assert not env.svc.loop.is_running
    acts = [e["action"] for e in env.c["admin"].get("/api/admin/audit").json["entries"]]
    assert acts.count("monitor.mode") >= 2


def test_mode_persists_across_restart(env):
    assert env.c["supervisor"].post("/api/monitor/mode", json={"mode": "auto"}, headers=H).status_code == 200
    assert json.loads((env.root / "data" / "state" / "settings.json").read_text())["loop_auto_start"] is True
    env.svc.loop.stop()
    app2 = create_app(AppConfig(root=env.root), db_path=env.root / "t.db", start_workers=True)
    try:
        assert app2.extensions["qcsuite"].loop.is_running                           # กลับมาเป็น Auto เอง
    finally:
        app2.extensions["qcsuite"].loop.stop()
    env.c["supervisor"].post("/api/monitor/mode", json={"mode": "manual"}, headers=H)
    assert AppConfig(root=env.root)["loop_auto_start"] is False          # รีสตาร์ทแล้วเป็น Manual


# ======================================================================= 5) metadata rules API
@pytest.mark.parametrize("role", ROLES)
def test_rules_api_by_role(env, role):
    c, have = env.c[role], ROLE_PERMS[role]
    g = c.get("/api/metadata-rules")
    if "settings.view" not in have:
        assert g.status_code == 403
        assert c.post("/api/metadata-rules", json={"rules": []}, headers=H).status_code == 403
        return
    assert g.status_code == 200 and g.json["rules"] == [] and "eq" in g.json["ops"]
    body = {"enabled": True, "on_pass": "full_qc", "rules": [rule("video.width", "gte", 1920)]}
    r = c.post("/api/metadata-rules", json=body, headers=H)
    if "settings.advanced" not in have:
        assert r.status_code == 403 and c.get("/api/metadata-rules").json["rules"] == []
        return
    assert r.status_code == 200 and len(r.json["rules"]) == 1
    assert (env.root / "config" / "metadata_rules.yaml").exists()
    assert c.post("/api/metadata-rules", json={"rules": [rule("x", "nope")]}, headers=H).status_code == 400
    assert c.get("/api/metadata-rules").json["rules"][0]["field"] == "video.width"   # ค่าเดิมไม่หาย
    acts = [e["action"] for e in env.c["admin"].get("/api/admin/audit").json["entries"]]
    assert "metadata_rules.update" in acts


@needs_ffmpeg
@pytest.mark.parametrize("role", ("admin", "supervisor", "operator"))
def test_rules_test_endpoint(env, media, role):
    set_rules(env, [rule("video.width", "gte", 1920)])
    name = env.add_media(media, f"t_{role}.mxf")
    r = env.c[role].post("/api/metadata-rules/test", json={"file": name}, headers=H)
    assert r.status_code == 200 and not r.json["passed"] and r.json["violations"][0]["actual"] == 320
    assert env.c[role].post("/api/metadata-rules/test", json={"file": "../config/config.yaml"}, headers=H).status_code == 404
    assert env.m.list_jobs() == []                                                    # ไม่สร้างงาน


# ======================================================================= 6) UI page structure
@pytest.mark.parametrize("role", ROLES)
def test_index_has_new_monitoring_layout(env, role):
    html = env.c[role].get("/").get_data(as_text=True)
    for el in ("modeManual", "modeAuto", "jobList", "detailBody", "metaCheckCard", "pickerModal",
               "btnOpenPicker", "rulesCard", "btnUpdate", "btnForce"):
        assert f'id="{el}"' in html, el
    for gone in ('data-tab="loop"', 'data-tab="progressing"', 'data-tab="output"', 'id="tab-loop"', 'id="tab-output"',
                 'id="approvalModal"', 'id="pendingSection"', 'id="btnApprove"', 'id="btnEject"'):
        assert gone not in html, gone
    js = env.c[role].get("/js/app.js").get_data(as_text=True)
    assert "ModeUI" in js and "RulesUI" in js and "LoopUI" not in js
