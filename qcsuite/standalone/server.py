"""
Server ภายในเครื่องของแอป Standalone (ฟังเฉพาะ 127.0.0.1) — หน้าเว็บในหน้าต่างแอปเรียกผ่าน /api/*

ป้องกันเว็บอื่นในเครื่องเรียก API นี้:
  - ทุก /api/* ต้องมี header X-Requested-With: QCSuite (ข้ามโดเมนส่ง custom header ไม่ได้ถ้าไม่ผ่าน CORS)
  - Host ต้องเป็น 127.0.0.1:<port> / localhost:<port> (กัน DNS rebinding)

ฟีเจอร์หลัก (ตรวจไฟล์ / ประวัติ / ดูเกณฑ์ / ปรับความละเอียด) ใช้ได้โดยไม่ต้อง Sign in และไม่ติดต่อ Server เลย
Sign in = sub-access สำหรับบริการที่ต้องส่ง request ไป Server หลักเท่านั้น (ตอนนี้: อัปเดตเกณฑ์ / อัปเดตแอป)
  -> endpoint ของบริการเหล่านี้ใช้ session_or_401() · การเชื่อมต่อออกนอกเครื่องอยู่ใน remote.py ที่เดียว
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from . import APP_TITLE, STANDALONE_VERSION, checker, qcformat, remote
from qcsuite.engine import scope as sc
from qcsuite.services.previews import Previews
from .store import Store, normalize_url

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
WEB_STATIC = HERE.parent / "web" / "static"        # ฟอนต์ / ไอคอน / ธีม ชุดเดียวกับ Server หลัก


def create_app(store: Optional[Store] = None, notifier=None) -> Flask:
    store = store or Store()
    chk = checker.Checker(store, notifier)
    previews = Previews(store.root / "previews")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    app.extensions["standalone"] = {"store": store, "checker": chk, "previews": previews}
    state: Dict[str, Any] = {"update": None, "download": None}   # ผลเช็กอัปเดตล่าสุด / สถานะดาวน์โหลดตัวติดตั้ง

    # ------------------------------------------------------------------ guards
    @app.before_request
    def guard():
        host = (request.host or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            abort(403)
        if request.path.startswith("/api/") and request.headers.get("X-Requested-With") != "QCSuite":
            return jsonify({"error": "missing X-Requested-With header"}), 400
        # คลิป Error Shot เปิดด้วย <video> (ส่ง header เองไม่ได้) -> ไม่ให้เว็บอื่นฝังคลิปจากเครื่องนี้
        if request.path.startswith("/preview/") and request.headers.get("Sec-Fetch-Site") == "cross-site":
            abort(403)
        return None

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def session_or_401():
        s = store.session()
        if not s:
            return None, (jsonify({"error": "บริการนี้ต้องติดต่อ Server หลัก — กรุณา Sign in", "code": "auth_required"}), 401)
        return s, None

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/app/<path:name>")
    def own_static(name):
        return send_from_directory(STATIC, name)

    @app.get("/<any(vendor, css, img):top>/<path:name>")
    def shared_static(top, name):
        return send_from_directory(WEB_STATIC / top, name)

    # ------------------------------------------------------------------ state / sign in
    def fmt_public(fmt):
        return {k: fmt.get(k) for k in ("format_version", "generated_at", "source", "origin")}

    @app.get("/api/state")
    def api_state():
        s = store.session()
        try:
            fmt, fmt_err = fmt_public(store.qc_format()), None
        except qcformat.FormatError as e:
            fmt, fmt_err = None, str(e)
        return jsonify({
            "app": {"title": APP_TITLE, "version": STANDALONE_VERSION, "platform": remote.client_platform()},
            "signed_in": bool(s),
            "user": (s or {}).get("user"), "expires_at": (s or {}).get("expires_at"),
            "server_url": (s or {}).get("server_url") or store.last_server_url(),
            "last_email": store.last_email(),
            "format": fmt, "format_error": fmt_err,
            "busy": chk.busy(), "update": state["update"], "download": state["download"],
        })

    @app.post("/api/signin")
    def api_signin():
        d = request.get_json(silent=True) or {}
        try:
            url = normalize_url(d.get("server_url") or store.last_server_url())
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        email, pw = (d.get("email") or "").strip(), d.get("password") or ""
        if not email or not pw:
            return jsonify({"error": "กรอกอีเมลและรหัสผ่าน"}), 400
        try:
            fv = store.qc_format()["format_version"]
        except qcformat.FormatError:
            fv = ""
        try:
            r = remote.signin(url, email, pw, fv)
        except remote.RemoteError as e:
            return jsonify({"error": str(e)}), e.status if 400 <= e.status < 500 else 502
        if not r.get("token"):
            return jsonify({"error": "Server ไม่ได้ส่ง token กลับมา"}), 502
        store.save_session(url, r["token"], r.get("user") or {}, int(r.get("expires_in") or 86400))
        state["update"] = r.get("update")
        return api_state()

    @app.post("/api/signout")
    def api_signout():
        store.clear_session()           # งานตรวจที่ค้างอยู่ทำต่อตามปกติ (ไม่ขึ้นกับ Sign in)           # ไม่ต้องติดต่อ Server (token หมดอายุเองที่ฝั่ง Server)
        state["update"] = None
        return api_state()

    # ------------------------------------------------------------------ QC Format / ค่าที่ปรับได้
    @app.get("/api/format")
    def api_format():
        try:
            fmt = store.qc_format()
        except qcformat.FormatError as e:
            return jsonify({"error": str(e)}), 500
        from qcsuite.engine import qc_rules
        from qcsuite.settings.parameters import PARAM_MAP
        rows = [{"key": k, "label": PARAM_MAP[k].label, "unit": PARAM_MAP[k].unit, "value": v,
                 "group": PARAM_MAP[k].group}
                for k, v in fmt["settings"].items() if not k.startswith(qc_rules.PREFIX)]
        rules = [{"key": k, "label": qc_rules.LABELS[k], "level": lv}
                 for k, lv in qc_rules.rules_from(fmt["settings"]).items()]
        return jsonify({**fmt_public(fmt), "settings": rows, "rules": rules, "metadata_rules": fmt["metadata_rules"],
                        "adjustable": qcformat.adjustable_schema(fmt, store.adjustments())})

    @app.post("/api/adjustments")
    def api_adjust():
        d = request.get_json(silent=True) or {}
        store.set_adjustments(d.get("values") or {})
        return api_format()

    # ------------------------------------------------------------------ ค่าของเครื่องนี้ (Error Shot)
    @app.get("/api/local-settings")
    def api_local():
        return jsonify(store.local_settings())

    @app.post("/api/local-settings")
    def api_local_save():
        try:
            d = store.set_local_settings(request.get_json(silent=True) or {})
            chk._ensure_workers()           # จำนวนที่ตรวจพร้อมกันมีผลทันที
            return jsonify(d)
        except (TypeError, ValueError) as e:
            return jsonify({"error": str(e)}), 400

    # ------------------------------------------------------------------ Workspace (ชุดงาน + โฟลเดอร์ที่ปักหมุด)
    def folder_info(path: str, wid: str, done: Dict[str, Any], pending: set) -> Dict[str, Any]:
        """ไฟล์วิดีโอในโฟลเดอร์ (รวมโฟลเดอร์ย่อย) · ใหม่ = ยังไม่เคยตรวจใน Workspace นี้ หรือแก้ไขหลังตรวจ"""
        if not os.path.isdir(path):
            return {"path": path, "ok": False, "videos": 0, "new": 0, "new_paths": []}
        files = expand_paths([path])
        new = []
        for f in files:
            if f in pending:
                continue
            try:
                st_ = os.stat(f)
            except OSError:
                continue
            prev = done.get(f)
            if not prev or prev[0] != st_.st_size or prev[1] is None or round(st_.st_mtime, 3) > float(prev[1]) + 0.001:
                new.append(f)
        return {"path": path, "ok": True, "videos": len(files), "new": len(new), "new_paths": new,
                "truncated": len(files) >= MAX_FILES}

    def ws_public(w: Dict[str, Any], cur: str, busy: Dict[str, int], scan: bool) -> Dict[str, Any]:
        out = {k: w.get(k) for k in ("id", "name", "export_dir")}
        out["export_dir_effective"] = w.get("export_dir") or store.local_settings()["error_shots_dir"]
        out["busy"] = busy.get(w["id"], 0)
        out["current"] = w["id"] == cur
        out["reports"] = len(store.list_reports(10 ** 6, w["id"]))
        if scan:
            done, pending = store.checked_files(w["id"]), chk.pending_paths(w["id"])
            out["folders"] = [{k: v for k, v in folder_info(f, w["id"], done, pending).items() if k != "new_paths"}
                              for f in w["folders"]]
        else:
            out["folders"] = [{"path": f} for f in w["folders"]]
        return out

    @app.get("/api/workspaces")
    def api_workspaces():
        """รายการ Workspace · สแกนโฟลเดอร์ที่ปักหมุดเฉพาะ Workspace ปัจจุบัน (Map Drive อาจช้า)"""
        cur, busy = store.current_workspace(), chk.busy_by_workspace()
        return jsonify({"current": cur, "workspaces": [ws_public(w, cur, busy, w["id"] == cur) for w in store.workspaces()]})

    def ws_error(e: Exception):
        return jsonify({"error": str(e).strip("'\"")}), 404 if isinstance(e, KeyError) else 400

    @app.post("/api/workspaces")
    def api_ws_create():
        try:
            w = store.create_workspace((request.get_json(silent=True) or {}).get("name"))
            store.set_current_workspace(w["id"])
        except (KeyError, ValueError) as e:
            return ws_error(e)
        return api_workspaces()

    @app.patch("/api/workspaces/<wid>")
    def api_ws_update(wid):
        try:
            store.update_workspace(wid, request.get_json(silent=True) or {})
        except (KeyError, ValueError) as e:
            return ws_error(e)
        return api_workspaces()

    @app.delete("/api/workspaces/<wid>")
    def api_ws_delete(wid):
        if chk.busy_by_workspace().get(wid):
            return jsonify({"error": "Workspace นี้ยังมีไฟล์ที่รอ / กำลังตรวจ — ยกเลิกก่อน หรือรอให้เสร็จ"}), 409
        try:
            moved = store.delete_workspace(wid)
        except (KeyError, ValueError) as e:
            return ws_error(e)
        chk.clear_finished(wid)                 # รายการไฟล์ของ Workspace นี้ (ผลตรวจย้ายไป ทั่วไป แล้ว)
        resp = api_workspaces().get_json()
        return jsonify(dict(resp, moved=moved))

    @app.post("/api/workspaces/<wid>/select")
    def api_ws_select(wid):
        try:
            store.set_current_workspace(wid)
        except KeyError as e:
            return ws_error(e)
        return api_workspaces()

    @app.post("/api/workspaces/<wid>/check")
    def api_ws_check(wid):
        """ตรวจโฟลเดอร์ที่ปักหมุด: only_new = เฉพาะไฟล์ใหม่ / แก้ไขหลังตรวจ · ไม่ส่ง folder = ทุกโฟลเดอร์ของ Workspace"""
        w = store.workspace(wid)
        if not w:
            return jsonify({"error": "ไม่พบ Workspace"}), 404
        d = request.get_json(silent=True) or {}
        folders = [d["folder"]] if d.get("folder") else w["folders"]
        if any(f not in w["folders"] for f in folders):
            return jsonify({"error": "โฟลเดอร์นี้ไม่ได้ปักหมุดไว้ใน Workspace นี้"}), 400
        done, pending = store.checked_files(wid), chk.pending_paths(wid)
        paths, offline = [], []
        for f in folders:
            info = folder_info(f, wid, done, pending)
            if not info["ok"]:
                offline.append(f)
                continue
            for p in (info["new_paths"] if d.get("only_new", True) else expand_paths([f])):
                if p not in pending and p not in paths:
                    paths.append(p)
        if not paths:
            msg = ("เข้าถึงโฟลเดอร์ไม่ได้ (Map Drive ยังไม่ได้เชื่อม?)" if offline and len(offline) == len(folders)
                   else "ไม่มีไฟล์ใหม่ให้ตรวจ" if d.get("only_new", True) else "ไม่มีไฟล์วิดีโอในโฟลเดอร์")
            return jsonify({"jobs": [], "offline": offline, "message": msg})
        s_ = store.session()
        try:
            jobs = chk.enqueue(paths, (s_ or {}).get("user"), None, wid)
        except qcformat.FormatError as e:
            return jsonify({"error": str(e)}), 500
        return jsonify({"jobs": jobs, "offline": offline})

    # ------------------------------------------------------------------ ขอบเขตการตรวจ (ตรวจอะไรบ้าง)
    @app.get("/api/scope")
    def api_scope():
        return jsonify({"scope": store.scope(), "text": sc.describe(store.scope()),
                        "audio_checks": [{"key": k, "label": v[0]} for k, v in sc.AUDIO_CHECKS.items()]})

    @app.post("/api/scope")
    def api_scope_save():
        try:
            d = store.set_scope(request.get_json(silent=True) or {})
        except sc.ScopeError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"scope": d, "text": sc.describe(d)})

    # ------------------------------------------------------------------ ตรวจไฟล์
    @app.post("/api/check")
    def api_check():
        s = store.session()             # ไม่บังคับ — ถ้า Sign in อยู่ ผลตรวจจะบันทึกอีเมลผู้ตรวจไว้ด้วย
        paths = expand_paths([str(p) for p in ((request.get_json(silent=True) or {}).get("paths") or []) if p])
        bad = [p for p in paths if not (os.path.isabs(p) and os.path.isfile(p) and checker.is_video(p))]
        ok = [p for p in paths if p not in bad]
        if not ok:
            return jsonify({"error": "เลือกไฟล์วิดีโอ (.mxf .mp4 .mov .mkv .avi .ts) อย่างน้อย 1 ไฟล์",
                            "rejected": bad}), 400
        body = request.get_json(silent=True) or {}
        try:
            jobs = chk.enqueue(ok, (s or {}).get("user"), body.get("scope"),   # ไม่ส่ง scope = ใช้ที่เลือกไว้
                               store.current_workspace())
        except sc.ScopeError as e:
            return jsonify({"error": str(e)}), 400
        except qcformat.FormatError as e:
            return jsonify({"error": str(e)}), 500
        return jsonify({"jobs": jobs, "rejected": bad})

    @app.get("/api/jobs")
    def api_jobs():
        cur = store.current_workspace()
        others = {k: v for k, v in chk.busy_by_workspace().items() if k != cur}
        return jsonify({"jobs": chk.list(cur), "workspace": cur, "other_busy": sum(others.values())})

    @app.get("/api/jobs/<jid>")
    def api_job(jid):
        j = chk.get(jid)
        return jsonify(j) if j else (jsonify({"error": "ไม่พบงาน"}), 404)

    @app.post("/api/jobs/<jid>/cancel")
    def api_cancel(jid):
        return jsonify({"ok": chk.cancel(jid)})

    @app.post("/api/jobs/<jid>/retry")
    def api_retry(jid):
        j = chk.retry(jid, (store.session() or {}).get("user"))
        return jsonify({"job": j}) if j else (jsonify({"error": "ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย/ลบ)"}), 409)

    @app.post("/api/jobs/clear")
    def api_clear():
        return jsonify({"cleared": chk.clear_finished(store.current_workspace())})

    @app.get("/api/reports")
    def api_reports():
        return jsonify({"reports": store.list_reports(workspace=store.current_workspace()), "folder": str(store.reports)})

    @app.get("/api/reports/<name>")
    def api_report(name):
        r = store.load_report(name)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        sa = r.get("standalone") or {}
        tech = r.get("technical_metadata") or {}
        return jsonify({"report": Path(name).name, "standalone": sa, "technical_metadata": tech,
                        "has_segments": r.get("qc_mode") == "full",
                        "metadata_check": r.get("metadata_check"), "qc_mode": r.get("qc_mode"),
                        "duration": (r.get("metadata") or {}).get("duration"),
                        "tracks": [{k: t.get(k) for k in ("label", "integrated_lufs", "true_peak_dbtp", "lra_lu",
                                                          "is_silent_track", "loudness_ok")}
                                   for t in r.get("audio_tracks_stats") or []],
                        "path": str(store.reports / Path(name).name)})

    # ------------------------------------------------------------------ Preview ทั้งไฟล์ + Error Shot (jump / export เอง)
    def ws_of(r: Dict[str, Any]) -> str:
        return (r.get("standalone") or {}).get("workspace") or "default"

    def report_src(name: str):
        r = store.load_report(name)
        return r, ((r or {}).get("standalone") or {}).get("path")

    def scope_kinds(r: Dict[str, Any]) -> Optional[List[str]]:
        """ชนิดปัญหาตามขอบเขตที่ตรวจ (หัวข้อที่ไม่ได้ตรวจไม่มีในรายการ Error Shot)"""
        return sc.apply(r.get("settings_used") or {}, {}, r["scope"])[2] if r.get("scope") else None

    def seg_key(seg: Dict[str, Any]) -> str:
        return f"{seg['clip_start']:.3f}-{seg['clip_end']:.3f}"

    def segments(r: Dict[str, Any], pre: float, post: float) -> List[Dict[str, Any]]:
        from qcsuite.engine import error_shots as es
        if r.get("qc_mode") != "full":
            return []
        exported = r.get("exports") or {}
        out = es.plan_segments(r, pre, post, scope_kinds(r))
        for x in out:
            e = exported.get(seg_key(x))
            x["exported"] = e if e and os.path.isfile(e.get("path") or "") else None
        return out

    def clamp_roll(v: Any, default: float) -> float:
        try:
            return min(60.0, max(0.0, float(v)))
        except (TypeError, ValueError):
            return float(default)

    @app.get("/api/reports/<name>/segments")
    def api_segments(name):
        r = store.load_report(name)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        local = store.local_settings()
        pre = clamp_roll(request.args.get("pre"), local["error_shot_pre_roll"])
        post = clamp_roll(request.args.get("post"), local["error_shot_post_roll"])
        src = (r.get("standalone") or {}).get("path")
        from qcsuite.engine.error_shots import _safe
        stem = os.path.splitext(os.path.basename(src or "clip"))[0]
        return jsonify({"segments": segments(r, pre, post), "pre": pre, "post": post,
                        "duration": (r.get("metadata") or {}).get("duration"),
                        "folder": str(Path(store.export_dir(ws_of(r))) / _safe(stem)),
                        "source_ok": bool(src and os.path.isfile(src))})

    @app.post("/api/reports/<name>/export")
    def api_export(name):
        """Export Error Shot ที่ผู้ใช้เลือก -> <โฟลเดอร์ Export>/<ชื่อไฟล์>/ (ไม่ลบคลิปที่ export ไว้ก่อน)"""
        from qcsuite.engine import error_shots as es
        rp = store.report_path(name)
        r, src = report_src(name) if rp else (None, None)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        if not src or not os.path.isfile(src):
            return jsonify({"error": f"ไม่พบไฟล์ต้นฉบับที่ {src} (ถูกย้าย/ลบ)"}), 409
        d = request.get_json(silent=True) or {}
        local = store.local_settings()
        pre = clamp_roll(d.get("pre"), local["error_shot_pre_roll"])
        post = clamp_roll(d.get("post"), local["error_shot_post_roll"])
        want = {int(i) for i in d.get("indexes") or [] if str(i).isdigit()}
        segs = [x for x in segments(r, pre, post) if x["index"] in want]
        if not segs:
            return jsonify({"error": "เลือก Error Shot อย่างน้อย 1 ช่วง"}), 400
        stem = es._safe(os.path.splitext(os.path.basename(src))[0])
        out_dir = Path(store.export_dir(ws_of(r))) / stem
        meta = es._probe(src)
        exports = r.setdefault("exports", {})
        done, failed = [], []
        for x in segs:
            try:
                fname = es.cut_segment(src, x, str(out_dir), stem, int(local["error_shot_height"]), meta)
            except (RuntimeError, OSError) as e:
                failed.append({"index": x["index"], "error": str(e)})
                continue
            path = str(out_dir / fname)
            exports[seg_key(x)] = {"path": path, "exported_at": round(time.time(), 3), "pre": pre, "post": post}
            done.append({"index": x["index"], "path": path})
        store.save_report(rp.name, r)
        return jsonify({"exported": done, "failed": failed, "folder": str(out_dir)}), (200 if done else 500)

    @app.get("/api/reports/<name>/preview")
    def api_preview(name):
        r, src = report_src(name)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        return jsonify(previews.status(Path(name).name, src))

    @app.post("/api/reports/<name>/preview")
    def api_preview_start(name):
        r, src = report_src(name)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        return jsonify(previews.start(Path(name).name, src))

    @app.post("/api/reports/<name>/preview/audio")
    def api_preview_audio(name):
        """Preview ทั้งไฟล์ที่เสียงเป็น channel ที่เลือก (ครั้งแรกอ่านเสียงทั้งไฟล์ แล้ว cache) -> url"""
        r, src = report_src(name)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        try:
            ch = int((request.get_json(silent=True) or {}).get("ch"))
        except (TypeError, ValueError):
            return jsonify({"error": "ระบุ channel (ch) เป็นตัวเลข"}), 400
        try:
            out = previews.variant(Path(name).name, src, ch)
        except FileNotFoundError as e:
            return jsonify({"error": str(e)}), 409
        except (ValueError, RuntimeError, OSError) as e:
            return jsonify({"error": f"เตรียมเสียงไม่สำเร็จ: {e}"}), 500
        return jsonify({"url": f"/preview/{Path(name).name}?audio={ch}&v={int(out.stat().st_mtime * 1000)}"})

    @app.get("/preview/<report>")
    def preview_media(report):
        p = previews.file(Path(report).name, request.args.get("audio", type=int))
        if not p:
            abort(404)
        return send_file(p, mimetype="video/mp4", conditional=True, max_age=0)

    @app.get("/api/reports/<name>/audio-options")
    def api_audio_options(name):
        """channel ทั้งหมดของไฟล์ต้นฉบับ (เลือกฟังใน Preview) + เสียงตั้งต้นของ Preview"""
        from qcsuite.engine import error_shots as es
        r, src = report_src(name)
        if not r:
            return jsonify({"error": "ไม่พบผลตรวจ"}), 404
        if not src or not os.path.isfile(src):
            return jsonify({"options": [], "default_label": None,
                            "note": "ไม่พบไฟล์ต้นฉบับที่เดิม — เลือกฟังทีละ channel ไม่ได้"})
        try:
            opts = es.audio_options(src)
        except Exception as e:
            return jsonify({"options": [], "default_label": None, "note": f"อ่าน Audio Track ไม่ได้: {e}"})
        counts: List[int] = []
        for o in opts:
            if o["channel"] == 0:
                counts.append(0)
            counts[-1] += 1
        return jsonify({"options": [{"ch": o["ch"], "label": o["label"]} for o in opts],
                        "default_label": es.preview_label(counts)})

    # ------------------------------------------------------------------ อัปเดต (ต้อง Sign in)
    @app.post("/api/update/check")
    def api_update_check():
        s, err = session_or_401()
        if err:
            return err
        try:
            fv = store.qc_format()["format_version"]
        except qcformat.FormatError:
            fv = ""
        try:
            r = remote.check_update(s["server_url"], s["token"], fv)
        except remote.RemoteError as e:
            if e.code == "auth_required":
                store.clear_session()
            return jsonify({"error": str(e), "code": e.code}), 401 if e.code == "auth_required" else 502
        state["update"] = r.get("update")
        state["_format"] = r.get("format")
        return jsonify({"update": state["update"]})

    @app.post("/api/update/format")
    def api_update_format():
        s, err = session_or_401()
        if err:
            return err
        data = state.get("_format")
        if not data:
            return jsonify({"error": "กด “ตรวจหาอัปเดต” ก่อน"}), 409
        try:
            fmt = store.apply_format(data)
        except qcformat.FormatError as e:
            return jsonify({"error": str(e)}), 422
        state.pop("_format", None)
        if state["update"]:
            state["update"] = dict(state["update"], format_update=False, format_version=fmt["format_version"])
        return jsonify({"format": fmt_public(fmt), "update": state["update"]})

    @app.post("/api/update/app")
    def api_update_app():
        s, err = session_or_401()
        if err:
            return err
        item = (state["update"] or {}).get("app_latest")
        if not item or not (state["update"] or {}).get("app_update"):
            return jsonify({"error": "ไม่มีเวอร์ชันใหม่ของแอป"}), 409
        if (state["download"] or {}).get("status") == "running":
            return jsonify({"download": state["download"]})
        dest_dir = Path.home() / "Downloads"
        state["download"] = {"status": "running", "name": item["name"], "done": 0, "total": item.get("size") or 0}

        def work():
            def prog(done, total):
                state["download"].update(done=done, total=total)
            try:
                p = remote.download(s["server_url"], item, dest_dir, prog)
                state["download"].update(status="done", path=str(p))
                open_file(p)
            except Exception as e:
                state["download"].update(status="error", error=str(e))
        threading.Thread(target=work, daemon=True, name="standalone-update").start()
        return jsonify({"download": state["download"]})

    return app


MAX_FILES = 500


def expand_paths(paths: List[str]) -> List[str]:
    """ไฟล์ = ตามเดิม · โฟลเดอร์ (ลากโฟลเดอร์มาวาง) = ไฟล์วิดีโอทั้งหมดข้างใน รวมโฟลเดอร์ย่อย (ข้ามไฟล์ซ่อน) เรียงตามชื่อ
    ไม่ซ้ำ · สูงสุด MAX_FILES ไฟล์ต่อครั้ง"""
    out: List[str] = []
    seen = set()

    def add(p: str) -> None:
        if p not in seen and len(out) < MAX_FILES:
            seen.add(p)
            out.append(p)
    for p in paths:
        if os.path.isabs(p) and os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files):
                    if not f.startswith(".") and checker.is_video(f):
                        add(os.path.join(root, f))
        else:
            add(p)
    return out


def open_file(p: Path) -> None:
    """เปิดตัวติดตั้งที่ดาวน์โหลด (ผู้ใช้กดติดตั้งเอง — แอปไม่ติดตั้งทับตัวเอง)"""
    import subprocess
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    elif os.name == "nt":
        os.startfile(str(p))      # noqa: S606 — ไฟล์ที่ตรวจ SHA-256 แล้ว
    else:
        subprocess.Popen(["xdg-open", str(p)])
