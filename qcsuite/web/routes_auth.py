"""Auth routes: register / login / logout / me / Google OAuth / alerts"""
from __future__ import annotations

from flask import Blueprint, jsonify, redirect, request, session

from qcsuite.auth import AuthError
from .security import current_user, require, services

bp = Blueprint("auth", __name__)


def _login(user):
    session.clear()
    session.permanent = True
    session["uid"] = user["id"]


WEB_ACCOUNT_ONLY = "Desktop App ใช้บัญชีเดียวกับ Web App — สมัคร / เปลี่ยนรหัสผ่านที่ Web App"


@bp.get("/auth/config")
def auth_config():
    s = services()
    desktop = s.config.is_desktop
    return jsonify({
        "google_enabled": s.google.enabled and not desktop,
        "registration": "closed" if desktop else s.auth.policy["registration"],
        "first_user": False if desktop else s.auth.user_count() == 0,
        "password_min_length": s.auth.policy["password_min_length"],
        "allowed_email_domains": s.auth.policy["allowed_email_domains"],
        "role": s.config.role,
        "web_account": desktop,
        "desktop_configured": bool(s.config.web_url and s.config.node_token) if desktop else None,
    })


@bp.post("/auth/register")
def register():
    s = services()
    if s.config.is_desktop:
        return jsonify({"error": WEB_ACCOUNT_ONLY}), 403
    d = request.get_json(silent=True) or {}
    try:
        user = s.auth.register(d.get("email"), d.get("name"), d.get("password"))
    except AuthError as e:
        return jsonify({"error": str(e)}), e.status
    s.db.audit(user, "user.register", user["email"], {"status": user["status"], "groups": user["group_names"]})
    if user["status"] == "pending":
        s.notify_permission("users.manage", "มีผู้สมัครใหม่รออนุมัติ",
                            f"{user['name']} <{user['email']}> สมัครสมาชิก — ไปที่แท็บ Users เพื่ออนุมัติ",
                            "warning", "#users")
        return jsonify({"status": "pending", "message": "สมัครสำเร็จ — รอผู้ดูแลระบบอนุมัติก่อนเข้าใช้งาน"}), 202
    _login(user)
    s.alert(user["id"], "ยินดีต้อนรับสู่ Broadcast QC Suite",
            "คุณเป็นผู้ใช้คนแรก จึงได้รับสิทธิ์ Administrator" if user["is_admin"] else
            f"บัญชีของคุณอยู่ในกลุ่ม {', '.join(g['label'] for g in user['groups'])}", "success")
    return jsonify({"status": "ok", "user": user}), 201


@bp.post("/auth/login")
def login():
    s = services()
    d = request.get_json(silent=True) or {}
    try:
        if s.config.is_desktop:          # ตรวจรหัสผ่านที่ Web App แล้วใช้บัญชีที่ sync มา
            user = s.sync.remote_login(d.get("email"), d.get("password"))
        else:
            user = s.auth.authenticate(d.get("email"), d.get("password"))
    except AuthError as e:
        s.db.audit(None, "login.failed", (d.get("email") or "")[:254], {"reason": str(e)})
        return jsonify({"error": str(e)}), e.status
    _login(user)
    s.db.audit(user, "login", user["email"], {"method": "web" if s.config.is_desktop else "password",
                                               "node": request.headers.get("X-QC-Node", "")[:80] or None})
    return jsonify({"status": "ok", "user": user})


@bp.post("/auth/logout")
def logout():
    u = current_user()
    if u:
        services().db.audit(u, "logout", u["email"])
    session.clear()
    return jsonify({"status": "ok"})


@bp.get("/auth/me")
def me():
    u = current_user()
    if not u:
        return jsonify({"authenticated": False}), 401
    c = services().config
    return jsonify({"authenticated": True, "user": u,
                    "node": {"role": c.role, "qc_enabled": not c.is_web, "managed_settings": c.is_desktop}})


@bp.post("/auth/password")
@require()
def change_password():
    s, u = services(), current_user()
    if s.config.is_desktop:
        return jsonify({"error": WEB_ACCOUNT_ONLY}), 409
    d = request.get_json(silent=True) or {}
    try:
        s.auth.change_password(u["id"], d.get("current"), d.get("new"))
    except AuthError as e:
        return jsonify({"error": str(e)}), e.status
    s.db.audit(u, "user.password_changed", u["email"])
    return jsonify({"status": "ok"})


# ------------------------------------------------------------------ Google
@bp.get("/auth/google/login")
def google_login():
    s = services()
    if not s.google.enabled or s.config.is_desktop:
        return redirect("/login.html?error=" + "Google Sign-In ยังไม่ได้ตั้งค่า (QC_GOOGLE_CLIENT_ID / SECRET)")
    flow = s.google.begin(request.host_url)
    session["g_state"], session["g_verifier"] = flow["state"], flow["verifier"]
    return redirect(flow["url"])


@bp.get("/auth/google/callback")
def google_callback():
    from urllib.parse import quote
    s = services()
    if request.args.get("error"):
        return redirect("/login.html?error=" + quote("Google: " + request.args["error"]))
    state, verifier = session.pop("g_state", None), session.pop("g_verifier", None)
    if not state or state != request.args.get("state"):
        return redirect("/login.html?error=" + quote("state ไม่ตรงกัน — ลองใหม่อีกครั้ง"))
    try:
        info = s.google.finish(request.args.get("code", ""), verifier, request.host_url)
        user = s.auth.login_google(info["sub"], info["email"], info.get("name") or "", info.get("picture"),
                                   bool(info.get("email_verified")))
    except AuthError as e:
        if e.status == 403 and "รออนุมัติ" in str(e):
            return redirect("/login.html?info=" + quote(str(e)))
        return redirect("/login.html?error=" + quote(str(e)))
    except Exception as e:
        return redirect("/login.html?error=" + quote(f"Google Sign-In ล้มเหลว: {e}"))
    _login(user)
    s.db.audit(user, "login", user["email"], {"method": "google"})
    return redirect("/")


# ------------------------------------------------------------------ alerts (ของผู้ใช้เอง)
@bp.get("/api/alerts")
@require()
def my_alerts():
    u = current_user()
    since = request.args.get("since", 0, type=int)
    return jsonify(services().auth.list_alerts(u["id"], since, request.args.get("limit", 50, type=int)))


@bp.post("/api/alerts/read")
@require()
def read_alerts():
    d = request.get_json(silent=True) or {}
    n = services().auth.mark_alerts_read(current_user()["id"], d.get("ids"))
    return jsonify({"marked": n})


# ------------------------------------------------------------------ ค่า Settings ส่วนตัว (มีผลเฉพาะผู้ใช้คนนี้)
def _prefs_payload(uid):
    from qcsuite.settings.parameters import schema
    s = services()
    defaults = s.config.personal_defaults()
    mine = {k: v for k, v in s.auth.get_prefs(uid).items() if k in defaults}
    return {"schema": schema(False, levels=["personal"]), "defaults": defaults, "overrides": mine,
            "values": {**defaults, **mine}}


@bp.get("/api/me/prefs")
@require()
def my_prefs():
    return jsonify(_prefs_payload(current_user()["id"]))


@bp.post("/api/me/prefs")
@require()
def save_my_prefs():
    """{key: value} = ตั้งค่าส่วนตัว | {key: null} = กลับไปใช้ค่ากลาง"""
    s, u = services(), current_user()
    d = request.get_json(silent=True)
    if not isinstance(d, dict) or not d:
        return jsonify({"error": "ส่งค่าเป็น {key: value}"}), 400
    res = s.config.coerce_personal(d)
    if res["applied"]:
        s.auth.set_prefs(u["id"], res["applied"])
    out = _prefs_payload(u["id"])
    out.update(applied=res["applied"], rejected=res["rejected"])
    status = 200 if not res["rejected"] else (207 if res["applied"] else 400)
    return jsonify(out), status
