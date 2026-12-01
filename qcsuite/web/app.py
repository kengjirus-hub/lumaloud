"""
Flask application factory

    from qcsuite.web.app import create_app
    app = create_app()

Services (ผูกไว้ที่ app.extensions["qcsuite"]):
    config  : AppConfig      — พารามิเตอร์ทั้งหมด
    db      : Database       — SQLite (users/groups/permissions/alerts/audit)
    auth    : AuthService    — กฎผู้ใช้/กลุ่ม/สิทธิ์
    google  : GoogleOAuth
    manager : QCManager      — คิว QC + แยกไฟล์
    loop    : LoopMonitor
"""
from __future__ import annotations

import logging
import os
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from flask import Flask, Response, jsonify, redirect, request, send_from_directory

from qcsuite.auth import AuthService, Database, GoogleOAuth
from qcsuite.services.analytics import Analytics
from qcsuite.services.loop_monitor import LoopMonitor
from qcsuite.services.maintenance import Maintenance
from qcsuite.services.qc_manager import QCManager
from qcsuite.settings import AppConfig

from . import routes_admin, routes_auth, routes_desktop, routes_download, routes_node, routes_qc, routes_system
from .security import csrf_guard, current_user

log = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parent / "static"
TEMPLATES = Path(__file__).resolve().parent / "templates"


class Services:
    def __init__(self, config: AppConfig, db: Database, auth: AuthService, google: GoogleOAuth):
        self.config, self.db, self.auth, self.google = config, db, auth, google
        self.manager: Optional[QCManager] = None
        self.loop: Optional[LoopMonitor] = None
        self.sync = None            # NodeSync (Desktop เท่านั้น)
        self.desktop_store = None   # DesktopStore (Desktop เท่านั้น)

    # ---- Alert helpers (ส่งข้อความแจ้งเตือนถึงผู้ใช้)
    def alert(self, user_id: int, title: str, message: str = "", level: str = "info", link: Optional[str] = None):
        self.auth.push_alert([user_id], title, message, level, link)

    def notify_permission(self, perm: str, title: str, message: str = "", level: str = "info",
                          link: Optional[str] = None):
        self.auth.push_alert(self.auth.users_with_permission(perm), title, message, level, link)

    def on_qc_event(self, event: str, **d: Any) -> None:
        """QCManager -> Alert
        ผ่าน -> ผู้สั่งตรวจ | ไม่ผ่าน / Metadata ผิด / ERROR (ไฟล์ถูกแยกไป failed) -> ผู้สั่งตรวจ + ผู้ที่ Force ได้ (qc.force)"""
        owner = (d.get("submitted_by") or {}).get("id")
        fn = d.get("filename")
        link = f"#report={d['report']}" if d.get("report") else None
        if event == "qc_finished" and d.get("verdict") in ("PASSED", "WARNING"):
            if owner:
                self.alert(owner, f"QC ผ่าน: {fn}", f"ผล {d['verdict']} — ย้ายเข้าโฟลเดอร์ผ่านแล้ว", "success", link)
            return
        if event not in ("qc_finished", "metadata_failed", "qc_error"):
            return
        title = {"qc_finished": "QC ไม่ผ่าน", "metadata_failed": "Metadata ไม่ผ่าน", "qc_error": "ตรวจไม่สำเร็จ"}[event]
        msg = " · ".join(d.get("issues") or [d.get("error") or ""])[:600]
        if d.get("disposition") == "failed":
            msg += " — แยกไป failed แล้ว · แก้ไฟล์แล้วกด Update เพื่อตรวจใหม่"
        recipients = set(self.auth.users_with_permission("qc.force"))
        if owner:
            recipients.add(owner)
        self.auth.push_alert(sorted(recipients), f"{title}: {fn}", msg, "error", link)


def _secret_key(root: Path) -> str:
    env = os.environ.get("QC_SECRET_KEY")
    if env:
        return env
    f = root / "data" / "state" / "secret_key"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        os.chmod(f, 0o600)
    return f.read_text().strip()


def create_app(config: Optional[AppConfig] = None, db_path: Optional[Path] = None,
               start_workers: bool = True) -> Flask:
    config = config or AppConfig()
    auth_cfg: Dict[str, Any] = config.auth_policy()
    db = Database(Path(db_path) if db_path else config.root / "data" / "state" / "qcsuite.db")
    svc = Services(config, db, AuthService(db, auth_cfg), GoogleOAuth())
    svc.manager = QCManager(config, notifier=svc.on_qc_event)
    svc.manager.prefs_provider = svc.auth.get_prefs
    svc.loop = LoopMonitor(config, svc.manager)
    svc.analytics = Analytics(svc.manager)
    from qcsuite.services.previews import Previews
    svc.previews = Previews(config.root / "data" / "previews")      # Preview ทั้งไฟล์ (สร้างเมื่อเปิดดู)
    svc.maintenance = Maintenance(svc.manager, config.root)
    if config.is_desktop:
        from qcsuite.services.desktop_store import DesktopStore
        from qcsuite.services.node_sync import NodeSync
        svc.desktop_store = DesktopStore(config.root)
        svc.desktop_store.apply(config)          # Web URL / token ที่บันทึกจากหน้าการเชื่อมต่อ (env มาก่อน)
        svc.sync = NodeSync(config, svc.auth, svc.manager, svc.manager.node)

    app = Flask(__name__, static_folder=str(STATIC), static_url_path="")
    # รายงานเก่าบางไฟล์มี NaN/Infinity (ไม่ใช่ JSON มาตรฐาน) -> ส่งเป็น null ให้ browser อ่านได้
    from flask.json.provider import DefaultJSONProvider
    from qcsuite.engine.jsonsafe import json_safe

    class _SafeJSON(DefaultJSONProvider):
        def dumps(self, obj, **kw):
            return super().dumps(json_safe(obj), **kw)

    app.json = _SafeJSON(app)
    app.config.update(
        SECRET_KEY=_secret_key(config.root),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("QC_COOKIE_SECURE") == "1",
        SESSION_COOKIE_NAME="qcsuite_session",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=float(auth_cfg["session_hours"])),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )
    app.extensions["qcsuite"] = svc

    # นโยบายบัญชี (auth_*) แก้จากหน้า Settings แล้วมีผลทันที
    def _check_group(v):
        if not svc.auth.group_exists(v):
            raise ValueError(f"ไม่มีกลุ่มชื่อ '{v}'")
    config.add_validator("auth_default_group", _check_group)

    def _auth_changed(applied):
        if any(k.startswith("auth_") for k in applied):
            pol = config.auth_policy()
            svc.auth.set_policy(pol)
            app.permanent_session_lifetime = timedelta(hours=pol["session_hours"])
    config.on_change(_auth_changed)

    app.before_request(csrf_guard)
    app.register_blueprint(routes_auth.bp)
    app.register_blueprint(routes_admin.bp)
    app.register_blueprint(routes_qc.bp)
    app.register_blueprint(routes_system.bp)
    app.register_blueprint(routes_node.bp)
    if config.is_desktop:
        app.register_blueprint(routes_desktop.bp)
    else:   # หน้าดาวน์โหลด + Sign in / อัปเดตของแอป Standalone อยู่ที่ Server หลัก
        app.register_blueprint(routes_download.bp)

    @app.get("/")
    def index():
        if not current_user():
            return redirect("/login.html")
        resp = send_from_directory(TEMPLATES, "index.html")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/favicon.ico")
    def favicon():
        if (STATIC / "img" / "favicon.ico").is_file():
            return send_from_directory(STATIC / "img", "favicon.ico", mimetype="image/x-icon", max_age=86400)
        return Response(status=204)

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.endswith((".js", ".css", ".html")):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.errorhandler(404)
    def nf(e):
        if request.path.startswith("/api/"):
            return jsonify({"error": "not found"}), 404
        return e

    if start_workers and svc.sync is not None:
        svc.sync.start()
    if start_workers and config["loop_auto_start"] and not config.is_web:
        svc.loop.start({"id": None, "name": "auto-start"})
    return app
