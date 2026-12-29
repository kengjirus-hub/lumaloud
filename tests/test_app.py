"""Settings · คิว · Auto check · bridge ระหว่างหน้าจอกับโปรแกรม (api.Api.call)"""
from __future__ import annotations

import json
import shutil
import time

import pytest

from lumaloud.api import Api
from lumaloud.settings import APP_DEFAULTS, DEFAULT_PROFILE_NAME, PROFILE_DEFAULTS, PROFILE_PARAMS, Settings
from lumaloud.store import Store


class Client:
    """เรียกเหมือนหน้าจอ: call(method, **args) -> data · error -> AssertionError พร้อมข้อความ"""

    def __init__(self, root):
        self.api = Api(Store(root), notifier=None, start=False)

    def raw(self, method, **args):
        return self.api.call(method, args)

    def __call__(self, method, **args):
        r = self.api.call(method, args)
        assert r["ok"], r.get("error")
        return r["data"]


@pytest.fixture()
def c(tmp_path):
    cl = Client(tmp_path / "home")
    yield cl
    cl.api._shutdown()


def wait_idle(c, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not c.api._queue.busy():
            return
        time.sleep(0.1)
    raise AssertionError("คิวไม่ว่าง")


# ---------------------------------------------------------------------- settings
def test_every_param_coerces_its_default():
    for p in PROFILE_PARAMS:
        assert p.coerce(p.default) == p.default, p.key


def test_settings_profiles(tmp_path):
    s = Settings(tmp_path / "s.json")
    assert s.profile()["name"] == DEFAULT_PROFILE_NAME and s.profile()["values"] == PROFILE_DEFAULTS
    assert not any(k.startswith(("target_", "true_peak", "spec_")) or k.endswith("_level") for k in PROFILE_DEFAULTS)
    pid = s.create_profile("งานลูกค้า")
    assert s.profile()["id"] == pid
    errs = s.update_profile({"freeze_min_duration": "0.5", "black_min_duration": 9999, "analysis_scale": "nope",
                             "black_on": False, "unknown": 1})
    v = s.profile()["values"]
    assert v["freeze_min_duration"] == 0.5 and v["black_min_duration"] == 600      # clamp ตามช่วง
    assert v["black_on"] is False and "analysis_scale" in errs and "unknown" not in v
    exported = s.export_profile(pid)
    s2 = Settings(tmp_path / "s.json")                                    # โหลดจากไฟล์ใหม่ได้ค่าเดิม
    assert s2.profile(pid)["values"]["freeze_min_duration"] == 0.5
    new = s2.import_profile(exported)
    assert s2.profile(new)["values"] == exported["values"] and new != pid
    s2.reset_profile(pid)
    assert s2.profile(pid)["values"] == PROFILE_DEFAULTS
    s2.delete_profile(pid)
    with pytest.raises(ValueError):
        for p in list(s2.data["profiles"]):
            s2.delete_profile(p)
    errs = s2.update_app({"workers": 99, "theme": "light", "watch_interval": "5"})
    assert s2.app()["workers"] == 8 and s2.app()["theme"] == "light" and s2.app()["watch_interval"] == 5
    s2.reset_app()
    assert s2.app() == APP_DEFAULTS


def test_settings_migrate_old_version(tmp_path):
    """settings.json / ไฟล์ Profile ของเวอร์ชันที่มีผ่าน / ไม่ผ่าน: <check>_level -> <check>_on · ค่าเกณฑ์ถูกทิ้ง"""
    old = {"active": "ebu-r128", "app": {"notify_on": "problem"},
           "profiles": {"ebu-r128": {"name": "EBU R128 · Broadcast", "preset": "ebu_r128",
                                     "values": {"black_level": "off", "freeze_level": "warn", "target_lufs": -24.0,
                                                "freeze_min_duration": 3.0, "spec_width": "1920"}}}}
    (tmp_path / "s.json").write_text(json.dumps(old), encoding="utf-8")
    s = Settings(tmp_path / "s.json")
    p = s.profile("ebu-r128")
    assert p["name"] == DEFAULT_PROFILE_NAME
    assert p["values"]["black_on"] is False and p["values"]["freeze_on"] is True and p["values"]["freeze_min_duration"] == 3.0
    assert "target_lufs" not in p["values"] and "spec_width" not in p["values"]
    assert s.app()["notify_on"] == "events"
    new = s.import_profile({"name": "เก่า", "values": {"stutter_level": "off"}})
    assert s.profile(new)["values"]["stutter_on"] is False


def test_settings_via_bridge(c):
    st = c("settings")
    assert {g["id"] for g in st["schema"]["profile_groups"]} >= {"black", "freeze", "stutter", "audio"}
    assert not {"loudness", "spec"} & {g["id"] for g in st["schema"]["profile_groups"]}
    assert "presets" not in st
    assert not any(k in str(st).lower() for k in ("role", "password", "signin"))
    r = c("settings_profile", values={"freeze_min_duration": 0.5})
    assert r["settings"]["values"]["freeze_min_duration"] == 0.5
    st = c("profile_create", name="Streaming")
    assert st["profiles"][-1]["name"] == "Streaming" and st["values"] == PROFILE_DEFAULTS
    assert not c.raw("presets")["ok"]


def test_bridge_exposes_only_call(c):
    public = [n for n in dir(c.api) if not n.startswith("_")]
    assert public == ["call"]                                 # pywebview ส่งให้หน้าจอเฉพาะ call()
    assert not c.raw("nope")["ok"]
    assert c.raw("report", id="../../etc")["error"] == "ไม่พบผลวิเคราะห์"
    assert "ใช้ได้ในหน้าต่างแอปเท่านั้น" in c.raw("pick_files")["error"]   # ไม่มีหน้าต่าง = ไม่มี dialog


# ---------------------------------------------------------------------- drag & drop -> queue -> report
def test_drop_files_and_folder(c, media, tmp_path):
    drop = tmp_path / "drop"
    (drop / "sub").mkdir(parents=True)
    shutil.copy(media["audio"], drop / "sub" / "a.wav")
    shutil.copy(media["clean"], drop / "c.mov")
    (drop / "notes.txt").write_text("x")
    r = c("add", paths=[str(drop), str(media["flash"]), "relative/path.mov"])
    assert r["added"] == 3 and r["rejected"] == ["relative/path.mov"]
    assert c("folders") == []                               # ลากมาวาง = ไม่เปิด Auto check
    wait_idle(c)
    reps = c("reports")
    assert reps["total"] == 3 and {x["source"] for x in reps["reports"]} == {"drop"}
    one = next(x for x in reps["reports"] if x["name"] == "a.wav")
    assert one["events"] > 0 and isinstance(one["compat"], list) and "verdict" not in one
    full = c("report", id=one["id"])
    assert "verdict" not in full and full["audio"]["programs"][0]["integrated"] is not None
    assert {x["id"] for x in full["compat"]} >= {"ebu_r128", "streaming", "legal_range"}
    from lumaloud import export
    for fmt, needle in (("html", "รองรับการนำไปใช้กับ"), ("csv", "check"), ("json", '"compat"')):
        assert needle in export.render(full, fmt)[0]
    assert "ไม่ผ่าน" not in export.render(full, "html")[0]
    assert reps["stats"]["total"] == 3 and reps["stats"]["error"] == 0
    assert c("reports", kind="events")["total"] == reps["stats"]["events"]
    assert all("meter" not in p for p in full["audio"]["programs"])     # meter เก็บแยกไฟล์
    meter = c("meter", id=one["id"])
    assert meter and meter["0"]["n"] > 0 and len(meter["0"]["peak"]) == full["audio"]["programs"][0]["channels"]
    vid = next(x for x in reps["reports"] if x["name"] == "c.mov")
    thumb = c("thumb", id=vid["id"], t=1.0)
    assert thumb.startswith("file://") and thumb.endswith(".jpg")
    jobs = c("poll", v=-1)["jobs"]
    assert all(j["status"] == "done" for j in jobs)
    assert c("reports_delete", ids=[one["id"]]) == 1
    assert c("meter", id=one["id"]) is None


def test_rejects_when_nothing_usable(c, tmp_path):
    (tmp_path / "x.txt").write_text("x")
    assert not c.raw("add", paths=[str(tmp_path / "x.txt")])["ok"]


# ---------------------------------------------------------------------- Add folder = Auto check
def test_add_folder_auto_check(c, media, tmp_path):
    c.api._settings.update_app({"watch_stable_sec": 0})
    w = tmp_path / "watch"
    w.mkdir()
    shutil.copy(media["clean"], w / "old.mov")
    fid = c("folder_add", path=str(w))["folder"]["id"]
    assert c.api._watcher.scan() == 1                     # ไฟล์ที่มีอยู่แล้วถูกตรวจ (watch_check_existing)
    wait_idle(c)
    assert c.api._watcher.scan() == 0                     # ตรวจแล้วไม่ตรวจซ้ำ
    shutil.copy(media["audio"], w / "new.wav")
    (w / "new_proxy.mov").write_bytes(b"x")              # ชื่อตรง ignore_patterns
    assert c.api._watcher.scan() == 1                     # ไฟล์ใหม่เข้าคิวเอง
    wait_idle(c)
    reps = c("reports")["reports"]
    assert {x["name"] for x in reps} == {"old.mov", "new.wav"} and {x["source"] for x in reps} == {"folder"}
    c("folder_update", id=fid, data={"enabled": False})
    shutil.copy(media["flash"], w / "later.mp4")
    assert c.api._watcher.scan() == 0                     # ปิด Auto check แล้วไม่ตรวจ
    assert c("folder_remove", id=fid) == []


def test_add_folder_without_existing(c, media, tmp_path):
    c.api._settings.update_app({"watch_stable_sec": 0, "watch_check_existing": False})
    w = tmp_path / "w2"
    w.mkdir()
    shutil.copy(media["clean"], w / "old.mov")
    c("folder_add", path=str(w))
    assert c.api._watcher.scan() == 0
    shutil.copy(media["flash"], w / "new.mp4")
    assert c.api._watcher.scan() == 1


def test_stable_wait(c, media, tmp_path):
    c.api._settings.update_app({"watch_stable_sec": 30})
    w = tmp_path / "w3"
    w.mkdir()
    c("folder_add", path=str(w))
    shutil.copy(media["clean"], w / "copying.mov")
    assert c.api._watcher.scan() == 0                     # ยังไม่นิ่งพอ
    assert c("folders")[0]["waiting"] == 1


def test_queue_cancel_and_pause(c, media):
    c("queue_pause", paused=True)
    c("add", paths=[str(media["video"])])
    jobs = c("poll", v=-1)["jobs"]
    assert jobs[0]["status"] == "queued"
    assert c("job_cancel", id=jobs[0]["id"])
    assert c("poll", v=-1)["jobs"][0]["status"] == "cancelled"
    c("queue_pause", paused=False)
