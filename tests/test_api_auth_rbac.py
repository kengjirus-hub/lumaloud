"""
API tests — auth, RBAC (ทุก role), settings (basic/advanced), presets, groups, alerts

รัน:  .venv/bin/python -m pytest tests/test_api_auth_rbac.py -q
ใช้ project root ชั่วคราว (copy config) — ไม่แตะข้อมูลจริงใน data/
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qcsuite.settings import AppConfig  # noqa: E402
from qcsuite.web.app import create_app  # noqa: E402

H = {"X-Requested-With": "QCSuite"}
PW = "Passw0rd123"


@pytest.fixture()
def env(tmp_path):
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config" / "config.yaml", tmp_path / "config" / "config.yaml")
    cfg = AppConfig(root=tmp_path)
    app = create_app(cfg, db_path=tmp_path / "t.db", start_workers=False)
    app.testing = True
    return app, tmp_path


def client(app):
    return app.test_client()


def register(c, email, name="User Test", pw=PW):
    return c.post("/auth/register", json={"email": email, "name": name, "password": pw}, headers=H)


def login(c, email, pw=PW):
    return c.post("/auth/login", json={"email": email, "password": pw}, headers=H)


def make_user(app, admin_c, email, groups):
    r = admin_c.post("/api/admin/users", json={"email": email, "name": email.split("@")[0], "password": PW,
                                               "groups": groups}, headers=H)
    assert r.status_code == 201, r.json
    c = client(app)
    assert login(c, email).status_code == 200
    return c, r.json["user"]


@pytest.fixture()
def roles(env):
    app, root = env
    admin = client(app)
    assert register(admin, "admin@test.com", "Admin").status_code == 201
    out = {"admin": admin}
    for g in ("supervisor", "operator", "viewer"):
        out[g], _ = make_user(app, admin, f"{g}@test.com", [g])
    out["anon"] = client(app)
    return app, root, out


# ======================================================================= auth
def test_first_user_is_admin_and_active(env):
    app, _ = env
    c = client(app)
    r = register(c, "first@test.com", "First")
    assert r.status_code == 201
    u = r.json["user"]
    assert u["is_admin"] and u["status"] == "active" and "users.manage" in u["permissions"]
    assert c.get("/auth/me").json["user"]["email"] == "first@test.com"


def test_second_registration_needs_approval_and_notifies_admin(env):
    app, _ = env
    a = client(app)
    register(a, "admin@test.com", "Admin")
    b = client(app)
    r = register(b, "new@test.com", "Newbie")
    assert r.status_code == 202 and r.json["status"] == "pending"
    assert login(b, "new@test.com").status_code == 403           # pending ห้าม login
    alerts = a.get("/api/alerts").json
    assert alerts["unread"] >= 1 and any("รออนุมัติ" in x["title"] for x in alerts["alerts"])
    uid = next(u["id"] for u in a.get("/api/admin/users").json["users"] if u["email"] == "new@test.com")
    assert a.patch(f"/api/admin/users/{uid}", json={"status": "active"}, headers=H).status_code == 200
    assert login(b, "new@test.com").status_code == 200
    assert any("อนุมัติ" in x["title"] for x in b.get("/api/alerts").json["alerts"])


def test_password_policy_and_duplicate(env):
    app, _ = env
    c = client(app)
    assert register(c, "a@test.com", "Abc", "short1").status_code == 400
    assert register(c, "a@test.com", "Abc", "onlyletters").status_code == 400
    assert register(c, "bad-email", "Abc").status_code == 400
    assert register(c, "a@test.com", "Abc").status_code == 201
    assert register(client(app), "A@TEST.com", "Abc").status_code == 409   # case-insensitive


def test_lockout_after_5_failures(env):
    app, _ = env
    c = client(app)
    register(c, "a@test.com", "Abc")
    c2 = client(app)
    for _ in range(5):
        assert login(c2, "a@test.com", "wrong9999").status_code == 401
    r = login(c2, "a@test.com")
    assert r.status_code == 429


def test_csrf_header_required(env):
    app, _ = env
    c = client(app)
    r = c.post("/auth/register", json={"email": "x@test.com", "name": "X", "password": PW})
    assert r.status_code == 400 and "CSRF" in r.json["error"]


def test_unauthenticated_blocked(roles):
    app, _, r = roles
    anon = r["anon"]
    for url in ("/api/files", "/api/settings", "/api/reports", "/api/qc/jobs", "/api/loop/status",
                "/api/admin/users", "/api/alerts", "/api/logs"):
        assert anon.get(url).status_code == 401, url
    assert anon.get("/").status_code == 302          # redirect -> login page
    assert anon.get("/login.html").status_code == 200
    assert anon.get("/index.html").status_code == 404   # index ไม่อยู่ใน static แล้ว


def test_google_disabled_without_env(env):
    app, _ = env
    c = client(app)
    assert c.get("/auth/config").json["google_enabled"] is False
    r = c.get("/auth/google/login")
    assert r.status_code == 302 and "/login.html?error=" in r.headers["Location"]


def test_google_login_flow_mocked(env, monkeypatch):
    """จำลอง Google ตอบกลับ — ทดสอบ state check, สร้างบัญชี, link บัญชีเดิม"""
    app, _ = env
    svc = app.extensions["qcsuite"]
    svc.google.client_id, svc.google.client_secret = "cid", "secret"
    c = client(app)
    register(c, "admin@test.com", "Admin")
    info = {"sub": "g-123", "email": "admin@test.com", "email_verified": True, "name": "Admin G", "picture": "p"}
    monkeypatch.setattr(svc.google, "finish", lambda code, verifier, host: info)
    g = client(app)
    r = g.get("/auth/google/login")
    assert r.status_code == 302 and "accounts.google.com" in r.headers["Location"]
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(r.headers["Location"]).query)
    assert q["code_challenge_method"] == ["S256"]
    bad = g.get("/auth/google/callback?state=WRONG&code=x")
    assert "/login.html?error=" in bad.headers["Location"]
    r = g.get("/auth/google/login")
    state = parse_qs(urlparse(r.headers["Location"]).query)["state"][0]
    ok = g.get(f"/auth/google/callback?state={state}&code=abc")
    assert ok.headers["Location"] == "/"
    me = g.get("/auth/me").json["user"]
    assert me["email"] == "admin@test.com" and me["google"] and me["is_admin"]   # linked to existing account


# ======================================================================= RBAC matrix
MATRIX = [
    # method, url, body, {role: expected_ok}
    ("GET", "/api/files", None, dict(admin=1, supervisor=1, operator=1, viewer=1)),
    ("GET", "/api/reports", None, dict(admin=1, supervisor=1, operator=1, viewer=1)),
    ("GET", "/api/settings", None, dict(admin=1, supervisor=1, operator=1, viewer=1)),   # basic values readable
    ("GET", "/api/schema", None, dict(admin=1, supervisor=1, operator=1, viewer=0)),
    ("GET", "/api/logs", None, dict(admin=1, supervisor=1, operator=1, viewer=0)),
    ("GET", "/api/loop/status", None, dict(admin=1, supervisor=1, operator=1, viewer=1)),
    ("POST", "/api/loop/pause", {}, dict(admin=1, supervisor=1, operator=0, viewer=0)),
    ("GET", "/api/admin/users", None, dict(admin=1, supervisor=0, operator=0, viewer=0)),
    ("GET", "/api/admin/groups", None, dict(admin=1, supervisor=0, operator=0, viewer=0)),
    ("POST", "/api/admin/alerts", {"title": "hi"}, dict(admin=1, supervisor=0, operator=0, viewer=0)),
    ("POST", "/api/qc/workers", {"max_workers": 2}, dict(admin=1, supervisor=0, operator=0, viewer=0)),
    ("POST", "/api/disposition/config", {"transfer_mode": "move"}, dict(admin=1, supervisor=0, operator=0, viewer=0)),
    ("POST", "/api/task/force", {"filename": "nope.mxf"}, dict(admin=1, supervisor=0, operator=0, viewer=0)),
    ("POST", "/api/task/update", {"filename": "nope.mxf"}, dict(admin=1, supervisor=1, operator=1, viewer=0)),
    ("POST", "/api/qc/start", {"filenames": ["__does_not_exist__.mxf"]}, dict(admin=1, supervisor=1, operator=1, viewer=0)),
    ("POST", "/api/error-shots/recut", {"report": "nope.json"}, dict(admin=1, supervisor=1, operator=1, viewer=0)),
]


@pytest.mark.parametrize("method,url,body,expect", MATRIX, ids=[m[1] + ":" + m[0] for m in MATRIX])
def test_rbac_matrix(roles, method, url, body, expect):
    _, _, r = roles
    for role, ok in expect.items():
        c = r[role]
        resp = c.open(url, method=method, json=body, headers=H)
        if ok:
            assert resp.status_code != 403 and resp.status_code != 401, (role, url, resp.status_code, resp.json)
        else:
            assert resp.status_code == 403, (role, url, resp.status_code)


# ======================================================================= settings basic vs advanced
def test_settings_visibility_by_role(roles):
    _, _, r = roles
    adm = r["admin"].get("/api/settings").json
    op = r["operator"].get("/api/settings").json
    assert "input_dir" in adm["current"] and adm["is_admin_view"]
    assert "input_dir" not in op["current"] and not op["is_admin_view"]
    assert all(p["level"] == "basic" for p in op["schema"]["params"])
    assert any(p["level"] == "advanced" for p in adm["schema"]["params"])
    assert "baton_standard" in adm["presets"] and "ebu_r128" in adm["presets"]
    assert "input_directory" not in r["operator"].get("/api/files").json


def test_settings_edit_rules(roles):
    _, root, r = roles
    # supervisor: basic ok, advanced rejected
    resp = r["supervisor"].post("/api/settings", json={"loudness_target_lufs": -24, "input_dir": "/tmp/x"}, headers=H)
    assert resp.status_code == 207
    assert resp.json["applied"] == {"loudness_target_lufs": -24.0}
    assert "input_dir" in resp.json["rejected"]
    # operator: no settings.edit at all
    assert r["operator"].post("/api/settings", json={"loudness_target_lufs": -20}, headers=H).status_code == 403
    # admin: advanced ok + clamped + persisted
    resp = r["admin"].post("/api/settings", json={"max_workers": 99, "output_dir": "data/out2"}, headers=H)
    assert resp.status_code == 200 and resp.json["applied"]["max_workers"] == 8
    saved = json.loads((root / "data" / "state" / "settings.json").read_text())
    assert saved["max_workers"] == 8 and saved["loudness_target_lufs"] == -24.0
    assert (root / "data" / "out2").is_dir()          # listener สร้างโฟลเดอร์ใหม่ให้ทันที


def test_presets_values():
    from qcsuite.settings.presets import PRESET_MAP
    ebu = PRESET_MAP["ebu_r128"].settings()
    assert (ebu["loudness_target_lufs"], ebu["loudness_tolerance_lu"], ebu["true_peak_max_dbtp"]) == (-23.0, 0.5, -1.0)
    assert ebu["short_term_high_lufs"] == -18.0 and ebu["momentary_max_lufs"] == -15.0
    bat = PRESET_MAP["baton_standard"].settings()
    assert bat["min_black_pixel_ratio"] == 0.98 and bat["min_black_duration"] == 2.0
    assert bat["min_silence_duration"] == 2.0 and bat["loudness_tolerance_lu"] == 1.0


# ======================================================================= admin rules
def test_admin_guards(roles):
    app, _, r = roles
    a = r["admin"]
    users = a.get("/api/admin/users").json["users"]
    me = next(u for u in users if u["email"] == "admin@test.com")
    # last admin cannot be demoted / disabled / deleted; cannot disable self
    assert a.patch(f"/api/admin/users/{me['id']}", json={"groups": ["viewer"]}, headers=H).status_code == 400
    assert a.patch(f"/api/admin/users/{me['id']}", json={"status": "disabled"}, headers=H).status_code == 400
    assert a.delete(f"/api/admin/users/{me['id']}", headers=H).status_code == 400
    # disable operator -> session invalid immediately
    op = next(u for u in users if u["email"] == "operator@test.com")
    assert a.patch(f"/api/admin/users/{op['id']}", json={"status": "disabled"}, headers=H).status_code == 200
    assert r["operator"].get("/api/files").status_code == 401
    # group changes take effect immediately (viewer -> operator gets qc.run)
    v = next(u for u in users if u["email"] == "viewer@test.com")
    assert r["viewer"].post("/api/qc/start", json={"filenames": ["x.mxf"]}, headers=H).status_code == 403
    a.patch(f"/api/admin/users/{v['id']}", json={"groups": ["operator"]}, headers=H)
    assert r["viewer"].post("/api/qc/start", json={"filenames": ["x.mxf"]}, headers=H).status_code != 403
    assert any("สิทธิ์" in x["title"] for x in r["viewer"].get("/api/alerts").json["alerts"])


def test_group_crud_and_rules(roles):
    _, _, r = roles
    a = r["admin"]
    gs = a.get("/api/admin/groups").json
    admin_g = next(g for g in gs["groups"] if g["name"] == "admin")
    assert a.patch(f"/api/admin/groups/{admin_g['id']}", json={"permissions": []}, headers=H).status_code == 400
    assert a.delete(f"/api/admin/groups/{admin_g['id']}", headers=H).status_code == 400
    assert a.post("/api/admin/groups", json={"name": "Bad Name!"}, headers=H).status_code == 400
    assert a.post("/api/admin/groups", json={"name": "x1", "permissions": ["nope.perm"]}, headers=H).status_code == 400
    g = a.post("/api/admin/groups", json={"name": "night-shift", "label": "Night", "permissions": ["qc.view", "qc.force"]},
               headers=H)
    assert g.status_code == 201
    gid = g.json["group"]["id"]
    assert a.post("/api/admin/groups", json={"name": "night-shift"}, headers=H).status_code == 409
    # user in custom group gets exactly those perms
    c, u = make_user(_ := roles[0], a, "night@test.com", ["night-shift"])
    me = c.get("/auth/me").json["user"]
    assert set(me["permissions"]) == {"qc.view", "qc.force"}
    assert a.delete(f"/api/admin/groups/{gid}", headers=H).status_code == 400      # has members
    a.patch(f"/api/admin/users/{u['id']}", json={"groups": ["viewer"]}, headers=H)
    assert a.delete(f"/api/admin/groups/{gid}", headers=H).status_code == 200


def test_broadcast_alert_targets(roles):
    _, _, r = roles
    a = r["admin"]
    assert a.post("/api/admin/alerts", json={"title": "Ops", "target": {"type": "group", "value": "operator"}},
                  headers=H).json["sent"] == 1
    assert any(x["title"] == "Ops" for x in r["operator"].get("/api/alerts").json["alerts"])
    assert not any(x["title"] == "Ops" for x in r["viewer"].get("/api/alerts").json["alerts"])
    n = r["operator"].post("/api/alerts/read", json={}, headers=H).json["marked"]
    assert n >= 1 and r["operator"].get("/api/alerts").json["unread"] == 0


def test_path_traversal_blocked(roles):
    _, _, r = roles
    a = r["admin"]
    assert a.get("/api/reports/../../config/config.yaml").status_code == 404
    assert a.get("/api/file-info?file=../config/config.yaml").status_code == 404
    assert a.get("/error-shots/../state/qcsuite.db").status_code == 404
    resp = a.post("/api/qc/start", json={"filenames": ["../config/config.yaml"]}, headers=H)
    assert resp.status_code == 400


def test_audit_log_records(roles):
    _, _, r = roles
    r["supervisor"].post("/api/settings", json={"loudness_target_lufs": -24}, headers=H)
    entries = r["admin"].get("/api/admin/audit").json["entries"]
    actions = {e["action"] for e in entries}
    assert {"user.register", "user.create", "login", "settings.update"} <= actions


def test_viewer_settings_no_advanced_leak(roles):
    _, _, r = roles
    d = r["viewer"].get("/api/settings").json
    assert "loudness_target_lufs" in d["current"]
    for k in ("input_dir", "output_dir", "passed_dir", "max_workers", "ftp_host"):
        assert k not in d["current"], k
