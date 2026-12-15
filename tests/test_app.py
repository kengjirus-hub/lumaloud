"""Settings · คิว · Auto check · bridge ระหว่างหน้าจอกับโปรแกรม (api.Api.call)"""
from __future__ import annotations

import shutil
import time

import pytest

from lumaloud.api import Api
from lumaloud.settings import APP_DEFAULTS, PROFILE_PARAMS, Settings, preset_values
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
    assert s.profile()["values"]["target_lufs"] == -23.0
    pid = s.create_profile("ATSC งานลูกค้า", "atsc_a85")
    assert s.profile()["id"] == pid and s.profile()["values"]["target_lufs"] == -24.0
    errs = s.update_profile({"target_lufs": "-16", "true_peak_max": 99, "black_level": "nope", "unknown": 1})
    v = s.profile()["values"]
    assert v["target_lufs"] == -16.0 and v["true_peak_max"] == 3      # clamp ตามช่วง
    assert "black_level" in errs and "unknown" not in v
    exported = s.export_profile(pid)
    s2 = Settings(tmp_path / "s.json")                                    # โหลดจากไฟล์ใหม่ได้ค่าเดิม
    assert s2.profile(pid)["values"]["target_lufs"] == -16.0
    new = s2.import_profile(exported)
    assert s2.profile(new)["values"] == exported["values"] and new != pid
    s2.reset_profile(pid)
    assert s2.profile(pid)["values"] == preset_values("atsc_a85")
    s2.delete_profile(pid)
    with pytest.raises(ValueError):
        for p in list(s2.data["profiles"]):
            s2.delete_profile(p)
    errs = s2.update_app({"workers": 99, "theme": "light", "watch_interval": "5"})
    assert s2.app()["workers"] == 8 and s2.app()["theme"] == "light" and s2.app()["watch_interval"] == 5
    s2.reset_app()
    assert s2.app() == APP_DEFAULTS


def test_settings_via_bridge(c):
    st = c("settings")
    assert {g["id"] for g in st["schema"]["profile_groups"]} >= {"black", "freeze", "stutter", "loudness"}
    assert not any(k in str(st).lower() for k in ("role", "password", "signin"))
    r = c("settings_profile", values={"freeze_min_duration": 0.5})
    assert r["settings"]["values"]["freeze_min_duration"] == 0.5
    st = c("profile_create", name="Streaming", preset="streaming")
    assert st["values"]["target_lufs"] == -14.0
    assert c("presets")["podcast"]["target_lufs"] == -16.0


def test_bridge_exposes_only_call(c):
    public = [n for n in dir(c.api) if not n.startswith("_")]
    assert public == ["call"]                                 # pywebview ส่งให้หน้าจอเฉพาะ call()
    assert not c.raw("nope")["ok"]
    assert c.raw("report", id="../../etc")["error"] == "ไม่พบผลตรวจ"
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
    full = c("report", id=one["id"])
    assert full["verdict"] == "fail" and full["audio"]["programs"][0]["integrated"] is not None
    from lumaloud import export
    for fmt, needle in (("html", "<html"), ("csv", "check"), ("json", '"findings"')):
        assert needle in export.render(full, fmt)[0]
    vid = next(x for x in reps["reports"] if x["name"] == "c.mov")
    thumb = c("thumb", id=vid["id"], t=1.0)
    assert thumb.startswith("file://") and thumb.endswith(".jpg")
    jobs = c("poll", v=-1)["jobs"]
    assert all(j["status"] == "done" for j in jobs)
    assert c("reports_delete", ids=[one["id"]]) == 1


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
