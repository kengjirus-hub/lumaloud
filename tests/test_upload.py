"""
Upload จากเครื่องผู้ใช้ -> Input (Monitoring → เลือกไฟล์ตรวจ → ลากวาง / เลือกไฟล์จากเครื่อง)
รัน:  .venv/bin/python -m pytest tests/test_upload.py -q
ใช้ Env จาก test_system_roles (project root ชั่วคราว ไม่แตะ data/ จริง)
"""
import os
import time
from collections import namedtuple
from pathlib import Path
from urllib.parse import quote

import pytest

from test_system_roles import H, ROLES, ROLE_PERMS, Env

DATA = b"\x06\x0e\x2b\x34" + os.urandom(3 * 1024 * 1024 + 123)   # > 2 MB (เพดาน API อื่น) — หลายก้อนทดสอบแยกด้านล่าง


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def up(c, name, data=DATA, mode=None, **kw):
    url = f"/api/files/upload?name={quote(name)}" + (f"&on_conflict={mode}" if mode else "")
    return c.post(url, data=data, headers={**H, "Content-Type": "application/octet-stream"}, **kw)


def inp(env):
    return Path(env.m.input_dir)


def leftovers(env):
    return [p.name for p in inp(env).iterdir() if p.name.startswith(".upload-")]


# ======================================================================= roles
@pytest.mark.parametrize("role", ROLES)
def test_upload_by_role(env, role):
    c, can = env.c[role], "qc.run" in ROLE_PERMS[role]
    r = up(c, f"{role}.mxf")
    assert r.status_code == (201 if can else 403), r.get_json()
    assert (inp(env) / f"{role}.mxf").exists() == can
    files = c.get("/api/files").json
    assert ("upload" in files) == can
    if can:
        assert (inp(env) / f"{role}.mxf").read_bytes() == DATA
        assert any(f["filename"] == f"{role}.mxf" for f in files["files"])
    chk = c.post("/api/files/upload/check", json={"files": [{"name": "a.mxf", "size": 10}]}, headers=H)
    assert chk.status_code == (200 if can else 403)


def test_anon_and_csrf(env):
    assert up(env.c["anon"], "a.mxf").status_code == 401
    r = env.c["operator"].post("/api/files/upload?name=a.mxf", data=DATA)       # ไม่มี X-Requested-With
    assert r.status_code == 400 and not (inp(env) / "a.mxf").exists()


# ======================================================================= content / names
def test_large_multi_chunk_and_thai_name(env):
    big = os.urandom(9 * 1024 * 1024 + 7)          # 3 ก้อน (CHUNK 4 MB) — ใหญ่กว่า MAX_CONTENT_LENGTH 2 MB ของ API อื่น
    name = "ข่าวภาคค่ำ ตอนที่ 1.mxf"
    r = up(env.c["operator"], name, big)
    assert r.status_code == 201, r.get_json()
    assert r.json["file"]["filename"] == name and r.json["file"]["size_bytes"] == len(big)
    assert (inp(env) / name).read_bytes() == big
    assert not leftovers(env)
    # API อื่นยังจำกัด 2 MB เหมือนเดิม
    assert env.c["admin"].post("/api/settings", data=b"x" * (3 * 1024 * 1024),
                               headers={**H, "Content-Type": "application/json"}).status_code == 413


@pytest.mark.parametrize("name", ["../evil.mxf", "a/b.mxf", "a\\b.mxf", ".hidden.mxf", "x.txt", "noext", "",
                                  "a:b.mxf", "a\x01.mxf", "x" * 300 + ".mxf", "evil.mxf.exe"])
def test_bad_names(env, name):
    r = up(env.c["operator"], name)
    assert r.status_code == 400, (name, r.get_json())
    assert sorted(os.listdir(inp(env))) == [] or not leftovers(env)
    assert not (inp(env).parent / "evil.mxf").exists()


def test_extensions_case_insensitive(env):
    for n in ("A.MXF", "b.Mp4", "c.mov", "d.mkv", "e.avi", "f.ts"):
        assert up(env.c["operator"], n, b"1234").status_code == 201, n


def test_empty_and_missing_length(env):
    assert up(env.c["operator"], "e.mxf", b"").status_code in (400, 411)
    r = env.c["operator"].post("/api/files/upload?name=e.mxf", data=b"", environ_overrides={"CONTENT_LENGTH": "0"},
                               headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code == 400 and r.json["code"] == "empty"
    # chunked (ไม่มี Content-Length) -> 411
    r = env.c["operator"].post("/api/files/upload?name=c.mxf", data=b"abc", environ_overrides={"CONTENT_LENGTH": ""},
                               headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code in (400, 411)         # ไม่รู้ขนาด = ไม่รับ (ตรวจพื้นที่/เพดานล่วงหน้าไม่ได้)
    assert not (inp(env) / "c.mxf").exists()


def test_incomplete_body_removes_part(env):
    """การเชื่อมต่อขาดกลางทาง (Content-Length มากกว่าที่ส่งจริง) -> 400 + ไม่มีไฟล์ / .part ค้าง"""
    import io
    r = env.c["operator"].post("/api/files/upload?name=cut.mxf", data=b"x" * 1000, environ_overrides={"CONTENT_LENGTH": "5000"},
                               headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code == 400 and r.json["code"] == "incomplete"
    assert not (inp(env) / "cut.mxf").exists() and not leftovers(env)
    # stream ที่ error กลางทาง (ClientDisconnected) -> ไม่มีไฟล์ค้าง
    from qcsuite.services.uploads import UploadError, UploadStore

    class Broken(io.BytesIO):
        def read(self, n=-1):
            if self.tell() >= 10:
                raise OSError("connection reset")
            return super().read(10)
    with pytest.raises(UploadError):
        UploadStore(str(inp(env))).save(Broken(b"y" * 100), "b.mxf", 100, "error", set)
    assert not (inp(env) / "b.mxf").exists() and not leftovers(env)


# ======================================================================= conflicts
def test_conflict_modes(env):
    c = env.c["operator"]
    assert up(c, "dup.mxf", b"v1").status_code == 201
    r = up(c, "dup.mxf", b"v2")
    assert r.status_code == 409 and r.json["code"] == "exists"
    assert (inp(env) / "dup.mxf").read_bytes() == b"v1"
    r = up(c, "dup.mxf", b"v3", "rename")
    assert r.status_code == 201 and r.json["file"]["filename"] == "dup (1).mxf" and r.json["file"]["renamed_from"] == "dup.mxf"
    assert up(c, "dup.mxf", b"v4", "rename").json["file"]["filename"] == "dup (2).mxf"
    r = up(c, "dup.mxf", b"v5", "replace")
    assert r.status_code == 201 and r.json["file"]["replaced"]
    assert (inp(env) / "dup.mxf").read_bytes() == b"v5"
    assert up(c, "dup.mxf", b"x", "weird").status_code == 400


def test_replace_busy_file_refused(env):
    c = env.c["operator"]
    up(c, "busy.mxf", b"v1")
    with env.m.lock:
        env.m.jobs["fake"] = {"id": "fake", "filename": "busy.mxf", "status": "running"}
    try:
        r = up(c, "busy.mxf", b"v2", "replace")
        assert r.status_code == 409 and r.json["code"] == "busy"
        chk = c.post("/api/files/upload/check", json={"files": [{"name": "busy.mxf", "size": 2}]}, headers=H).json
        assert chk["files"][0]["exists"] and chk["files"][0]["busy"]
    finally:
        with env.m.lock:
            env.m.jobs.pop("fake")
    assert (inp(env) / "busy.mxf").read_bytes() == b"v1"


# ======================================================================= limits
def test_size_limit_setting(env):
    a, op = env.c["admin"], env.c["operator"]
    assert a.post("/api/settings", json={"upload_max_gb": 1}, headers=H).status_code == 200
    assert op.post("/api/settings", json={"upload_max_gb": 500}, headers=H).status_code == 403   # ค่าขั้นสูง
    r = op.post("/api/files/upload?name=big.mxf", data=b"x", environ_overrides={"CONTENT_LENGTH": str(1024 ** 3 + 1)},
                headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code == 413 and r.json["code"] == "too_large"
    assert op.get("/api/files").json["upload"]["max_bytes"] == 1024 ** 3
    chk = op.post("/api/files/upload/check", json={"files": [{"name": "big.mxf", "size": 1024 ** 3 + 1},
                                                           {"name": "ok.mxf", "size": 10}]}, headers=H).json
    assert [f["ok"] for f in chk["files"]] == [False, True] and chk["files"][0]["code"] == "too_large"


def test_disk_full(env, monkeypatch):
    import shutil
    DU = namedtuple("DU", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: DU(10 ** 12, 10 ** 12, 100 * 1024 ** 2))
    r = up(env.c["operator"], "d.mxf")
    assert r.status_code == 507 and not (inp(env) / "d.mxf").exists()
    chk = env.c["operator"].post("/api/files/upload/check", json={"files": [{"name": "d.mxf", "size": 10}]}, headers=H).json
    assert chk["fits"] is False


def test_check_endpoint(env):
    c = env.c["operator"]
    up(c, "here.mxf", b"1")
    r = c.post("/api/files/upload/check", json={"files": [
        {"name": "here.mxf", "size": 5}, {"name": "new.mov", "size": 5}, {"name": "x.doc", "size": 5},
        {"name": "../a.mxf", "size": 5}, {"name": "nosize.mxf"}, "junk"]}, headers=H)
    assert r.status_code == 200
    f = r.json["files"]
    assert f[0]["ok"] and f[0]["exists"] and not f[0]["busy"]
    assert f[1]["ok"] and not f[1]["exists"]
    assert [x["ok"] for x in f[2:]] == [False, False, False, False]
    assert r.json["total_bytes"] == 10 and r.json["fits"]
    assert c.post("/api/files/upload/check", json={}, headers=H).status_code == 400
    assert c.post("/api/files/upload/check", json={"files": "x"}, headers=H).status_code == 400


# ======================================================================= integration
def test_audit_log_and_paths_redacted(env):
    up(env.c["operator"], "aud.mxf")
    e = next(x for x in env.c["admin"].get("/api/admin/audit").json["entries"] if x["action"] == "file.upload")
    assert e["actor"] == "operator@test.com" and e["target"] == "aud.mxf"
    assert any("อัปโหลด aud.mxf" in l["message"] for l in env.m.logs)
    r = up(env.c["operator"], "aud2.mxf")
    assert str(env.root) not in r.get_data(as_text=True)


def test_loop_ignores_part_and_sees_finished(env):
    """ไฟล์ .part ที่กำลังอัปโหลด Loop / รายการไฟล์มองไม่เห็น"""
    (inp(env) / ".upload-abc.part").write_bytes(b"partial")
    env.cfg.update({"loop_file_pattern": "*.*"}, allow_advanced=True)
    env.svc.loop._check_folder()
    env.svc.loop._check_folder()
    assert not any(q["name"].startswith(".") for q in env.svc.loop.get_queue())
    assert not any(f["filename"].startswith(".") for f in env.c["admin"].get("/api/files").json["files"])


def test_stale_part_cleaned_by_maintenance(env):
    p = inp(env) / ".upload-old.part"
    p.write_bytes(b"x" * 10)
    old = time.time() - 3600
    os.utime(p, (old, old))
    fresh = inp(env) / ".upload-new.part"
    fresh.write_bytes(b"y")
    a = env.c["admin"]
    temp = next(c for c in a.get("/api/maintenance/cache").json["categories"] if c["key"] == "temp")
    assert temp["count"] >= 1
    assert a.post("/api/maintenance/cache/clear", json={"categories": ["temp"]}, headers=H).status_code == 200
    assert not p.exists() and fresh.exists()        # ที่ยังเขียนอยู่ไม่แตะ


def test_page_has_upload_ui(env):
    html = env.c["operator"].get("/").get_data(as_text=True)
    for i in ("uploadZone", "uploadInput", "uploadList", "chkUploadAutoStart", "conflictModal", "dropOverlay", "uploadBadge"):
        assert f'id="{i}"' in html, i
    assert "js/upload.js" in html
    assert env.c["operator"].get("/js/upload.js").status_code == 200
