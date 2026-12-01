"""
Session + permission guard สำหรับ Flask

- session cookie (HttpOnly, SameSite=Lax) เก็บ user_id + auth_version
- ทุก request โหลด user สด ๆ จาก DB → ระงับ/เปลี่ยนสิทธิ์มีผลทันที
- CSRF: request ที่เปลี่ยนข้อมูล (POST/PUT/PATCH/DELETE) ต้องมี header X-Requested-With
  (เบราว์เซอร์ส่ง custom header ข้ามโดเมนไม่ได้ถ้าไม่ผ่าน CORS preflight → กัน CSRF ได้)
"""
from __future__ import annotations

from functools import wraps
from typing import Any, Callable, Dict, Optional

from flask import current_app, g, jsonify, request, session



def services():
    return current_app.extensions["qcsuite"]


def current_user() -> Optional[Dict[str, Any]]:
    if "user" in g:
        return g.user
    uid = session.get("uid")
    user = services().auth.get_user(uid) if uid else None
    if user and user["status"] != "active":
        session.clear()
        user = None
    g.user = user
    return user


def has_perm(perm: str) -> bool:
    u = current_user()
    return bool(u and perm in u["permissions"])


def actor_label() -> str:
    u = current_user()
    return f"{u['name']} <{u['email']}>" if u else "system"


def require(*perms: str, any_of: bool = False) -> Callable:
    """@require("qc.run")  — login required + permission(s). no args = login only"""
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            u = current_user()
            if not u:
                return jsonify({"error": "กรุณาเข้าสู่ระบบ", "code": "auth_required"}), 401
            if perms:
                ok = any(p in u["permissions"] for p in perms) if any_of else all(p in u["permissions"] for p in perms)
                if not ok:
                    return jsonify({"error": "คุณไม่มีสิทธิ์ใช้งานส่วนนี้", "code": "forbidden",
                                    "required": list(perms)}), 403
            return fn(*a, **kw)
        return wrapper
    return deco


def csrf_guard():
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith(("/api/", "/auth/")):
        if request.headers.get("X-Requested-With") != "QCSuite":
            return jsonify({"error": "missing X-Requested-With header (CSRF protection)"}), 400
    return None
