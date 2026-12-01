"""
Settings 3 ระดับ — ทุก role
  ส่วนตัว (personal)  : ทุกคนปรับได้ มีผลเฉพาะบัญชีตัวเอง      -> /api/me/prefs
  ค่ากลาง (basic)      : settings.edit (supervisor / admin) มีผลกับทุกคน -> /api/settings
  Administrator (advanced + ค่าเริ่มต้นของค่าส่วนตัว)             -> /api/settings (settings.advanced)

รัน:  .venv/bin/python -m pytest tests/test_personal_settings.py -q
"""
import os
import re
import time
from pathlib import Path

import pytest

from test_system_roles import H, PW, ROLE_PERMS, ROLES, Env, login, make_user, media, needs_ffmpeg  # noqa: F401

from qcsuite.settings.parameters import PARAM_MAP, PERSONAL_KEYS  # noqa: E402


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def prefs(c):
    r = c.get("/api/me/prefs")
    assert r.status_code == 200
    return r.json


# ======================================================================= classification
def test_param_levels():
    assert set(PERSONAL_KEYS) == {"error_shot_pre_roll", "error_shot_post_roll", "ui_loud_series", "ui_feed_filter",
                                  "ui_log_autoscroll", "ui_toast_seconds", "ui_theme", "ui_lang"}
    # เกณฑ์ตัดสินผ่าน/ไม่ผ่าน ต้องไม่เป็นค่าส่วนตัว (ไม่งั้นใครก็ปล่อยไฟล์ตัวเองผ่านได้)
    for k in ("loudness_target_lufs", "loudness_tolerance_lu", "true_peak_max_dbtp", "luma_black_threshold",
              "min_black_duration", "silence_threshold_lufs", "expected_audio_tracks"):
        assert PARAM_MAP[k].level == "basic", k
    for k in ("input_dir", "max_workers", "transfer_mode", "temporal_drop_ratio", "error_shot_max_clips"):
        assert PARAM_MAP[k].level == "advanced", k


# ======================================================================= personal prefs: ทุก role
@pytest.mark.parametrize("role", ROLES)
def test_prefs_only_affect_self(env, role):
    c = env.c[role]
    d = prefs(c)
    assert {p["key"] for p in d["schema"]["params"]} == set(PERSONAL_KEYS)
    assert d["overrides"] == {} and d["values"]["error_shot_pre_roll"] == 2.0
    r = c.post("/api/me/prefs", json={"error_shot_pre_roll": 0.5, "ui_feed_filter": "bad", "ui_toast_seconds": 99},
               headers=H)
    assert r.status_code == 200, r.json
    assert r.json["values"]["error_shot_pre_roll"] == 0.5 and r.json["values"]["ui_feed_filter"] == "bad"
    assert r.json["values"]["ui_toast_seconds"] == 15.0                     # clamp ตาม max
    assert set(r.json["overrides"]) == {"error_shot_pre_roll", "ui_feed_filter", "ui_toast_seconds"}
    for other in ROLES:                                                      # คนอื่นไม่เปลี่ยน
        if other != role:
            assert prefs(env.c[other])["overrides"] == {}, other
    assert env.cfg["error_shot_pre_roll"] == 2.0                             # ค่ากลางไม่เปลี่ยน
    # login ใหม่ (อีกเครื่อง) ได้ค่าเดิม
    c2 = env.app.test_client()
    assert login(c2, env.users[role]["email"]).status_code == 200
    assert prefs(c2)["values"]["error_shot_pre_roll"] == 0.5
    # null = กลับไปใช้ค่ากลาง
    r = c.post("/api/me/prefs", json={"error_shot_pre_roll": None}, headers=H)
    assert r.status_code == 200 and "error_shot_pre_roll" not in r.json["overrides"]
    assert r.json["values"]["error_shot_pre_roll"] == 2.0


@pytest.mark.parametrize("role", ROLES)
def test_prefs_reject_global_and_admin_keys(env, role):
    c = env.c[role]
    for key, val in (("loudness_target_lufs", -10), ("input_dir", "/tmp"), ("max_workers", 8), ("nope", 1)):
        r = c.post("/api/me/prefs", json={key: val}, headers=H)
        assert r.status_code == 400 and key in r.json["rejected"], (role, key)
    r = c.post("/api/me/prefs", json={"ui_feed_filter": "weird", "ui_loud_series": "m"}, headers=H)
    assert r.status_code == 207 and r.json["applied"] == {"ui_loud_series": "m"}
    assert c.post("/api/me/prefs", json=[], headers=H).status_code == 400
    assert c.post("/api/me/prefs", json={}, headers=H).status_code == 400
    assert env.cfg["loudness_target_lufs"] == -23.0 and env.cfg["max_workers"] == 2


def test_prefs_anon_401(env):
    assert env.c["anon"].get("/api/me/prefs").status_code == 401
    assert env.c["anon"].post("/api/me/prefs", json={"ui_loud_series": "m"}, headers=H).status_code == 401


def test_prefs_deleted_with_user(env):
    env.c["operator"].post("/api/me/prefs", json={"ui_loud_series": "m"}, headers=H)
    uid = env.users["operator"]["id"]
    assert env.svc.auth.get_prefs(uid) == {"ui_loud_series": "m"}
    assert env.c["admin"].delete(f"/api/admin/users/{uid}", headers=H).status_code == 200
    assert env.svc.db.q1("SELECT COUNT(*) n FROM user_prefs WHERE user_id=?", (uid,))["n"] == 0


# ======================================================================= global vs admin
@pytest.mark.parametrize("role", ROLES)
def test_global_settings_levels_by_role(env, role):
    c, have = env.c[role], ROLE_PERMS[role]
    r = c.post("/api/settings", json={"loudness_tolerance_lu": 2.0}, headers=H)          # ค่ากลาง
    assert (r.status_code == 200) == ("settings.edit" in have), role
    r = c.post("/api/settings", json={"error_shot_pre_roll": 1.0}, headers=H)            # ค่าเริ่มต้นของค่าส่วนตัว
    if "settings.advanced" in have:
        assert r.status_code == 200 and env.cfg["error_shot_pre_roll"] == 1.0
    else:
        assert r.status_code == 403 and env.cfg["error_shot_pre_roll"] == 2.0
    # schema ค่ากลาง: personal เห็นเฉพาะ admin (เป็น "ค่าเริ่มต้น"), advanced เฉพาะ admin
    levels = {p["level"] for p in c.get("/api/settings").json["schema"]["params"]}
    assert levels == ({"basic", "advanced", "personal"} if "settings.advanced" in have else {"basic"}), role


def test_admin_default_applies_to_users_without_override(env):
    env.c["operator"].post("/api/me/prefs", json={"error_shot_post_roll": 5.0}, headers=H)
    assert env.c["admin"].post("/api/settings", json={"error_shot_post_roll": 3.0}, headers=H).status_code == 200
    assert prefs(env.c["viewer"])["values"]["error_shot_post_roll"] == 3.0      # ไม่ได้ปรับเอง -> ค่ากลางใหม่
    op = prefs(env.c["operator"])
    assert op["values"]["error_shot_post_roll"] == 5.0 and op["defaults"]["error_shot_post_roll"] == 3.0


# ======================================================================= personal QC values ถูกใช้กับงานของตัวเอง
@needs_ffmpeg
def test_personal_shot_length_applies_to_own_jobs(env, media):
    env.c["operator"].post("/api/me/prefs", json={"error_shot_pre_roll": 0.5, "error_shot_post_roll": 0.5}, headers=H)
    n_op, n_adm = env.add_media(media, "p_op.mxf"), env.add_media(media, "p_adm.mxf")
    # admin ส่งค่าเฉพาะงานที่เป็นค่าส่วนตัวมาด้วย -> ไม่ทับค่าส่วนตัว (ค่าส่วนตัวมาจาก prefs เท่านั้น)
    j_op = env.run_qc("operator", [n_op])[0]
    j_adm = env.run_qc("admin", [n_adm], settings={"error_shot_pre_roll": 9})[0]
    r_op = env.c["viewer"].get(f"/api/qc/result?id={j_op['id']}").json
    r_adm = env.c["viewer"].get(f"/api/qc/result?id={j_adm['id']}").json
    assert r_op["error_shots"]["pre_roll"] == 0.5 and r_op["settings_used"]["error_shot_post_roll"] == 0.5
    assert r_adm["error_shots"]["pre_roll"] == 2.0                            # admin ใช้ค่ากลาง
    # Update โดย supervisor -> ใช้ค่าส่วนตัวของ supervisor
    env.c["supervisor"].post("/api/me/prefs", json={"error_shot_pre_roll": 1.5}, headers=H)
    r = env.c["supervisor"].post("/api/task/update", json={"filename": n_op}, headers=H)
    jid = r.json["job"]["id"]
    env.wait_jobs([jid])
    assert env.c["viewer"].get(f"/api/qc/result?id={jid}").json["error_shots"]["pre_roll"] == 1.5


@needs_ffmpeg
def test_auto_mode_uses_prefs_of_who_turned_it_on(env, media):
    env.c["admin"].post("/api/settings", json={"loop_interval_seconds": 1}, headers=H)
    env.c["supervisor"].post("/api/me/prefs", json={"error_shot_post_roll": 4.0}, headers=H)
    name = env.add_media(media, "auto_p.mxf")
    old = time.time() - 30
    os.utime(Path(env.m.input_dir) / name, (old, old))
    env.c["supervisor"].post("/api/monitor/mode", json={"mode": "auto"}, headers=H)
    t0 = time.time()
    while time.time() - t0 < 60 and env.svc.loop.get_status()["processed_count"] < 1:
        time.sleep(0.3)
    jid = env.m.list_jobs()[0]["id"]
    assert env.c["viewer"].get(f"/api/qc/result?id={jid}").json["error_shots"]["post_roll"] == 4.0
    env.c["supervisor"].post("/api/monitor/mode", json={"mode": "manual"}, headers=H)


# ======================================================================= UI
@pytest.mark.parametrize("role", ROLES)
def test_settings_page_has_personal_card(env, role):
    html = env.c[role].get("/").get_data(as_text=True)
    assert 'id="prefsCard"' in html and 'id="btnSavePrefs"' in html
    # การ์ดค่ากลาง (แยกตามแท็บย่อย) ต้องถูกซ่อนด้วยสิทธิ์ settings.view ผ่าน class .settings-form-card
    assert re.search(r'class="glass-card settings-form-card[^"]*" data-perm="settings.view"', html)
    js = env.c[role].get("/js/session.js").get_data(as_text=True)
    assert '\'.nav-tab[data-tab="settings"]\', "settings.view"' not in js        # ทุกคนเข้า Settings ได้
