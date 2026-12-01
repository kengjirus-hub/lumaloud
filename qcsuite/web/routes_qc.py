"""QC / Settings / Disposition / Loop / Report routes (ทุก route มี permission guard)"""
from __future__ import annotations

import json
import os
import shutil
import time
from typing import Generator

from flask import Blueprint, Response, jsonify, request, send_file

from .security import actor_label, current_user, has_perm, require, services

bp = Blueprint("qc", __name__)


def _mgr():
    return services().manager


def _me_ref():
    u = current_user()
    return {"id": u["id"], "name": u["name"], "email": u["email"]} if u else None


# ------------------------------------------------------------------ path redaction
# ผู้ที่ไม่มี settings.advanced ต้องไม่เห็น path จริงบน server (รายงาน / job / disposition มี path เต็ม)
#   <root>/data/input/x.mxf  -> data/input/x.mxf     |   /mnt/nas/passed/x.mxf -> passed/x.mxf
def _redact_rules():
    m, root = _mgr(), str(services().config.root)
    rules = {}
    for d in (m.input_dir, m.output_dir, m.passed_dir, m.failed_dir, m.error_shots_dir):
        for v in {d, os.path.realpath(d)}:
            v = v.rstrip(os.sep)
            rules.setdefault(v, os.path.basename(v))
    for v in {root, os.path.realpath(root)}:
        v = v.rstrip(os.sep)
        for d in list(rules):
            if d.startswith(v + os.sep):
                rules[d] = os.path.relpath(d, v)
        rules[v] = "."
    for ws in m.online_sources():          # Online: /Volumes/QC_NAS/passed/x.mxf -> QC_NAS/passed/x.mxf
        for k, d in ws.dirs().items():
            for v in {d, os.path.realpath(d)}:
                rules[v.rstrip(os.sep)] = f"{ws.id}/{k}"
        for v in {ws.root, os.path.realpath(ws.root)}:
            rules[v.rstrip(os.sep)] = ws.id
    return sorted(rules.items(), key=lambda kv: -len(kv[0]))


def _redact(obj, rules):
    if isinstance(obj, str):
        if os.sep not in obj:
            return obj
        for prefix, repl in rules:
            if obj == prefix:
                return repl
            obj = obj.replace(prefix + os.sep, "" if repl == "." else repl + os.sep)
        return obj
    if isinstance(obj, dict):
        return {k: _redact(v, rules) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact(v, rules) for v in obj]
    return obj


@bp.after_request
def _redact_paths(resp):
    if resp.mimetype == "application/json" and not resp.direct_passthrough and current_user() \
            and not has_perm("settings.advanced"):
        data = resp.get_json(silent=True)
        if data is not None:
            resp.set_data(json.dumps(_redact(data, _redact_rules()), ensure_ascii=False))
    return resp


# ------------------------------------------------------------------ files & status
@bp.get("/api/status")
@require("qc.view")
def get_status():
    return jsonify(_mgr().get_state())


@bp.get("/api/files")
@require("qc.view")
def list_files():
    m = _mgr()
    files = m.list_input_files()
    out = {"count": len(files), "files": files, "node": m.node,
           "sources": m.sources_status(with_paths=has_perm("settings.advanced"))}
    if has_perm("qc.run"):
        from qcsuite.services.uploads import VIDEO_EXTS
        out["upload"] = {"max_bytes": int(services().config["upload_max_gb"]) * 1024 ** 3, "extensions": list(VIDEO_EXTS)}
    if has_perm("settings.advanced"):
        out["input_directory"] = m.input_dir
    return jsonify(out)


@bp.post("/api/files/upload")
@require("qc.run")
def upload_file():
    """อัปโหลด 1 ไฟล์จากเครื่องผู้ใช้เข้า Input — body = เนื้อไฟล์ดิบ, ?name=ชื่อไฟล์&on_conflict=error|replace|rename"""
    from qcsuite.services.uploads import UploadError, UploadStore
    s, m, me = services(), _mgr(), current_user()
    max_bytes = int(s.config["upload_max_gb"]) * 1024 ** 3
    request.max_content_length = max_bytes          # ยกเว้นเพดาน 2 MB ของ API อื่นเฉพาะ route นี้
    mode = request.args.get("on_conflict", "error")

    def busy():
        with m.lock:
            return {j["filename"] for j in m.jobs.values() if j["status"] in m.ACTIVE}

    store = UploadStore(m.input_dir)
    try:
        name = store.precheck(request.args.get("name"), request.content_length, max_bytes, mode, busy)
        info = store.save(request.stream, name, request.content_length, mode, busy)
    except UploadError as e:
        return jsonify({"error": str(e), "code": e.code}), e.status
    s.db.audit(me, "file.upload", info["filename"],
               {"size_bytes": info["size_bytes"], "replaced": info["replaced"], "renamed_from": info["renamed_from"]})
    m.add_log("INFO", f"📤 อัปโหลด {info['filename']} ({info['size_mb']} MB) โดย {me['name']}"
              + (" — แทนที่ไฟล์เดิม" if info["replaced"] else ""))
    return jsonify({"status": "uploaded", "file": info}), 201


@bp.post("/api/files/upload/check")
@require("qc.run")
def upload_check():
    """ตรวจก่อนอัปโหลด {"files":[{"name","size"}]} -> ชื่อ/นามสกุล/ขนาด/พื้นที่ดิสก์/ชื่อซ้ำ ทีละไฟล์"""
    from qcsuite.services.uploads import DISK_RESERVE, UploadError, UploadStore
    s, m = services(), _mgr()
    items = (request.get_json(silent=True) or {}).get("files")
    if not isinstance(items, list) or not items:
        return jsonify({"error": "ส่ง files เป็น list ของ {name, size}"}), 400
    max_bytes = int(s.config["upload_max_gb"]) * 1024 ** 3
    with m.lock:
        busy = {j["filename"] for j in m.jobs.values() if j["status"] in m.ACTIVE}
    store, out, total = UploadStore(m.input_dir), [], 0
    for it in items[:500]:
        it = it if isinstance(it, dict) else {}
        try:
            size = int(it.get("size"))
        except (TypeError, ValueError):
            size = None
        r = {"name": it.get("name"), "size": size, "ok": True, "exists": False, "busy": False}
        try:
            r["name"] = store.precheck(it.get("name"), size, max_bytes, "rename", lambda: busy)
            r["exists"] = os.path.exists(os.path.join(m.input_dir, r["name"]))
            r["busy"] = r["exists"] and r["name"] in busy
            total += size
        except UploadError as e:
            r.update(ok=False, error=str(e), code=e.code)
        out.append(r)
    free = shutil.disk_usage(m.input_dir).free
    return jsonify({"files": out, "max_bytes": max_bytes, "free_bytes": free, "total_bytes": total,
                    "fits": free - total >= DISK_RESERVE})


def _safe_input(name: str):
    """ref ของไฟล์ใน Input ("a.mxf" = Offline, "QC_NAS/a.mxf" = Online) -> path จริง | None"""
    m = _mgr()
    if not name or os.path.isabs(name):
        return None
    try:
        ws, fn = m.resolve_ref(name)
    except ValueError:
        return None
    p = os.path.join(ws.input, fn)
    return p if os.path.isfile(p) else None


@bp.get("/api/file-info")
@require("qc.view")
def file_info():
    p = _safe_input(request.args.get("file", ""))
    if not p:
        return jsonify({"error": "File not found"}), 404
    return jsonify(_mgr().get_technical_metadata(p))


@bp.get("/api/file-report")
@require("qc.view")
def file_report():
    name = request.args.get("file")
    if not name:
        return jsonify({"error": "Missing 'file' parameter"}), 400
    path = _mgr().latest_report_for(name)
    if not path:
        return jsonify({"found": False})
    try:
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        rep.setdefault("report_file", os.path.basename(path))
        return jsonify({"found": True, "report": rep})
    except Exception as e:
        return jsonify({"found": False, "error": str(e)})


# ------------------------------------------------------------------ settings
@bp.get("/api/settings")
@require("qc.view")          # ค่า basic อ่านได้ทุกคน (Monitor ต้องแสดงเกณฑ์จริง) — ค่า advanced เฉพาะ settings.advanced
def get_settings():
    return jsonify(services().config.ui_payload(include_advanced=has_perm("settings.advanced")))


@bp.post("/api/settings")
@require("settings.edit")
def save_settings():
    s = services()
    data = request.get_json(silent=True) or {}
    res = s.config.update(data, allow_advanced=has_perm("settings.advanced"))
    if res["applied"]:
        s.db.audit(current_user(), "settings.update", ",".join(res["applied"]), res["applied"])
    status = 200 if not res["rejected"] else (207 if res["applied"] else 403)
    return jsonify({"status": "success" if res["applied"] else "rejected", "applied": res["applied"],
                    "rejected": res["rejected"],
                    "settings": s.config.visible_values(has_perm("settings.advanced"))}), status


@bp.get("/api/schema")
@require("settings.view")
def get_schema():
    from qcsuite.settings import schema
    return jsonify(schema(has_perm("settings.advanced")))


# ------------------------------------------------------------------ jobs
@bp.post("/api/qc/start")
@require("qc.run")
def start_qc():
    data = request.get_json(silent=True) or {}
    names = data.get("filenames") or ([data["filename"]] if data.get("filename") else [])
    if not names:
        return jsonify({"error": "Please provide 'filename' or 'filenames'"}), 400
    if services().config.is_web:
        from qcsuite.services.qc_manager import QCDisabledError
        return jsonify({"error": str(QCDisabledError()), "code": "qc_disabled"}), 409
    # ค่าเกณฑ์เฉพาะงาน: ผู้ที่ไม่มีสิทธิ์ settings.edit ใช้ค่ากลางเท่านั้น
    custom = data.get("settings") if has_perm("settings.edit") else None
    from qcsuite.settings.parameters import PARAM_MAP
    if isinstance(custom, dict):
        # ค่าเฉพาะงาน: basic (+ advanced สำหรับ settings.advanced) — ค่าส่วนตัวมาจาก "ค่าส่วนตัวของฉัน" เท่านั้น
        allowed = ("basic", "advanced") if has_perm("settings.advanced") else ("basic",)
        custom = {k: v for k, v in custom.items() if k in PARAM_MAP and PARAM_MAP[k].level in allowed}
    else:
        custom = None
    from qcsuite.engine import scope as sc
    scope = data.get("scope")
    if scope is not None:
        try:
            scope = sc.clean(scope)
        except sc.ScopeError as e:
            return jsonify({"error": str(e)}), 400
    jobs, errors = _mgr().enqueue_many(names, custom, _me_ref(), scope)
    if not jobs:
        return jsonify({"error": "; ".join(e["error"] for e in errors), "errors": errors}), 400
    return jsonify({"status": "queued", "jobs": jobs, "errors": errors, "file": jobs[0]["filename"]})


@bp.get("/api/qc/scope-options")
@require("qc.run")
def scope_options():
    """ตัวเลือกของ "ตรวจอะไรบ้าง" (หน้าต่างเลือกไฟล์ตรวจ)"""
    from qcsuite.engine import scope as sc
    return jsonify({"default": sc.DEFAULT, "audio_checks": [{"key": k, "label": v[0]} for k, v in sc.AUDIO_CHECKS.items()],
                    "full_text": sc.describe(sc.DEFAULT)})


@bp.get("/api/qc/jobs")
@require("qc.view")
def list_jobs():
    m = _mgr()
    return jsonify({"jobs": m.list_jobs(), "max_workers": m.max_workers, "cpu_count": m.cpu_count})


@bp.post("/api/qc/jobs/clear")
@require("qc.run")
def clear_jobs():
    return jsonify({"cleared": _mgr().clear_finished()})


@bp.post("/api/qc/workers")
@require("settings.advanced")
def set_workers():
    n = (request.get_json(silent=True) or {}).get("max_workers")
    try:
        return jsonify({"max_workers": _mgr().set_max_workers(int(n))})
    except (TypeError, ValueError):
        return jsonify({"error": "max_workers must be an integer 1-8"}), 400


@bp.post("/api/qc/cancel")
@require("qc.run")
def cancel_qc():
    m, me = _mgr(), current_user()
    data = request.get_json(silent=True) or {}
    can_any = has_perm("qc.cancel_any")

    def mine(job_id):
        j = m.jobs.get(job_id)
        return bool(j) and (j.get("submitted_by") or {}).get("id") == me["id"]

    if data.get("id") and not data.get("all"):
        if not (can_any or mine(data["id"])):
            return jsonify({"error": "ยกเลิกได้เฉพาะงานที่คุณสั่งเอง"}), 403
        n = 1 if m.cancel_job(data["id"]) else 0
    else:
        with m.lock:
            ids = [i for i, j in m.jobs.items() if j["status"] in m.ACTIVE and (can_any or mine(i))]
        n = sum(1 for i in ids if m.cancel_job(i))
    return jsonify({"status": "cancelled" if n else "failed", "count": n,
                    "message": f"Cancel signal sent to {n} job(s)" if n else "No active job to cancel"})


@bp.get("/api/qc/events")
@require("qc.view")
def sse_events():
    m = _mgr()
    show_logs = has_perm("logs.view")
    rules = None if has_perm("settings.advanced") else _redact_rules()
    since_arg = request.args.get("since")
    start_seq = m._log_seq
    if since_arg is not None:
        try:
            start_seq = int(since_arg)
        except ValueError:
            pass

    def stream() -> Generator[str, None, None]:
        last_seq, last_payload, idle = start_seq, None, 0
        while True:
            jobs = m.list_jobs()
            new_logs = m.logs_since(last_seq)
            if new_logs:
                last_seq = new_logs[-1]["seq"]
            payload = {"jobs": jobs, "max_workers": m.max_workers, "status": m.get_state()["status"],
                       "new_logs": new_logs if show_logs else []}
            if rules:
                payload = _redact(payload, rules)
            body = json.dumps(payload, ensure_ascii=False)
            busy = any(j["status"] in ("queued", "running") for j in jobs)
            if body != last_payload or idle >= 20:
                yield f"data: {body}\n\n"
                last_payload, idle = body, 0
            else:
                idle += 1
            time.sleep(0.3 if busy else 0.8)

    return Response(stream(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@bp.get("/api/qc/result")
@require("qc.view")
def qc_result():
    m = _mgr()
    jid = request.args.get("id") or m.last_finished_id
    res = m.get_job_result(jid) if jid else None
    if not res:
        return jsonify({"error": "No result available yet"}), 404
    return jsonify(res)


@bp.get("/api/logs")
@require("logs.view")
def get_logs():
    m = _mgr()
    with m.lock:
        return jsonify({"count": len(m.logs), "logs": list(m.logs)})


# ------------------------------------------------------------------ reports
@bp.get("/api/reports")
@require("qc.view")
def list_reports():
    reps = _mgr().list_reports()
    if not has_perm("settings.advanced"):
        for r in reps:
            r.pop("path", None)
    return jsonify({"count": len(reps), "reports": reps})


@bp.get("/api/reports/<path:filename>")
@require("qc.view")
def get_report(filename: str):
    full = _mgr().report_path(filename)          # output/ ของทุกแหล่ง (Offline + Online)
    if not full:
        return jsonify({"error": "Report file not found"}), 404
    if request.args.get("download", "false").lower() == "true":
        if not has_perm("reports.download"):
            return jsonify({"error": "คุณไม่มีสิทธิ์ดาวน์โหลดรายงาน"}), 403
        return send_file(full, as_attachment=True)
    if full.endswith(".json"):
        with open(full, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("report_file", os.path.basename(full))
        return jsonify(data)
    return send_file(full, mimetype="text/plain")


# ------------------------------------------------------------------ disposition / decision
@bp.get("/api/disposition")
@require("qc.view")
def get_disposition():
    d = _mgr().get_disposition()
    if not has_perm("settings.advanced"):
        for k in ("passed_dir", "failed_dir"):
            d[k] = os.path.basename(d[k].rstrip(os.sep))
    return jsonify(d)


@bp.post("/api/disposition/config")
@require("settings.advanced")
def set_disposition_config():
    res = _mgr().update_disposition_config(request.get_json(silent=True) or {})
    services().db.audit(current_user(), "disposition.config", "", request.get_json(silent=True))
    return jsonify(res)


# ------------------------------------------------------------------ failed tasks: Update / Force
def _task_name():
    d = (request.get_json(silent=True) or {}) if request.method == "POST" else request.args
    name = d.get("filename") or d.get("file")
    if not name and d.get("report"):   # อ้างอิงจากรายงานก็ได้
        name = (_mgr().disposition_for_report(d["report"]) or {}).get("filename")
    name = os.path.basename(name or "")
    return name or None


def _task_payload(st):
    st["can_update"] = bool(st.get("is_failed")) and has_perm("qc.run")
    st["can_force"] = bool(st.get("is_failed")) and has_perm("qc.force")
    return st


@bp.get("/api/task")
@require("qc.view")
def task_state():
    name = _task_name()
    if not name:
        return jsonify({"error": "Missing 'file' or 'report'"}), 400
    return jsonify(_task_payload(_mgr().task_state(name)))


@bp.post("/api/task/update")
@require("qc.run")
def task_update():
    """แก้ไฟล์แล้ว -> ตรวจใหม่ทันที (ผู้ใช้ทั่วไปที่สั่งตรวจได้)"""
    name = _task_name()
    if not name:
        return jsonify({"error": "Missing 'filename'"}), 400
    try:
        job = _mgr().update_task(name, _me_ref())
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    services().db.audit(current_user(), "task.update", name, {"job": job["id"]})
    handed = job.get("status") == "handed_off"        # Web App: ส่งกลับ Input ให้ Desktop ตรวจ
    return jsonify({"status": "handed_off" if handed else "queued", "job": job,
                    "message": "ส่งกลับ Input แล้ว — Desktop App จะตรวจใหม่อัตโนมัติ" if handed else None,
                    "state": _task_payload(_mgr().task_state(name))})


@bp.post("/api/task/force")
@require("qc.force")
def task_force():
    """ส่งไฟล์ที่ไม่ผ่านเข้า passed โดยไม่ตรวจใหม่ (Administrator)"""
    s, m = services(), _mgr()
    name = _task_name()
    if not name:
        return jsonify({"error": "Missing 'filename'"}), 400
    note = str((request.get_json(silent=True) or {}).get("note") or "")[:300]
    try:
        res = m.force_task(name, actor_label(), note)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    s.db.audit(current_user(), "task.force", name, {"note": note, "report": res.get("report_file")})
    rep = m._task_report(name) or {}
    owner = (rep.get("submitted_by") or {}).get("id")
    me = current_user()
    if owner and owner != me["id"]:
        s.alert(owner, f"Force ผ่าน: {name}", f"โดย {me['name']}{f' — {note}' if note else ''}", "warning",
                f"#report={res.get('report_file')}" if res.get("report_file") else None)
    res["state"] = _task_payload(res["state"])
    return jsonify(res)


# ------------------------------------------------------------------ error shots
@bp.post("/api/error-shots/recut")
@require("shots.recut")
def recut():
    d = request.get_json(silent=True) or {}
    if services().config.is_web:      # Web App ไม่ประมวลผลวิดีโอ (ffmpeg) — ตัด Error Shot ใหม่ที่ Desktop App
        return jsonify({"error": "ตัด Error Shot ใหม่ได้ที่ Desktop App — Web App ไม่ประมวลผลวิดีโอ"}), 409
    try:
        return jsonify(_mgr().recut_error_shots(d.get("report", ""), d.get("pre", 2.0), d.get("post", 2.0)))
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 400


# ------------------------------------------------------------------ Preview ทั้งไฟล์ + ฟังเสียงทีละ channel
WEB_NO_VIDEO = "Web App ไม่ประมวลผลวิดีโอ — ดู Preview ทั้งไฟล์ / ฟังทีละ channel ได้ที่ Desktop App"


def _report_and_src(name: str):
    """(ชื่อรายงาน, รายงาน, path ไฟล์ต้นฉบับหรือ None) — ไม่พบรายงาน = (None, None, None)"""
    name = os.path.basename(name or "")
    rp = _mgr().report_path(name) if name else None
    if not rp:
        return None, None, None
    try:
        with open(rp, "r", encoding="utf-8") as f:
            rep = json.load(f)
    except (OSError, ValueError):
        return None, None, None
    return name, rep, _mgr().locate_source(rep)


def _preview_guard(name: str):
    if services().config.is_web:
        return None, None, None, (jsonify({"error": WEB_NO_VIDEO, "code": "web_no_video"}), 409)
    n, rep, src = _report_and_src(name)
    if not n:
        return None, None, None, (jsonify({"error": "ไม่พบรายงาน"}), 404)
    return n, rep, src, None


@bp.route("/api/preview", methods=["GET", "POST"])
@require("qc.view")
def preview_status():
    """GET = สถานะ · POST = เริ่มสร้าง (ถ้ายังไม่มี) — Preview ทั้งไฟล์ 360p (services/previews.py)"""
    n, _rep, src, err = _preview_guard(request.args.get("report") or (request.get_json(silent=True) or {}).get("report"))
    if err:
        return err
    pv = services().previews
    st = pv.start(n, src) if request.method == "POST" else pv.status(n, src)
    if st.get("url"):
        st["url"] = st["url"].replace(f"/preview/{n}", f"/preview-media/{n}")
    return jsonify(st)


@bp.get("/api/audio-options")
@require("qc.view")
def audio_options():
    """channel ทั้งหมดของไฟล์ต้นฉบับ (A1, A1 Ch3 …) + ชื่อเสียงตั้งต้นของคลิป / Preview"""
    from qcsuite.engine import error_shots as es
    n, _rep, src, err = _preview_guard(request.args.get("report"))
    if err:
        return err
    if not src:
        return jsonify({"options": [], "default_label": None, "note": "ไม่พบไฟล์ต้นฉบับ — เลือกฟังทีละ channel ไม่ได้"})
    try:
        opts = es.audio_options(src)
    except Exception as e:
        return jsonify({"options": [], "default_label": None, "note": f"อ่าน Audio Track ไม่ได้: {e}"})
    counts = []
    for o in opts:
        if o["channel"] == 0:
            counts.append(0)
        counts[-1] += 1
    return jsonify({"options": [{"ch": o["ch"], "label": o["label"]} for o in opts],
                    "default_label": es.preview_label(counts)})


def _ch_arg(v):
    try:
        ch = int(v)
    except (TypeError, ValueError):
        return None
    return ch if ch > 0 else None


@bp.post("/api/preview/audio")
@require("qc.view")
def preview_audio():
    d = request.get_json(silent=True) or {}
    n, _rep, src, err = _preview_guard(d.get("report"))
    if err:
        return err
    ch = _ch_arg(d.get("ch"))
    if not ch:
        return jsonify({"error": "ระบุ channel (ch) เป็นตัวเลข"}), 400
    try:
        out = services().previews.variant(n, src, ch)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 409
    except (ValueError, RuntimeError, OSError) as e:
        return jsonify({"error": f"เตรียมเสียงไม่สำเร็จ: {e}"}), 500
    return jsonify({"url": f"/preview-media/{n}?audio={ch}&v={int(out.stat().st_mtime * 1000)}"})


@bp.get("/preview-media/<report>")
@require("qc.view")
def preview_media(report):
    p = services().previews.file(os.path.basename(report), _ch_arg(request.args.get("audio")))
    if not p:
        return jsonify({"error": "not found"}), 404
    return send_file(p, mimetype="video/mp4", conditional=True, max_age=0)


@bp.post("/api/error-shots/audio")
@require("qc.view")
def shot_audio():
    """คลิป Error Shot ที่เสียงเป็น channel ที่เลือก (ครั้งแรก ~1 วินาที แล้วใช้ซ้ำ) -> url"""
    from qcsuite.engine import error_shots as es
    d = request.get_json(silent=True) or {}
    n, rep, src, err = _preview_guard(d.get("report"))
    if err:
        return err
    ch = _ch_arg(d.get("ch"))
    shot = next((s for s in (rep.get("error_shots") or {}).get("shots", []) if s.get("index") == d.get("index")), None)
    if not ch or not shot or not shot.get("file"):
        return jsonify({"error": "ระบุคลิป (index) และ channel (ch)"}), 400
    clip = _mgr().shot_path(shot["file"])
    if not clip:
        return jsonify({"error": "ไม่พบคลิป — กด “ตัดใหม่”"}), 404
    rel_dir, base = os.path.split(shot["file"])
    rel = f"{rel_dir}/.audio/{os.path.splitext(base)[0]}__ch{ch}.mp4"
    out = os.path.join(os.path.dirname(clip), ".audio", f"{os.path.splitext(base)[0]}__ch{ch}.mp4")
    if not (os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(clip)):
        if not src:
            return jsonify({"error": "ไม่พบไฟล์ต้นฉบับ (ถูกย้าย / ลบ) จึงเลือกฟังทีละ channel ไม่ได้"}), 409
        try:
            es.audio_variant(src, clip, float(shot["clip_start"]), float(shot["duration"]), ch, out)
        except (ValueError, RuntimeError, OSError) as e:
            return jsonify({"error": f"เตรียมเสียงไม่สำเร็จ: {e}"}), 500
    return jsonify({"url": f"/error-shots/{rel}?v={int(os.path.getmtime(out) * 1000)}"})


@bp.get("/error-shots/<path:relpath>")
@require("qc.view")
def serve_shot(relpath: str):
    full = _mgr().shot_path(relpath)
    if not full:
        return jsonify({"error": "not found"}), 404
    dl = request.args.get("download") == "1"
    if dl and not has_perm("reports.download"):
        return jsonify({"error": "คุณไม่มีสิทธิ์ดาวน์โหลด"}), 403
    return send_file(full, mimetype="video/mp4", conditional=True, as_attachment=dl)


# ------------------------------------------------------------------ loop
def _loop():
    return services().loop


@bp.get("/api/loop/status")
@require("loop.view")
def loop_status():
    return jsonify(_loop().get_status())


@bp.get("/api/loop/config")
@require("loop.view")
def loop_config():
    cfg = _loop().get_config()
    if not has_perm("settings.advanced"):
        cfg["watch_folder"] = os.path.basename(cfg["watch_folder"].rstrip(os.sep))
    return jsonify(cfg)


@bp.get("/api/loop/queue")
@require("loop.view")
def loop_queue():
    q = _loop().get_queue()
    if not has_perm("settings.advanced"):
        q = [{k: v for k, v in i.items() if k != "path"} for i in q]
    return jsonify({"queue": q, "count": len(q)})


# ------------------------------------------------------------------ monitoring page
@bp.get("/api/monitor/feed")
@require("qc.view")
def monitor_feed():
    """?since=&until= (epoch วินาที) · ?mine=1 = เฉพาะงานที่ผู้ใช้คนนี้สั่งตรวจ / อัปโหลดแล้วตรวจ"""
    a = request.args
    me = current_user()
    items = _mgr().monitor_feed(a.get("limit", 100, type=int) or 100,
                                since=a.get("since", type=float), until=a.get("until", type=float),
                                user_id=(me or {}).get("id") if a.get("mine") in ("1", "true") else None)
    return jsonify({"items": items, "count": len(items)})


def _mode_payload():
    lp = _loop()
    st = lp.get_status()
    web = services().config.is_web
    return {"mode": "auto" if st["is_running"] else "manual", "loop": st,
            "auto_start": bool(services().config["loop_auto_start"]),
            "role": services().config.role, "qc_enabled": not web,
            "can_switch": has_perm("loop.control") and not web, "can_run": has_perm("qc.run") and not web}


@bp.get("/api/monitor/mode")
@require("loop.view")
def get_mode():
    return jsonify(_mode_payload())


@bp.post("/api/monitor/mode")
@require("loop.control")
def set_mode():
    """Manual = ผู้ใช้เลือกไฟล์เอง | Auto = Loop Monitor เฝ้าโฟลเดอร์ Input (จำค่าไว้ — รีสตาร์ทแล้วกลับมาโหมดเดิม)"""
    s, lp = services(), _loop()
    mode = (request.get_json(silent=True) or {}).get("mode")
    if mode not in ("auto", "manual"):
        return jsonify({"error": "mode ต้องเป็น auto หรือ manual"}), 400
    if s.config.is_web:
        return jsonify({"error": "Web App ไม่ตรวจ QC เอง — Desktop App เป็นผู้ตรวจ"}), 409
    if mode == "auto":
        lp.start(_me_ref())
        if lp.is_paused:
            lp.resume()
    else:
        lp.stop()
    s.config.update({"loop_auto_start": mode == "auto"}, allow_advanced=True)
    s.db.audit(current_user(), "monitor.mode", mode)
    return jsonify(_mode_payload())


# ------------------------------------------------------------------ metadata rules
@bp.get("/api/metadata-rules")
@require("settings.view")
def get_metadata_rules():
    return jsonify(_mgr().meta_rules.describe())


@bp.post("/api/metadata-rules")
@require("settings.advanced")
def save_metadata_rules():
    from qcsuite.engine.metadata_rules import RuleError
    if services().config.is_desktop:
        return jsonify({"error": "Metadata Rules เป็นค่ากลาง — แก้ได้ที่ Web App (Desktop ดึงให้อัตโนมัติ)"}), 409
    data = request.get_json(silent=True)
    try:
        res = _mgr().meta_rules.save(data if isinstance(data, dict) else {})
    except RuleError as e:
        return jsonify({"error": str(e)}), 400
    services().db.audit(current_user(), "metadata_rules.update", "", {"rules": len(res["rules"]),
                                                                       "enabled": res["enabled"],
                                                                       "on_pass": res["on_pass"]})
    return jsonify(res)


@bp.post("/api/metadata-rules/test")
@require("settings.view")
def test_metadata_rules():
    """ลองรัน rule ปัจจุบันกับไฟล์ใน Input (ไม่สร้างงาน)"""
    p = _safe_input((request.get_json(silent=True) or {}).get("file", ""))
    if not p:
        return jsonify({"error": "File not found"}), 404
    return jsonify(_mgr().meta_rules.check(_mgr().get_technical_metadata(p)))


@bp.post("/api/loop/<action>")
@require("loop.control")
def loop_action(action: str):
    lp = _loop()
    if action in ("start", "resume") and services().config.is_web:
        return jsonify({"success": False, "error": "Web App ไม่ตรวจ QC เอง — Desktop App เป็นผู้ตรวจ"}), 409
    if action == "start":
        ok = lp.start(_me_ref())
        msg = "🔄 Loop monitoring started" if ok else "Loop already running"
    elif action == "stop":
        ok, msg = lp.stop(), "🛑 Loop monitoring stopped"
    elif action == "pause":
        ok = lp.pause()
        msg = "⏸️ Loop monitoring paused" if ok else "Loop not running"
    elif action == "resume":
        ok = lp.resume()
        msg = "▶️ Loop monitoring resumed" if ok else "Loop not paused"
    elif action == "clear-history":
        ok, msg = lp.clear_processed_history(), "🗑️ Processing history cleared"
    else:
        return jsonify({"error": "unknown action"}), 404
    services().db.audit(current_user(), f"loop.{action}", "", {"ok": ok})
    return jsonify({"success": ok, "message": msg})
