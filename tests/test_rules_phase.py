"""
กฎตัดสิน Pass / Fail (qc_rules) · Phase / Polarity Checker · Metadata level=ignore
ตัวกรอง Monitoring (วันเวลา / เฉพาะของฉัน) · Force -> Success · Analytics ตามกฎ · JSON ไม่มี NaN

รัน:  .venv/bin/python -m pytest tests/test_rules_phase.py -q
"""
import json
import math
import subprocess
import time

import numpy as np
import pytest

from test_system_roles import FFMPEG, H, Env, media, needs_ffmpeg  # noqa: F401  (media = fixture)

from qcsuite.engine import qc_rules  # noqa: E402
from qcsuite.engine.jsonsafe import json_safe  # noqa: E402
from qcsuite.engine.metadata_rules import evaluate, validate  # noqa: E402
from qcsuite.engine.phase import PhaseAccumulator, auto_pairs, parse_pairs, resolve_pairs, validate_pairs_spec  # noqa: E402
from qcsuite.settings.presets import PRESETS  # noqa: E402

ALL_RULES = [qc_rules.param_key(k) for k in qc_rules.RULE_KEYS]


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


# ======================================================================= qc_rules (pure)
def test_defaults_match_previous_behaviour():
    s = {"has_black_frames": True}
    assert qc_rules.evaluate(s, qc_rules.rules_from(None))["verdict"] == "FAILED"
    s = {"has_silence": True, "has_low_volume_alert": True, "has_high_volume_alert": True}
    assert qc_rules.evaluate(s, qc_rules.rules_from(None))["verdict"] == "WARNING"
    assert qc_rules.evaluate({}, qc_rules.rules_from(None))["verdict"] == "PASSED"


def test_levels_fail_warn_ignore():
    s = {"mono_sum_would_clip": True, "has_true_peak_over": True}
    r = qc_rules.rules_from({"rule_mono_clip": "warn", "rule_true_peak": "ignore"})
    ev = qc_rules.evaluate(s, r)
    assert ev == {"verdict": "WARNING", "failed": [], "warned": ["mono_clip"], "ignored": ["true_peak"]}
    qc_rules.apply(s, r)
    assert qc_rules.levels_of(s) == {"mono_clip": "warn"}            # ignore ไม่ถูกนับ
    assert qc_rules.level_of(s, "true_peak") == "ignore"


def test_invalid_rule_value_falls_back_to_default():
    assert qc_rules.rules_from({"rule_black": "nope"})["black"] == "fail"


def test_metadata_policy():
    mc = {"enabled": True, "passed": False, "errors": 1, "warnings": 1}
    for lv, verdict, stops in (("fail", "FAILED", True), ("warn", "WARNING", False), ("ignore", "PASSED", False)):
        r = qc_rules.rules_from({"rule_metadata": lv})
        assert qc_rules.evaluate({}, r, mc)["verdict"] == verdict, lv
        assert qc_rules.metadata_stops_qc(mc, r) is stops, lv


def test_presets_do_not_override_rules():
    for p in PRESETS:
        assert not [k for k in p.settings() if k.startswith(qc_rules.PREFIX)], p.key


# ======================================================================= Metadata Rule level=ignore
def test_metadata_rule_ignore_is_not_checked():
    cfg = validate({"rules": [{"field": "video.width", "op": "eq", "value": 1920, "level": "ignore"},
                              {"field": "video.height", "op": "eq", "value": 1080, "level": "warning"}]})
    out = evaluate(cfg, {"video": {"width": 720, "height": 576}})
    assert out["rules_count"] == 1 and out["errors"] == 0 and out["warnings"] == 1 and out["passed"]


# ======================================================================= phase (pure)
def test_pair_parsing():
    assert parse_pairs("1-2, 3/4", 0) == [(0, 1), (2, 3)]
    assert parse_pairs("1-2, 5-6", 4) == [(0, 1)]                    # ไฟล์มี track ไม่ถึง -> ข้าม
    # ไม่รู้ layout (เช่น MXF 8 ch "unknown") -> จับคู่เรียง · รู้ว่าเป็น 5.1 / 7.1 -> L/R + Ls/Rs (ข้าม C/LFE)
    assert auto_pairs([[0, 1, 2, 3, 4, 5], [6], [7], [8]]) == [(0, 1), (2, 3), (4, 5), (6, 7)]
    assert auto_pairs([[0, 1, 2, 3, 4, 5], [6], [7]], ["5.1", "mono", "mono"]) == [(0, 1), (4, 5), (6, 7)]
    assert auto_pairs([list(range(8))], ["8 channels"]) == [(0, 1), (2, 3), (4, 5), (6, 7)]
    assert auto_pairs([list(range(8))], ["7.1"]) == [(0, 1), (4, 5), (6, 7)]
    # ระบุด้วย Audio Track + Channel
    assert parse_pairs("A1Ch1-A1Ch2, A1:3-A1:4", [[0, 1, 2, 3]]) == [(0, 1), (2, 3)]
    assert parse_pairs("A1-A2, A2Ch1-A3Ch1", [[0], [1]]) == [(0, 1)]          # A3 ไม่มี -> ข้าม
    assert resolve_pairs("oops", [[0], [1]])[0] == [(0, 1)]           # ผิดรูปแบบ -> auto + warning
    validate_pairs_spec("auto")
    with pytest.raises(ValueError):
        validate_pairs_spec("abc")


def _run_phase(left, right, sr=48000, chunk=4800):
    acc = PhaseAccumulator([(0, 1)])
    for i in range(0, left.size, chunk):
        acc.add(0, left[i:i + chunk], sr)
        acc.add(1, right[i:i + chunk], sr)
    return acc.finalize({"phase_invert_threshold": -0.5, "phase_out_threshold": -0.3, "phase_min_duration": 1.0})["pairs"][0]


def test_phase_detection():
    sr = 48000
    t = np.arange(sr * 8) / sr
    sig = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    assert _run_phase(sig, sig)["status"] == "mono"
    inv = _run_phase(sig, -sig)
    assert inv["polarity_inverted"] and inv["correlation"] <= -0.99
    flip = sig.copy()
    flip[3 * sr:5 * sr] *= -1
    p = _run_phase(sig, flip)
    assert not p["polarity_inverted"] and len(p["out_of_phase_periods"]) == 1
    r = p["out_of_phase_periods"][0]
    assert 2.5 <= r["start"] <= 3.5 and 4.5 <= r["end"] <= 5.5
    quiet = np.zeros_like(sig)
    assert _run_phase(quiet, quiet)["status"] == "no_signal"


# ======================================================================= JSON NaN
def test_json_safe():
    out = json_safe({"a": [1.5, float("nan"), float("inf"), np.float32("nan"), np.int64(3)], "b": (1, -math.inf)})
    assert json.dumps(out, allow_nan=False) == '{"a": [1.5, null, null, null, 3], "b": [1, null]}'


def test_api_never_returns_nan(env):
    rep = {"metadata": {"filename": "n.mxf"}, "summary_status": {"verdict": "PASSED"},
           "loudness_timeline": {"tracks": [{"m": [1.6, float("nan")]}]}}
    (env.root / "data" / "output" / "n_20260101_000000_qc_report.json").write_text(json.dumps(rep))   # รายงานเก่า (มี NaN)
    r = env.c["admin"].get("/api/file-report?file=n.mxf")
    assert "NaN" not in r.get_data(as_text=True) and r.json["report"]["loudness_timeline"]["tracks"][0]["m"][1] is None


# ======================================================================= end-to-end
def _make_phase_file(path, expr):
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=gray:s=320x240:d=8:r=25", "-f", "lavfi", "-i",
                    f"aevalsrc={expr}:s=48000:d=8", "-shortest", "-c:v", "mpeg2video", "-c:a", "pcm_s16le", str(path)],
                   check=True)


@needs_ffmpeg
def test_rules_change_verdict_and_sorting(env, media):
    a = env.c["admin"]
    base = env.run_qc("admin", [env.add_media(media, "r0.mxf")])[0]
    assert base["verdict"] == "FAILED" and "fail" in base["issue_levels"]
    assert a.post("/api/settings", json={k: "warn" for k in ALL_RULES}, headers=H).status_code == 200
    j = env.run_qc("admin", [env.add_media(media, "r1.mxf")])[0]
    assert j["verdict"] == "WARNING" and j["disposition"] == "passed" and set(j["issue_levels"]) == {"warn"}
    a.post("/api/settings", json={k: "ignore" for k in ALL_RULES}, headers=H)
    j = env.run_qc("admin", [env.add_media(media, "r2.mxf")])[0]
    rep = a.get(f"/api/qc/result?id={j['id']}").json
    assert j["verdict"] == "PASSED" and j["issues"] == [] and rep["summary_status"]["rule_ignored"]


@needs_ffmpeg
def test_phase_end_to_end(env, tmp_path):
    a = env.c["admin"]
    _make_phase_file(tmp_path / "oop.mov", "0.05*sin(2*PI*440*t)|if(between(t\\,3\\,5)\\,-1\\,1)*0.05*sin(2*PI*440*t)")
    _make_phase_file(tmp_path / "inv.mov", "0.05*sin(2*PI*440*t)|-0.05*sin(2*PI*440*t)")
    a.post("/api/settings", json={"rule_loudness": "ignore", "rule_phase_out": "fail"}, headers=H)
    j = env.run_qc("admin", [env.add_media(tmp_path, "p1.mov", "oop.mov")])[0]
    rep = a.get(f"/api/qc/result?id={j['id']}").json
    assert j["verdict"] == "FAILED" and rep["summary_status"]["has_out_of_phase"]
    assert any("PHASE" in s["kinds"] for s in rep["error_shots"]["shots"])
    j = env.run_qc("admin", [env.add_media(tmp_path, "p2.mov", "inv.mov")])[0]
    rep = a.get(f"/api/qc/result?id={j['id']}").json
    assert rep["summary_status"]["phase_inverted_pairs"] == ["A1 Ch1/Ch2"] and j["verdict"] == "FAILED"
    # ปิดการตรวจ -> ไม่มีผล phase
    a.post("/api/settings", json={"phase_check_enabled": False}, headers=H)
    j = env.run_qc("admin", [env.add_media(tmp_path, "p3.mov", "inv.mov")])[0]
    rep = a.get(f"/api/qc/result?id={j['id']}").json
    assert rep["phase_check"]["pairs"] == [] and not rep["summary_status"]["has_phase_inverted"]


@needs_ffmpeg
def test_metadata_warn_policy_continues_full_qc(env, media):
    a = env.c["admin"]
    a.post("/api/metadata-rules", json={"enabled": True, "on_pass": "full_qc", "rules": [
        {"name": "4K only", "field": "video.width", "op": "eq", "value": 3840, "level": "error"}]}, headers=H)
    j = env.run_qc("admin", [env.add_media(media, "m0.mxf", "good.mxf")])[0]
    assert j["qc_mode"] == "metadata_only" and j["verdict"] == "FAILED"
    a.post("/api/settings", json={"rule_metadata": "warn"}, headers=H)
    j = env.run_qc("admin", [env.add_media(media, "m1.mxf", "good.mxf")])[0]
    assert j["qc_mode"] == "full" and j["verdict"] in ("WARNING", "FAILED")
    assert "metadata" in a.get(f"/api/qc/result?id={j['id']}").json["summary_status"]["rule_warned"]


@needs_ffmpeg
def test_feed_filters_force_and_analytics(env, media):
    a, op = env.c["admin"], env.c["operator"]
    env.run_qc("operator", [env.add_media(media, "x.mxf")])           # bad -> FAILED
    t_mid = time.time() + 0.5
    time.sleep(1.2)
    env.run_qc("admin", [env.add_media(media, "y.mxf")])
    names = lambda q, c=a: sorted(i["filename"] for i in c.get(f"/api/monitor/feed?{q}").json["items"])
    assert names("") == ["x.mxf", "y.mxf"]
    assert names("mine=1") == ["y.mxf"] and names("mine=1", op) == ["x.mxf"]
    assert names(f"since={t_mid}") == ["y.mxf"] and names(f"until={t_mid}") == ["x.mxf"]

    assert a.post("/api/task/force", json={"filename": "x.mxf"}, headers=H).status_code == 200
    it = next(i for i in a.get("/api/monitor/feed").json["items"] if i["filename"] == "x.mxf")
    assert it["dispo"] == "passed" and it.get("forced_by") and not it["superseded"]
    d = a.get("/api/analytics?days=1").json
    assert d["totals"]["forced_files"] == 1
    assert next(r for r in d["recent_failures"] if r["filename"] == "x.mxf")["forced"]

    # Update -> รอบเก่าเป็น superseded แม้กรองให้เหลือแต่ช่วงเวลาของรอบเก่า (Update/Force ไม่ขึ้นผิด)
    t_old = time.time()
    time.sleep(1.2)
    a.post("/api/task/update", json={"filename": "y.mxf"}, headers=H)
    env.wait_jobs([j["id"] for j in env.m.list_jobs()])
    old = [i for i in a.get(f"/api/monitor/feed?until={t_old}").json["items"] if i["filename"] == "y.mxf"]
    assert len(old) == 1 and old[0]["superseded"] and old[0]["dispo"] == "superseded"


# ======================================================================= ความเงียบ: Stream vs Channel (ตรวจย้อนได้)
from qcsuite.engine.loudness import silence_groups, silence_issues  # noqa: E402


def _trk(ti, stream, ch, silent, peak=-120.0):
    return {"track_index": ti, "stream_index": stream, "channel_index": ch, "is_silent_track": silent,
            "max_peak_dbfs": peak if silent else -6.0}


def test_silence_groups_one_8ch_stream():
    """ไฟล์ stream เดียว 8 ch ใช้จริง Ch 1–4 -> 'Channel ว่าง' ไม่ใช่ 'Track ไม่มีเสียง' """
    tracks = [_trk(i, 1, i, i >= 4) for i in range(8)]
    g = silence_groups(tracks, "x.mxf")
    assert len(g) == 1 and not g[0]["whole"] and g[0]["silent_channels"] == [5, 6, 7, 8]
    assert g[0]["stream_no"] == 1 and g[0]["stream_index"] == 1 and g[0]["digital"]
    assert "-map 0:a:0" in g[0]["verify_cmd"] and "c0=c4" in g[0]["verify_cmd"]
    (key, text), = silence_issues(g)
    assert key == "silent_channel" and "Audio Track A1" in text and "Ch 5–8" in text and "8 ch" in text and "T5" not in text


def test_silence_groups_mono_streams_merged():
    tracks = [_trk(i, i + 1, 0, i >= 2) for i in range(8)]          # 8 mono stream, A3–A8 เงียบ
    g = silence_groups(tracks)
    assert [x["stream_no"] for x in g] == [3, 4, 5, 6, 7, 8] and all(x["whole"] for x in g)
    (key, text), = silence_issues(g)                                  # รวมเป็นบรรทัดเดียว
    assert key == "silent_track" and "Audio Track A3–A8" in text and "6 track" in text


def test_silence_not_digital_reports_peak():
    g = silence_groups([_trk(0, 0, 0, False), _trk(1, 0, 1, True, peak=-82.5)])
    assert not g[0]["digital"] and g[0]["max_peak_dbfs"] == -82.5
    assert "-82.5 dBFS" in silence_issues(g)[0][1]


def test_silent_channel_rule_and_legacy_reports():
    s = {"silent_channels": [5, 6]}
    assert qc_rules.evaluate(s, qc_rules.rules_from({"rule_silent_channel": "warn"}))["verdict"] == "WARNING"
    assert qc_rules.evaluate(s, qc_rules.rules_from(None))["verdict"] == "FAILED"
    # รายงานเก่า (ก่อนแยก): ใช้ระดับของ silent_track ที่บันทึกไว้
    assert qc_rules.level_of({"rules": {"silent_track": "warn"}}, "silent_channel") == "warn"


@needs_ffmpeg
def test_silent_channels_end_to_end(env, tmp_path):
    """สร้างไฟล์จริง: stream เดียว 8 ch (Ch 5–8 = 0) แล้วยืนยันกับ ffmpeg astats ว่าเงียบจริง"""
    src = tmp_path / "one8.mov"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=gray:s=320x240:d=5:r=25", "-f", "lavfi", "-i",
                    "aevalsrc=0.05*sin(2*PI*440*t)|0.05*sin(2*PI*440*t)|0.05*sin(2*PI*550*t)|0.05*sin(2*PI*550*t)|0|0|0|0:s=48000:d=5",
                    "-shortest", "-c:v", "mpeg2video", "-c:a", "pcm_s24le", str(src)], check=True)
    a = env.c["admin"]
    a.post("/api/settings", json={"rule_loudness": "ignore", "rule_silent_channel": "warn"}, headers=H)
    j = env.run_qc("admin", [env.add_media(tmp_path, "s8.mov", "one8.mov")])[0]
    rep = a.get(f"/api/qc/result?id={j['id']}").json
    s = rep["summary_status"]
    assert s["silent_tracks"] == [] and s["silent_channels"] == [5, 6, 7, 8]
    assert j["verdict"] == "WARNING" and any("Ch 5–8" in i for i in j["issues"])
    assert not any("ไม่มีเสียงใน Track" in i for i in j["issues"])
    # ข้อเท็จจริงจาก ffmpeg (อิสระจาก engine): ch5 = -inf, ch1 มีสัญญาณ
    def peak(c):
        out = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", str(src), "-map", "0:a:0", "-af",
                              f"pan=mono|c0=c{c},astats=metadata=0:measure_perchannel=none:measure_overall=Peak_level",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
        return out.split("Peak level dB:")[-1].split()[0]
    assert peak(4) == "-inf" and peak(0) != "-inf"


# ======================================================================= Audio Track / Channel (ตามโครงสร้างไฟล์จริง)
from qcsuite.engine.loudness import audio_layout, layout_text  # noqa: E402
from qcsuite.services.qc_manager import audio_layout_alert  # noqa: E402
from qcsuite.settings import AppConfig  # noqa: E402


def test_audio_layout_labels():
    one8 = [_trk(i, 1, i, False) for i in range(8)]
    lay = audio_layout(one8)
    assert lay[2]["label"] == "A1 Ch3" and lay[2]["track_no"] == 1 and lay[2]["channels"] == 8
    assert layout_text(one8) == "1 Audio Track (8 ch)"
    mono = [_trk(i, i + 1, 0, False) for i in range(4)]
    assert audio_layout(mono)[3]["label"] == "A4" and layout_text(mono) == "4 Audio Track (1+1+1+1 ch)"


def test_track_and_channel_counts():
    assert audio_layout_alert(1, 8, [8], 1, 8) is None
    assert audio_layout_alert(1, 8, [8], None, None) is None
    a = audio_layout_alert(1, 8, [8], 8, None)                       # ตั้ง 8 track แต่ไฟล์มี 1 track 8 ch
    assert a["actual_tracks"] == 1 and a["expected_tracks"] == 8 and "1 Audio Track" in a["message"]
    a = audio_layout_alert(1, 8, [8], None, 4)
    assert a["actual_channels"] == 8 and a["expected_channels"] == 4 and a["actual"] == 8


def test_settings_migration_moves_old_track_count(tmp_path):
    (tmp_path / "data" / "state").mkdir(parents=True)
    (tmp_path / "data" / "state" / "settings.json").write_text(json.dumps({"expected_audio_tracks": 8, "rule_silent_track": "warn"}))
    c = AppConfig(root=tmp_path)
    assert c["expected_audio_tracks"] is None and c["expected_audio_channels"] == 8 and c["rule_silent_channel"] == "warn"
    c.update({"expected_audio_tracks": 1, "rule_silent_channel": "fail"}, True)    # บันทึกแล้ว = schema ใหม่ ไม่ migrate ซ้ำ
    c2 = AppConfig(root=tmp_path)
    assert c2["expected_audio_tracks"] == 1 and c2["expected_audio_channels"] == 8 and c2["rule_silent_channel"] == "fail"


@needs_ffmpeg
def test_one_track_eight_channels_end_to_end(env, tmp_path):
    """MXF แบบ 1 Audio Track × 8 ch (Ch1–2 stereo, Ch3–8 ว่าง) — โครงสร้างเดียวกับไฟล์ใน data/passed"""
    src = tmp_path / "t8.mxf"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=5", "-f", "lavfi", "-i",
                    "aevalsrc=0.1*sin(2*PI*440*t)|0.1*sin(2*PI*440*t)|0|0|0|0|0|0:s=48000:d=5",
                    "-shortest", "-c:v", "mpeg2video", "-c:a", "pcm_s24le", "-f", "mxf", str(src)], check=True)
    a = env.c["admin"]
    a.post("/api/settings", json={"rule_loudness": "ignore", "rule_silent_channel": "warn",
                                  "expected_audio_tracks": 1, "expected_audio_channels": 8}, headers=H)
    j = env.run_qc("admin", [env.add_media(tmp_path, "x8.mxf", "t8.mxf")])[0]
    rep = a.get(f"/api/qc/result?id={j['id']}").json
    s = rep["summary_status"]
    assert not s["has_audio_track_mismatch"] and s["silent_channels"] == [3, 4, 5, 6, 7, 8]
    assert [t["label"] for t in rep["audio_tracks_stats"]][:3] == ["A1 Ch1", "A1 Ch2", "A1 Ch3"]
    assert any("Audio Track A1" in i and "Ch 3–8" in i for i in j["issues"]) and j["verdict"] == "WARNING"
    pairs = {p["label"]: p["status"] for p in rep["phase_check"]["pairs"]}
    assert pairs["A1 Ch1/Ch2"] in ("mono", "normal") and pairs["A1 Ch3/Ch4"] == "no_signal"
    # ตั้งจำนวนผิด -> ข้อความบอกโครงสร้างจริงของไฟล์
    a.post("/api/settings", json={"expected_audio_tracks": 8, "expected_audio_channels": None}, headers=H)
    j = env.run_qc("admin", [env.add_media(tmp_path, "y8.mxf", "t8.mxf")])[0]
    assert j["verdict"] == "FAILED" and any("1 Audio Track (8 ch)" in i for i in j["issues"])


# ======================================================================= Auto (Loop Monitor): รูปแบบไฟล์
from qcsuite.services.loop_monitor import LoopMonitor  # noqa: E402


def test_loop_pattern_matching():
    m = LoopMonitor.matches
    assert m("C00040300 homg-tha30_Sec (1).MXF", "*.mxf")            # ตัวพิมพ์ใหญ่ (ไฟล์จริงจากกล้อง/ตัดต่อ)
    assert not m("x.mp4", "*.mxf") and m("x.mp4", "*.mxf, *.mp4") and m("x.MOV", "*.*")
    assert not m("notes.txt", "*.*") and not m("x.mxf.part", "*.*")    # ไม่ใช่ไฟล์วิดีโอ


@needs_ffmpeg
def test_auto_picks_uppercase_and_reports_unmatched(env, media):
    import os
    import shutil
    from pathlib import Path
    a = env.c["admin"]
    a.post("/api/settings", json={"loop_interval_seconds": 1, "loop_file_pattern": "*.mxf"}, headers=H)
    inp = Path(env.m.input_dir)
    for n in ("UPPER.MXF", "clip.mp4"):
        shutil.copy(media / "good.mxf", inp / n)
        old = time.time() - 30
        os.utime(inp / n, (old, old))
    a.post("/api/monitor/mode", json={"mode": "auto"}, headers=H)
    t0 = time.time()
    while time.time() - t0 < 30 and env.svc.loop.get_status()["processed_count"] < 1:
        time.sleep(0.2)
    st = a.get("/api/monitor/mode").json["loop"]
    a.post("/api/monitor/mode", json={"mode": "manual"}, headers=H)
    assert {j["filename"] for j in env.m.list_jobs()} == {"UPPER.MXF"}
    assert st["scan"]["unmatched"] == ["clip.mp4"] and st["file_pattern"] == "*.mxf"
