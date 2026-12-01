"""
Standalone: QC Format · หน้าดาวน์โหลด (สาธารณะ) · Sign in / อัปเดตของแอป Standalone · แอป Standalone ในเครื่อง

รัน:  .venv/bin/python -m pytest tests/test_standalone.py -q
ใช้โฟลเดอร์ชั่วคราวทั้งหมด (ไม่แตะ data/ จริง)
"""
import json
import sys
import time
from pathlib import Path
import threading

import pytest

from test_system_roles import H, PW, ROOT, Env, media, needs_ffmpeg  # noqa: F401

from qcsuite.standalone import STANDALONE_VERSION, qcformat, remote
from qcsuite.standalone import store as sa_store


def _fmt(**over):
    from qcsuite.settings.parameters import QC_KEYS, PARAM_MAP
    s = {k: PARAM_MAP[k].default for k in QC_KEYS}
    s.update(over)
    return qcformat.build(s, {"enabled": True, "on_pass": "full_qc", "rules": []}, source="test")


# ======================================================================= QC Format
def test_format_roundtrip_and_tamper():
    f = _fmt(loudness_target_lufs=-24.0)
    v = qcformat.validate(json.loads(json.dumps(f)))
    assert v["format_version"] == f["format_version"] and v["settings"]["loudness_target_lufs"] == -24.0
    assert not any(k.startswith("error_shot_") for k in v["settings"])
    bad = json.loads(json.dumps(f))
    bad["settings"]["loudness_target_lufs"] = -14.0          # แก้ค่าเอง -> เวอร์ชันไม่ตรง
    with pytest.raises(qcformat.FormatError):
        qcformat.validate(bad)
    with pytest.raises(qcformat.FormatError):
        qcformat.validate({"nope": 1})


def test_adjustments_only_resolution_params():
    f = qcformat.validate(_fmt())
    adj = qcformat.clean_adjustments({"min_black_duration": 0.5, "loudness_target_lufs": -10, "min_silence_duration": "2"})
    assert adj == {"min_black_duration": 0.5, "min_silence_duration": 2.0}
    eff = qcformat.effective(f, {"min_black_duration": 99, "true_peak_max_dbtp": 0})
    assert eff["min_black_duration"] == 10.0                  # clamp ตามช่วงของพารามิเตอร์
    assert eff["true_peak_max_dbtp"] == f["settings"]["true_peak_max_dbtp"]   # ค่าอื่นล็อก


# ======================================================================= Server: download + standalone API
@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    e.dist = tmp_path / "dist"
    e.dist.mkdir()
    e.svc.config.update({"standalone_dist_dir": str(e.dist)}, allow_advanced=True)
    return e


def _put(env, name, data=b"x" * 2048):
    (env.dist / name).write_bytes(data)


def test_download_page_and_list_are_public(env):
    _put(env, "QCSuite-Standalone-4.0.0-macOS-arm64.dmg")
    _put(env, "QCSuite-Standalone-4.1.0-macOS-arm64.dmg")
    _put(env, "QCSuite-Standalone-4.1.0-Windows-x64-Setup.exe")
    _put(env, "secret-notes.txt")
    _put(env, "QCSuite-4.0.0-macOS-arm64.dmg")                 # Desktop App — ไม่ใช่ Standalone
    anon = env.c["anon"]
    assert anon.get("/download").status_code == 200
    d = anon.get("/api/public/downloads").get_json()
    names = {i["name"] for i in d["items"]}
    assert names == {"QCSuite-Standalone-4.0.0-macOS-arm64.dmg", "QCSuite-Standalone-4.1.0-macOS-arm64.dmg",
                     "QCSuite-Standalone-4.1.0-Windows-x64-Setup.exe"}
    assert d["latest"]["macOS-arm64"]["version"] == "4.1.0"
    import hashlib
    assert d["latest"]["macOS-arm64"]["sha256"] == hashlib.sha256(b"x" * 2048).hexdigest()
    r = anon.get("/download/files/QCSuite-Standalone-4.1.0-Windows-x64-Setup.exe")
    assert r.status_code == 200 and r.data == b"x" * 2048 and "attachment" in r.headers["Content-Disposition"]


@pytest.mark.parametrize("name", ["secret-notes.txt", "..%2Fconfig%2Fconfig.yaml", "QCSuite-Standalone-9.0.0-macOS-arm64.dmg"])
def test_download_rejects_other_files(env, name):
    _put(env, "secret-notes.txt")
    assert env.c["anon"].get(f"/download/files/{name}").status_code == 404


def test_download_symlink_outside_folder_rejected(env, tmp_path):
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"secret")
    (env.dist / "QCSuite-Standalone-4.0.0-macOS-x64.dmg").symlink_to(outside)
    assert env.c["anon"].get("/download/files/QCSuite-Standalone-4.0.0-macOS-x64.dmg").status_code == 404


def test_snapshot_version_folders(env):
    """Snapshot/<เวอร์ชัน>/ — ทุกเวอร์ชันแสดง · release.json = วันที่ + สิ่งที่เปลี่ยน · ไฟล์ผิดโฟลเดอร์เวอร์ชันไม่แสดง"""
    for v in ("4.0.0", "4.1.0"):
        (env.dist / v).mkdir()
    (env.dist / "4.0.0" / "QCSuite-Standalone-4.0.0-macOS-arm64.dmg").write_bytes(b"a" * 10)
    (env.dist / "4.1.0" / "QCSuite-Standalone-4.1.0-macOS-arm64.dmg").write_bytes(b"b" * 10)
    (env.dist / "4.1.0" / "release.json").write_text(json.dumps({"built_at": 1700000000, "notes": "แก้ Preview"}))
    (env.dist / "4.1.0" / "QCSuite-Standalone-4.0.0-macOS-x64.dmg").write_bytes(b"c")     # อยู่ผิดเวอร์ชัน
    (env.dist / "4.1.0" / "secret.txt").write_bytes(b"s")
    _put(env, "QCSuite-Standalone-3.9.0-Windows-x64-Setup.exe")                          # แบบเดิม (วางตรงๆ)
    anon = env.c["anon"]
    d = anon.get("/api/public/downloads").get_json()
    by = {i["name"]: i for i in d["items"]}
    assert set(by) == {"QCSuite-Standalone-4.0.0-macOS-arm64.dmg", "QCSuite-Standalone-4.1.0-macOS-arm64.dmg",
                       "QCSuite-Standalone-3.9.0-Windows-x64-Setup.exe"}
    assert by["QCSuite-Standalone-4.1.0-macOS-arm64.dmg"]["notes"] == "แก้ Preview"
    assert by["QCSuite-Standalone-4.1.0-macOS-arm64.dmg"]["modified"] == 1700000000
    assert d["latest"]["macOS-arm64"]["version"] == "4.1.0"
    assert anon.get("/download/files/QCSuite-Standalone-4.0.0-macOS-arm64.dmg").data == b"a" * 10
    assert anon.get("/download/files/QCSuite-Standalone-3.9.0-Windows-x64-Setup.exe").status_code == 200
    assert anon.get("/download/files/QCSuite-Standalone-4.0.0-macOS-x64.dmg").status_code == 404


def test_snapshot_version_dir_symlink_rejected(env, tmp_path):
    out = tmp_path / "elsewhere"
    out.mkdir()
    (out / "QCSuite-Standalone-5.0.0-macOS-arm64.dmg").write_bytes(b"x")
    (env.dist / "5.0.0").symlink_to(out)
    assert env.c["anon"].get("/api/public/downloads").get_json()["items"] == []
    assert env.c["anon"].get("/download/files/QCSuite-Standalone-5.0.0-macOS-arm64.dmg").status_code == 404


def test_publish_into_snapshot_version(env, tmp_path):
    sys.path.insert(0, str(ROOT / "packaging"))
    import build
    inst = tmp_path / "QCSuite-Standalone-4.2.0-macOS-arm64.dmg"
    inst.write_bytes(b"new")
    out = build.publish(inst, env.root, notes="รุ่นทดสอบ")
    assert out == env.dist / "4.2.0" / inst.name and out.read_bytes() == b"new"
    rel = json.loads((env.dist / "4.2.0" / "release.json").read_text())
    assert rel["version"] == "4.2.0" and rel["notes"] == "รุ่นทดสอบ" and rel["built_at"] > 0
    assert not list((env.dist / "4.2.0").glob("*.part"))
    inst.write_bytes(b"newer")
    build.publish(inst, env.root)                                    # ซ้ำ = แทนไฟล์ · notes เดิมยังอยู่
    assert out.read_bytes() == b"newer"
    assert json.loads((env.dist / "4.2.0" / "release.json").read_text())["notes"] == "รุ่นทดสอบ"


def test_download_routes_absent_on_desktop_role(tmp_path, monkeypatch):
    import shutil
    from qcsuite.settings import AppConfig
    from qcsuite.web.app import create_app
    from test_system_roles import ROOT
    monkeypatch.setenv("QC_ROLE", "desktop")
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config" / "config.yaml", tmp_path / "config" / "config.yaml")
    app = create_app(AppConfig(root=tmp_path), db_path=tmp_path / "t.db", start_workers=False)
    assert app.test_client().get("/api/public/downloads").status_code == 404


def _signin(env, who, pw=PW, **extra):
    return env.c["anon"].post("/api/standalone/signin", headers=H, json={
        "email": f"{who}@test.com", "password": pw, "app_version": "4.0.0", "format_version": "", "os": "macOS",
        "arch": "arm64", **extra})


def test_signin_requires_valid_account_and_qc_run(env):
    assert _signin(env, "operator", "wrong").status_code == 401
    r = _signin(env, "viewer")
    assert r.status_code == 403 and "สั่งตรวจ QC" in r.get_json()["error"]
    assert env.c["anon"].post("/api/standalone/signin", json={}).status_code == 400   # ไม่มี X-Requested-With
    r = _signin(env, "operator")
    assert r.status_code == 200
    d = r.get_json()
    assert d["token"] and d["user"]["email"] == "operator@test.com"
    assert d["expires_in"] == 7 * 86400
    assert d["update"]["format_update"] is True and d["update"]["app_update"] is False


def test_update_needs_token_and_reports_new_versions(env):
    _put(env, "QCSuite-Standalone-4.2.0-macOS-arm64.dmg")
    tok = _signin(env, "operator").get_json()["token"]
    anon = env.c["anon"]
    assert anon.get("/api/standalone/update").status_code == 401
    assert anon.get("/api/standalone/update", headers={"Authorization": "Bearer nope"}).status_code == 401
    r = anon.get("/api/standalone/update?app_version=4.0.0&os=macOS&arch=arm64",
                 headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["update"]["app_update"] and d["update"]["app_latest"]["version"] == "4.2.0"
    fmt = qcformat.validate(d["format"])                       # Format จาก Server ตรวจผ่าน
    assert fmt["settings"]["loudness_target_lufs"] == env.svc.config["loudness_target_lufs"]
    # ค่ากลางเปลี่ยน -> เวอร์ชัน format เปลี่ยน
    env.svc.config.update({"loudness_target_lufs": -24.0}, allow_advanced=True)
    d2 = anon.get(f"/api/standalone/update?format_version={fmt['format_version']}",
                  headers={"Authorization": f"Bearer {tok}"}).get_json()
    assert d2["update"]["format_update"] is True and d2["format"]["settings"]["loudness_target_lufs"] == -24.0
    # ระงับบัญชี -> token ใช้ไม่ได้ทันที
    uid = env.users["operator"]["id"]
    assert env.c["admin"].patch(f"/api/admin/users/{uid}", headers=H, json={"status": "disabled"}).status_code == 200
    assert anon.get("/api/standalone/update", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_signin_audited(env):
    _signin(env, "operator")
    _signin(env, "operator", "wrong")
    acts = [a["action"] for a in env.svc.auth.audit_tail(20)]
    assert "standalone.signin" in acts and "standalone.signin_failed" in acts


# ======================================================================= Standalone app (ในเครื่อง)
SA = {"X-Requested-With": "QCSuite"}


@pytest.fixture()
def sa(tmp_path, monkeypatch):
    """แอป Standalone + บันทึกทุกการเรียก remote (ต้องไม่มีก่อน Sign in)"""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "qc_format.json").write_text(json.dumps(_fmt()), encoding="utf-8")
    (bundle / "standalone.json").write_text(json.dumps({"server_url": "https://qc.example.com"}), encoding="utf-8")
    monkeypatch.setattr(sa_store, "BUNDLE", bundle)
    monkeypatch.setattr(sa_store.Store, "_keyring", staticmethod(lambda: None))
    calls = []

    def fake_call(method, url, body=None, token=None):
        calls.append((method, url))
        if url.endswith("/api/standalone/signin"):
            if body["password"] != PW:
                raise remote.RemoteError("อีเมลหรือรหัสผ่านไม่ถูกต้อง", 401)
            return {"token": "T", "expires_in": 3600, "user": {"id": 1, "name": "Op", "email": body["email"]},
                    "update": {"format_update": False, "app_update": False}}
        raise AssertionError(url)
    monkeypatch.setattr(remote, "_call", fake_call)
    from qcsuite.standalone.server import create_app
    st = sa_store.Store(tmp_path / "home")
    st.set_local_settings({"error_shots_dir": str(tmp_path / "shots")})     # ไม่เขียนลง ~/Movies จริง
    app = create_app(st)
    app.calls = calls
    app.store = st
    return app


def test_core_features_need_no_signin_and_no_network(sa):
    c = sa.test_client()
    s = c.get("/api/state", headers=SA).get_json()
    assert s["signed_in"] is False and s["server_url"] == "https://qc.example.com"
    assert s["format"]["origin"] == "bundle"
    assert c.get("/api/format", headers=SA).status_code == 200
    assert c.post("/api/adjustments", headers=SA, json={"values": {"min_black_duration": 1}}).status_code == 200
    assert c.get("/api/reports", headers=SA).status_code == 200
    # ตรวจไฟล์ไม่ต้อง Sign in (ไฟล์ไม่มีจริง -> 400 เพราะไม่พบไฟล์ ไม่ใช่ 401)
    assert c.post("/api/check", headers=SA, json={"paths": ["/tmp/none.mxf"]}).status_code == 400
    # บริการที่ต้องติดต่อ Server = sub-access ต้อง Sign in
    r = c.post("/api/update/check", headers=SA)
    assert r.status_code == 401 and r.get_json()["code"] == "auth_required"
    assert c.post("/api/update/format", headers=SA).status_code == 401
    assert c.post("/api/update/app", headers=SA).status_code == 401
    assert c.get("/").status_code == 200
    assert sa.calls == []                                       # ไม่มี request ออกนอกเครื่องเลย


def test_local_api_guards(sa):
    c = sa.test_client()
    assert c.get("/api/state").status_code == 400               # ไม่มี X-Requested-With
    assert c.get("/api/state", headers={**SA, "Host": "evil.example:8775"}).status_code == 403   # DNS rebinding


def test_signin_then_signout(sa):
    c = sa.test_client()
    r = c.post("/api/signin", headers=SA, json={"email": "op@test.com", "password": "bad"})
    assert r.status_code == 401 and c.get("/api/state", headers=SA).get_json()["signed_in"] is False
    r = c.post("/api/signin", headers=SA, json={"email": "op@test.com", "password": PW})
    assert r.status_code == 200 and r.get_json()["signed_in"] is True
    assert sa.calls == [("POST", "https://qc.example.com/api/standalone/signin")] * 2
    assert (sa.store.root / "token").stat().st_mode & 0o077 == 0     # token ไม่มี keychain = ไฟล์สิทธิ์ 600
    s = c.post("/api/signout", headers=SA).get_json()
    assert s["signed_in"] is False and s["last_email"] == "op@test.com"
    assert len(sa.calls) == 2                                   # Sign out ไม่ติดต่อ Server


@needs_ffmpeg
def test_signed_in_check_records_user_and_signout_keeps_jobs(sa, media, tmp_path):
    import shutil
    c = sa.test_client()
    c.post("/api/signin", headers=SA, json={"email": "op@test.com", "password": PW})
    f = tmp_path / "bad.mxf"
    shutil.copy(media / "bad.mxf", f)
    jid = c.post("/api/check", headers=SA, json={"paths": [str(f)]}).get_json()["jobs"][0]["id"]
    c.post("/api/signout", headers=SA)                          # ไม่ยกเลิกงานที่กำลังตรวจ
    j = _wait(c, jid)
    assert j["status"] == "completed"
    assert c.get(f"/api/reports/{j['report']}", headers=SA).get_json()["standalone"]["user"] == "op@test.com"


def test_signin_rejects_bad_url(sa):
    r = sa.test_client().post("/api/signin", headers=SA, json={"server_url": "ftp://x", "email": "a@b.c", "password": PW})
    assert r.status_code == 400 and sa.calls == []


def test_adjust_only_resolution(sa):
    c = sa.test_client()
    f = c.post("/api/adjustments", headers=SA, json={"values": {"min_black_duration": 1.0,
                                                                 "loudness_target_lufs": -10}}).get_json()
    adj = {a["key"]: a for a in f["adjustable"]}
    assert adj["min_black_duration"]["value"] == 1.0 and adj["min_black_duration"]["adjusted"]
    target = next(s for s in f["settings"] if s["key"] == "loudness_target_lufs")
    assert target["value"] == -23.0                             # ค่าอื่นแก้ไม่ได้
    assert json.loads((sa.store.root / "adjustments.json").read_text()) == {"min_black_duration": 1.0}


def test_tampered_update_not_applied(sa):
    st = sa.store
    good = st.qc_format()["format_version"]
    bad = _fmt(loudness_target_lufs=-30.0)
    bad["settings"]["true_peak_max_dbtp"] = 0.0
    with pytest.raises(qcformat.FormatError):
        st.apply_format(bad)
    assert st.qc_format()["format_version"] == good
    new = _fmt(loudness_target_lufs=-24.0)
    assert st.apply_format(new)["origin"] == "update"
    assert sa_store.Store(st.root).qc_format()["settings"]["loudness_target_lufs"] == -24.0


def _wait(c, jid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}", headers=SA).get_json()
        if j["status"] in ("completed", "error", "cancelled"):
            return j
        time.sleep(0.2)
    raise AssertionError("job did not finish")


@needs_ffmpeg
def test_check_files_alert_without_moving(sa, media, tmp_path):
    import shutil
    c = sa.test_client()                                        # ไม่ Sign in — ฟีเจอร์หลักทำงานปกติ
    bad, good = tmp_path / "bad.mxf", tmp_path / "good.mxf"
    shutil.copy(media / "bad.mxf", bad)
    shutil.copy(media / "good.mxf", good)
    r = c.post("/api/check", headers=SA, json={"paths": [str(bad), str(good), str(tmp_path / "x.txt")]}).get_json()
    assert len(r["jobs"]) == 2 and r["rejected"] == [str(tmp_path / "x.txt")]
    jb, jg = (_wait(c, j["id"]) for j in r["jobs"])
    assert jb["status"] == "completed" and jb["result_status"] == "nonconform" and jb["fail_count"] >= 1
    rep = c.get(f"/api/reports/{jb['report']}", headers=SA).get_json()["standalone"]
    keys = {a["key"] for a in rep["alerts"] if a["level"] == "fail"}
    assert "black" in keys
    assert any(e["key"] == "black" and e["start"] == 0 for e in rep["events"])
    assert "verdict" not in json.dumps(rep)                     # ผลแบบ Standalone ไม่มีคำว่า Pass/Fail
    assert jg["status"] == "completed"
    assert bad.exists() and good.exists()                       # ไม่ย้าย / พักไฟล์
    hist = c.get("/api/reports", headers=SA).get_json()["reports"]
    assert {h["filename"] for h in hist} == {"bad.mxf", "good.mxf"}
    assert sa.calls == []                                       # ตรวจไฟล์ไม่ติดต่อ Server เลย
    assert c.get("/api/state", headers=SA).get_json()["signed_in"] is False


@needs_ffmpeg
def test_adjusted_resolution_changes_result(sa, media, tmp_path):
    import shutil
    c = sa.test_client()
    f = tmp_path / "bad.mxf"
    shutil.copy(media / "bad.mxf", f)
    c.post("/api/adjustments", headers=SA, json={"values": {"min_black_duration": 5.0}})   # จอดำ 3 s < 5 s
    j = _wait(c, c.post("/api/check", headers=SA, json={"paths": [str(f)]}).get_json()["jobs"][0]["id"])
    rep = c.get(f"/api/reports/{j['report']}", headers=SA).get_json()["standalone"]
    assert "black" not in {a["key"] for a in rep["alerts"]}
    assert rep["adjusted"] == ["min_black_duration"]


# ======================================================================= End-to-end: แอป Standalone <-> Server หลักจริง (HTTP)
def test_standalone_against_real_server(env, tmp_path, monkeypatch):
    from werkzeug.serving import make_server
    from qcsuite.standalone.server import create_app as sa_app
    _put(env, f"QCSuite-Standalone-{'.'.join(str(int(x) + (1 if i == 0 else 0)) for i, x in enumerate(STANDALONE_VERSION.split('.')))}-macOS-arm64.dmg",
         b"installer-bytes")
    monkeypatch.setattr(remote, "client_platform", lambda: {"os": "macOS", "arch": "arm64"})
    srv = make_server("127.0.0.1", 0, env.app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        bundle = tmp_path / "bundle2"
        bundle.mkdir()
        (bundle / "qc_format.json").write_text(json.dumps(_fmt(loudness_target_lufs=-24.0)), encoding="utf-8")
        monkeypatch.setattr(sa_store, "BUNDLE", bundle)
        monkeypatch.setattr(sa_store.Store, "_keyring", staticmethod(lambda: None))
        st = sa_store.Store(tmp_path / "sa-home")
        c = sa_app(st).test_client()
        assert c.post("/api/signin", headers=SA, json={"server_url": url, "email": "viewer@test.com",
                                                       "password": PW}).status_code == 403
        s = c.post("/api/signin", headers=SA, json={"server_url": url, "email": "operator@test.com",
                                                    "password": PW}).get_json()
        assert s["signed_in"] and s["update"]["format_update"] and s["update"]["app_update"]
        assert c.post("/api/update/format", headers=SA).status_code == 409        # ต้องตรวจหาอัปเดตก่อน
        assert c.post("/api/update/check", headers=SA).status_code == 200
        f = c.post("/api/update/format", headers=SA).get_json()
        assert f["format"]["origin"] == "update"
        assert st.qc_format()["settings"]["loudness_target_lufs"] == env.svc.config["loudness_target_lufs"]
        # ดาวน์โหลดตัวติดตั้ง (ตรวจ SHA-256) — ไม่เปิดไฟล์จริงในเทสต์
        item = s["update"]["app_latest"]
        p = remote.download(url, item, tmp_path / "dl")
        assert p.read_bytes() == b"installer-bytes"
        with pytest.raises(remote.RemoteError):
            remote.download(url, dict(item, sha256="0" * 64), tmp_path / "dl2")
        assert not list((tmp_path / "dl2").glob("*"))
    finally:
        srv.shutdown()


# ======================================================================= Standalone: Error Shot (ในเครื่อง)










# ======================================================================= Standalone: ปิดแล้วเปิดโปรแกรมใหม่ ข้อมูลไม่หาย
def _reopen(sa):
    from qcsuite.standalone.server import create_app
    return create_app(sa_store.Store(sa.store.root)).test_client()




def test_unfinished_jobs_marked_interrupted_and_retry(sa, tmp_path):
    f = tmp_path / "clip.mxf"
    f.write_bytes(b"not really video")
    (sa.store.root / "jobs.json").write_text(json.dumps([
        {"id": "aaa", "path": str(f), "filename": "clip.mxf", "status": "running", "progress": {"stage": "Decoding", "progress": 40}},
        {"id": "bbb", "path": str(tmp_path / "gone.mxf"), "filename": "gone.mxf", "status": "queued"}]))
    c = _reopen(sa)
    jobs = {x["id"]: x for x in c.get("/api/jobs", headers=SA).get_json()["jobs"]}
    assert jobs["aaa"]["status"] == jobs["bbb"]["status"] == "cancelled" and jobs["aaa"]["interrupted"]
    assert "ปิดโปรแกรม" in jobs["aaa"]["progress"]["stage"]
    r = c.post("/api/jobs/aaa/retry", headers=SA)
    assert r.status_code == 200 and r.get_json()["job"]["path"] == str(f)
    assert c.post("/api/jobs/bbb/retry", headers=SA).status_code == 409   # ไฟล์ต้นฉบับหาย


def test_first_run_lists_existing_reports(sa):
    sa.store.save_report("20260101-000000_x_old.json", {"standalone": {"filename": "old.mxf", "path": "/x/old.mxf",
                                                                        "status": "conform", "alerts": [], "finished_at": 1.0}})
    (sa.store.root / "jobs.json").unlink(missing_ok=True)       # เวอร์ชันก่อนหน้าไม่มี jobs.json
    jobs = _reopen(sa).get("/api/jobs", headers=SA).get_json()["jobs"]
    assert [(x["filename"], x["result_status"], x["report"]) for x in jobs] == [("old.mxf", "conform", "20260101-000000_x_old.json")]


# ======================================================================= Standalone: ตรวจอะไรบ้าง (scope)
from qcsuite.engine import scope as sc  # noqa: E402


def test_scope_parse_and_clean():
    assert sc.parse_tracks("all") == sc.parse_tracks("") == "all"
    assert sc.parse_tracks("1, 3") == [1, 3] == sc.parse_tracks([3, 1, 3])
    assert sc.parse_tracks("A1-A4, 7") == [1, 2, 3, 4, 7]
    for bad in ("x", "0", "4-2", "1-99"):
        with pytest.raises(sc.ScopeError):
            sc.parse_tracks(bad)
    assert sc.clean(None) == sc.DEFAULT and sc.is_full(sc.clean({}))
    with pytest.raises(sc.ScopeError):
        sc.clean({"video": False, "audio": False, "metadata": False})
    with pytest.raises(sc.ScopeError):
        sc.clean({"audio": True, "audio_checks": []})
    assert sc.clean({"audio": False, "audio_checks": []})["audio"] is False
    assert sc.describe(sc.DEFAULT) == "ภาพ · เสียง ทุก Track · Metadata"      # ต้องตรงกับ FULL_TEXT ใน standalone.js
    assert sc.describe(sc.clean({"video": False, "audio_tracks": "1,2", "audio_checks": ["loudness"], "metadata": False})) \
        == "เสียง A1, A2 (Loudness / True Peak)"


def test_scope_apply_rules():
    f = qcformat.validate(_fmt())
    s, r, kinds, decode = sc.apply(f["settings"], f["metadata_rules"],
                                   sc.clean({"video": False, "audio_checks": ["loudness"], "metadata": False}))
    assert s["rule_black"] == s["rule_silence"] == s["rule_phase_inverted"] == s["rule_metadata"] == "ignore"
    assert s["rule_loudness"] == f["settings"]["rule_loudness"]               # หัวข้อที่ยังตรวจ = ตาม QC Format
    assert r["enabled"] is False and s["phase_check_enabled"] is False and s["_scope_video"] is False
    assert "BLACK" not in kinds and "SILENCE" not in kinds and "TOO_LOUD" in kinds and decode
    assert sc.apply(f["settings"], {}, sc.clean({"video": False, "audio": False}))[3] is False


@pytest.fixture(scope="module")
def two_track(tmp_path_factory):
    """ภาพ 4 s (จอดำ 2 s แรก) · A1 = tone · A2 = เงียบทั้งเส้น (mono track แยก stream)"""
    import subprocess
    from test_system_roles import FFMPEG
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    p = tmp_path_factory.mktemp("tt") / "two_track.mxf"
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=black:s=320x180:r=25:d=2", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=2",
                    "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=4,volume=0.8",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=4",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                    "-map", "[v]", "-map", "2:a", "-map", "3:a",
                    "-c:v", "mpeg2video", "-b:v", "2M", "-c:a", "pcm_s16le", "-ar", "48000", "-f", "mxf", str(p)],
                   check=True, capture_output=True)
    return p


def _run(path, scope):
    from qcsuite.standalone import checker
    f = qcformat.validate(_fmt())
    r = checker.run_pipeline(str(path), qcformat.effective(f, {}), f["metadata_rules"], scope=sc.clean(scope))
    return r, checker.outcome(r)


@needs_ffmpeg
def test_scope_tracks_decode_only_selected(two_track):
    r, o = _run(two_track, {})
    assert [t["label"] for t in r["audio_tracks_stats"]] == ["A1", "A2"]
    assert "silent_track" in {a["key"] for a in o["alerts"]} and r["black_periods"]
    r, o = _run(two_track, {"audio_tracks": [2]})
    assert [t["label"] for t in r["audio_tracks_stats"]] == ["A2"]               # ชื่อจริงในไฟล์ ไม่ใช่ A1
    assert "silent_track" in {a["key"] for a in o["alerts"]}
    r, o = _run(two_track, {"audio_tracks": [1]})
    assert [t["label"] for t in r["audio_tracks_stats"]] == ["A1"]
    assert not {"silent_track", "track_mismatch"} & {a["key"] for a in o["alerts"]}
    assert r["audio_track_alert"] is None                                          # นับ layout จากทั้งไฟล์


@needs_ffmpeg
def test_scope_video_off_and_audio_off(two_track):
    r, o = _run(two_track, {"video": False})
    assert r["qc_mode"] == "full" and r["black_periods"] == [] and r["metadata"]["total_frames"] == 0
    assert "black" not in {a["key"] for a in o["alerts"]} and r["audio_tracks_stats"]
    r, o = _run(two_track, {"audio": False})
    assert r["audio_tracks_stats"] == [] and r["black_periods"]
    assert {a["key"] for a in o["alerts"]} == {"black"}
    r, o = _run(two_track, {"video": False, "audio": False})
    assert r["qc_mode"] == "metadata_only"




# ======================================================================= Standalone: เลือกฟังทีละ channel ใน Preview
def _probe_clip(path):
    import subprocess
    from qcsuite.engine.binaries import ffmpeg, ffprobe
    info = json.loads(subprocess.run([ffprobe(), "-v", "error", "-show_entries", "stream=codec_type,codec_name,channels:format=duration",
                                      "-of", "json", str(path)], capture_output=True, text=True).stdout)
    vol = subprocess.run([ffmpeg(), "-nostdin", "-i", str(path), "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    mx = float(vol.split("max_volume:")[1].split("dB")[0]) if "max_volume:" in vol else -999
    return info, mx


@needs_ffmpeg
def test_audio_options_labels(two_track):
    from qcsuite.engine import error_shots as es
    assert [(o["ch"], o["label"]) for o in es.audio_options(str(two_track))] == [(1, "A1"), (2, "A2")]
    assert es.preview_label([1, 1]) == "A1 / A2" and es.preview_label([8]) == "A1 Ch1 / A1 Ch2"
    assert es.preview_label([1]) == "A1" and es.preview_label([]) == "ไม่มีเสียง"




# ======================================================================= Standalone: Export Error Shot (เลือกเอง) + Preview ทั้งไฟล์
def test_local_settings_default_folder_and_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(sa_store.Store, "_keyring", staticmethod(lambda: None))
    st = sa_store.Store(tmp_path / "h")
    d = st.local_settings()
    assert d["error_shots_dir"] == str(sa_store.default_shots_dir()) == d["error_shots_dir_default"]
    assert sa_store.default_shots_dir().parent.name in ("Movies", "Videos")
    assert "error_shot_enabled" not in d and d["error_shot_pre_roll"] == 2.0      # ไม่มีการตัดอัตโนมัติแล้ว
    with pytest.raises(ValueError):
        st.set_local_settings({"error_shots_dir": "relative/shots"})
    f = tmp_path / "afile"
    f.write_text("x")
    with pytest.raises(ValueError):
        st.set_local_settings({"error_shots_dir": str(f)})
    d = st.set_local_settings({"error_shots_dir": str(tmp_path / "new" / "shots"), "error_shot_pre_roll": 99})
    assert d["error_shots_dir"] == str(tmp_path / "new" / "shots") and (tmp_path / "new" / "shots").is_dir()
    assert d["error_shot_pre_roll"] == 60.0
    assert st.set_local_settings({"error_shots_dir": ""})["error_shots_dir"] == str(sa_store.default_shots_dir())


def test_local_settings_api(sa, tmp_path):
    c = sa.test_client()
    assert c.post("/api/local-settings", headers=SA, json={"error_shots_dir": "x/y"}).status_code == 400
    d = c.post("/api/local-settings", headers=SA, json={"error_shot_post_roll": 4}).get_json()
    assert d["error_shot_post_roll"] == 4.0 and d["error_shots_dir"] == str(tmp_path / "shots")
    assert sa.calls == []


@needs_ffmpeg
def test_no_auto_cut_segments_and_manual_export(sa, media, tmp_path):
    import shutil
    c = sa.test_client()
    f = tmp_path / "bad.mxf"
    shutil.copy(media / "bad.mxf", f)
    j = _wait(c, c.post("/api/check", headers=SA, json={"paths": [str(f)]}).get_json()["jobs"][0]["id"])
    rep = j["report"]
    assert not (tmp_path / "shots").exists() or not list((tmp_path / "shots").rglob("*.mp4"))   # ไม่ตัดอัตโนมัติ
    d = c.get(f"/api/reports/{rep}/segments", headers=SA).get_json()
    assert d["pre"] == 2.0 and d["source_ok"] and d["folder"] == str(tmp_path / "shots" / "bad")
    segs = d["segments"]
    assert segs and "BLACK" in segs[0]["kinds"] and segs[0]["clip_start"] == 0 and not segs[0]["exported"]
    assert all(i["where"] is None for i in segs[0]["incidents"] if i["kind"] == "BLACK")   # จอดำ = ภาพ
    d0 = c.get(f"/api/reports/{rep}/segments?pre=0&post=0", headers=SA).get_json()["segments"]
    assert d0[0]["clip_end"] < segs[0]["clip_end"]                      # ก่อน/หลังเปลี่ยนช่วง
    assert c.post(f"/api/reports/{rep}/export", headers=SA, json={"indexes": []}).status_code == 400
    r = c.post(f"/api/reports/{rep}/export", headers=SA, json={"indexes": [segs[0]["index"]], "pre": 2, "post": 2}).get_json()
    assert len(r["exported"]) == 1 and not r["failed"] and r["folder"] == str(tmp_path / "shots" / "bad")
    out = Path(r["exported"][0]["path"])
    assert out.is_file() and out.suffix == ".mp4" and out.parent == tmp_path / "shots" / "bad"
    again = c.get(f"/api/reports/{rep}/segments", headers=SA).get_json()["segments"]
    assert again[0]["exported"]["path"] == str(out)
    # เปิดโปรแกรมใหม่ — ยังรู้ว่า export แล้ว
    assert _reopen(sa).get(f"/api/reports/{rep}/segments", headers=SA).get_json()["segments"][0]["exported"]
    assert f.exists() and sa.calls == []
    f.unlink()
    assert c.post(f"/api/reports/{rep}/export", headers=SA, json={"indexes": [1]}).status_code == 409


def _wait_preview(c, rep, timeout=120):
    t0 = time.time()
    st = c.post(f"/api/reports/{rep}/preview", headers=SA).get_json()
    while st["state"] in ("queued", "running") and time.time() - t0 < timeout:
        time.sleep(0.2)
        st = c.get(f"/api/reports/{rep}/preview", headers=SA).get_json()
    return st


@needs_ffmpeg
def test_full_preview_and_listen_per_channel(sa, two_track, tmp_path):
    import shutil
    c = sa.test_client()
    f = tmp_path / "two_track.mxf"
    shutil.copy(two_track, f)
    j = _wait(c, c.post("/api/check", headers=SA, json={"paths": [str(f)]}).get_json()["jobs"][0]["id"])
    rep = j["report"]
    st = _wait_preview(c, rep)
    assert st["state"] == "done" and st["url"].startswith(f"/preview/{rep}")
    m = c.get(st["url"])
    assert m.status_code == 200 and m.mimetype == "video/mp4"
    proxy = sa.store.root / "previews" / Path(rep).stem / "proxy.mp4"
    info, _ = _probe_clip(proxy)
    assert abs(float(info["format"]["duration"]) - 4.0) < 0.2           # ทั้งไฟล์ (ไม่ใช่แค่ช่วงปัญหา)
    assert {s["codec_name"] for s in info["streams"]} >= {"h264", "aac"}
    assert c.get(f"/preview/{rep}", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    # ครั้งที่สอง = ใช้ของเดิม
    mt = proxy.stat().st_mtime
    assert c.post(f"/api/reports/{rep}/preview", headers=SA).get_json()["state"] == "done" and proxy.stat().st_mtime == mt
    ao = c.get(f"/api/reports/{rep}/audio-options", headers=SA).get_json()
    assert [o["label"] for o in ao["options"]] == ["A1", "A2"] and ao["default_label"] == "A1 / A2"
    levels = {}
    for ch in (1, 2):
        r = c.post(f"/api/reports/{rep}/preview/audio", headers=SA, json={"ch": ch})
        assert r.status_code == 200, r.get_json()
        assert c.get(r.get_json()["url"]).status_code == 200
        info, levels[ch] = _probe_clip(proxy.parent / f"ch{ch}.mp4")
        assert abs(float(info["format"]["duration"]) - 4.0) < 0.2
    assert levels[1] > -30 and levels[2] < -60                           # ได้ยินเฉพาะ channel ที่เลือก
    assert c.post(f"/api/reports/{rep}/preview/audio", headers=SA, json={"ch": 9}).status_code == 500
    assert c.get(f"/preview/{rep}?audio=7").status_code == 404
    # ไฟล์ต้นฉบับเปลี่ยน -> Preview สร้างใหม่
    time.sleep(0.05)
    f.touch()
    assert c.get(f"/api/reports/{rep}/preview", headers=SA).get_json()["state"] == "none"
    assert _wait_preview(c, rep)["state"] == "done" and not (proxy.parent / "ch1.mp4").exists()
    f.unlink()
    assert c.post(f"/api/reports/{rep}/preview/audio", headers=SA, json={"ch": 2}).status_code == 409
    assert sa.calls == []


def test_preview_missing_source(sa):
    sa.store.save_report("20260101-000000_y_gone.json", {"standalone": {"filename": "gone.mxf", "path": "/nope/gone.mxf"},
                                                          "qc_mode": "full", "metadata": {"duration": 5}})
    st = sa.test_client().post("/api/reports/20260101-000000_y_gone.json/preview", headers=SA).get_json()
    assert st["state"] == "none" and "ไม่พบไฟล์ต้นฉบับ" in st["error"]


@needs_ffmpeg
def test_jobs_and_results_survive_restart(sa, media, tmp_path):
    import shutil
    c = sa.test_client()
    f = tmp_path / "bad.mxf"
    shutil.copy(media / "bad.mxf", f)
    j = _wait(c, c.post("/api/check", headers=SA, json={"paths": [str(f)]}).get_json()["jobs"][0]["id"])
    c.post("/api/adjustments", headers=SA, json={"values": {"min_black_duration": 1.0}})
    c.post("/api/local-settings", headers=SA, json={"error_shot_pre_roll": 3})
    assert _wait_preview(c, j["report"])["state"] == "done"
    c2 = _reopen(sa)                                            # เปิดโปรแกรมใหม่
    jobs = c2.get("/api/jobs", headers=SA).get_json()["jobs"]
    assert [x["id"] for x in jobs] == [j["id"]]
    k = jobs[0]
    assert k["status"] == "completed" and k["result_status"] == "nonconform" and k["report"] == j["report"]
    assert c2.get(f"/api/reports/{k['report']}/preview", headers=SA).get_json()["state"] == "done"   # Preview ไม่ต้องสร้างใหม่
    assert c2.get(f"/api/reports/{k['report']}/segments", headers=SA).get_json()["pre"] == 3.0
    assert {a["key"]: a["value"] for a in c2.get("/api/format", headers=SA).get_json()["adjustable"]}["min_black_duration"] == 1.0
    c2.post("/api/jobs/clear", headers=SA)
    c3 = _reopen(sa)
    assert c3.get("/api/jobs", headers=SA).get_json()["jobs"] == []
    assert len(c3.get("/api/reports", headers=SA).get_json()["reports"]) == 1


@needs_ffmpeg
def test_scope_api_persists_and_limits_segments(sa, media, tmp_path):
    import shutil
    c = sa.test_client()
    assert c.post("/api/scope", headers=SA, json={"video": False, "audio": False, "metadata": False}).status_code == 400
    assert c.post("/api/scope", headers=SA, json={"audio_tracks": "zz"}).status_code == 400
    d = c.post("/api/scope", headers=SA, json={"video": False}).get_json()
    assert d["scope"]["video"] is False and d["text"] == "เสียง ทุก Track · Metadata"
    assert _reopen(sa).get("/api/scope", headers=SA).get_json()["scope"]["video"] is False
    f = tmp_path / "bad.mxf"
    shutil.copy(media / "bad.mxf", f)
    j = _wait(c, c.post("/api/check", headers=SA, json={"paths": [str(f)]}).get_json()["jobs"][0]["id"])
    assert j["scope_text"] == "เสียง ทุก Track · Metadata"
    sa_ = c.get(f"/api/reports/{j['report']}", headers=SA).get_json()["standalone"]
    assert sa_["partial"] and "black" not in {a["key"] for a in sa_["alerts"]}
    kinds = {k for x in c.get(f"/api/reports/{j['report']}/segments", headers=SA).get_json()["segments"] for k in x["kinds"]}
    assert "BLACK" not in kinds                                        # หัวข้อที่ไม่ตรวจไม่มีในรายการ Error Shot
    j2 = _wait(c, c.post("/api/check", headers=SA, json={"paths": [str(f)], "scope": {}}).get_json()["jobs"][0]["id"])
    assert j2["scope_text"] == sc.describe(sc.DEFAULT)
    assert c.get("/api/scope", headers=SA).get_json()["scope"]["video"] is False
    j3 = c.post(f"/api/jobs/{j['id']}/retry", headers=SA).get_json()["job"]
    assert j3["scope_text"] == "เสียง ทุก Track · Metadata"


# ======================================================================= Standalone: ลากโฟลเดอร์มาวาง + คิวหลายไฟล์ (ไฟล์เล็กก่อน / พร้อมกัน)
def test_expand_dropped_folder(tmp_path):
    from qcsuite.standalone.server import expand_paths
    d = tmp_path / "drop"
    (d / "sub").mkdir(parents=True)
    (d / ".hidden").mkdir()
    for p in ("b.mxf", "a.MP4", "notes.txt", ".x.mxf", "sub/c.mov", ".hidden/d.mxf"):
        (d / p).write_bytes(b"x")
    single = tmp_path / "one.mxf"
    single.write_bytes(b"x")
    assert expand_paths([str(d), str(single), str(single)]) == [str(d / "a.MP4"), str(d / "b.mxf"), str(d / "sub" / "c.mov"), str(single)]


@pytest.fixture()
def fake_pipeline(monkeypatch):
    """แทนการตรวจจริงด้วยงานปลอม (เร็ว) — บันทึกลำดับที่เริ่ม และจำนวนที่ตรวจพร้อมกันสูงสุด"""
    from qcsuite.standalone import checker
    rec = {"order": [], "running": 0, "max": 0, "threads": [], "lock": threading.Lock(), "delay": 0.3}

    def fake(path, settings, rules, progress=None, log_cb=None, cancel=None, scope=None, decode_threads=None):
        with rec["lock"]:
            rec["order"].append(Path(path).name)
            rec["threads"].append(decode_threads)
            rec["running"] += 1
            rec["max"] = max(rec["max"], rec["running"])
        time.sleep(rec["delay"])
        with rec["lock"]:
            rec["running"] -= 1
        return {"summary_status": {"verdict": "PASSED"}, "qc_mode": "full", "settings_used": settings}
    monkeypatch.setattr(checker, "run_pipeline", fake)
    return rec


def _files(tmp_path, sizes):
    out = []
    for name, n in sizes:
        p = tmp_path / name
        p.write_bytes(b"\0" * n)
        out.append(str(p))
    return out


def _wait_all(c, n, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        jobs = c.get("/api/jobs", headers=SA).get_json()["jobs"]
        if len(jobs) >= n and all(j["status"] in ("completed", "error", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.05)
    raise AssertionError("queue did not finish")


def test_queue_smallest_first(sa, fake_pipeline, tmp_path):
    c = sa.test_client()
    c.post("/api/local-settings", headers=SA, json={"queue_workers": 1, "queue_order": "size_asc"})
    paths = _files(tmp_path, [("big.mxf", 9000), ("mid.mxf", 5000), ("small.mxf", 100)])
    jobs = c.post("/api/check", headers=SA, json={"paths": paths}).get_json()["jobs"]
    assert [j["size"] for j in jobs] == [9000, 5000, 100]
    _wait_all(c, 3)
    assert fake_pipeline["order"] == ["small.mxf", "mid.mxf", "big.mxf"] and fake_pipeline["max"] == 1


def test_queue_small_file_jumps_ahead_and_added_order(sa, fake_pipeline, tmp_path):
    c = sa.test_client()
    c.post("/api/local-settings", headers=SA, json={"queue_workers": 1})
    a, b = _files(tmp_path, [("a.mxf", 8000), ("b.mxf", 7000)])
    c.post("/api/check", headers=SA, json={"paths": [a, b]})
    time.sleep(0.1)                                                     # b (เล็กกว่า) กำลังตรวจ · a รอคิว
    (tiny,) = _files(tmp_path, [("tiny.mxf", 10)])
    c.post("/api/check", headers=SA, json={"paths": [tiny]})            # เพิ่มทีหลังแต่เล็กสุด -> แซง a
    _wait_all(c, 3)
    assert fake_pipeline["order"] == ["b.mxf", "tiny.mxf", "a.mxf"]
    fake_pipeline["order"].clear()
    c.post("/api/jobs/clear", headers=SA)
    c.post("/api/local-settings", headers=SA, json={"queue_order": "added"})
    c.post("/api/check", headers=SA, json={"paths": [a, b, tiny]})
    _wait_all(c, 3)
    assert fake_pipeline["order"] == ["a.mxf", "b.mxf", "tiny.mxf"]


def test_queue_parallel_workers(sa, fake_pipeline, tmp_path):
    import os
    c = sa.test_client()
    assert c.post("/api/local-settings", headers=SA, json={"queue_workers": 9}).status_code == 400
    assert c.post("/api/local-settings", headers=SA, json={"queue_order": "random"}).status_code == 400
    d = c.post("/api/local-settings", headers=SA, json={"queue_workers": 3}).get_json()
    assert d["queue_workers"] == 3 and 1 <= d["queue_workers_auto"] <= 3
    paths = _files(tmp_path, [(f"f{i}.mxf", 100 * (i + 1)) for i in range(6)])
    c.post("/api/check", headers=SA, json={"paths": paths})
    _wait_all(c, 6)
    assert fake_pipeline["max"] == 3
    order = fake_pipeline["order"]                                         # 3 thread บันทึกเวลาเริ่มสลับกันได้
    assert set(order[:3]) == {"f0.mxf", "f1.mxf", "f2.mxf"} and set(order[3:]) == {"f3.mxf", "f4.mxf", "f5.mxf"}
    cpu = os.cpu_count() or 4
    assert all(t >= 2 for t in fake_pipeline["threads"]) and min(fake_pipeline["threads"]) <= max(2, cpu // 2)
    # ลดเหลือ 1 -> ตรวจทีละไฟล์
    fake_pipeline.update(max=0)
    c.post("/api/jobs/clear", headers=SA)
    c.post("/api/local-settings", headers=SA, json={"queue_workers": 1})
    c.post("/api/check", headers=SA, json={"paths": paths[:4]})
    _wait_all(c, 4)
    assert fake_pipeline["max"] == 1


def test_queue_settings_survive_restart(sa):
    sa.test_client().post("/api/local-settings", headers=SA, json={"queue_workers": 2, "queue_order": "added"})
    d = _reopen(sa).get("/api/local-settings", headers=SA).get_json()
    assert d["queue_workers"] == 2 and d["queue_order"] == "added"


# ======================================================================= Standalone: Workspace (ชุดงาน + โฟลเดอร์ที่ปักหมุด)
def _ws(c):
    return c.get("/api/workspaces", headers=SA).get_json()


def test_workspace_crud_and_validation(sa, tmp_path):
    c = sa.test_client()
    d = _ws(c)
    assert [w["name"] for w in d["workspaces"]] == ["ทั่วไป"] and d["current"] == "default"
    assert c.post("/api/workspaces", headers=SA, json={"name": "  "}).status_code == 400
    d = c.post("/api/workspaces", headers=SA, json={"name": "ละคร  Ep.1"}).get_json()
    w = next(x for x in d["workspaces"] if x["current"])
    assert w["name"] == "ละคร Ep.1" and d["current"] == w["id"]               # สร้างแล้วสลับไปทันที
    assert c.post("/api/workspaces", headers=SA, json={"name": "ละคร ep.1"}).status_code == 400   # ชื่อซ้ำ
    assert c.patch(f"/api/workspaces/{w['id']}", headers=SA, json={"folders": ["relative/x"]}).status_code == 400
    assert c.patch(f"/api/workspaces/{w['id']}", headers=SA, json={"export_dir": "rel"}).status_code == 400
    d = c.patch(f"/api/workspaces/{w['id']}", headers=SA, json={"name": "ข่าว", "export_dir": str(tmp_path / "exp"),
                                                               "folders": ["/Volumes/NotMounted/x", "/Volumes/NotMounted/x"]}).get_json()
    w = next(x for x in d["workspaces"] if x["current"])
    assert w["name"] == "ข่าว" and w["export_dir_effective"] == str(tmp_path / "exp")
    assert w["folders"] == [{"path": "/Volumes/NotMounted/x", "ok": False, "videos": 0, "new": 0}]   # Map Drive ยังไม่เชื่อม
    assert c.delete("/api/workspaces/default", headers=SA).status_code == 400
    assert c.post("/api/workspaces/nope/select", headers=SA).status_code == 404
    assert _reopen(sa).get("/api/workspaces", headers=SA).get_json()["current"] == w["id"]           # จำไว้หลังเปิดใหม่
    assert sa.calls == []


def test_workspace_isolates_jobs_history_and_export(sa, fake_pipeline, tmp_path):
    c = sa.test_client()
    (a,) = _files(tmp_path, [("a.mxf", 100)])
    c.post("/api/check", headers=SA, json={"paths": [a]})                     # ทั่วไป
    _wait_all(c, 1)
    wid = c.post("/api/workspaces", headers=SA, json={"name": "งาน B"}).get_json()["current"]
    assert c.get("/api/jobs", headers=SA).get_json()["jobs"] == []            # รายการแยกกัน
    assert c.get("/api/reports", headers=SA).get_json()["reports"] == []
    (b,) = _files(tmp_path, [("b.mxf", 100)])
    c.post("/api/check", headers=SA, json={"paths": [b]})
    jobs = _wait_all(c, 1)
    assert [j["filename"] for j in jobs] == ["b.mxf"] and jobs[0]["workspace"] == wid
    assert [r["filename"] for r in c.get("/api/reports", headers=SA).get_json()["reports"]] == ["b.mxf"]
    c.post("/api/jobs/clear", headers=SA)                                      # ล้างเฉพาะ Workspace นี้
    c.post("/api/workspaces/default/select", headers=SA)
    assert [j["filename"] for j in c.get("/api/jobs", headers=SA).get_json()["jobs"]] == ["a.mxf"]
    assert [r["filename"] for r in c.get("/api/reports", headers=SA).get_json()["reports"]] == ["a.mxf"]
    # โฟลเดอร์ Export: Workspace ที่ตั้งเอง vs ค่าใน ตั้งค่า
    c.patch(f"/api/workspaces/{wid}", headers=SA, json={"export_dir": str(tmp_path / "expB")})
    rep_b = sa.store.list_reports(workspace=wid)[0]["report"]
    rep_a = sa.store.list_reports(workspace="default")[0]["report"]
    sa.store.save_report(rep_b, dict(sa.store.load_report(rep_b), qc_mode="full"))
    sa.store.save_report(rep_a, dict(sa.store.load_report(rep_a), qc_mode="full"))
    assert c.get(f"/api/reports/{rep_b}/segments", headers=SA).get_json()["folder"] == str(tmp_path / "expB" / "b")
    assert c.get(f"/api/reports/{rep_a}/segments", headers=SA).get_json()["folder"] == str(tmp_path / "shots" / "a")
    # ลบ Workspace: ผลตรวจย้ายไป ทั่วไป
    r = c.delete(f"/api/workspaces/{wid}", headers=SA).get_json()
    assert r["moved"] == 1 and r["current"] == "default"
    assert {x["filename"] for x in c.get("/api/reports", headers=SA).get_json()["reports"]} == {"a.mxf", "b.mxf"}
    assert sa.store.load_report(rep_b)["standalone"]["workspace"] == "default"


def test_pinned_folder_new_files(sa, fake_pipeline, tmp_path):
    import os
    c = sa.test_client()
    wid = c.post("/api/workspaces", headers=SA, json={"name": "NAS"}).get_json()["current"]
    proj = tmp_path / "proj"
    (proj / "day2").mkdir(parents=True)
    for p, n in (("x.mxf", 300), ("day2/y.mxf", 100), ("notes.txt", 5)):
        (proj / p).write_bytes(b"\0" * n)
    c.patch(f"/api/workspaces/{wid}", headers=SA, json={"folders": [str(proj)]})
    f = _ws(c)["workspaces"][-1]["folders"][0]
    assert f["ok"] and f["videos"] == 2 and f["new"] == 2
    r = c.post(f"/api/workspaces/{wid}/check", headers=SA, json={"folder": str(proj)}).get_json()
    assert sorted(j["filename"] for j in r["jobs"]) == ["x.mxf", "y.mxf"]
    again = c.post(f"/api/workspaces/{wid}/check", headers=SA, json={"folder": str(proj)}).get_json()
    assert again["jobs"] == []                                                # รอคิวอยู่แล้ว ไม่เพิ่มซ้ำ
    _wait_all(c, 2)
    assert fake_pipeline["order"] == ["y.mxf", "x.mxf"]                       # ไฟล์เล็กก่อน
    f = _ws(c)["workspaces"][-1]["folders"][0]
    assert f["new"] == 0
    assert c.post(f"/api/workspaces/{wid}/check", headers=SA, json={"folder": str(proj)}).get_json()["message"] == "ไม่มีไฟล์ใหม่ให้ตรวจ"
    # เพิ่มไฟล์ใหม่ + แก้ไขไฟล์เดิม -> นับเป็นใหม่
    (proj / "z.mxf").write_bytes(b"\0" * 50)
    st = os.stat(proj / "x.mxf")
    os.utime(proj / "x.mxf", (st.st_atime, st.st_mtime + 60))
    assert _ws(c)["workspaces"][-1]["folders"][0]["new"] == 2
    r = c.post(f"/api/workspaces/{wid}/check", headers=SA, json={}).get_json()  # ทุกโฟลเดอร์ เฉพาะไฟล์ใหม่
    assert sorted(j["filename"] for j in r["jobs"]) == ["x.mxf", "z.mxf"]
    _wait_all(c, 4)
    r = c.post(f"/api/workspaces/{wid}/check", headers=SA, json={"folder": str(proj), "only_new": False}).get_json()
    assert len(r["jobs"]) == 3                                                # ตรวจทั้งหมดอีกครั้ง
    # Workspace อื่นยังไม่เคยตรวจไฟล์เหล่านี้
    other = c.post("/api/workspaces", headers=SA, json={"name": "อื่น"}).get_json()["current"]
    c.patch(f"/api/workspaces/{other}", headers=SA, json={"folders": [str(proj)]})
    assert _ws(c)["workspaces"][-1]["folders"][0]["new"] == 3
    assert c.post(f"/api/workspaces/{other}/check", headers=SA, json={"folder": "/etc"}).status_code == 400   # ไม่ได้ปักหมุด
    assert c.delete(f"/api/workspaces/{wid}", headers=SA).status_code in (200, 409)


def test_pre_workspace_data_lands_in_default(sa):
    sa.store.save_report("20260101-000000_z_old.json", {"standalone": {"filename": "old.mxf", "path": "/x/old.mxf",
                                                                        "status": "conform", "alerts": [], "finished_at": 1.0}})
    (sa.store.root / "jobs.json").write_text(json.dumps([{"id": "j1", "path": "/x/old.mxf", "filename": "old.mxf",
                                                          "status": "completed", "report": "20260101-000000_z_old.json"}]))
    (sa.store.reports / "index.json").unlink(missing_ok=True)
    c = _reopen(sa)
    assert [j["filename"] for j in c.get("/api/jobs", headers=SA).get_json()["jobs"]] == ["old.mxf"]
    assert [r["filename"] for r in c.get("/api/reports", headers=SA).get_json()["reports"]] == ["old.mxf"]
    assert (sa.store.reports / "index.json").is_file()


def test_report_limit_is_per_workspace(sa, monkeypatch):
    monkeypatch.setattr(sa_store, "MAX_REPORTS", 3)
    st = sa.store
    for i in range(5):
        st.save_report(f"a{i}.json", {"standalone": {"workspace": "default", "filename": f"a{i}", "finished_at": i}})
    st.save_report("b0.json", {"standalone": {"workspace": "w2", "filename": "b0", "finished_at": 0}})
    assert [r["report"] for r in st.list_reports(workspace="default")] == ["a4.json", "a3.json", "a2.json"]
    assert [r["report"] for r in st.list_reports(workspace="w2")] == ["b0.json"]      # ไม่ถูกลบเพราะ Workspace อื่นเต็ม
