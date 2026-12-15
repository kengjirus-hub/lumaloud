"""Engine: ตรวจจับปัญหาที่ใส่ไว้ในไฟล์ทดสอบได้ตรงเวลา และไม่แจ้งเกินในไฟล์ที่ไม่มีปัญหา"""
from __future__ import annotations

import subprocess
import threading

import pytest

from lumaloud.engine import binaries
from lumaloud.engine.analyze import analyze
from lumaloud.engine.audio import plan_programs
from lumaloud.engine.proc import Cancelled
from lumaloud.settings import preset_values


def run(path, **over):
    st = preset_values("ebu_r128")
    st.update(over)
    return analyze(str(path), st)


def find(r, check):
    return [f for f in r["findings"] if f["check"] == check]


def near(a, b, tol=0.1):
    return a is not None and abs(a - b) <= tol


def ebur128_integrated(path, graph):
    p = subprocess.run([binaries.ffmpeg(), "-nostdin", "-i", str(path), "-filter_complex", f"{graph}ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True)
    line = [ln for ln in p.stderr.splitlines() if ln.strip().startswith("I:")][-1]
    return float(line.split()[1])


# ---------------------------------------------------------------------- ภาพ
@pytest.fixture(scope="module")
def vrep(media):
    return run(media["video"])


def test_black(vrep):
    b = find(vrep, "black")
    assert len(b) == 1 and near(b[0]["start"], 3.0) and near(b[0]["end"], 5.0)
    assert b[0]["level"] == "fail"


def test_freeze_not_counting_black(vrep):
    f = find(vrep, "freeze")
    assert len(f) == 1 and near(f[0]["start"], 5.0) and near(f[0]["end"], 8.0)


def test_stutter_single_repeated_frame(vrep):
    s = find(vrep, "stutter")
    assert len(s) == 1 and near(s[0]["start"], 9.24, 0.05)


def test_dropped_frames(vrep):
    g = find(vrep, "frame_gap")
    assert len(g) == 1 and near(g[0]["start"], 10.4, 0.05) and g[0]["value"] == 5
    assert vrep["video"]["summary"]["dropped_frames"] == 5


def test_video_summary_and_timeline(vrep):
    s = vrep["video"]["summary"]
    assert s["fps_measured"] == 25.0 and s["black_total"] == pytest.approx(2.0, abs=0.05)
    tl = vrep["video"]["timeline"]
    assert len(tl["t"]) == len(tl["luma"]) == len(tl["motion"]) == len(tl["brng"]) > 50
    assert vrep["verdict"] == "fail"


def test_flash(media):
    r = run(media["flash"])
    f = find(r, "flash")
    assert len(f) == 1 and near(f[0]["start"], 2.0, 0.15) and near(f[0]["end"], 4.0, 0.15)
    assert not find(r, "stutter")          # ช่วงกะพริบไม่ถูกนับเป็นเฟรมกระตุก


def test_ignore_head_and_levels(media):
    r = run(media["video"], ignore_head_sec=5.5, freeze_level="warn", stutter_level="off")
    assert not find(r, "black")                         # 3–5 s อยู่ในช่วงที่ไม่นับ
    f = find(r, "freeze")
    assert f and f[0]["start"] == pytest.approx(5.5) and f[0]["level"] == "warn"
    assert not find(r, "stutter")


# ---------------------------------------------------------------------- เสียง
@pytest.fixture(scope="module")
def arep(media):
    return run(media["audio"])


def test_loudness_matches_ffmpeg_meter(media, arep):
    p = arep["audio"]["programs"][0]
    assert p["integrated"] == pytest.approx(ebur128_integrated(media["audio"], "[0:a]"), abs=0.15)
    assert p["true_peak"] is not None and p["true_peak"] >= -0.5
    assert p["short_term_max"] is not None and p["momentary_max"] >= p["short_term_max"]


def test_audio_defects(arep):
    sil = find(arep, "silence")
    assert len(sil) == 1 and near(sil[0]["start"], 2.0) and near(sil[0]["end"], 5.0)
    d = find(arep, "dropout")
    assert len(d) == 1 and near(d[0]["start"], 7.0, 0.02) and d[0]["value"] == pytest.approx(50, abs=5)
    c = find(arep, "clipping")
    assert len(c) == 1 and near(c[0]["start"], 9.0) and near(c[0]["end"], 9.5)
    tp = find(arep, "true_peak")
    assert tp and near(tp[0]["start"], 9.0) and tp[0]["level"] == "fail"
    ph = find(arep, "phase")
    assert len(ph) == 1 and near(ph[0]["start"], 10.0, 0.15) and near(ph[0]["end"], 11.5, 0.15)
    assert find(arep, "integrated")[0]["level"] == "fail"
    assert arep["verdict"] == "fail"


def test_clean_file_and_mono_pairing(media):
    r = run(media["clean"])
    progs = r["audio"]["programs"]
    assert len(progs) == 1 and progs[0]["label"] == "A1 + A2" and progs[0]["channels"] == 2
    assert progs[0]["integrated"] == pytest.approx(ebur128_integrated(media["clean"], "[0:1][0:2]amerge=inputs=2,"), abs=0.15)
    # ตั้งเป้าให้ตรงกับไฟล์ -> ไม่มีอะไรผิดปกติ
    r2 = run(media["clean"], target_lufs=progs[0]["integrated"], momentary_level="off", short_term_level="off")
    assert r2["findings"] == [] and r2["verdict"] == "pass"


def test_spec_check(media):
    r = run(media["clean"], spec_container="mxf", spec_width="1920", spec_fps="25", spec_audio_streams="2")
    rows = {s["field"]: s["ok"] for s in r["spec"]}
    assert rows == {"container": False, "width": False, "fps": True, "audio_streams": True}
    assert len(find(r, "spec")) == 2


def test_plan_programs():
    mono = [{"order": i, "index": i + 1, "channels": 1} for i in range(5)]
    assert [p["label"] for p in plan_programs(mono, "auto")] == ["A1 + A2", "A3 + A4", "A5"]
    assert len(plan_programs(mono, "mono")) == 5
    st = [{"order": 0, "index": 1, "channels": 2}, {"order": 1, "index": 2, "channels": 6}]
    assert [p["channels"] for p in plan_programs(st, "auto")] == [2, 6]
    assert [p["label"] for p in plan_programs(st, "pair")] == ["A1 Ch1 + A1 Ch2", "A2 Ch1 + A2 Ch2", "A2 Ch3 + A2 Ch4",
                                                              "A2 Ch5 + A2 Ch6"]


def test_cancel(media):
    ev = threading.Event()
    ev.set()
    with pytest.raises(Cancelled):
        analyze(str(media["video"]), preset_values("ebu_r128"), cancel=ev)


def test_unreadable_file(tmp_path):
    bad = tmp_path / "broken.mxf"
    bad.write_bytes(b"not a media file" * 100)
    with pytest.raises(Exception):
        analyze(str(bad), preset_values("ebu_r128"))
