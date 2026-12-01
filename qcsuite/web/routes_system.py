"""System routes: Analytics · Browse โฟลเดอร์ (ปุ่ม Browse ใน Settings) · ล้าง Cache"""
from __future__ import annotations

import os
import re
from pathlib import Path

from flask import Blueprint, jsonify, request

from .security import current_user, require, services

bp = Blueprint("system", __name__)
NAME_RE = re.compile(r"^[^/\\\x00]{1,120}$")


# ------------------------------------------------------------------ analytics
@bp.get("/api/analytics")
@require("qc.view")
def analytics():
    return jsonify(services().analytics.summary(request.args.get("days", 30, type=int) or 30))


# ------------------------------------------------------------------ folder browser (Administrator)
def _roots(root: Path):
    out = [{"label": "โฟลเดอร์โปรเจกต์", "path": str(root)}, {"label": "Home", "path": str(Path.home())}]
    if os.name == "nt":            # Windows: drive ทุกตัวที่มีอยู่ (รวม network drive ที่ map ไว้ เช่น Z:)
        import string
        out += [{"label": f"{d}:", "path": f"{d}:\\"} for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\")]
        return out
    for base in ("/Volumes", "/mnt", "/media"):
        if os.path.isdir(base):
            out += [{"label": e.name, "path": e.path} for e in sorted(os.scandir(base), key=lambda e: e.name)
                    if e.is_dir() and not e.name.startswith(".")]
    out.append({"label": "/", "path": "/"})
    return out


def _rel(p: Path, root: Path) -> str:
    """เก็บเป็น relative ถ้าอยู่ใต้โฟลเดอร์โปรเจกต์ (ย้ายเครื่องแล้วไม่เสีย)"""
    try:
        return str(p.relative_to(root)) or "."
    except ValueError:
        return str(p)


@bp.get("/api/fs/browse")
@require("settings.advanced")
def browse():
    """รายการโฟลเดอร์บนเครื่อง Server (ไฟล์ไม่แสดง) — ใช้เลือก Path ในหน้า Settings"""
    root = services().config.root
    raw = os.path.expanduser(request.args.get("path") or ".")
    p = Path(raw if os.path.isabs(raw) else root / raw).resolve()
    while not p.is_dir() and p != p.parent:          # path ยังไม่มี -> เริ่มที่ parent ที่มีจริง
        p = p.parent
    hidden = request.args.get("hidden") == "1"
    dirs, more = [], False
    try:
        entries = sorted(os.scandir(p), key=lambda e: e.name.lower())
    except OSError as e:
        return jsonify({"error": f"เปิดโฟลเดอร์ไม่ได้: {e.strerror}"}), 403
    for e in entries:
        try:
            if not e.is_dir() or (e.name.startswith(".") and not hidden):
                continue
        except OSError:
            continue
        if len(dirs) >= 500:
            more = True
            break
        dirs.append({"name": e.name, "path": str(Path(e.path))})
    return jsonify({"path": str(p), "rel": _rel(p, root), "parent": str(p.parent) if p != p.parent else None,
                    "dirs": dirs, "truncated": more, "writable": os.access(p, os.W_OK), "roots": _roots(root)})


@bp.post("/api/fs/mkdir")
@require("settings.advanced")
def mkdir():
    s = services()
    d = request.get_json(silent=True) or {}
    parent, name = Path(os.path.expanduser(d.get("path") or "")), (d.get("name") or "").strip()
    if not parent.is_absolute() or not parent.is_dir():
        return jsonify({"error": "ไม่พบโฟลเดอร์แม่"}), 404
    if not NAME_RE.match(name) or name in (".", ".."):
        return jsonify({"error": "ชื่อโฟลเดอร์ไม่ถูกต้อง"}), 400
    target = parent / name
    try:
        target.mkdir(exist_ok=False)
    except FileExistsError:
        return jsonify({"error": "มีโฟลเดอร์ชื่อนี้แล้ว"}), 409
    except OSError as e:
        return jsonify({"error": f"สร้างไม่ได้: {e.strerror}"}), 403
    s.db.audit(current_user(), "fs.mkdir", str(target))
    return jsonify({"path": str(target), "rel": _rel(target.resolve(), s.config.root)}), 201


# ------------------------------------------------------------------ cache (Administrator)
@bp.get("/api/maintenance/cache")
@require("settings.advanced")
def cache_scan():
    return jsonify({"categories": services().maintenance.scan()})


@bp.post("/api/maintenance/cache/clear")
@require("settings.advanced")
def cache_clear():
    s = services()
    keys = (request.get_json(silent=True) or {}).get("categories") or []
    if not isinstance(keys, list) or not keys:
        return jsonify({"error": "เลือกหมวดที่จะล้างอย่างน้อย 1 หมวด"}), 400
    try:
        res = s.maintenance.clear([str(k) for k in keys])
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    s.db.audit(current_user(), "cache.clear", ",".join(keys), {"freed_bytes": res["freed_bytes"],
                                                               "cleared": res["cleared"]})
    return jsonify(res)
