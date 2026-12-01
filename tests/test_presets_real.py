"""
Preset behaviour on real files: Baton Standard vs EBU R128 vs default
  .venv/bin/python tests/test_presets_real.py LAI20260404_POMO_2.mxf
"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from qcsuite.engine.analyzer import VideoAsset
from qcsuite.services.qc_manager import StreamableQCAnalyzer
from qcsuite.settings import defaults
from qcsuite.settings.presets import PRESET_MAP

fails = []


def run(fn, s):
    res = StreamableQCAnalyzer(s).run_qc_stream(VideoAsset(os.path.join(ROOT, "data", "input", fn)),
                                                min_silence_duration=s["min_silence_duration"])
    return res


def check(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c:
        fails.append(m)


fn = sys.argv[1] if len(sys.argv) > 1 else "LAI20260404_POMO_2.mxf"
out = {}
for key in ("default", "ebu_r128", "baton_standard"):
    s = defaults("qc") if key == "default" else PRESET_MAP[key].settings()
    r = run(fn, s)
    blacks = r["black_periods"]
    sil = sum(len(t["silence_periods"]) for t in r["audio_tracks_stats"])
    m_alerts = sum(1 for t in r["audio_tracks_stats"] for a in t["volume_alerts"] if a.get("meter") == "M")
    std = r["loudness_standard"]
    out[key] = dict(blacks=blacks, sil=sil, m=m_alerts, std=std, verdict=r["summary_status"]["verdict"])
    print(f"{key:15s} verdict={out[key]['verdict']:7s} blacks={[(b['start'], b['duration']) for b in blacks]} "
          f"silences={sil} M-alerts={m_alerts} target={std['target_lufs']}±{std['tolerance_lu']}")

# POMO_2: black 1.08→3.40 = 2.32 s ; silence ~3.2 s
check(len(out["default"]["blacks"]) == 1, "default (1-frame) detects the 2.32 s black")
check(len(out["baton_standard"]["blacks"]) == 1, "Baton (≥2 s, 98%) still detects the 2.32 s black")
check(out["ebu_r128"]["std"]["tolerance_lu"] == 0.5, "EBU R128 report uses ±0.5 LU")
check(out["baton_standard"]["std"]["tolerance_lu"] == 1.0, "Baton report uses ±1 LU")

# Baton min black 2.0s: a black of < 2 s must be ignored -> raise to 2.4 to prove the threshold is applied
s = PRESET_MAP["baton_standard"].settings(); s["min_black_duration"] = 2.4
check(len(run(fn, s)["black_periods"]) == 0, "Baton threshold is enforced (2.32 s < 2.4 s -> ignored)")

# momentary check: ตั้งเกณฑ์ M ต่ำกว่าค่าสูงสุดที่วัดได้ของไฟล์นี้ 3 LU -> ต้องมี alert (meter=M) เกินเกณฑ์จริง
s = PRESET_MAP["ebu_r128"].settings()
base = run(fn, s)
peak_m = max((t["max_momentary_lufs"] for t in base["audio_tracks_stats"] if not t.get("is_silent_track")), default=None)
if peak_m is None or peak_m <= -69.9:
    print("  SKIP momentary check (ไฟล์ไม่มีเสียง)")
else:
    lim = round(peak_m - 3, 1)
    s.update(momentary_max_lufs=max(-30.0, lim), loudness_alert_min_duration=0.1)
    lim = s["momentary_max_lufs"]
    if lim >= peak_m:
        print(f"  SKIP momentary check (ไฟล์เบาเกิน: M สูงสุด {peak_m} LUFS ต่ำกว่าเกณฑ์ต่ำสุดที่ตั้งได้ -30)")
    else:
        r = run(fn, s)
        mm = [a for t in r["audio_tracks_stats"] for a in t["volume_alerts"] if a.get("meter") == "M"]
        check(len(mm) > 0 and all(a["level"] > lim for a in mm), f"momentary limit {lim} LUFS produces M alerts ({len(mm)})")

print("\nRESULT:", "PASS" if not fails else f"FAIL ({len(fails)})")
sys.exit(1 if fails else 0)
