"""End-to-end API test against a running server (real MXF files):
login -> settings -> QC -> report -> shots -> Failed/Success sorting -> Update / Force.

  python tests/test_e2e_api.py http://127.0.0.1:8090 admin@example.com Passw0rd123
  ต้องมี data/input/E2E_POMO_2.mxf และ E2E_BLACK.mxf (ไฟล์ที่ไม่ผ่าน QC) · เซิร์ฟเวอร์ใช้ root อื่น: QC_E2E_DATA=<root>/data
"""
import http.cookiejar, json, os, sys, time, urllib.request, urllib.error

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"
EMAIL = sys.argv[2] if len(sys.argv) > 2 else "e2e-admin@test.local"
PASSWORD = sys.argv[3] if len(sys.argv) > 3 else "E2eTest12345"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("QC_E2E_DATA") or os.path.join(ROOT, "data")   # โฟลเดอร์ data ของเซิร์ฟเวอร์ที่ทดสอบ
fails = []
_jar = http.cookiejar.CookieJar()
_op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_jar))


def call(path, body=None, method=None):
    req = urllib.request.Request(BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Requested-With": "QCSuite"})
    try:
        with _op.open(req, timeout=600) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


# 0) login (register first admin if the DB is empty)
st, _ = call("/auth/login", {"email": EMAIL, "password": PASSWORD})
if st != 200:
    st, _ = call("/auth/register", {"email": EMAIL, "name": "E2E Admin", "password": PASSWORD})
check(st in (200, 201), f"login as {EMAIL} ({st})")
st, me = call("/auth/me")
check(st == 200 and me["user"]["is_admin"], "logged in user is admin")

# 1) settings round-trip (incl. new keys) + persistence file
st, s = call("/api/settings")
check(st == 200 and "loudness_target_lufs" in s["current"] and "input_dir" in s["current"], "GET /api/settings (admin view)")
ORIGINAL = {k: s["current"][k] for k in ("min_black_duration", "error_shot_pre_roll", "error_shot_post_roll")}
st, r = call("/api/settings", {"min_black_duration": 0.5, "error_shot_pre_roll": 1.0, "error_shot_post_roll": 3.0})
check(st == 200 and r["settings"]["min_black_duration"] == 0.5 and r["settings"]["error_shot_post_roll"] == 3.0,
      "POST settings saves min_black_duration / pre / post")
check(os.path.exists(os.path.join(DATA, "state", "settings.json")), "data/state/settings.json persisted")

# 2) run QC on two copies via API, with dispositions
st, r = call("/api/qc/start", {"filenames": ["E2E_POMO_2.mxf", "E2E_BLACK.mxf"], "settings": r["settings"]})
check(st == 200 and len(r["jobs"]) == 2, "queued 2 jobs")
ids = {j["filename"]: j["id"] for j in r["jobs"]}
saw_live_lufs = False
t0 = time.time()
while time.time() - t0 < 400:
    _, jl = call("/api/qc/jobs")
    js = {j["id"]: j for j in jl["jobs"]}
    for j in js.values():
        if j["status"] == "running" and j.get("audio_lufs"):
            saw_live_lufs = True
    if all(js[i]["status"] in ("completed", "error", "cancelled") for i in ids.values()):
        break
    time.sleep(0.4)
check(saw_live_lufs, "live job state carried audio_lufs (graph feed)")
for fn, jid in ids.items():
    j = js[jid]
    check(j["status"] == "completed", f"{fn} completed (got {j['status']} {j.get('error')})")
    st, rep = call(f"/api/qc/result?id={jid}")
    check(st == 200 and rep.get("report_file"), f"{fn} result has report_file")
    check("loudness_timeline" in rep and rep["loudness_timeline"]["tracks"], f"{fn} has loudness_timeline")
    check(all("integrated_lufs" in t for t in rep["audio_tracks_stats"]), f"{fn} tracks have integrated_lufs")
    check(all(b["duration"] >= 0.5 for b in rep["black_periods"]), f"{fn} blacks respect min 0.5s")
    print(f"     verdict={rep['summary_status']['verdict']} blacks={[(b['start'], b['duration']) for b in rep['black_periods']]} "
          f"I={[t['integrated_lufs'] for t in rep['audio_tracks_stats']]} issues={j['issues']}")
    shots = (rep.get("error_shots") or {}).get("shots", [])
    if rep["summary_status"]["verdict"] != "PASSED":
        check(len(shots) > 0 and all(s["file"] for s in shots), f"{fn} error shots created ({len(shots)})")
        check(rep["error_shots"]["pre_roll"] == 1.0 and rep["error_shots"]["post_roll"] == 3.0, f"{fn} shots used pre 1.0/post 3.0")
        # media served with range support
        req = urllib.request.Request(BASE + "/error-shots/" + urllib.request.quote(shots[0]["file"]), headers={"Range": "bytes=0-99"})
        with _op.open(req) as resp:
            check(resp.status == 206 and resp.headers["Content-Type"] == "video/mp4", f"{fn} shot served w/ Range (206 video/mp4)")
    ids[fn] = rep["report_file"]

# 3) path traversal blocked
st, _ = call("/error-shots/../state/qcsuite.db")
check(st == 404, "error-shots path traversal blocked")

# 4) re-cut with new range
rf = ids["E2E_BLACK.mxf"]
st, info = call("/api/error-shots/recut", {"report": rf, "pre": 0.5, "post": 0.5})
check(st == 200 and info["pre_roll"] == 0.5 and all(s["file"] for s in info["shots"]), "recut with pre/post 0.5 works")
bk = [s for s in info["shots"] if "BLACK" in s["kinds"]]
if bk:
    inc = next(i for i in bk[0]["incidents"] if i["kind"] == "BLACK")
    want = round(inc["start"] - bk[0]["clip_start"], 3)
    check(abs(inc["offset_in_clip"] - want) < 0.01 and bk[0]["clip_start"] <= max(0.0, inc["start"] - 0.5) + 1e-6,
          f"black offset in clip consistent ({inc['offset_in_clip']} == {want}) and pre-roll ≥ 0.5s (หรือเริ่มที่ 0 ถ้าจอดำอยู่ต้นไฟล์)")

# 5) FAILED -> แยกไป failed/ ทันที · Update (ตรวจใหม่) · Force (admin) -> passed/
for fn in ids:
    st, d = call(f"/api/task?file={urllib.request.quote(fn)}")
    check(st == 200 and d["state"] == "failed" and d["is_failed"], f"{fn} sorted to failed/ (got {d.get('state')})")
    check(os.path.exists(os.path.join(DATA, "failed", fn)), f"{fn} file is in failed/")
st, d = call("/api/task/update", {"filename": "E2E_POMO_2.mxf"})
check(st == 200 and d["job"]["status"] in ("queued", "running"), "Update re-queues the file")
t0 = time.time()
while time.time() - t0 < 400:
    _, j = call(f"/api/task?file=E2E_POMO_2.mxf")
    if not j.get("active_job"):
        break
    time.sleep(0.5)
check(j["state"] == "failed", "unchanged file fails again after Update")
st, d = call("/api/task/force", {"filename": "E2E_BLACK.mxf", "note": "e2e"})
check(st == 200 and "/passed/" in d["destination"] and os.path.exists(d["destination"]), "Force moved file to passed/")
st, _ = call("/api/task/force", {"filename": "E2E_BLACK.mxf"})
check(st == 409, "Force again on a passed file -> 409")
st, _ = call("/api/task/force", {})
check(st == 400, "missing filename -> 400")

# 6) recut still works after the source moved to passed/
st, info = call("/api/error-shots/recut", {"report": ids["E2E_BLACK.mxf"], "pre": 2, "post": 2})
check(st == 200 and info["shots"] and all(s["file"] for s in info["shots"]), "recut finds moved source in passed/")

# 7) audit trail + alert to submitter
st, a = call("/api/admin/audit?limit=50")
acts = [e["action"] for e in a.get("entries", [])]
check("task.update" in acts and "task.force" in acts, "audit log recorded update/force")
st, al = call("/api/alerts")
check(any("QC ไม่ผ่าน" in x["title"] for x in al.get("alerts", [])), "submitter got 'QC ไม่ผ่าน' alert")

# restore settings
call("/api/settings", ORIGINAL)

print("\nRESULT:", "PASS" if not fails else f"FAIL ({len(fails)})")
for f in fails:
    print("  -", f)
