"""
ทุกค่าใน Settings × ทุก role — แก้ได้ตามสิทธิ์ และค่าที่แก้ "ถูกใช้จริง"
  + Analytics / Browse โฟลเดอร์ / ล้าง Cache

รัน:  .venv/bin/python -m pytest tests/test_settings_applied.py -q
"""
import json
import os
import shutil
import subprocess
import time
from datetime import timedelta
from pathlib import Path

import pytest

from test_system_roles import FFMPEG, H, PW, ROLE_PERMS, ROLES, Env, login, media, needs_ffmpeg  # noqa: F401

from qcsuite.settings.parameters import PARAMS  # noqa: E402


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def other_value(p):
    """ค่าที่ถูกต้องและต่างจาก default"""
    if p.type == "bool":
        return not p.default
    if p.type == "choice":
        return next(c for c in p.choices if c != p.default)
    if p.type == "int_or_auto":
        return int(p.min)
    if p.type in ("int", "float"):
        v = p.min if p.default != p.min else p.max
        return int(v) if p.type == "int" else float(v)
    if p.type == "path":
        return f"data/alt_{p.key}"
    return {"auth_default_group": "operator", "loop_file_pattern": "*.mov", "phase_pairs": "1-2",
            "auth_allowed_email_domains": "test.com",
            "online_sources": "TEST_NAS | /nonexistent/qc_nas"}.get(p.key, "x")


def may_edit(p, have):
    if p.level == "basic":
        return "settings.edit" in have
    return "settings.advanced" in have          # advanced + ค่าเริ่มต้นของค่าส่วนตัว


# ======================================================================= 1) ทุกค่า × ทุก role
@pytest.mark.parametrize("role", ROLES)
def test_every_param_editable_by_level(env, role):
    c, have = env.c[role], ROLE_PERMS[role]
    for p in PARAMS:
        if p.key in ("loop_auto_start",):
            continue
        v = other_value(p)
        r = c.post("/api/settings", json={p.key: v}, headers=H)
        if may_edit(p, have):
            assert r.status_code == 200, (role, p.key, r.status_code, r.get_json())
            assert env.cfg[p.key] == v, (role, p.key)
            # บันทึกลงไฟล์ -> เปิดระบบใหม่ค่ายังอยู่
            saved = json.loads((env.root / "data" / "state" / "settings.json").read_text())
            assert saved.get(p.key) == v, (role, p.key)
            assert c.post("/api/settings", json={p.key: p.default if p.default is not None else "auto"},
                          headers=H).status_code == 200
        else:
            assert r.status_code == 403, (role, p.key, r.status_code)
            assert env.cfg[p.key] == p.default, (role, p.key)


@pytest.mark.parametrize("role", ROLES)
def test_visibility_of_every_param(env, role):
    have = ROLE_PERMS[role]
    d = env.c[role].get("/api/settings").json
    shown = {p["key"] for p in d["schema"]["params"]}
    for p in PARAMS:
        if p.level == "basic":
            assert p.key in shown and p.key in d["current"], (role, p.key)
        elif "settings.advanced" in have:
            assert p.key in shown, (role, p.key)
        else:
            assert p.key not in shown, (role, p.key)
            if p.level == "advanced":
                assert p.key not in d["current"], (role, p.key)


# ======================================================================= 2) ค่า QC ถูกใช้จริงกับ engine
@needs_ffmpeg
def test_basic_qc_values_change_the_result(env, media):
    """supervisor ปรับค่ากลาง -> ผลตรวจเปลี่ยนตามจริง (ไฟล์ bad: จอดำ 3 s + เงียบ 3 s + loudness -21.3)"""
    sup = env.c["supervisor"]
    base = env.run_qc("supervisor", [env.add_media(media, "b0.mxf")])[0]
    assert base["verdict"] == "FAILED"
    changes = {"min_black_duration": 5.0, "min_silence_duration": 5.0, "loudness_tolerance_lu": 5.0,
               "short_term_high_lufs": -5.0, "short_term_low_lufs": -60.0, "true_peak_max_dbtp": 0.0,
               "error_shot_enabled": False}
    assert sup.post("/api/settings", json=changes, headers=H).status_code == 200
    job = env.run_qc("operator", [env.add_media(media, "b1.mxf")])[0]          # operator ใช้ค่ากลางที่ supervisor ตั้ง
    rep = env.c["viewer"].get(f"/api/qc/result?id={job['id']}").json
    for k, v in changes.items():
        assert rep["settings_used"][k] == v, k
    s = rep["summary_status"]
    assert not s["has_black_frames"] and not s["has_silence"] and not s["has_loudness_out_of_spec"]
    assert rep["loudness_standard"]["tolerance_lu"] == 5.0
    assert "error_shots" not in rep                                              # ปิด Error Shot แล้ว
    assert job["verdict"] in ("PASSED", "WARNING") and job["disposition"] == "passed"


@needs_ffmpeg
def test_expected_tracks_and_luma(env, media):
    a = env.c["admin"]
    a.post("/api/settings", json={"expected_audio_tracks": 4, "luma_black_threshold": 0.0}, headers=H)
    job = env.run_qc("admin", [env.add_media(media, "t.mxf", "good.mxf")])[0]
    rep = a.get(f"/api/qc/result?id={job['id']}").json
    assert rep["summary_status"]["has_audio_track_mismatch"] and job["verdict"] == "FAILED"
    assert rep["settings_used"]["luma_black_threshold"] == 0.0
    assert any("Luma=0.0" in l["message"] for l in env.m.logs if l["job_id"] == job["id"])   # engine ได้ค่าจริง


@needs_ffmpeg
def test_advanced_qc_values_applied(env, media):
    a = env.c["admin"]
    assert a.post("/api/settings", json={"error_shot_max_clips": 1, "error_shot_height": 240, "momentary_max_lufs": -30.0,
                                        "loudness_alert_min_duration": 0.1, "temporal_drop_ratio": 0.9},
                  headers=H).status_code == 200
    job = env.run_qc("admin", [env.add_media(media, "adv.mxf")])[0]
    rep = a.get(f"/api/qc/result?id={job['id']}").json
    shots = rep["error_shots"]["shots"]
    assert len(shots) == 1 and rep["settings_used"]["temporal_drop_ratio"] == 0.9
    assert any(al.get("meter") == "M" for t in rep["audio_tracks_stats"] for al in t["volume_alerts"])
    h = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height", "-of", "csv=p=0",
                        str(Path(env.m.error_shots_dir) / shots[0]["file"])], capture_output=True, text=True).stdout.strip()
    assert h == "240"


# ======================================================================= 3) ค่าระบบถูกใช้จริง
@needs_ffmpeg
def test_paths_sorting_and_transfer_mode(env, media):
    a = env.c["admin"]
    dirs = {"input_dir": "data/in2", "output_dir": "data/out2", "passed_dir": "data/ok2", "failed_dir": "data/ng2",
            "error_shots_dir": "data/shots2"}
    assert a.post("/api/settings", json={**dirs, "transfer_mode": "copy"}, headers=H).status_code == 200
    for v in dirs.values():
        assert (env.root / v).is_dir(), v
    shutil.copy(media / "bad.mxf", env.root / "data/in2/x.mxf")
    assert [f["filename"] for f in a.get("/api/files").json["files"]] == ["x.mxf"]
    job = env.run_qc("admin", ["x.mxf"])[0]
    assert (env.root / "data/out2" / os.path.basename(job["report_json"])).exists()
    assert (env.root / "data/ng2/x.mxf").exists() and (env.root / "data/in2/x.mxf").exists()     # copy = ต้นฉบับอยู่
    assert any((env.root / "data/shots2").rglob("*.mp4"))
    # auto_sort ปิด -> ไฟล์อยู่ที่เดิม ไม่ถูกแยก
    os.remove(env.root / "data/in2/x.mxf")
    shutil.copy(media / "good.mxf", env.root / "data/in2/y.mxf")
    a.post("/api/settings", json={"auto_sort": False, "transfer_mode": "move"}, headers=H)
    job = env.run_qc("admin", ["y.mxf"])[0]
    assert job["disposition"] is None and (env.root / "data/in2/y.mxf").exists()


def test_workers_and_log_limit(env):
    a = env.c["admin"]
    a.post("/api/settings", json={"max_workers": 3, "max_log_entries": 200}, headers=H)
    assert env.m.max_workers == 3 and env.m.max_log_entries == 200
    for i in range(400):
        env.m.add_log("INFO", f"l{i}")
    assert len(env.m.logs) <= 300


@needs_ffmpeg
def test_loop_interval_and_pattern(env, media):
    a = env.c["admin"]
    a.post("/api/settings", json={"loop_interval_seconds": 1, "loop_file_pattern": "*.mov"}, headers=H)
    for n in ("skip.mxf", "take.mov"):
        shutil.copy(media / "good.mxf", Path(env.m.input_dir) / n)
        old = time.time() - 30
        os.utime(Path(env.m.input_dir) / n, (old, old))
    a.post("/api/monitor/mode", json={"mode": "auto"}, headers=H)
    t0 = time.time()
    while time.time() - t0 < 30 and env.svc.loop.get_status()["processed_count"] < 1:
        time.sleep(0.2)
    time.sleep(2.5)
    names = {j["filename"] for j in env.m.list_jobs()}
    assert names == {"take.mov"}, names
    a.post("/api/monitor/mode", json={"mode": "manual"}, headers=H)


# ======================================================================= 4) ค่าบัญชีผู้ใช้ (auth_*) มีผลทันที
def test_auth_settings_applied_live(env):
    a, H2 = env.c["admin"], H
    reg = lambda email, pw=PW: env.app.test_client().post("/auth/register", json={"email": email, "name": "Nn", "password": pw},
                                                          headers=H2)
    assert a.post("/api/settings", json={"auth_registration": "closed"}, headers=H).status_code == 200
    assert reg("c@test.com").status_code == 403
    assert env.app.test_client().get("/auth/config").json["registration"] == "closed"
    a.post("/api/settings", json={"auth_registration": "open", "auth_default_group": "operator",
                                 "auth_allowed_email_domains": "corp.com, @Other.org", "auth_password_min_length": 12,
                                 "auth_session_hours": 2}, headers=H)
    assert reg("x@test.com", "Passw0rd123456").status_code == 403                     # โดเมนไม่อนุญาต
    assert reg("x@corp.com").status_code == 400                                       # รหัสสั้นกว่า 12
    r = reg("x@other.org", "Passw0rd123456")
    assert r.status_code == 201 and r.json["user"]["group_names"] == ["operator"] and r.json["user"]["status"] == "active"
    assert env.app.permanent_session_lifetime == timedelta(hours=2)
    assert a.post("/api/settings", json={"auth_default_group": "nope"}, headers=H).status_code == 403
    assert env.svc.auth.policy["default_group"] == "operator"


# ======================================================================= 5) Analytics
@needs_ffmpeg
@pytest.mark.parametrize("role", ROLES)
def test_analytics_by_role(env, media, role):
    env.run_qc("operator", [env.add_media(media, "an_bad.mxf"), env.add_media(media, "an_ok.mxf", "good.mxf")])
    env.c["admin"].post("/api/task/force", json={"filename": "an_bad.mxf"}, headers=H)
    d = env.c[role].get("/api/analytics?days=7").json
    t = d["totals"]
    assert t["runs"] == 2 and t["files"] == 2 and t["passed"] == 1 and t["failed"] == 1 and t["forced"] == 1
    assert t["files_success"] == 2 and t["files_failed"] == 0 and t["success_rate"] == 50.0
    assert sum(h["ok"] + h["bad"] for h in d["traffic"]["by_hour"]) == 2 and len(d["traffic"]["by_day"]) == 8
    p = d["performance"]
    assert p["samples"] == 2 and p["bytes_per_sec"] > 0 and abs(p["bytes_per_min"] - p["bytes_per_sec"] * 60) < 60
    assert p["avg_realtime_factor"] > 0 and p["total_bytes"] > 0
    assert {i["key"] for i in d["issues"]} >= {"black", "silence"}
    assert d["recent_failures"][0]["filename"] == "an_bad.mxf"
    assert str(env.root) not in json.dumps(d)
    assert env.c["anon"].get("/api/analytics").status_code == 401


# ======================================================================= 6) Browse โฟลเดอร์
@pytest.mark.parametrize("role", ROLES)
def test_browse_by_role(env, role):
    c = env.c[role]
    r = c.get("/api/fs/browse?path=data")
    if "settings.advanced" not in ROLE_PERMS[role]:
        assert r.status_code == 403
        assert c.post("/api/fs/mkdir", json={"path": str(env.root), "name": "x"}, headers=H).status_code == 403
        return
    d = r.json
    assert d["rel"] == "data" and {"input", "output", "state"} <= {x["name"] for x in d["dirs"]}
    assert c.get("/api/fs/browse?path=data/does/not/exist").json["rel"] == "data"     # ไล่ขึ้นหา parent ที่มีจริง
    assert c.get("/api/fs/browse?path=" + str(env.root.parent)).json["rel"] == str(env.root.parent)
    (env.root / "data" / ".hidden").mkdir()
    assert ".hidden" not in {x["name"] for x in c.get("/api/fs/browse?path=data").json["dirs"]}
    assert ".hidden" in {x["name"] for x in c.get("/api/fs/browse?path=data&hidden=1").json["dirs"]}
    r = c.post("/api/fs/mkdir", json={"path": str(env.root / "data"), "name": "new_in"}, headers=H)
    assert r.status_code == 201 and r.json["rel"] == "data/new_in" and (env.root / "data/new_in").is_dir()
    assert c.post("/api/fs/mkdir", json={"path": str(env.root / "data"), "name": "new_in"}, headers=H).status_code == 409
    for bad in ("../x", "a/b", "..", ""):
        assert c.post("/api/fs/mkdir", json={"path": str(env.root / "data"), "name": bad}, headers=H).status_code == 400, bad
    assert c.post("/api/fs/mkdir", json={"path": "relative", "name": "x"}, headers=H).status_code == 404
    # ใช้ path ที่เลือกเป็น input_dir ได้จริง
    assert c.post("/api/settings", json={"input_dir": "data/new_in"}, headers=H).status_code == 200
    assert env.m.input_dir == str(env.root / "data/new_in")


# ======================================================================= 7) ล้าง Cache
@needs_ffmpeg
def test_cache_clear(env, media):
    a = env.c["admin"]
    for r in ("supervisor", "operator", "viewer"):
        assert env.c[r].get("/api/maintenance/cache").status_code == 403
        assert env.c[r].post("/api/maintenance/cache/clear", json={"categories": ["logs"]}, headers=H).status_code == 403
    name = env.add_media(media, "c.mxf")
    job = env.run_qc("operator", [name])[0]
    rf = os.path.basename(job["report_json"])
    shots_dir = Path(env.m.error_shots_dir)
    orphan = shots_dir / "ghost" / "ghost_E01.mp4"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"x" * 1000)
    tmp = Path(env.m.output_dir) / "junk.json.tmp"
    tmp.write_text("x")
    replaced = Path(env.m.failed_dir) / "_replaced" / "old.mxf"
    replaced.parent.mkdir(parents=True)
    replaced.write_bytes(b"x" * 10)
    old = time.time() - 600
    for f in (orphan, tmp, *shots_dir.rglob("*.mp4")):
        os.utime(f, (old, old))
    cats = {c["key"]: c for c in a.get("/api/maintenance/cache").json["categories"]}
    assert cats["orphan_shots"]["count"] == 1 and cats["orphan_shots"]["bytes"] == 1000
    assert cats["all_shots"]["count"] >= 2 and cats["temp"]["count"] == 1 and cats["replaced"]["count"] == 1
    assert cats["finished_jobs"]["count"] == 1 and cats["logs"]["count"] > 0
    r = a.post("/api/maintenance/cache/clear", json={"categories": ["orphan_shots", "temp", "finished_jobs", "logs"]}, headers=H)
    assert r.status_code == 200 and r.json["freed_bytes"] >= 1001
    assert not orphan.exists() and not orphan.parent.exists() and not tmp.exists() and replaced.exists()
    assert env.m.list_jobs() == [] and env.m.logs == []
    rep = a.get(f"/api/reports/{rf}").json
    assert rep["error_shots"]["shots"] and (shots_dir / rep["error_shots"]["shots"][0]["file"]).exists()   # คลิปที่ใช้อยู่ไม่ถูกลบ
    # ล้างคลิปทั้งหมด -> รายงานถูกล้างรายการคลิป และตัดใหม่ได้
    a.post("/api/maintenance/cache/clear", json={"categories": ["all_shots", "replaced"]}, headers=H)
    assert not any(shots_dir.rglob("*.mp4")) and not replaced.exists()
    assert "error_shots" not in a.get(f"/api/reports/{rf}").json
    assert a.post("/api/error-shots/recut", json={"report": rf}, headers=H).status_code == 200
    assert a.post("/api/maintenance/cache/clear", json={"categories": ["nope"]}, headers=H).status_code == 400
    assert a.post("/api/maintenance/cache/clear", json={}, headers=H).status_code == 400
    assert "cache.clear" in [e["action"] for e in a.get("/api/admin/audit").json["entries"]]


@needs_ffmpeg
def test_cache_never_touches_running_job_shots(env, media):
    shots_dir = Path(env.m.error_shots_dir)
    name = env.add_media(media, "busy.mxf")
    env.m._dispatch_locked = lambda: None
    env.c["operator"].post("/api/qc/start", json={"filenames": [name]}, headers=H)
    d = shots_dir / "busy"
    d.mkdir(parents=True)
    f = d / "busy_E01.mp4"
    f.write_bytes(b"x")
    os.utime(f, (time.time() - 600,) * 2)
    env.c["admin"].post("/api/maintenance/cache/clear", json={"categories": ["all_shots"]}, headers=H)
    assert f.exists()


# ======================================================================= 8) หน้าเว็บ
@pytest.mark.parametrize("role", ROLES)
def test_page_has_new_parts(env, role):
    html = env.c[role].get("/").get_data(as_text=True)
    for el in ("tab-analytics", "stdCard", "folderModal", "cacheCard", "btnBrowserCache", "anKpis"):
        assert f'id="{el}"' in html, el
    assert 'data-tab="analytics"' in html and "js/extras.js" in html
    js = env.c[role].get("/js/extras.js").get_data(as_text=True)
    assert "FolderPicker" in js and "AnalyticsUI" in js and "Standards" in js
