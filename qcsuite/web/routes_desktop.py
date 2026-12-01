"""Desktop routes — หน้า "การเชื่อมต่อ Desktop" (/desktop.html) · ลงทะเบียนเฉพาะ QC_ROLE=desktop

ยังไม่ได้ตั้งค่า : ใครก็ตั้งได้ (เครื่องฟังเฉพาะ 127.0.0.1 และยังไม่มีบัญชีในเครื่อง — ต้องตั้งก่อนจึง login ได้)
ตั้งค่าแล้ว      : ดูได้เมื่อ login · แก้ได้เฉพาะ settings.advanced (Administrator)
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from .security import current_user, has_perm, services

bp = Blueprint("desktop", __name__, url_prefix="/api/desktop")


def _configured() -> bool:
    c = services().config
    return bool(c.web_url and c.node_token)


def _payload():
    s = services()
    st = s.sync.public()
    st.pop("token", None)
    return {"configured": _configured(), "node": s.manager.node, "role": s.config.role, "root": str(s.config.root),
            "web_url": s.config.web_url, "token_set": bool(s.config.node_token),
            "env_locked": s.desktop_store.env_locked(), "sync": st,
            "can_edit": not _configured() or has_perm("settings.advanced")}


@bp.get("/connection")
def get_connection():
    if _configured() and not current_user():
        return jsonify({"configured": True, "error": "กรุณาเข้าสู่ระบบ", "code": "auth_required"}), 401
    return jsonify(_payload())


@bp.post("/connection")
def set_connection():
    """{"web_url", "token"?} — ทดสอบกับ Web ก่อนบันทึก (token ว่าง = ใช้ token เดิม)"""
    from qcsuite.services.desktop_store import normalize_url
    from qcsuite.services.node_sync import NodeSync
    s = services()
    if _configured() and not has_perm("settings.advanced"):
        return jsonify({"error": "แก้การเชื่อมต่อได้เฉพาะ Administrator"}), 403 if current_user() else 401
    locked = s.desktop_store.env_locked()
    if locked["web_url"] or locked["token"]:
        return jsonify({"error": "การเชื่อมต่อถูกกำหนดด้วย environment variable (QC_WEB_URL / QC_NODE_TOKEN)"}), 409
    d = request.get_json(silent=True) or {}
    try:
        url = normalize_url(str(d.get("web_url") or ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    token = str(d.get("token") or "").strip() or s.config.node_token
    if not token:
        return jsonify({"error": "ใส่ Node Token (ค่าเดียวกับ QC_NODE_TOKEN บน Web App)"}), 400
    test = NodeSync.test_connection(url, token, s.manager.node)
    if not test["ok"]:
        return jsonify({"error": test["error"], "test": test}), 422
    if d.get("test_only"):
        return jsonify({"status": "ok", "test": test})
    where = s.desktop_store.save(url, token if d.get("token") else None)
    s.config.web_url, s.config.node_token = url, token
    s.db.audit(current_user(), "desktop.connection", url, {"token_store": where})
    try:
        s.sync.pull()
    except Exception as e:      # บันทึกแล้ว — sync รอบถัดไปจะลองใหม่
        return jsonify({**_payload(), "status": "saved", "warning": f"บันทึกแล้ว แต่ sync ครั้งแรกไม่สำเร็จ: {e}",
                        "test": test})
    s.sync.start()
    return jsonify({**_payload(), "status": "saved", "test": test})


@bp.post("/sync")
def sync_now():
    s = services()
    if not current_user():
        return jsonify({"error": "กรุณาเข้าสู่ระบบ", "code": "auth_required"}), 401
    try:
        res = s.sync.pull()
    except Exception as e:
        return jsonify({**_payload(), "error": str(e)}), 502
    return jsonify({**_payload(), "applied": res["applied"]})
