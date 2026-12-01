"""Node routes — Web App (Online) <-> Desktop App (Primary)

node_info : (ทุกเครื่อง) บทบาทของเครื่องนี้ + สถานะการ sync (Desktop)
node_sync : (Web) ค่ากลาง + Metadata Rules + กลุ่ม/ผู้ใช้ ให้ Desktop — ต้องมี Authorization: Bearer <QC_NODE_TOKEN>
            (ไม่ใช้ session — เป็น endpoint ระหว่างเครื่อง)
"""
from __future__ import annotations

import hmac

from flask import Blueprint, jsonify, request

from .security import has_perm, require, services

bp = Blueprint("node", __name__)


@bp.get("/api/node")
@require()
def node_info():
    s = services()
    out = {"role": s.config.role, "node": s.manager.node, "qc_enabled": not s.config.is_web,
           "managed_settings": s.config.is_desktop}
    if s.config.is_desktop and s.sync is not None:
        st = s.sync.public()
        if not has_perm("settings.advanced"):
            st.pop("web_url", None)
        out["sync"] = st
    return jsonify(out)


@bp.get("/api/node/sync")
def node_sync():
    s = services()
    token = s.config.node_token
    if s.config.is_desktop or not token:
        return jsonify({"error": "node sync ปิดอยู่ (ต้องเป็น Web App และตั้ง QC_NODE_TOKEN)"}), 404
    got = request.headers.get("Authorization", "")
    if not got.startswith("Bearer ") or not hmac.compare_digest(got[7:].encode(), token.encode()):
        s.db.audit(None, "node.sync_denied", request.headers.get("X-QC-Node", "")[:80],
                   {"ip": request.remote_addr})
        return jsonify({"error": "invalid node token"}), 401
    rules = s.manager.meta_rules.describe()
    return jsonify({
        "role": s.config.role,
        "settings": s.config.sync_payload(),
        "metadata_rules": {k: rules.get(k) for k in ("enabled", "on_pass", "rules")},
        **s.auth.export_directory(),
    })
