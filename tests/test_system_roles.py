"""
System x Role tests — ทุกระบบ (QC / Reports / Decision / Error Shots / Loop / Settings / Logs / SSE /
Users / Groups / Alerts / Audit / Account) กับทุก role (admin / supervisor / operator / viewer / anon
+ custom groups)

รัน:  .venv/bin/python -m pytest tests/test_system_roles.py -q
ต้องมี ffmpeg (สร้างไฟล์ MXF สังเคราะห์) — ใช้ project root ชั่วคราว ไม่แตะ data/ จริง
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qcsuite.auth.permissions import DEFAULT_GROUPS, PERMISSION_CODES  # noqa: E402
from qcsuite.settings import AppConfig  # noqa: E402
from qcsuite.web.app import create_app  # noqa: E402

H = {"X-Requested-With": "QCSuite"}
PW = "Passw0rd123"
ROLES = ("admin", "supervisor", "operator", "viewer")
ROLE_PERMS = {g["name"]: set(g["permissions"]) for g in DEFAULT_GROUPS}
FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg not installed")


# ======================================================================= media (สร้างครั้งเดียวต่อ session)
@pytest.fixture(scope="session")
def media(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    d = tmp_path_factory.mktemp("media")
    enc = ["-c:v", "mpeg2video", "-b:v", "2M", "-c:a", "pcm_s16le", "-ar", "48000", "-f", "mxf"]
    # bad: 3s black+silence แล้ว 3s ภาพ+เสียง -> FAILED (black / silence / loudness)
    subprocess.run([FFMPEG, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=black:s=320x180:r=25:d=3",
                    "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=3",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=3",
                    "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=3,pan=stereo|c0=c0|c1=c0",
                    "-filter_complex", "[0:v][2:a][1:v][3:a]concat=n=2:v=1:a=1[v][a]",
                    "-map", "[v]", "-map", "[a]", *enc, str(d / "bad.mxf")], check=True)
    # good: ภาพ + tone ~-23 LUFS
    subprocess.run([FFMPEG, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=4",
                    "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=4,volume=0.82,pan=stereo|c0=c0|c1=c0",
                    *enc, str(d / "good.mxf")], check=True)
    return d


# ======================================================================= app / clients
def client(app):
    return app.test_client()


def login(c, email, pw=PW):
    return c.post("/auth/login", json={"email": email, "password": pw}, headers=H)


def make_user(app, admin_c, email, groups):
    r = admin_c.post("/api/admin/users", json={"email": email, "name": email.split("@")[0], "password": PW,
                                               "groups": groups}, headers=H)
    assert r.status_code == 201, r.json
    c = client(app)
    assert login(c, email).status_code == 200
    return c, r.json["user"]


class Env:
    def __init__(self, tmp_path):
        (tmp_path / "config").mkdir()
        shutil.copy(ROOT / "config" / "config.yaml", tmp_path / "config" / "config.yaml")
        self.root = tmp_path
        self.cfg = AppConfig(root=tmp_path)
        self.app = create_app(self.cfg, db_path=tmp_path / "t.db", start_workers=False)
        self.app.testing = True
        self.svc = self.app.extensions["qcsuite"]
        self.m = self.svc.manager
        self.c = {"anon": client(self.app)}
        self.users = {}
        a = client(self.app)
        r = a.post("/auth/register", json={"email": "admin@test.com", "name": "Admin", "password": PW}, headers=H)
        assert r.status_code == 201
        self.c["admin"], self.users["admin"] = a, r.json["user"]
        for g in ("supervisor", "operator", "viewer"):
            self.c[g], self.users[g] = make_user(self.app, a, f"{g}@test.com", [g])

    def add_media(self, media, name, src="bad.mxf"):
        shutil.copy(media / src, Path(self.m.input_dir) / name)
        return name

    def wait_jobs(self, ids, timeout=120):
        t0 = time.time()
        while time.time() - t0 < timeout:
            js = {j["id"]: j for j in self.m.list_jobs()}
            if all(js.get(i, {}).get("status") in self.m.FINISHED for i in ids):
                return js
            time.sleep(0.2)
        raise AssertionError(f"jobs did not finish: {ids}")

    def run_qc(self, role, names, **body):
        r = self.c[role].post("/api/qc/start", json={"filenames": names, **body}, headers=H)
        assert r.status_code == 200, (role, r.status_code, r.json)
        ids = [j["id"] for j in r.json["jobs"]]
        js = self.wait_jobs(ids)
        return [js[i] for i in ids]

    def close(self):
        self.svc.loop.stop()
        self.m.cancel_all()


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def seed_report_and_shot(e):
    """รายงาน + คลิปปลอม สำหรับ matrix (ไม่ต้องรัน QC จริง)"""
    rep = {"metadata": {"filename": "seed.mxf"}, "summary_status": {"verdict": "FAILED"},
           "source_path": str(Path(e.m.input_dir) / "seed.mxf"), "audio_tracks_stats": []}
    name = "seed_20260101_000000_qc_report.json"
    (Path(e.m.output_dir) / name).write_text(json.dumps(rep))
    shot_dir = Path(e.m.error_shots_dir) / "seed"
    shot_dir.mkdir(parents=True, exist_ok=True)
    (shot_dir / "seed_E01_BLACK_00-00-00.mp4").write_bytes(b"\x00" * 64)
    return name, "seed/seed_E01_BLACK_00-00-00.mp4"


# ======================================================================= 1) endpoint x role matrix
#   perms: tuple = ต้องมีทุกตัว | ("any", ...) = มีตัวใดตัวหนึ่ง | () = login อย่างเดียว
ENDPOINTS = [
    ("GET", "/api/status", None, ("qc.view",)),
    ("GET", "/api/files", None, ("qc.view",)),
    ("POST", "/api/files/upload?name=x.txt", {}, ("qc.run",)),
    ("POST", "/api/files/upload/check", {"files": [{"name": "a.mxf", "size": 1}]}, ("qc.run",)),
    ("GET", "/api/file-info?file=seed.mxf", None, ("qc.view",)),
    ("GET", "/api/file-report?file=seed.mxf", None, ("qc.view",)),
    ("GET", "/api/settings", None, ("qc.view",)),
    ("POST", "/api/settings", {"loudness_target_lufs": -23}, ("settings.edit",)),
    ("GET", "/api/schema", None, ("settings.view",)),
    ("POST", "/api/qc/start", {"filenames": ["__nope__.mxf"]}, ("qc.run",)),
    ("GET", "/api/qc/jobs", None, ("qc.view",)),
    ("POST", "/api/qc/jobs/clear", {}, ("qc.run",)),
    ("POST", "/api/qc/workers", {"max_workers": 2}, ("settings.advanced",)),
    ("POST", "/api/qc/cancel", {}, ("qc.run",)),
    ("GET", "/api/qc/result", None, ("qc.view",)),
    ("GET", "/api/logs", None, ("logs.view",)),
    ("GET", "/api/reports", None, ("qc.view",)),
    ("GET", "/api/reports/{report}", None, ("qc.view",)),
    ("GET", "/api/reports/{report}?download=true", None, ("qc.view", "reports.download")),
    ("GET", "/api/disposition", None, ("qc.view",)),
    ("POST", "/api/disposition/config", {"transfer_mode": "move"}, ("settings.advanced",)),
    ("GET", "/api/task?file=seed.mxf", None, ("qc.view",)),
    ("POST", "/api/task/update", {"filename": "seed.mxf"}, ("qc.run",)),
    ("POST", "/api/task/force", {"filename": "seed.mxf"}, ("qc.force",)),
    ("POST", "/api/error-shots/recut", {"report": "nope.json"}, ("shots.recut",)),
    ("POST", "/api/error-shots/audio", {"report": "{report}", "index": 1, "ch": 1}, ("qc.view",)),
    ("GET", "/error-shots/{shot}", None, ("qc.view",)),
    ("GET", "/api/qc/scope-options", None, ("qc.run",)),
    ("GET", "/api/preview?report={report}", None, ("qc.view",)),
    ("POST", "/api/preview", {"report": "{report}"}, ("qc.view",)),
    ("GET", "/api/audio-options?report={report}", None, ("qc.view",)),
    ("POST", "/api/preview/audio", {"report": "{report}", "ch": 1}, ("qc.view",)),
    ("GET", "/preview-media/{report}", None, ("qc.view",)),
    ("GET", "/error-shots/{shot}?download=1", None, ("qc.view", "reports.download")),
    ("GET", "/api/loop/status", None, ("loop.view",)),
    ("GET", "/api/loop/config", None, ("loop.view",)),
    ("GET", "/api/loop/queue", None, ("loop.view",)),
    ("POST", "/api/loop/start", {}, ("loop.control",)),
    ("POST", "/api/loop/pause", {}, ("loop.control",)),
    ("POST", "/api/loop/resume", {}, ("loop.control",)),
    ("POST", "/api/loop/stop", {}, ("loop.control",)),
    ("POST", "/api/loop/clear-history", {}, ("loop.control",)),
    ("GET", "/api/admin/users", None, ("users.manage",)),
    ("POST", "/api/admin/users", {"email": "bad"}, ("users.manage",)),
    ("PATCH", "/api/admin/users/99999", {"name": "X Y"}, ("users.manage",)),
    ("DELETE", "/api/admin/users/99999", None, ("users.manage",)),
    ("GET", "/api/admin/users/99999", None, ("users.manage",)),
    ("GET", "/api/admin/groups", None, ("any", "users.manage", "groups.manage")),
    ("POST", "/api/admin/groups", {"name": "Bad Name!"}, ("groups.manage",)),
    ("PATCH", "/api/admin/groups/99999", {"label": "x"}, ("groups.manage",)),
    ("DELETE", "/api/admin/groups/99999", None, ("groups.manage",)),
    ("PUT", "/api/admin/groups/99999/members", {"user_ids": []}, ("users.manage", "groups.manage")),
    ("POST", "/api/admin/alerts", {"title": "hi"}, ("alerts.broadcast",)),
    ("GET", "/api/admin/audit", None, ("users.manage",)),
    ("GET", "/api/monitor/feed", None, ("qc.view",)),
    ("GET", "/api/monitor/mode", None, ("loop.view",)),
    ("POST", "/api/monitor/mode", {"mode": "manual"}, ("loop.control",)),
    ("GET", "/api/metadata-rules", None, ("settings.view",)),
    ("POST", "/api/metadata-rules", {"enabled": True, "on_pass": "full_qc", "rules": []}, ("settings.advanced",)),
    ("POST", "/api/metadata-rules/test", {"file": "seed.mxf"}, ("settings.view",)),
    ("GET", "/api/analytics", None, ("qc.view",)),
    ("GET", "/api/fs/browse?path=data", None, ("settings.advanced",)),
    ("POST", "/api/fs/mkdir", {"path": "/nonexistent-dir", "name": "x"}, ("settings.advanced",)),
    ("GET", "/api/maintenance/cache", None, ("settings.advanced",)),
    ("POST", "/api/maintenance/cache/clear", {"categories": ["logs"]}, ("settings.advanced",)),
    ("GET", "/api/me/prefs", None, ()),
    ("POST", "/api/me/prefs", {"ui_toast_seconds": 4}, ()),
    ("GET", "/api/alerts", None, ()),
    ("POST", "/api/alerts/read", {}, ()),
    ("POST", "/auth/password", {"current": "wrong-pass1", "new": "Another123"}, ()),
    ("GET", "/api/node", None, ()),
]


def fill(body, report):
    return {k: (report if v == "{report}" else v) for k, v in body.items()} if isinstance(body, dict) else body
def allowed(perms, have):
    if perms and perms[0] == "any":
        return any(p in have for p in perms[1:])
    return all(p in have for p in perms)


def test_matrix_covers_every_route(env):
    """กันลืม: ทุก route ใน app ต้องอยู่ใน matrix (หรือเป็น public/SSE ที่ทดสอบแยก)"""
    public = {"/", "/favicon.ico", "/auth/config", "/auth/register", "/auth/login", "/auth/logout", "/auth/me",
              "/auth/google/login", "/auth/google/callback", "/api/qc/events", "/static/<path:filename>",
              "/<path:filename>",
              "/api/node/sync",     # ใช้ node token (ไม่ใช่ session)
              # หน้าดาวน์โหลด (สาธารณะ) + API ของแอป Standalone (บัญชี / token ไม่ใช้ session) — tests/test_standalone.py
              "/download", "/api/public/downloads", "/download/files/<name>",
              "/api/standalone/signin", "/api/standalone/update"}
    covered = {u.split("?")[0] for _, u, _, _ in ENDPOINTS}
    norm = {"/api/reports/{report}": "/api/reports/<path:filename>", "/error-shots/{shot}": "/error-shots/<path:relpath>",
            "/preview-media/{report}": "/preview-media/<report>",
            "/api/admin/users/99999": "/api/admin/users/<int:uid>", "/api/admin/groups/99999": "/api/admin/groups/<int:gid>",
            "/api/admin/groups/99999/members": "/api/admin/groups/<int:gid>/members"}
    covered = {norm.get(u, u) for u in covered}
    covered |= {"/api/loop/<action>"} if any(u.startswith("/api/loop/") and u.split("/")[-1] in
                                             ("start", "stop") for u in covered) else set()
    missing = [r.rule for r in env.app.url_map.iter_rules() if r.rule not in covered | public]
    assert not missing, missing


@pytest.mark.parametrize("role", ("anon",) + ROLES)
def test_endpoint_matrix(env, role):
    report, shot = seed_report_and_shot(env)
    have = ROLE_PERMS.get(role, set())
    c = env.c[role]
    for method, url, body, perms in ENDPOINTS:
        url = url.format(report=report, shot=shot)
        body = fill(body, report)
        resp = c.open(url, method=method, json=body, headers=H)
        if role == "anon":
            assert resp.status_code == 401, (role, method, url, resp.status_code)
        elif allowed(perms, have):
            assert resp.status_code not in (401, 403, 500), (role, method, url, resp.status_code, resp.get_json())
        else:
            assert resp.status_code == 403, (role, method, url, resp.status_code, resp.get_json())
    env.svc.loop.stop()


def test_custom_groups_matrix(env):
    """custom group ได้สิทธิ์ตรงตามที่กำหนดเท่านั้น (ทุก permission ทีละตัว)"""
    a = env.c["admin"]
    report, shot = seed_report_and_shot(env)
    for i, perm in enumerate(PERMISSION_CODES):
        g = a.post("/api/admin/groups", json={"name": f"only-{i}", "permissions": [perm]}, headers=H)
        assert g.status_code == 201, g.json
        c, _ = make_user(env.app, a, f"only{i}@test.com", [f"only-{i}"])
        assert c.get("/auth/me").json["user"]["permissions"] == [perm]
        for method, url, body, perms in ENDPOINTS:
            url = url.format(report=report, shot=shot)
            body = fill(body, report)
            resp = c.open(url, method=method, json=body, headers=H)
            if allowed(perms, {perm}):
                assert resp.status_code not in (401, 403, 500), (perm, method, url, resp.status_code, resp.get_json())
            else:
                assert resp.status_code == 403, (perm, method, url, resp.status_code)
        env.svc.loop.stop()


def test_multi_group_union(env):
    a = env.c["admin"]
    c, u = make_user(env.app, a, "both@test.com", ["viewer", "operator"])
    assert set(c.get("/auth/me").json["user"]["permissions"]) == ROLE_PERMS["viewer"] | ROLE_PERMS["operator"]
    assert c.get("/api/logs").status_code == 200


# ======================================================================= 2) QC workflow ต่อ role
@needs_ffmpeg
@pytest.mark.parametrize("role", ("admin", "supervisor", "operator"))
def test_qc_run_report_shots_by_role(env, media, role):
    name = env.add_media(media, f"{role}_bad.mxf")
    job = env.run_qc(role, [name])[0]
    assert job["status"] == "completed" and job["verdict"] == "FAILED", job
    # Failed -> แยกไป failed ทันที (ไม่มีคิวรอตัดสินใจแล้ว)
    assert job["disposition"] == "failed" and job["submitted_by"]["id"] == env.users[role]["id"]
    assert (Path(env.m.failed_dir) / name).exists() and not (Path(env.m.input_dir) / name).exists()
    rep = env.c[role].get(f"/api/qc/result?id={job['id']}").json
    rf = rep["report_file"]
    shots = rep["error_shots"]["shots"]
    assert shots and all(s["file"] for s in shots)
    for r in ROLES:  # ทุก role ดูรายงาน/คลิปได้
        c = env.c[r]
        assert c.get(f"/api/reports/{rf}").status_code == 200, r
        assert c.get(f"/api/file-report?file={name}").json["found"], r
        assert any(x["filename"] == rf for x in c.get("/api/reports").json["reports"]), r
        s = c.get("/error-shots/" + shots[0]["file"], headers={"Range": "bytes=0-9"})
        assert s.status_code == 206 and s.mimetype == "video/mp4", r
        dl_rep = c.get(f"/api/reports/{rf}?download=true")
        dl_shot = c.get("/error-shots/" + shots[0]["file"] + "?download=1")
        can_dl = "reports.download" in ROLE_PERMS[r]
        assert (dl_rep.status_code == 200) == can_dl and (dl_shot.status_code == 200) == can_dl, r
        st = c.get(f"/api/task?file={name}").json
        assert st["state"] == "failed" and st["is_failed"] and st["report_file"] == rf, r
        assert st["can_update"] == ("qc.run" in ROLE_PERMS[r]) and st["can_force"] == ("qc.force" in ROLE_PERMS[r]), r
        assert c.get(f"/api/task?report={rf}").json["filename"] == name, r
    # alert ถึงผู้สั่ง + ผู้ที่ Force ได้ (admin)
    for r in ROLES:
        got = [x for x in env.c[r].get("/api/alerts").json["alerts"] if x["title"] == f"QC ไม่ผ่าน: {name}"]
        assert bool(got) == (r == role or "qc.force" in ROLE_PERMS[r]), r
        if got:
            assert "Update" in got[0]["message"]


@needs_ffmpeg
def test_viewer_cannot_run_qc(env, media):
    name = env.add_media(media, "v.mxf")
    assert env.c["viewer"].post("/api/qc/start", json={"filenames": [name]}, headers=H).status_code == 403
    assert env.m.list_jobs() == []


@needs_ffmpeg
@pytest.mark.parametrize("role", ROLES)
def test_update_and_force_permissions_by_role(env, media, role):
    """Update = ผู้ที่สั่งตรวจได้ (qc.run) | Force = Administrator (qc.force) เท่านั้น"""
    name = env.add_media(media, f"u_{role}.mxf")
    env.run_qc("operator", [name])
    c, have = env.c[role], ROLE_PERMS[role]
    r = c.post("/api/task/force", json={"filename": name}, headers=H)
    if "qc.force" in have:
        assert r.status_code == 200 and (Path(env.m.passed_dir) / name).exists(), r.json
        assert r.json["state"]["state"] == "passed" and not r.json["state"]["is_failed"]
        return
    assert r.status_code == 403 and (Path(env.m.failed_dir) / name).exists()
    r = c.post("/api/task/update", json={"filename": name}, headers=H)
    if "qc.run" not in have:
        assert r.status_code == 403 and (Path(env.m.failed_dir) / name).exists()
        return
    assert r.status_code == 200 and r.json["job"]["submitted_by"]["id"] == env.users[role]["id"]
    js = env.wait_jobs([r.json["job"]["id"]])
    assert js[r.json["job"]["id"]]["verdict"] == "FAILED"            # ไฟล์ยังไม่ได้แก้ -> ไม่ผ่านเหมือนเดิม
    files = sorted(os.listdir(env.m.failed_dir))
    assert name in files and not any(f.endswith("_1.mxf") for f in files)   # ไม่มีสำเนาซ้ำใน failed/
    assert not (Path(env.m.failed_dir) / "_replaced").exists()             # ไฟล์เดียวกัน = ไม่ต้องเก็บรุ่นเก่า


@needs_ffmpeg
@pytest.mark.parametrize("role", ("supervisor", "operator"))
def test_update_with_fixed_file_delivered_to_input(env, media, role):
    """ไฟล์ Failed -> ส่งเวอร์ชันแก้ไขชื่อเดิมเข้า Input -> Update -> ตรวจตัวใหม่ -> Success"""
    name = env.add_media(media, f"fix_{role}.mxf")
    old_rf = os.path.basename(env.run_qc("operator", [name])[0]["report_json"])
    env.add_media(media, name, "good.mxf")                              # เวอร์ชันแก้ไขแล้ว
    r = env.c[role].post("/api/task/update", json={"filename": name}, headers=H)
    assert r.status_code == 200, r.json
    js = env.wait_jobs([r.json["job"]["id"]])
    assert js[r.json["job"]["id"]]["verdict"] == "PASSED"
    assert (Path(env.m.passed_dir) / name).exists() and not (Path(env.m.failed_dir) / name).exists()
    assert len(os.listdir(Path(env.m.failed_dir) / "_replaced")) == 1      # รุ่นเก่าเก็บไว้ ไม่ลบ
    st = env.c["viewer"].get(f"/api/task?file={name}").json
    assert st["state"] == "passed" and not st["is_failed"] and st["report_file"] != old_rf
    feed = [i for i in env.c["viewer"].get("/api/monitor/feed").json["items"] if i["filename"] == name]
    assert [i["superseded"] for i in feed] == [False, True] and feed[0]["dispo"] == "passed"
    assert feed[1]["dispo"] == "superseded" and feed[1]["report_file"] == old_rf
    assert env.c[role].post("/api/task/update", json={"filename": name}, headers=H).status_code == 409   # ผ่านแล้ว
    acts = [e["action"] for e in env.c["admin"].get("/api/admin/audit").json["entries"]]
    assert "task.update" in acts


@needs_ffmpeg
def test_force_rules_and_alert(env, media):
    name = env.add_media(media, "force.mxf")
    env.run_qc("operator", [name])
    a = env.c["admin"]
    r = a.post("/api/task/force", json={"filename": name, "note": "ลูกค้าอนุมัติ"}, headers=H)
    assert r.status_code == 200 and (Path(env.m.passed_dir) / name).exists()
    assert a.post("/api/task/force", json={"filename": name}, headers=H).status_code == 409   # ผ่านแล้ว
    hist = a.get("/api/disposition").json["history"][0]
    assert hist["action"] == "force_passed" and "Admin" in hist["by"]
    al = [x for x in env.c["operator"].get("/api/alerts").json["alerts"] if x["title"] == f"Force ผ่าน: {name}"]
    assert al and "ลูกค้าอนุมัติ" in al[0]["message"]
    entry = next(e for e in a.get("/api/admin/audit").json["entries"] if e["action"] == "task.force")
    assert entry["target"] == name and "ลูกค้าอนุมัติ" in entry["detail"]
    it = next(i for i in env.c["viewer"].get("/api/monitor/feed").json["items"] if i["filename"] == name)
    assert it["dispo"] == "passed" and it["forced_by"]
    assert a.post("/api/task/force", json={}, headers=H).status_code == 400
    assert a.post("/api/task/force", json={"filename": "nope.mxf"}, headers=H).status_code == 409
    assert a.post("/api/task/update", json={"filename": "../../etc/passwd"}, headers=H).status_code == 409


@needs_ffmpeg
def test_update_force_blocked_while_running(env, media):
    name = env.add_media(media, "busy.mxf")
    env.run_qc("operator", [name])
    env.m._dispatch_locked = lambda: None                     # งานใหม่ค้าง queued
    assert env.c["operator"].post("/api/task/update", json={"filename": name}, headers=H).status_code == 200
    st = env.c["viewer"].get(f"/api/task?file={name}").json
    assert st["active_job"] and not st["is_failed"]
    assert env.c["operator"].post("/api/task/update", json={"filename": name}, headers=H).status_code == 409
    assert env.c["admin"].post("/api/task/force", json={"filename": name}, headers=H).status_code == 409


@needs_ffmpeg
def test_error_verdict_goes_to_failed_with_report(env, media):
    name = env.add_media(media, "broken.mxf")
    (Path(env.m.input_dir) / name).write_bytes(b"not a video" * 100)
    # Metadata Pre-check (เปิดอยู่) จับไฟล์เสียได้ก่อน -> FAILED แบบ metadata_only
    job = env.run_qc("operator", [name])[0]
    assert job["verdict"] == "FAILED" and job["qc_mode"] == "metadata_only" and job["disposition"] == "failed"
    assert any("อ่าน metadata ไม่ได้" in i for i in job["issues"])
    # ปิด Pre-check -> engine ล้ม -> ERROR ก็ต้องแยกไป failed พร้อมรายงานเช่นกัน
    assert env.c["admin"].post("/api/metadata-rules", json={"enabled": False, "rules": []}, headers=H).status_code == 200
    r = env.c["operator"].post("/api/task/update", json={"filename": name}, headers=H)
    job = env.wait_jobs([r.json["job"]["id"]])[r.json["job"]["id"]]
    assert job["status"] == "error" and job["disposition"] == "failed" and job["report_file"]
    assert (Path(env.m.failed_dir) / name).exists()
    st = env.c["operator"].get(f"/api/task?file={name}").json
    assert st["is_failed"] and st["verdict"] == "ERROR" and st["can_update"]
    assert any(x["title"].startswith("ตรวจไม่สำเร็จ") for x in env.c["admin"].get("/api/alerts").json["alerts"])
    env.add_media(media, name, "good.mxf")                    # ส่งไฟล์ใหม่ที่ไม่เสีย
    r = env.c["operator"].post("/api/task/update", json={"filename": name}, headers=H)
    assert env.wait_jobs([r.json["job"]["id"]])[r.json["job"]["id"]]["verdict"] == "PASSED"


def test_legacy_pending_migrated_to_failed(tmp_path):
    """v3.0 เก็บไฟล์ไม่ผ่านไว้ใน Input รอ Approve/Eject -> เปิดระบบใหม่ ย้ายไป failed ให้อัตโนมัติ"""
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config" / "config.yaml", tmp_path / "config" / "config.yaml")
    inp = tmp_path / "data" / "input"
    inp.mkdir(parents=True)
    (inp / "old.mxf").write_bytes(b"x")
    state = tmp_path / "data" / "state"
    state.mkdir(parents=True)
    (state / "disposition.json").write_text(json.dumps({"pending": [{
        "id": "p1", "filename": "old.mxf", "source_path": str(inp / "old.mxf"), "verdict": "FAILED",
        "issues": ["พบจอดำ 1 ช่วง"], "report_json": None, "time": "2026-01-01 00:00:00"}], "history": []}))
    app = create_app(AppConfig(root=tmp_path), db_path=tmp_path / "t.db", start_workers=False)
    m = app.extensions["qcsuite"].manager
    assert (Path(m.failed_dir) / "old.mxf").exists() and not (inp / "old.mxf").exists()
    saved = json.loads((state / "disposition.json").read_text())
    assert "pending" not in saved and saved["history"][-1]["action"] == "auto_failed"


@needs_ffmpeg
@pytest.mark.parametrize("role", ROLES)
def test_recut_by_role(env, media, role):
    name = env.add_media(media, f"r_{role}.mxf")
    rf = os.path.basename(env.run_qc("admin", [name])[0]["report_json"])
    r = env.c[role].post("/api/error-shots/recut", json={"report": rf, "pre": 0.5, "post": 0.5}, headers=H)
    if "shots.recut" not in ROLE_PERMS[role]:
        assert r.status_code == 403
        return
    assert r.status_code == 200 and r.json["pre_roll"] == 0.5 and all(s["file"] for s in r.json["shots"])
    assert env.c[role].post("/api/error-shots/recut", json={"report": rf, "pre": "x"}, headers=H).status_code == 400
    # หลังย้ายไฟล์ (Force -> passed) แล้วยัง recut ได้
    env.c["admin"].post("/api/task/force", json={"report": rf}, headers=H)
    assert (Path(env.m.passed_dir) / name).exists()
    assert env.c[role].post("/api/error-shots/recut", json={"report": rf}, headers=H).status_code == 200


@needs_ffmpeg
def test_auto_pass_and_alert(env, media):
    name = env.add_media(media, "good_op.mxf", "good.mxf")
    job = env.run_qc("operator", [name], settings={"loudness_tolerance_lu": 5.0})
    # operator ไม่มี settings.edit -> ค่าเฉพาะงานถูกละเลย (ใช้เกณฑ์กลาง)
    rep = env.c["operator"].get(f"/api/qc/result?id={job[0]['id']}").json
    assert rep["settings_used"]["loudness_tolerance_lu"] == env.cfg["loudness_tolerance_lu"]
    assert job[0]["verdict"] == "PASSED" and job[0]["disposition"] == "passed", job[0]
    assert (Path(env.m.passed_dir) / name).exists() and not (Path(env.m.input_dir) / name).exists()
    assert any(x["title"] == f"QC ผ่าน: {name}" for x in env.c["operator"].get("/api/alerts").json["alerts"])
    # ไฟล์ผ่าน -> ไม่แจ้งคนอื่น
    assert not any(name in x["title"] for x in env.c["supervisor"].get("/api/alerts").json["alerts"])
    rf = os.path.basename(job[0]["report_json"])
    assert env.c["viewer"].get(f"/api/task?file={name}").json["state"] == "passed"


@needs_ffmpeg
def test_custom_job_settings_respect_level(env, media):
    """supervisor (settings.edit, ไม่มี advanced) ส่งค่าเฉพาะงานได้แค่ระดับ basic"""
    n1 = env.add_media(media, "cs1.mxf")
    job = env.run_qc("supervisor", [n1], settings={"loudness_tolerance_lu": 3.0, "error_shot_max_clips": 1,
                                                    "temporal_drop_ratio": 0.9})
    used = env.c["supervisor"].get(f"/api/qc/result?id={job[0]['id']}").json["settings_used"]
    assert used["loudness_tolerance_lu"] == 3.0
    assert used["error_shot_max_clips"] == env.cfg["error_shot_max_clips"]
    assert used["temporal_drop_ratio"] == env.cfg["temporal_drop_ratio"]
    n2 = env.add_media(media, "cs2.mxf")
    job = env.run_qc("admin", [n2], settings={"temporal_drop_ratio": 0.9})
    assert env.c["admin"].get(f"/api/qc/result?id={job[0]['id']}").json["settings_used"]["temporal_drop_ratio"] == 0.9


@needs_ffmpeg
def test_duplicate_enqueue_and_clear(env, media):
    name = env.add_media(media, "dup.mxf")
    env.m._dispatch_locked = lambda: None          # ค้างไว้ในคิว
    c = env.c["operator"]
    assert c.post("/api/qc/start", json={"filenames": [name]}, headers=H).status_code == 200
    assert c.post("/api/qc/start", json={"filenames": [name]}, headers=H).status_code == 400


# ======================================================================= 3) cancel own vs others
@needs_ffmpeg
def test_cancel_rules(env, media):
    env.m._dispatch_locked = lambda: None          # งานค้าง queued -> ยกเลิกได้แน่นอน
    names = {r: env.add_media(media, f"c_{r}.mxf") for r in ("supervisor", "operator", "admin")}
    ids = {}
    for r, n in names.items():
        ids[r] = env.c[r].post("/api/qc/start", json={"filenames": [n]}, headers=H).json["jobs"][0]["id"]
    op, sup = env.c["operator"], env.c["supervisor"]
    assert op.post("/api/qc/cancel", json={"id": ids["supervisor"]}, headers=H).status_code == 403
    assert env.c["viewer"].post("/api/qc/cancel", json={"id": ids["operator"]}, headers=H).status_code == 403
    r = op.post("/api/qc/cancel", json={"all": True}, headers=H)     # cancel all = เฉพาะของตัวเอง
    assert r.json["count"] == 1
    st = {j["id"]: j["status"] for j in env.m.list_jobs()}
    assert st[ids["operator"]] == "cancelled" and st[ids["supervisor"]] == "queued"
    assert sup.post("/api/qc/cancel", json={"id": ids["admin"]}, headers=H).json["count"] == 1   # qc.cancel_any
    assert sup.post("/api/qc/cancel", json={}, headers=H).json["count"] == 1
    assert all(j["status"] == "cancelled" for j in env.m.list_jobs())
    assert op.post("/api/qc/jobs/clear", json={}, headers=H).json["cleared"] == 3


# ======================================================================= 4) Loop monitor
@needs_ffmpeg
def test_loop_processes_new_file(env, media):
    a = env.c["admin"]
    assert a.post("/api/settings", json={"loop_interval_seconds": 1}, headers=H).status_code == 200
    name = env.add_media(media, "loop.mxf")
    old = time.time() - 30
    os.utime(Path(env.m.input_dir) / name, (old, old))
    sup = env.c["supervisor"]
    assert sup.post("/api/loop/start", json={}, headers=H).json["success"]
    assert sup.post("/api/loop/start", json={}, headers=H).json["success"] is False
    t0 = time.time()
    while time.time() - t0 < 60 and env.svc.loop.get_status()["processed_count"] < 1:
        time.sleep(0.3)
    st = env.c["viewer"].get("/api/loop/status").json
    assert st["is_running"] and st["processed_count"] == 1 and st["failed"] == 1
    job = env.m.list_jobs()[0]
    assert job["submitted_by"]["id"] == env.users["supervisor"]["id"] and job["submitted_by"]["name"].startswith("Loop")
    assert sup.post("/api/loop/pause", json={}, headers=H).json["success"]
    assert env.c["operator"].get("/api/loop/status").json["is_paused"]
    assert sup.post("/api/loop/resume", json={}, headers=H).json["success"]
    assert sup.post("/api/loop/stop", json={}, headers=H).json["success"]
    assert not env.c["viewer"].get("/api/loop/status").json["is_running"]
    assert sup.post("/api/loop/bogus", json={}, headers=H).status_code == 404
    hist = json.loads((env.root / "data" / "state" / "loop_state.json").read_text())
    assert name in hist["processed_files"]
    assert sup.post("/api/loop/clear-history", json={}, headers=H).json["success"]
    acts = [e["action"] for e in a.get("/api/admin/audit").json["entries"]]
    assert {"loop.start", "loop.pause", "loop.stop", "loop.clear-history"} <= set(acts)


# ======================================================================= 5) Settings ต่อ role
@pytest.mark.parametrize("role", ROLES)
def test_settings_by_role(env, role):
    c, have = env.c[role], ROLE_PERMS[role]
    d = c.get("/api/settings").json
    assert d["is_admin_view"] == ("settings.advanced" in have)
    assert ("input_dir" in d["current"]) == ("settings.advanced" in have)
    sc = c.get("/api/schema")
    assert sc.status_code == (200 if "settings.view" in have else 403)
    r = c.post("/api/settings", json={"min_black_duration": 0.5}, headers=H)
    if "settings.edit" not in have:
        assert r.status_code == 403
        return
    assert r.status_code == 200 and r.json["applied"] == {"min_black_duration": 0.5}
    r = c.post("/api/settings", json={"max_workers": 3}, headers=H)
    if "settings.advanced" in have:
        assert r.status_code == 200 and env.m.max_workers == 3
        assert c.post("/api/qc/workers", json={"max_workers": "x"}, headers=H).status_code == 400
        assert c.post("/api/qc/workers", json={"max_workers": 1}, headers=H).json["max_workers"] == 1
    else:
        assert r.status_code == 403 and "max_workers" in r.json["rejected"]
    assert c.post("/api/settings", json={"nope_key": 1}, headers=H).status_code == 403
    # ค่าถูกบันทึก + มีผลกับทุก role
    assert env.c["viewer"].get("/api/settings").json["current"]["min_black_duration"] == 0.5


def test_disposition_config_admin(env):
    a = env.c["admin"]
    r = a.post("/api/disposition/config", json={"transfer_mode": "copy", "passed_dir": "data/ok2"}, headers=H)
    assert r.status_code == 200 and r.json["transfer_mode"] == "copy"
    assert (env.root / "data" / "ok2").is_dir()
    assert env.c["supervisor"].get("/api/disposition").json["passed_dir"] == "ok2"   # basename เท่านั้น


# ======================================================================= 6) Logs + SSE
@pytest.mark.parametrize("role", ROLES)
def test_sse_and_logs_by_role(env, role):
    env.m.add_log("INFO", "hello-log")
    env.m.add_log("INFO", f"moved → {env.m.passed_dir}/x.mxf")
    c = env.c[role]
    resp = c.get("/api/qc/events?since=0", buffered=False)
    assert resp.status_code == 200 and resp.mimetype == "text/event-stream"
    chunk = next(iter(resp.response))
    resp.close()
    assert (str(env.root) in chunk.decode()) == (role == "admin"), role
    payload = json.loads(chunk.decode().split("data: ", 1)[1])
    has_logs = any(l["message"] == "hello-log" for l in payload["new_logs"])
    assert has_logs == ("logs.view" in ROLE_PERMS[role]), role
    lg = c.get("/api/logs")
    assert lg.status_code == (200 if "logs.view" in ROLE_PERMS[role] else 403)


def test_sse_anon_401(env):
    assert env.c["anon"].get("/api/qc/events").status_code == 401


# ======================================================================= 7) path leak (non-advanced roles)
@needs_ffmpeg
@pytest.mark.parametrize("role", ("supervisor", "operator", "viewer"))
def test_no_server_path_leak(env, media, role):
    name = env.add_media(media, f"leak_{role}.mxf")
    job = env.run_qc("admin", [name])[0]
    rf = os.path.basename(job["report_json"])
    c, secret = env.c[role], str(env.root)
    urls = ["/api/status", "/api/files", "/api/settings", "/api/qc/jobs", f"/api/qc/result?id={job['id']}",
            "/api/reports", f"/api/reports/{rf}", f"/api/file-report?file={name}", "/api/disposition",
            f"/api/task?file={name}", "/api/loop/status", "/api/loop/config", "/api/loop/queue"]
    for u in urls:
        r = c.get(u)
        assert r.status_code == 200, (u, r.status_code)
        assert secret not in r.get_data(as_text=True), (role, u)
    # admin ยังเห็น path ได้
    assert secret in env.c["admin"].get("/api/files").get_data(as_text=True)


# ======================================================================= 8) user / group administration
def test_user_manager_without_admin(env):
    """custom group ที่มี users.manage แต่ไม่ใช่ admin: จัดการผู้ใช้ทั่วไปได้ แต่แตะ admin ไม่ได้"""
    a = env.c["admin"]
    a.post("/api/admin/groups", json={"name": "hr", "permissions": ["users.manage"]}, headers=H)
    hr, hr_u = make_user(env.app, a, "hr@test.com", ["hr"])
    admin_id = env.users["admin"]["id"]
    assert hr.post("/api/admin/users", json={"email": "x@test.com", "name": "Xx", "password": PW,
                                             "groups": ["admin"]}, headers=H).status_code == 403
    r = hr.post("/api/admin/users", json={"email": "y@test.com", "name": "Yy", "password": PW,
                                          "groups": ["operator"]}, headers=H)
    assert r.status_code == 201
    yid = r.json["user"]["id"]
    assert hr.patch(f"/api/admin/users/{admin_id}", json={"name": "Hacked"}, headers=H).status_code == 403
    assert hr.patch(f"/api/admin/users/{yid}", json={"groups": ["admin"]}, headers=H).status_code == 403
    assert hr.delete(f"/api/admin/users/{admin_id}", headers=H).status_code == 403
    assert hr.patch(f"/api/admin/users/{yid}", json={"groups": ["supervisor"], "name": "Yy2"}, headers=H).status_code == 200
    assert hr.patch(f"/api/admin/users/{hr_u['id']}", json={"status": "disabled"}, headers=H).status_code == 400
    assert hr.patch(f"/api/admin/users/{yid}", json={"status": "weird"}, headers=H).status_code == 400
    assert hr.patch(f"/api/admin/users/{yid}", json={"groups": []}, headers=H).status_code == 400
    assert hr.patch(f"/api/admin/users/{yid}", json={"groups": ["no-such-group"]}, headers=H).status_code in (400, 404)
    assert hr.delete(f"/api/admin/users/{hr_u['id']}", headers=H).status_code == 400
    assert hr.delete(f"/api/admin/users/{yid}", headers=H).status_code == 200
    assert hr.get("/api/admin/groups").status_code == 200
    assert hr.post("/api/admin/groups", json={"name": "zz"}, headers=H).status_code == 403
    # privilege escalation via group edit ไม่ได้ (ไม่มี groups.manage)
    hr_gid = next(g["id"] for g in hr.get("/api/admin/groups").json["groups"] if g["name"] == "hr")
    assert hr.patch(f"/api/admin/groups/{hr_gid}", json={"permissions": PERMISSION_CODES}, headers=H).status_code == 403


def test_group_manager_permissions_live(env):
    a = env.c["admin"]
    gs = {g["name"]: g for g in a.get("/api/admin/groups").json["groups"]}
    # ถอด qc.view จาก viewer -> viewer โดน 403 ทันที, คืนสิทธิ์ -> ใช้ได้
    assert a.patch(f"/api/admin/groups/{gs['viewer']['id']}", json={"permissions": ["loop.view"]}, headers=H).status_code == 200
    assert env.c["viewer"].get("/api/files").status_code == 403
    assert a.patch(f"/api/admin/groups/{gs['viewer']['id']}", json={"permissions": ["qc.view", "loop.view"]},
                   headers=H).status_code == 200
    assert env.c["viewer"].get("/api/files").status_code == 200
    assert a.delete(f"/api/admin/groups/{gs['operator']['id']}", headers=H).status_code == 400   # system
    assert a.patch(f"/api/admin/groups/{gs['admin']['id']}", json={"label": "Admins"}, headers=H).status_code == 200


def test_second_admin_and_demotion(env):
    a = env.c["admin"]
    a2, u2 = make_user(env.app, a, "admin2@test.com", ["admin"])
    me = env.users["admin"]
    assert a2.patch(f"/api/admin/users/{me['id']}", json={"groups": ["viewer"]}, headers=H).status_code == 200
    assert env.c["admin"].get("/api/admin/users").status_code == 403         # มีผลทันที
    assert a2.patch(f"/api/admin/users/{u2['id']}", json={"groups": ["viewer"]}, headers=H).status_code == 400


def test_deleted_user_session_invalid(env):
    a = env.c["admin"]
    assert a.delete(f"/api/admin/users/{env.users['operator']['id']}", headers=H).status_code == 200
    assert env.c["operator"].get("/api/files").status_code == 401
    assert env.c["operator"].get("/auth/me").status_code == 401


# ======================================================================= 9) account (ทุก role)
@pytest.mark.parametrize("role", ROLES)
def test_account_password_logout(env, role):
    c, email = env.c[role], env.users[role]["email"]
    assert c.post("/auth/password", json={"current": "wrong-pass1", "new": "Another123"}, headers=H).status_code == 400
    assert c.post("/auth/password", json={"current": PW, "new": "short"}, headers=H).status_code == 400
    assert c.post("/auth/password", json={"current": PW, "new": "Another123"}, headers=H).status_code == 200
    assert c.post("/auth/logout", headers=H).status_code == 200
    assert c.get("/auth/me").status_code == 401
    assert login(c, email).status_code == 401
    assert login(c, email, "Another123").status_code == 200
    assert c.get("/auth/me").json["user"]["email"] == email


@pytest.mark.parametrize("role", ROLES)
def test_alerts_own_only(env, role):
    a = env.c["admin"]
    assert a.post("/api/admin/alerts", json={"title": f"to-{role}", "level": "bogus",
                                             "target": {"type": "users", "value": [env.users[role]["id"]]}},
                  headers=H).json["sent"] == 1
    for r in ROLES:
        al = env.c[r].get("/api/alerts").json["alerts"]
        hit = [x for x in al if x["title"] == f"to-{role}"]
        assert bool(hit) == (r == role), r
        if hit:
            assert hit[0]["level"] == "info"
    # mark read ของคนอื่นไม่ได้
    aid = next(x["id"] for x in env.c[role].get("/api/alerts").json["alerts"] if x["title"] == f"to-{role}")
    other = "viewer" if role != "viewer" else "operator"
    assert env.c[other].post("/api/alerts/read", json={"ids": [aid]}, headers=H).json["marked"] == 0


def test_registration_modes(env):
    s = env.svc.auth
    s.policy["registration"] = "closed"
    assert client(env.app).post("/auth/register", json={"email": "c@test.com", "name": "Cc", "password": PW},
                                headers=H).status_code == 403
    s.policy["registration"] = "open"
    c = client(env.app)
    r = c.post("/auth/register", json={"email": "o@test.com", "name": "Oo", "password": PW}, headers=H)
    assert r.status_code == 201 and r.json["user"]["group_names"] == ["viewer"]
    assert c.get("/api/files").status_code == 200 and c.get("/api/logs").status_code == 403


def test_index_page_by_role(env):
    assert env.c["anon"].get("/").status_code == 302
    for r in ROLES:
        assert env.c[r].get("/").status_code == 200, r
