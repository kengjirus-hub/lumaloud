"""Engine: ตรวจจับเหตุการณ์ที่ใส่ไว้ในไฟล์ทดสอบได้ตรงเวลา · ไม่แจ้งเกินในไฟล์ปกติ · ความเข้ากันได้กับระบบปลายทาง"""
from __future__ import annotations

import subprocess
import threading

import pytest

from lumaloud.engine import binaries, compat
from lumaloud.engine.analyze import analyze
from lumaloud.engine.audio import plan_programs
from lumaloud.engine.proc import Cancelled
from lumaloud.settings import PROFILE_DEFAULTS


def run(path, **over):
    st = dict(PROFILE_DEFAULTS)
    st.update(over)
    return analyze(str(path), st)


def find(r, check):
    return [f for f in r["findings"] if f["check"] == check]


def entry(r, cid):
    return next(c for c in r["compat"] if c["id"] == cid)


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


def test_no_verdict_in_report(vrep):
    assert "verdict" not in vrep and "spec" not in vrep
    assert all("level" not in f for f in vrep["findings"]) and all("level" not in s for s in vrep["summary"])


def test_black(vrep):
    b = find(vrep, "black")
    assert len(b) == 1 and near(b[0]["start"], 3.0) and near(b[0]["end"], 5.0)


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
    assert "brng_over_sec" in s and "brng_spans" in s
    tl = vrep["video"]["timeline"]
    assert len(tl["t"]) == len(tl["luma"]) == len(tl["motion"]) == len(tl["brng"]) > 50
    assert entry(vrep, "legal_range")["status"] in ("ok", "no")


def test_flash(media):
    r = run(media["flash"])
    f = find(r, "flash")
    assert len(f) == 1 and near(f[0]["start"], 2.0, 0.15) and near(f[0]["end"], 4.0, 0.15)
    assert not find(r, "stutter")          # ช่วงกะพริบไม่ถูกนับเป็นเฟรมกระตุก


def test_ignore_head_and_toggles(media):
    r = run(media["video"], ignore_head_sec=5.5, stutter_on=False)
    assert not find(r, "black")                         # 3–5 s อยู่ในช่วงที่ไม่นับ
    f = find(r, "freeze")
    assert f and f[0]["start"] == pytest.approx(5.5)
    assert not find(r, "stutter")                       # ปิดหัวข้อ = ไม่ตรวจจับ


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
    ph = find(arep, "phase")
    assert len(ph) == 1 and near(ph[0]["start"], 10.0, 0.15) and near(ph[0]["end"], 11.5, 0.15)
    # ค่าที่เทียบกับเกณฑ์ (Loudness / True Peak) ไม่เป็นเหตุการณ์ แต่ไปอยู่ใน compat
    assert {f["check"] for f in arep["findings"]} <= {"silence", "dropout", "clipping", "phase"}
    r128 = entry(arep, "ebu_r128")
    tp = next(x for x in r128["rows"] if x["label"] == "True Peak")
    assert r128["status"] == "no" and tp["ok"] is False          # True Peak ≥ -0.5 dBTP เกิน -1
    assert entry(arep, "legal_range")["status"] == "na"           # ไม่มีภาพ


def test_meter_track(arep):
    """ค่าทุก 100 ms สำหรับ Loudness meter ระหว่างเล่น: ตรงกับค่าสรุปของรายงาน"""
    p = arep["audio"]["programs"][0]
    m = p["meter"]
    assert m["step"] == 0.1 and m["n"] >= 115                          # ไฟล์ทดสอบยาว ~12 s
    assert all(len(m[k]) == m["n"] for k in ("m", "s", "i", "tp"))
    assert len(m["peak"]) == p["channels"] and all(len(x) == m["n"] for x in m["peak"])
    assert max(m["s"]) / 10 == pytest.approx(p["short_term_max"], abs=0.15)
    assert m["i"][-1] / 10 == pytest.approx(p["integrated"], abs=0.15)  # Integrated สะสมถึงท้ายไฟล์ = ค่ารวม
    assert max(x for ch in m["peak"] for x in ch) / 10 == pytest.approx(p["sample_peak"], abs=0.15)
    assert max(m["m"][25:50]) == -700                                    # ช่วงเงียบ 2–5 s (Momentary ช้ากว่า 0.4 s)


def test_clean_file_and_mono_pairing(media):
    r = run(media["clean"])
    progs = r["audio"]["programs"]
    assert len(progs) == 1 and progs[0]["label"] == "A1 + A2" and progs[0]["channels"] == 2
    assert progs[0]["integrated"] == pytest.approx(ebur128_integrated(media["clean"], "[0:1][0:2]amerge=inputs=2,"), abs=0.15)
    assert r["findings"] == []
    assert entry(r, "legal_range")["status"] == "ok"             # ไฟล์ทดสอบจำกัดช่วง 17–234


def test_compat_evaluate():
    rep = {"audio": {"programs": [{"label": "A1", "integrated": -23.4, "true_peak": -1.5, "short_term_max": -17.0,
                                   "silent": False}]}, "video": None}
    st = {c["id"]: c["status"] for c in compat.evaluate(rep)}
    assert st == {"ebu_r128": "ok", "ebu_r128_s1": "no", "atsc_a85": "no", "arib_trb32": "ok", "streaming": "no",
                  "podcast": "no", "legal_range": "na"}
    assert compat.supported(compat.evaluate(rep)) == ["EBU R128", "ARIB TR-B32"]
    # ไม่มีเสียง / รายงานเก่าที่ไม่มีค่า brng_over_sec = ประเมินไม่ได้
    old = {"audio": {"programs": [{"label": "A1", "integrated": None, "silent": True}]},
           "video": {"summary": {"brng_max_pct": 3.0}}}
    assert {c["status"] for c in compat.evaluate(old)} == {"na"}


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
        analyze(str(media["video"]), dict(PROFILE_DEFAULTS), cancel=ev)


def test_unreadable_file(tmp_path):
    bad = tmp_path / "broken.mxf"
    bad.write_bytes(b"not a media file" * 100)
    with pytest.raises(Exception):
        analyze(str(bad), dict(PROFILE_DEFAULTS))
