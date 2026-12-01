"""
Download + Standalone routes (Server หลัก: role standalone / web)

สาธารณะ (ไม่ต้อง login):
  GET  /download                      หน้าดาวน์โหลดแอป Standalone
  GET  /api/public/downloads          รายการไฟล์ติดตั้ง (ชื่อ / เวอร์ชัน / OS / ขนาด / SHA-256)
  GET  /download/files/<name>         ดาวน์โหลดไฟล์ติดตั้ง

แอป Standalone (ไม่ใช้ session cookie):
  POST /api/standalone/signin         {email, password, app_version, format_version, os, arch}
                                      -> token (อายุ standalone_signin_days) + สถานะอัปเดต
  GET  /api/standalone/update         Authorization: Bearer <token>  -> QC Format ปัจจุบัน + ตัวติดตั้งใหม่สุด
สิทธิ์ที่ต้องมี: qc.run (สั่งตรวจ QC)
"""
from __future__ import annotations

import socket

from flask import Blueprint, current_app, jsonify, request, send_file, send_from_directory
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from qcsuite.auth import AuthError
from qcsuite.services import distribution
from qcsuite.standalone import qcformat

from .security import services

bp = Blueprint("download", __name__)
SALT = "qcsuite-standalone-v1"
PERM = "qc.run"


def _store():
    return distribution.store_for(services().config)


def _public_items():
    items = _store().list()
    for e in items:
        e["url"] = f"/download/files/{e['name']}"
    return items


@bp.get("/download")
def download_page():
    from .app import STATIC
    resp = send_from_directory(STATIC, "download.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/api/public/downloads")
def public_downloads():
    c = services().config
    items = _public_items()
    return jsonify({"items": items, "latest": distribution.latest_by_platform(items),
                    "share_path": c["standalone_share_path"] or None,
                    "available": _store().available()})


@bp.get("/download/files/<name>")
def download_file(name):
    p = _store().open_path(name)
    if not p:
        return jsonify({"error": "ไม่พบไฟล์"}), 404
    return send_file(p, as_attachment=True, download_name=p.name, conditional=True, max_age=0)


# ------------------------------------------------------------------ Standalone app
def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt=SALT)


def _max_age() -> int:
    return int(services().config["standalone_signin_days"]) * 86400


def _format():
    s = services()
    return qcformat.from_server(s.config, s.manager.meta_rules, source=socket.gethostname())


def _update_info(app_version: str, format_version: str, os_name: str, arch: str):
    fmt = _format()
    latest = distribution.latest_by_platform(_public_items()).get(distribution.platform_key(os_name, arch))
    app_new = bool(latest and distribution.version_key(latest["version"]) > distribution.version_key(app_version or "0"))
    return fmt, {
        "format_version": fmt["format_version"],
        "format_update": fmt["format_version"] != (format_version or ""),
        "app_latest": latest,
        "app_update": app_new,
    }


@bp.post("/api/standalone/signin")
def standalone_signin():
    s = services()
    d = request.get_json(silent=True) or {}
    try:
        user = s.auth.authenticate(d.get("email"), d.get("password"))
    except AuthError as e:
        s.db.audit(None, "standalone.signin_failed", (d.get("email") or "")[:254], {"reason": str(e)})
        return jsonify({"error": str(e)}), e.status
    if PERM not in user["permissions"]:
        s.db.audit(user, "standalone.signin_denied", user["email"])
        return jsonify({"error": "บัญชีนี้ไม่มีสิทธิ์ “สั่งตรวจ QC” จึงใช้แอป Standalone ไม่ได้"}), 403
    device = str(d.get("device") or "")[:80]
    try:
        _fmt, upd = _update_info(d.get("app_version"), d.get("format_version"), d.get("os"), d.get("arch"))
    except qcformat.FormatError as e:
        return jsonify({"error": f"Server ส่ง QC Format ไม่ได้: {e}"}), 503
    token = _serializer().dumps({"uid": user["id"], "device": device})
    s.db.audit(user, "standalone.signin", user["email"], {"device": device or None,
                                                          "app_version": str(d.get("app_version") or "")[:20]})
    return jsonify({"token": token, "expires_in": _max_age(),
                    "user": {k: user[k] for k in ("id", "name", "email")},
                    "update": upd})


@bp.get("/api/standalone/update")
def standalone_update():
    s = services()
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return jsonify({"error": "ต้อง Sign in ก่อน", "code": "auth_required"}), 401
    try:
        data = _serializer().loads(auth[7:], max_age=_max_age())
    except SignatureExpired:
        return jsonify({"error": "Sign in หมดอายุ — กรุณา Sign in ใหม่", "code": "auth_required"}), 401
    except BadSignature:
        return jsonify({"error": "token ไม่ถูกต้อง", "code": "auth_required"}), 401
    user = s.auth.get_user(data.get("uid"))
    if not user or user["status"] != "active" or PERM not in user["permissions"]:
        return jsonify({"error": "บัญชีถูกระงับ หรือไม่มีสิทธิ์ใช้แอป Standalone แล้ว", "code": "auth_required"}), 401
    a = request.args
    try:
        fmt, upd = _update_info(a.get("app_version"), a.get("format_version"), a.get("os"), a.get("arch"))
    except qcformat.FormatError as e:
        return jsonify({"error": f"Server ส่ง QC Format ไม่ได้: {e}"}), 503
    return jsonify({"update": upd, "format": fmt})
