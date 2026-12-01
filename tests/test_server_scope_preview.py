"""
Server (Monitoring) — ตรวจบางส่วน (scope) · Preview ทั้งไฟล์ · ฟังทีละ channel
รัน:  .venv/bin/python -m pytest tests/test_server_scope_preview.py -q
"""
import json
import os
import time
from pathlib import Path

import pytest

from tests.test_system_roles import H, Env, media, needs_ffmpeg  # noqa: F401  (media = fixture)


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.svc.previews.cancel_all()
    e.close()


def _report(env, job):
    return env.c["admin"].get(f"/api/qc/result?id={job['id']}").json


# ======================================================================= scope
@needs_ffmpeg
def test_partial_scope_keeps_file_and_is_excluded(env, media):
    a = env.c["admin"]
    full = env.run_qc("operator", [env.add_media(media, "full.mxf")])[0]
    assert full["disposition"] == "failed"
    name = env.add_media(media, "part.mxf")
    job = env.run_qc("operator", [name], scope={"video": True, "audio": False, "metadata": False})[0]
    assert job["status"] == "completed" and job["verdict"] == "FAILED"          # จอดำ 3 วินาที
    assert job["disposition"] is None and job["scope_text"] == "ภาพ"
    assert (Path(env.m.input_dir) / name).exists()                               # ไม่แยกไฟล์
    assert not (Path(env.m.failed_dir) / name).exists()
    rep = _report(env, job)
    assert rep["scope"]["video"] is True and rep["scope"]["audio"] is False and rep["scope"]["text"] == "ภาพ"
    kinds = {k for s in rep["error_shots"]["shots"] for k in s["kinds"]}
    assert kinds == {"BLACK"}                                                    # ตัดเฉพาะหัวข้อที่ตรวจ
    # Analytics นับเฉพาะผลตรวจเต็ม
    t = a.get("/api/analytics?days=7").json["totals"]
    assert t["runs"] == 1 and t["files"] == 1
    # feed: ตรวจบางส่วน = dispo partial · ไม่ทำให้ผลตรวจเต็มของไฟล์อื่นเป็นรอบเก่า
    feed = {i["filename"]: i for i in a.get("/api/monitor/feed").json["items"]}
    assert feed["part.mxf"]["dispo"] == "partial" and feed["part.mxf"]["superseded"] is False
    assert feed["full.mxf"]["dispo"] == "failed"
    # Update / Force อ้างอิงผลตรวจเต็มเท่านั้น -> ไฟล์ที่มีแต่ผลบางส่วน = ไม่มีรายงานล่าสุด
    assert env.m.latest_report_for(name) is None
    assert env.m.latest_report_for("full.mxf")


@needs_ffmpeg
def test_partial_after_full_does_not_supersede(env, media):
    name = env.add_media(media, "same.mxf")
    env.run_qc("operator", [name])
    shutil_back = Path(env.m.failed_dir) / name
    os.replace(shutil_back, Path(env.m.input_dir) / name)
    full_rep = env.m.latest_report_for(name)
    env.run_qc("operator", [name], scope={"audio": True, "video": False, "metadata": False,
                                          "audio_tracks": [1], "audio_checks": ["silence"]})
    assert env.m.latest_report_for(name) == full_rep
    items = [i for i in env.c["admin"].get("/api/monitor/feed").json["items"] if i["filename"] == name]
    assert sorted(i["dispo"] for i in items) == ["failed", "partial"]
    assert not any(i["superseded"] for i in items)


@needs_ffmpeg
def test_full_scope_dict_is_normal_run(env, media):
    name = env.add_media(media, "whole.mxf")
    job = env.run_qc("operator", [name], scope={"video": True, "audio": True, "metadata": True})[0]
    assert job["disposition"] == "failed" and not job.get("scope_text")
    assert "scope" not in _report(env, job)


@pytest.mark.parametrize("scope", [
    {"video": False, "audio": False, "metadata": False},
    {"audio": True, "audio_checks": []},
    {"audio_tracks": "x9"},
    {"audio_tracks": "4-2"},
])
def test_scope_validation(env, scope):
    r = env.c["operator"].post("/api/qc/start", json={"filenames": ["a.mxf"], "scope": scope}, headers=H)
    assert r.status_code == 400 and r.json["error"]


def test_scope_options(env):
    d = env.c["operator"].get("/api/qc/scope-options").json
    assert d["default"]["audio_tracks"] == "all" and d["full_text"] == "ภาพ · เสียง ทุก Track · Metadata"
    assert [c["key"] for c in d["audio_checks"]] == ["loudness", "silence", "phase", "layout"]
    assert env.c["viewer"].get("/api/qc/scope-options").status_code == 403


# ======================================================================= preview / audio
def _wait_preview(c, rf, timeout=90):
    t0 = time.time()
    st = c.post("/api/preview", json={"report": rf}, headers=H).json
    while st["state"] in ("queued", "running") and time.time() - t0 < timeout:
        time.sleep(0.3)
        st = c.get(f"/api/preview?report={rf}").json
    return st


@needs_ffmpeg
def test_preview_and_channel_audio(env, media):
    job = env.run_qc("operator", [env.add_media(media, "pv.mxf")])[0]
    rf = _report(env, job)["report_file"]
    c = env.c["viewer"]                                                          # qc.view พอ
    opts = c.get(f"/api/audio-options?report={rf}").json
    assert [o["ch"] for o in opts["options"]] == [1, 2] and opts["default_label"]
    st = _wait_preview(c, rf)
    assert st["state"] == "done" and st["url"].startswith(f"/preview-media/{rf}"), st
    m = c.get(st["url"], headers={"Range": "bytes=0-99"})
    assert m.status_code == 206 and m.mimetype == "video/mp4"
    assert (env.root / "data" / "previews" / Path(rf).stem / "proxy.mp4").is_file()
    a = c.post("/api/preview/audio", json={"report": rf, "ch": 2}, headers=H)
    assert a.status_code == 200 and "audio=2" in a.json["url"], a.json
    assert c.get(a.json["url"]).status_code == 200
    assert c.post("/api/preview/audio", json={"report": rf, "ch": "x"}, headers=H).status_code == 400
    # คลิป Error Shot ที่เสียงเป็น channel เดียว (แคชไว้ใน .audio/)
    shot = _report(env, job)["error_shots"]["shots"][0]
    r = c.post("/api/error-shots/audio", json={"report": rf, "index": shot["index"], "ch": 1}, headers=H)
    assert r.status_code == 200 and "/.audio/" in r.json["url"], r.json
    assert c.get(r.json["url"]).status_code == 200
    again = c.post("/api/error-shots/audio", json={"report": rf, "index": shot["index"], "ch": 1}, headers=H).json
    assert again["url"].split("?")[0] == r.json["url"].split("?")[0]
    assert c.post("/api/error-shots/audio", json={"report": rf, "index": 999, "ch": 1}, headers=H).status_code == 400
    # Cache: มีหมวด previews (ไม่นับไฟล์ที่เพิ่งสร้าง — อาจกำลังใช้อยู่)
    cats = {x["key"]: x for x in env.c["admin"].get("/api/maintenance/cache").json["categories"]}
    assert "previews" in cats


def test_preview_unknown_report(env):
    c = env.c["viewer"]
    assert c.get("/api/preview?report=nope.json").status_code == 404
    assert c.get("/api/audio-options?report=../../etc/passwd").status_code == 404
    assert c.get("/preview-media/nope.json").status_code == 404


def test_preview_routes_web_role_409(env):
    env.cfg.role = "web"
    rep = {"metadata": {"filename": "w.mxf"}, "summary_status": {"verdict": "FAILED"}}
    name = "w_20260101_000000_qc_report.json"
    (Path(env.m.output_dir) / name).write_text(json.dumps(rep))
    c = env.c["viewer"]
    for r in (c.get(f"/api/preview?report={name}"), c.post("/api/preview", json={"report": name}, headers=H),
              c.get(f"/api/audio-options?report={name}"),
              c.post("/api/preview/audio", json={"report": name, "ch": 1}, headers=H),
              c.post("/api/error-shots/audio", json={"report": name, "index": 1, "ch": 1}, headers=H)):
        assert r.status_code == 409 and r.json["code"] == "web_no_video"
