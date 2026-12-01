"""Real-file backend test: LUFS accuracy vs ffmpeg, black min-duration, error shots."""
import json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qcsuite.services.qc_manager import StreamableQCAnalyzer
from qcsuite.engine.analyzer import VideoAsset
from qcsuite.engine.error_shots import extract_error_shots
from qcsuite.settings import defaults

DEFAULT_SETTINGS = defaults("qc")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
files = sys.argv[1:] or ["LAI20260404_POMO_2.mxf"]
fails = []


def ffmpeg_ref(path, stream_idx, ch):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-filter_complex",
                        f"[0:a:{stream_idx}]pan=mono|c0=c{ch},ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    s = p.stderr[p.stderr.rfind("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+) LUFS", s).group(1))
    tp = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", s)
    return i, (None if not tp or tp.group(1) == "-inf" else float(tp.group(1)))


for fn in files:
    path = os.path.join(ROOT, "data", "input", fn)
    s = dict(DEFAULT_SETTINGS)
    t = time.time()
    res = StreamableQCAnalyzer(s).run_qc_stream(VideoAsset(path), min_silence_duration=s["min_silence_duration"])
    dt = time.time() - t
    ss = res["summary_status"]
    print(f"\n=== {fn}  ({res['metadata']['duration']}s media, {dt:.1f}s wall)  verdict={ss['verdict']}")
    print("   blacks:", [(b["start"], b["end"], b["duration"]) for b in res["black_periods"]][:6])
    a_streams = {}
    for tr in res["audio_tracks_stats"]:
        a_streams.setdefault(tr["stream_index"], []).append(tr)
    order = sorted(a_streams)
    for tr in res["audio_tracks_stats"]:
        ref_i, ref_tp = ffmpeg_ref(path, order.index(tr["stream_index"]), tr["channel_index"])
        mine = tr["integrated_lufs"]
        mine_tp = tr["true_peak_dbtp"]
        print(f"   T{tr['track_index']+1}: I={mine} (ffmpeg {ref_i})  TP={mine_tp} (ffmpeg {ref_tp})  silent={tr['is_silent_track']} "
              f"alerts={[(a['type'], a['start'], a['end'], a['level']) for a in tr['volume_alerts']][:4]} "
              f"silences={len(tr['silence_periods'])}")
        if mine is None:
            if ref_i > -69.9:
                fails.append(f"{fn} T{tr['track_index']+1}: reported silent but ffmpeg I={ref_i}")
        elif abs(mine - ref_i) > 0.15:
            fails.append(f"{fn} T{tr['track_index']+1}: I {mine} vs {ref_i}")
        if ref_tp is not None and mine_tp is not None and abs(mine_tp - ref_tp) > 0.15:
            fails.append(f"{fn} T{tr['track_index']+1}: TP {mine_tp} vs {ref_tp}")
    tl = res["loudness_timeline"]["tracks"]
    print("   timeline points/track:", [len(x["t"]) for x in tl], " json size KB:",
          round(len(json.dumps(res, ensure_ascii=False)) / 1024, 1))

    # min black duration filter: re-run cheaply by filtering
    if res["black_periods"]:
        longest = max(b["duration"] for b in res["black_periods"])
        s2 = dict(s, min_black_duration=longest + 0.01)
        r2 = StreamableQCAnalyzer(s2).run_qc_stream(VideoAsset(path))
        print(f"   min_black_duration={s2['min_black_duration']:.2f}s -> blacks {len(r2['black_periods'])} (expect 0)")
        if r2["black_periods"]:
            fails.append(f"{fn}: min_black_duration filter not applied")

    if ss["verdict"] != "PASSED":
        out = os.path.join("/tmp", "qcsuite_error_shots_test")
        info = extract_error_shots(path, res, out, pre=1.5, post=2.5, max_shots=3,
                                   log=lambda l, m: print("   [shots]", l, m))
        for sh in info["shots"]:
            fp = os.path.join(out, sh["file"]) if sh["file"] else None
            if not fp:
                fails.append(f"{fn}: shot {sh['index']} failed: {sh['error']}"); continue
            pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                            "stream=codec_type,codec_name,channels,start_time,duration:format=duration",
                                            "-of", "json", fp], capture_output=True, text=True).stdout)
            dur = float(pr["format"]["duration"])
            kinds = [x["codec_type"] for x in pr["streams"]]
            v = next(x for x in pr["streams"] if x["codec_type"] == "video")
            a = next((x for x in pr["streams"] if x["codec_type"] == "audio"), None)
            drift = abs(float(v.get("duration", dur)) - float(a.get("duration", dur))) if a else None
            want = sh["clip_end"] - sh["clip_start"]
            print(f"   shot{sh['index']}: {sh['labels']} [{sh['clip_start']}-{sh['clip_end']}] want {want:.2f}s got {dur:.2f}s "
                  f"streams={kinds} A/V dur diff={drift if drift is None else round(drift,3)}s")
            if abs(dur - want) > 0.2:
                fails.append(f"{fn}: shot{sh['index']} duration {dur} vs {want}")
            if a is None or (drift is not None and drift > 0.1):
                fails.append(f"{fn}: shot{sh['index']} A/V not in sync / missing audio")

print("\nRESULT:", "PASS" if not fails else "FAIL")
for f in fails:
    print("  -", f)
