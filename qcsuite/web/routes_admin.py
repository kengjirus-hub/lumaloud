"""Admin routes: users / groups / permissions / broadcast alerts / audit"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from qcsuite.auth import AuthError
from .security import current_user, require, services

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def _err(e: AuthError):
    return jsonify({"error": str(e)}), e.status


@bp.before_request
def _desktop_read_only():
    """Desktop App: ผู้ใช้/กลุ่มมาจาก Web App (sync ทุก 60 วินาที) — แก้ที่ Web เท่านั้น"""
    if services().config.is_desktop and request.method in ("POST", "PUT", "PATCH", "DELETE") \
            and request.path.startswith(("/api/admin/users", "/api/admin/groups")):
        return jsonify({"error": "ผู้ใช้และกลุ่มจัดการที่ Web App — Desktop ดึงข้อมูลให้อัตโนมัติ"}), 409
    return None


# ------------------------------------------------------------------ users
@bp.get("/users")
@require("users.manage")
def list_users():
    return jsonify({"users": services().auth.list_users()})


@bp.post("/users")
@require("users.manage")
def create_user():
    s, d = services(), request.get_json(silent=True) or {}
    groups = d.get("groups") or []
    if "admin" in groups and not current_user()["is_admin"]:
        return jsonify({"error": "เฉพาะ Administrator เท่านั้นที่เพิ่มผู้ใช้เข้ากลุ่ม admin ได้"}), 403
    try:
        user = s.auth.admin_create_user(d.get("email"), d.get("name"), d.get("password"), groups)
    except AuthError as e:
        return _err(e)
    s.db.audit(current_user(), "user.create", user["email"], {"groups": user["group_names"]})
    s.alert(user["id"], "บัญชีของคุณถูกสร้างแล้ว", f"สร้างโดย {current_user()['name']}", "info")
    return jsonify({"user": user}), 201


@bp.patch("/users/<int:uid>")
@require("users.manage")
def update_user(uid: int):
    s, d, me = services(), request.get_json(silent=True) or {}, current_user()
    before = s.auth.get_user(uid)
    if not before:
        return jsonify({"error": "ไม่พบผู้ใช้"}), 404
    # เฉพาะ admin เท่านั้นที่แตะบัญชี admin หรือมอบกลุ่ม admin ได้
    if not me["is_admin"] and (before["is_admin"] or "admin" in (d.get("groups") or [])):
        return jsonify({"error": "เฉพาะ Administrator เท่านั้นที่จัดการบัญชี/สิทธิ์ Administrator ได้"}), 403
    allowed = {k: d[k] for k in ("name", "email", "status", "groups", "password", "unlock") if k in d}
    try:
        user = s.auth.admin_update_user(me, uid, allowed)
    except AuthError as e:
        return _err(e)
    detail = {k: v for k, v in allowed.items() if k != "password"}
    if allowed.get("password"):
        detail["password"] = "reset"
    if "email" in allowed and before["email"] != user["email"]:
        detail["email"] = f"{before['email']} -> {user['email']}"
    s.db.audit(me, "user.update", user["email"], detail)
    if before["status"] == "pending" and user["status"] == "active":
        s.alert(uid, "บัญชีได้รับการอนุมัติแล้ว", f"อนุมัติโดย {me['name']} — เข้าใช้งานได้ทันที", "success")
    if "groups" in allowed and set(before["group_names"]) != set(user["group_names"]):
        s.alert(uid, "สิทธิ์การใช้งานของคุณเปลี่ยนแปลง",
                f"กลุ่มปัจจุบัน: {', '.join(g['label'] for g in user['groups'])}", "info")
    return jsonify({"user": user})


@bp.get("/users/<int:uid>")
@require("users.manage")
def user_detail(uid: int):
    """ข้อมูลผู้ใช้ 1 คน + กิจกรรมล่าสุด (หน้าต่าง แก้ไขผู้ใช้)"""
    s = services()
    u = s.auth.get_user(uid)
    if not u:
        return jsonify({"error": "ไม่พบผู้ใช้"}), 404
    return jsonify({"user": u, "activity": s.auth.audit_for_user(uid, u["email"])})


@bp.delete("/users/<int:uid>")
@require("users.manage")
def delete_user(uid: int):
    s, me = services(), current_user()
    target = s.auth.get_user(uid)
    if target and target["is_admin"] and not me["is_admin"]:
        return jsonify({"error": "เฉพาะ Administrator เท่านั้นที่ลบบัญชี Administrator ได้"}), 403
    try:
        s.auth.admin_delete_user(me, uid)
    except AuthError as e:
        return _err(e)
    s.db.audit(me, "user.delete", target["email"] if target else str(uid))
    return jsonify({"status": "deleted"})


# ------------------------------------------------------------------ groups & permissions
@bp.get("/groups")
@require("users.manage", "groups.manage", any_of=True)
def list_groups():
    s = services()
    return jsonify({"groups": s.auth.list_groups(), "permissions": s.auth.list_permissions()})


@bp.post("/groups")
@require("groups.manage")
def create_group():
    s, d = services(), request.get_json(silent=True) or {}
    try:
        g = s.auth.create_group(d.get("name"), d.get("label"), d.get("description"), d.get("permissions") or [])
    except AuthError as e:
        return _err(e)
    s.db.audit(current_user(), "group.create", g["name"], {"permissions": g["permissions"]})
    return jsonify({"group": g}), 201


@bp.patch("/groups/<int:gid>")
@require("groups.manage")
def update_group(gid: int):
    s, d = services(), request.get_json(silent=True) or {}
    try:
        g = s.auth.update_group(gid, {k: d[k] for k in ("label", "description", "permissions") if k in d})
    except AuthError as e:
        return _err(e)
    s.db.audit(current_user(), "group.update", g["name"], d)
    return jsonify({"group": g})


@bp.put("/groups/<int:gid>/members")
@require("users.manage", "groups.manage")
def set_group_members(gid: int):
    """ตั้งสมาชิกของกลุ่มทั้งชุด {"user_ids": [...]} — ใช้กฎเดียวกับการแก้ผู้ใช้ทีละคน (admin / ต้องมี 1 กลุ่ม ฯลฯ)"""
    s, me = services(), current_user()
    g = next((x for x in s.auth.list_groups() if x["id"] == gid), None)
    if not g:
        return jsonify({"error": "ไม่พบกลุ่ม"}), 404
    ids = (request.get_json(silent=True) or {}).get("user_ids")
    try:
        want = {int(i) for i in ids} if isinstance(ids, list) else None
    except (TypeError, ValueError):
        want = None
    if want is None:
        return jsonify({"error": "ส่ง user_ids เป็น list ของเลข id"}), 400
    users = {u["id"]: u for u in s.auth.list_users()}
    if want - set(users):
        return jsonify({"error": "ไม่พบผู้ใช้บางคน"}), 404
    if g["name"] == "admin" and not me["is_admin"]:
        return jsonify({"error": "เฉพาะ Administrator เท่านั้นที่จัดการสมาชิกกลุ่ม Administrator ได้"}), 403
    changed, errors = [], []
    for uid, u in users.items():
        has, should = g["name"] in u["group_names"], uid in want
        if has == should:
            continue
        if u["is_admin"] and not me["is_admin"]:
            errors.append({"user_id": uid, "email": u["email"], "error": "เฉพาะ Administrator เท่านั้นที่แก้บัญชี Administrator ได้"})
            continue
        groups = [x for x in u["group_names"] if x != g["name"]] + ([g["name"]] if should else [])
        try:
            s.auth.admin_update_user(me, uid, {"groups": groups})
        except AuthError as e:
            errors.append({"user_id": uid, "email": u["email"], "error": str(e)})
            continue
        changed.append({"user_id": uid, "email": u["email"], "action": "add" if should else "remove"})
        s.alert(uid, "สิทธิ์การใช้งานของคุณเปลี่ยนแปลง",
                f"{'เพิ่มเข้า' if should else 'นำออกจาก'}กลุ่ม {g['label']} โดย {me['name']}", "info")
    if changed:
        s.db.audit(me, "group.members", g["name"], {"changed": changed})
    group = next(x for x in s.auth.list_groups() if x["id"] == gid)
    return jsonify({"group": group, "changed": changed, "errors": errors}), (207 if errors else 200)


@bp.delete("/groups/<int:gid>")
@require("groups.manage")
def delete_group(gid: int):
    s = services()
    try:
        s.auth.delete_group(gid)
    except AuthError as e:
        return _err(e)
    s.db.audit(current_user(), "group.delete", str(gid))
    return jsonify({"status": "deleted"})


# ------------------------------------------------------------------ broadcast alerts / audit
@bp.post("/alerts")
@require("alerts.broadcast")
def broadcast():
    s, d = services(), request.get_json(silent=True) or {}
    title = (d.get("title") or "").strip()
    if not title:
        return jsonify({"error": "ต้องมีหัวข้อข้อความ"}), 400
    target = d.get("target") or {"type": "all"}
    users = [u for u in s.auth.list_users() if u["status"] == "active"]
    if target.get("type") == "group":
        users = [u for u in users if target.get("value") in u["group_names"]]
    elif target.get("type") == "users":
        ids = {int(i) for i in target.get("value") or []}
        users = [u for u in users if u["id"] in ids]
    n = s.auth.push_alert([u["id"] for u in users], title, d.get("message") or "",
                          d.get("level") or "info")
    s.db.audit(current_user(), "alert.broadcast", str(target), {"title": title, "recipients": n})
    return jsonify({"sent": n})


@bp.get("/audit")
@require("users.manage")
def audit():
    return jsonify({"entries": services().auth.audit_tail(request.args.get("limit", 200, type=int))})
