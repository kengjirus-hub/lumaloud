"""
AuthService — กฎธุรกิจของผู้ใช้ / กลุ่ม / สิทธิ์ / Alert ทั้งหมดอยู่ที่นี่ (route เรียกใช้อย่างเดียว)

ข้อกำหนด (Policy)
  ผู้ใช้
   • email ไม่ซ้ำ (ไม่สนตัวพิมพ์), ชื่อ 2-80 ตัวอักษร
   • รหัสผ่าน ≥ password_min_length ตัว และต้องมีทั้งตัวอักษรและตัวเลข
   • ผู้ใช้คนแรกของระบบ = Administrator + active ทันที (bootstrap)
   • สมัครเอง: registration=open → active + default_group
               registration=approval → pending (รอ admin อนุมัติ) + แจ้ง admin
               registration=closed → ปิด (admin สร้างให้เท่านั้น)
   • allowed_email_domains (ถ้ากำหนด) ใช้กับทั้ง register และ Google
   • login ผิด 5 ครั้ง → ล็อก 15 นาที
   • ระงับ/ลบตัวเองไม่ได้, ลด/ระงับ admin คนสุดท้ายไม่ได้
  กลุ่ม
   • name: a-z 0-9 _ - (2-40), ไม่ซ้ำ
   • system group ลบ/เปลี่ยนชื่อไม่ได้; สิทธิ์ของ group "admin" แก้ไม่ได้ (มีทุกสิทธิ์เสมอ)
   • ลบ group ที่ยังมีสมาชิกไม่ได้
  สิทธิ์
   • กำหนดได้เฉพาะ code ที่อยู่ใน catalog (permissions.py)
"""
from __future__ import annotations

import re
import json
import time
from typing import Any, Dict, List, Optional, Sequence

from werkzeug.security import check_password_hash, generate_password_hash

from .db import Database
from .permissions import ADMIN_GROUP, PERMISSION_MAP


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
GROUP_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,39}$")
MAX_FAILED = 5
LOCK_SECONDS = 15 * 60


class AuthService:
    def __init__(self, db: Database, policy: Dict[str, Any]):
        self.db = db
        self.policy: Dict[str, Any] = {}
        self.set_policy(policy)

    def set_policy(self, policy: Dict[str, Any]) -> None:
        """ตั้ง/เปลี่ยนนโยบายบัญชี (เรียกซ้ำได้ตอนแก้ Settings — มีผลทันที)"""
        doms = policy.get("allowed_email_domains") or []
        if isinstance(doms, str):
            doms = doms.split(",")
        pol = {
            "registration": policy.get("registration", "approval"),
            "default_group": policy.get("default_group", "viewer"),
            "allowed_email_domains": [d.strip().lower().lstrip("@") for d in doms if d and d.strip()],
            "password_min_length": int(policy.get("password_min_length", 8)),
        }
        if pol["registration"] not in ("open", "approval", "closed"):
            pol["registration"] = "approval"
        self.policy = pol

    def group_exists(self, name: str) -> bool:
        return self.db.q1("SELECT 1 FROM groups WHERE name=?", ((name or "").strip(),)) is not None

    # ================================================================== helpers
    def user_count(self) -> int:
        return self.db.q1("SELECT COUNT(*) n FROM users")["n"]

    def _group_id(self, name: str) -> int:
        r = self.db.q1("SELECT id FROM groups WHERE name=?", (name,))
        if not r:
            raise AuthError(f"ไม่พบกลุ่ม '{name}'", 404)
        return r["id"]

    def _check_email(self, email: str) -> str:
        email = (email or "").strip().lower()
        if not EMAIL_RE.match(email) or len(email) > 254:
            raise AuthError("รูปแบบอีเมลไม่ถูกต้อง")
        doms = self.policy["allowed_email_domains"]
        if doms and email.split("@", 1)[1] not in doms:
            raise AuthError(f"อนุญาตเฉพาะอีเมลโดเมน: {', '.join(doms)}", 403)
        return email

    def _check_name(self, name: str) -> str:
        name = (name or "").strip()
        if not (2 <= len(name) <= 80):
            raise AuthError("ชื่อต้องยาว 2-80 ตัวอักษร")
        return name

    def check_password(self, pw: str) -> None:
        n = self.policy["password_min_length"]
        if not pw or len(pw) < n:
            raise AuthError(f"รหัสผ่านต้องยาวอย่างน้อย {n} ตัวอักษร")
        if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
            raise AuthError("รหัสผ่านต้องมีทั้งตัวอักษรและตัวเลข")

    def _active_admin_ids(self) -> List[int]:
        return [r["id"] for r in self.db.q(
            "SELECT u.id FROM users u JOIN user_groups ug ON ug.user_id=u.id JOIN groups g ON g.id=ug.group_id "
            "WHERE g.name=? AND u.status='active'", (ADMIN_GROUP,))]

    # ================================================================== read models
    def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        r = self.db.q1("SELECT * FROM users WHERE id=?", (user_id,))
        return self._user_dict(r) if r else None

    def _user_dict(self, r) -> Dict[str, Any]:
        groups = [dict(g) for g in self.db.q(
            "SELECT g.name, g.label FROM groups g JOIN user_groups ug ON ug.group_id=g.id WHERE ug.user_id=? "
            "ORDER BY g.id", (r["id"],))]
        perms = sorted({p["permission_code"] for p in self.db.q(
            "SELECT gp.permission_code FROM group_permissions gp JOIN user_groups ug ON ug.group_id=gp.group_id "
            "WHERE ug.user_id=?", (r["id"],))})
        return {
            "id": r["id"], "email": r["email"], "name": r["name"], "status": r["status"],
            "avatar_url": r["avatar_url"], "has_password": bool(r["password_hash"]), "google": bool(r["google_sub"]),
            "created_at": r["created_at"], "last_login_at": r["last_login_at"],
            "locked_until": r["locked_until"] if r["locked_until"] and r["locked_until"] > time.time() else None,
            "failed_logins": r["failed_logins"],
            "groups": groups, "group_names": [g["name"] for g in groups],
            "permissions": perms, "is_admin": any(g["name"] == ADMIN_GROUP for g in groups),
        }

    def list_users(self) -> List[Dict[str, Any]]:
        return [self._user_dict(r) for r in self.db.q("SELECT * FROM users ORDER BY status='pending' DESC, id")]

    def list_groups(self) -> List[Dict[str, Any]]:
        out = []
        for g in self.db.q("SELECT * FROM groups ORDER BY is_system DESC, id"):
            perms = [r["permission_code"] for r in self.db.q(
                "SELECT permission_code FROM group_permissions WHERE group_id=?", (g["id"],))]
            members = self.db.q1("SELECT COUNT(*) n FROM user_groups WHERE group_id=?", (g["id"],))["n"]
            out.append({"id": g["id"], "name": g["name"], "label": g["label"], "description": g["description"],
                        "is_system": bool(g["is_system"]), "locked": g["name"] == ADMIN_GROUP,
                        "permissions": sorted(perms), "member_count": members})
        return out

    def list_permissions(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.db.q("SELECT * FROM permissions ORDER BY category, code")]

    # ================================================================== registration / login
    def register(self, email: str, name: str, password: str) -> Dict[str, Any]:
        first = self.user_count() == 0
        if not first and self.policy["registration"] == "closed":
            raise AuthError("ระบบปิดการสมัครสมาชิก — ติดต่อผู้ดูแลระบบ", 403)
        email, name = self._check_email(email), self._check_name(name)
        self.check_password(password)
        status = "active" if first or self.policy["registration"] == "open" else "pending"
        group = ADMIN_GROUP if first else self.policy["default_group"]
        return self._create(email, name, generate_password_hash(password), None, None, status, [group])

    def _create(self, email, name, pw_hash, google_sub, avatar, status, groups: Sequence[str]) -> Dict[str, Any]:
        gids = [self._group_id(g) for g in groups]
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                raise AuthError("อีเมลนี้ถูกใช้งานแล้ว", 409)
            cur = c.execute("INSERT INTO users(email,name,password_hash,google_sub,avatar_url,status,created_at) "
                            "VALUES(?,?,?,?,?,?,?)", (email, name, pw_hash, google_sub, avatar, status, time.time()))
            uid = cur.lastrowid
            c.executemany("INSERT INTO user_groups VALUES(?,?)", [(uid, g) for g in gids])
        return self.get_user(uid)

    def authenticate(self, email: str, password: str) -> Dict[str, Any]:
        email = (email or "").strip().lower()
        r = self.db.q1("SELECT * FROM users WHERE email=?", (email,))
        now = time.time()
        if r and r["locked_until"] and r["locked_until"] > now:
            mins = int((r["locked_until"] - now) // 60) + 1
            raise AuthError(f"บัญชีถูกล็อกชั่วคราว ลองใหม่ใน {mins} นาที", 429)
        if not r or not r["password_hash"] or not check_password_hash(r["password_hash"], password or ""):
            if r:
                fails = r["failed_logins"] + 1
                with self.db.tx() as c:
                    c.execute("UPDATE users SET failed_logins=?, locked_until=? WHERE id=?",
                              (0 if fails >= MAX_FAILED else fails,
                               now + LOCK_SECONDS if fails >= MAX_FAILED else None, r["id"]))
            if r and not r["password_hash"]:
                raise AuthError("บัญชีนี้ใช้ Google Sign-In — กรุณาเข้าสู่ระบบด้วย Google", 401)
            raise AuthError("อีเมลหรือรหัสผ่านไม่ถูกต้อง", 401)
        self._assert_can_login(r)
        with self.db.tx() as c:
            c.execute("UPDATE users SET failed_logins=0, locked_until=NULL, last_login_at=? WHERE id=?", (now, r["id"]))
        return self.get_user(r["id"])

    @staticmethod
    def _assert_can_login(r) -> None:
        if r["status"] == "pending":
            raise AuthError("บัญชีของคุณรอผู้ดูแลระบบอนุมัติ", 403)
        if r["status"] == "disabled":
            raise AuthError("บัญชีนี้ถูกระงับการใช้งาน", 403)

    def login_google(self, sub: str, email: str, name: str, avatar: Optional[str], email_verified: bool) -> Dict[str, Any]:
        if not email_verified:
            raise AuthError("อีเมล Google นี้ยังไม่ได้ยืนยัน", 403)
        email = self._check_email(email)
        r = self.db.q1("SELECT * FROM users WHERE google_sub=?", (sub,)) or \
            self.db.q1("SELECT * FROM users WHERE email=?", (email,))
        if r is None:
            first = self.user_count() == 0
            if not first and self.policy["registration"] == "closed":
                raise AuthError("ยังไม่มีบัญชีในระบบ — ติดต่อผู้ดูแลระบบ", 403)
            status = "active" if first or self.policy["registration"] == "open" else "pending"
            user = self._create(email, self._check_name(name or email.split("@")[0]), None, sub, avatar, status,
                                [ADMIN_GROUP if first else self.policy["default_group"]])
            r = self.db.q1("SELECT * FROM users WHERE id=?", (user["id"],))
        else:  # link Google to existing account (same verified email)
            with self.db.tx() as c:
                c.execute("UPDATE users SET google_sub=?, avatar_url=COALESCE(?, avatar_url) WHERE id=?",
                          (sub, avatar, r["id"]))
        self._assert_can_login(r)
        with self.db.tx() as c:
            c.execute("UPDATE users SET last_login_at=? WHERE id=?", (time.time(), r["id"]))
        return self.get_user(r["id"])

    def change_password(self, user_id: int, current: Optional[str], new: str) -> None:
        r = self.db.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if r["password_hash"] and not check_password_hash(r["password_hash"], current or ""):
            # 400 (ไม่ใช่ 401) — 401 สงวนไว้สำหรับ "ยังไม่ได้ login / session หมดอายุ"
            raise AuthError("รหัสผ่านปัจจุบันไม่ถูกต้อง", 400)
        self.check_password(new)
        with self.db.tx() as c:
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), user_id))

    # ================================================================== admin: users
    def admin_create_user(self, email: str, name: str, password: str, groups: Sequence[str]) -> Dict[str, Any]:
        email, name = self._check_email(email), self._check_name(name)
        self.check_password(password)
        groups = list(groups or [self.policy["default_group"]])
        return self._create(email, name, generate_password_hash(password), None, None, "active", groups)

    def admin_update_user(self, actor: Dict[str, Any], user_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        target = self.db.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not target:
            raise AuthError("ไม่พบผู้ใช้", 404)
        admins = self._active_admin_ids()
        is_target_admin = user_id in admins
        if "status" in data:
            st = data["status"]
            if st not in ("active", "pending", "disabled"):
                raise AuthError("status ไม่ถูกต้อง")
            if user_id == actor["id"] and st != "active":
                raise AuthError("ระงับบัญชีของตัวเองไม่ได้")
            if is_target_admin and st != "active" and len(admins) <= 1:
                raise AuthError("ต้องมี Administrator ที่ใช้งานได้อย่างน้อย 1 คน")
        if "groups" in data:
            groups = list(dict.fromkeys(data["groups"] or []))
            if not groups:
                raise AuthError("ผู้ใช้ต้องอยู่อย่างน้อย 1 กลุ่ม")
            gids = [self._group_id(g) for g in groups]
            if is_target_admin and ADMIN_GROUP not in groups:
                if user_id == actor["id"]:
                    raise AuthError("ถอดสิทธิ์ Administrator ของตัวเองไม่ได้")
                if len(admins) <= 1:
                    raise AuthError("ต้องมี Administrator ที่ใช้งานได้อย่างน้อย 1 คน")
        email = None
        if data.get("email") is not None and str(data["email"]).strip().lower() != target["email"]:
            email = self._check_email(str(data["email"]))
            if self.db.q1("SELECT 1 FROM users WHERE email=? AND id<>?", (email, user_id)):
                raise AuthError("อีเมลนี้ถูกใช้งานแล้ว", 409)
        name = self._check_name(data["name"]) if "name" in data else None
        if data.get("password"):
            self.check_password(data["password"])
        with self.db.tx() as c:
            if name is not None:
                c.execute("UPDATE users SET name=? WHERE id=?", (name, user_id))
            if email is not None:
                c.execute("UPDATE users SET email=? WHERE id=?", (email, user_id))
            if data.get("unlock"):
                c.execute("UPDATE users SET failed_logins=0, locked_until=NULL WHERE id=?", (user_id,))
            if "status" in data:
                c.execute("UPDATE users SET status=? WHERE id=?", (data["status"], user_id))
            if "groups" in data:
                c.execute("DELETE FROM user_groups WHERE user_id=?", (user_id,))
                c.executemany("INSERT INTO user_groups VALUES(?,?)", [(user_id, g) for g in gids])
        if data.get("password"):
            with self.db.tx() as c:
                c.execute("UPDATE users SET password_hash=?, failed_logins=0, locked_until=NULL WHERE id=?",
                          (generate_password_hash(data["password"]), user_id))
        return self.get_user(user_id)

    def admin_delete_user(self, actor: Dict[str, Any], user_id: int) -> None:
        if user_id == actor["id"]:
            raise AuthError("ลบบัญชีของตัวเองไม่ได้")
        admins = self._active_admin_ids()
        if user_id in admins and len(admins) <= 1:
            raise AuthError("ต้องมี Administrator ที่ใช้งานได้อย่างน้อย 1 คน")
        with self.db.tx() as c:
            if c.execute("DELETE FROM users WHERE id=?", (user_id,)).rowcount == 0:
                raise AuthError("ไม่พบผู้ใช้", 404)

    # ================================================================== admin: groups
    def create_group(self, name: str, label: str, description: str, permissions: Sequence[str]) -> Dict[str, Any]:
        name = (name or "").strip().lower()
        if not GROUP_RE.match(name):
            raise AuthError("ชื่อกลุ่มใช้ได้เฉพาะ a-z 0-9 _ - ยาว 2-40 ตัว และขึ้นต้นด้วยตัวอักษร/ตัวเลข")
        label = (label or name).strip()[:60]
        perms = self._valid_perms(permissions)
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM groups WHERE name=?", (name,)).fetchone():
                raise AuthError("มีกลุ่มชื่อนี้แล้ว", 409)
            gid = c.execute("INSERT INTO groups(name,label,description,is_system,created_at) VALUES(?,?,?,0,?)",
                            (name, label, (description or "")[:300], time.time())).lastrowid
            c.executemany("INSERT INTO group_permissions VALUES(?,?)", [(gid, p) for p in perms])
        return next(g for g in self.list_groups() if g["id"] == gid)

    def update_group(self, group_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        g = self.db.q1("SELECT * FROM groups WHERE id=?", (group_id,))
        if not g:
            raise AuthError("ไม่พบกลุ่ม", 404)
        if g["name"] == ADMIN_GROUP and "permissions" in data:
            raise AuthError("สิทธิ์ของกลุ่ม Administrator แก้ไขไม่ได้ (มีทุกสิทธิ์เสมอ)")
        with self.db.tx() as c:
            if "label" in data:
                c.execute("UPDATE groups SET label=? WHERE id=?", ((data["label"] or g["name"]).strip()[:60], group_id))
            if "description" in data:
                c.execute("UPDATE groups SET description=? WHERE id=?", ((data["description"] or "")[:300], group_id))
            if "permissions" in data:
                perms = self._valid_perms(data["permissions"])
                c.execute("DELETE FROM group_permissions WHERE group_id=?", (group_id,))
                c.executemany("INSERT INTO group_permissions VALUES(?,?)", [(group_id, p) for p in perms])
        return next(x for x in self.list_groups() if x["id"] == group_id)

    def delete_group(self, group_id: int) -> None:
        g = self.db.q1("SELECT * FROM groups WHERE id=?", (group_id,))
        if not g:
            raise AuthError("ไม่พบกลุ่ม", 404)
        if g["is_system"]:
            raise AuthError("กลุ่มระบบลบไม่ได้")
        if self.db.q1("SELECT COUNT(*) n FROM user_groups WHERE group_id=?", (group_id,))["n"]:
            raise AuthError("ลบไม่ได้: ยังมีสมาชิกอยู่ในกลุ่มนี้ — ย้ายสมาชิกออกก่อน")
        with self.db.tx() as c:
            c.execute("DELETE FROM groups WHERE id=?", (group_id,))

    # ================================================================== Desktop: บัญชี / กลุ่มจาก Web App
    def mirror_groups(self, groups: Sequence[Dict[str, Any]]) -> int:
        """ทำให้กลุ่มและสิทธิ์ในเครื่องตรงกับ Web (กลุ่ม admin มีทุกสิทธิ์เสมอ ไม่แตะ)"""
        n = 0
        with self.db.tx() as c:
            for g in groups or []:
                name = str(g.get("name") or "").strip().lower()
                if not GROUP_RE.match(name):
                    continue
                label = str(g.get("label") or name).strip()[:60]
                desc = str(g.get("description") or "")[:300]
                row = c.execute("SELECT id FROM groups WHERE name=?", (name,)).fetchone()
                if row:
                    gid = row["id"]
                    c.execute("UPDATE groups SET label=?, description=? WHERE id=?", (label, desc, gid))
                else:
                    gid = c.execute("INSERT INTO groups(name,label,description,is_system,created_at) VALUES(?,?,?,?,?)",
                                    (name, label, desc, int(bool(g.get("is_system"))), time.time())).lastrowid
                if name != ADMIN_GROUP:
                    perms = [p for p in dict.fromkeys(g.get("permissions") or []) if p in PERMISSION_MAP]
                    c.execute("DELETE FROM group_permissions WHERE group_id=?", (gid,))
                    c.executemany("INSERT INTO group_permissions VALUES(?,?)", [(gid, p) for p in perms])
                n += 1
        return n

    def mirror_user(self, u: Dict[str, Any]) -> Dict[str, Any]:
        """สร้าง/อัปเดตบัญชีในเครื่องจากข้อมูลผู้ใช้ของ Web (ไม่มีรหัสผ่านในเครื่อง — login ผ่าน Web เท่านั้น)"""
        email = self._check_email(u.get("email"))
        name = str(u.get("name") or email.split("@")[0]).strip()[:80] or email
        status = u.get("status") if u.get("status") in ("active", "pending", "disabled") else "disabled"
        names = [g for g in (u.get("group_names") or []) if self.group_exists(g)] or [self.policy["default_group"]]
        gids = [self._group_id(g) for g in names]
        with self.db.tx() as c:
            row = c.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
            if row:
                uid = row["id"]
                c.execute("UPDATE users SET name=?, status=?, avatar_url=? WHERE id=?",
                          (name, status, u.get("avatar_url"), uid))
                c.execute("DELETE FROM user_groups WHERE user_id=?", (uid,))
            else:
                uid = c.execute("INSERT INTO users(email,name,password_hash,google_sub,avatar_url,status,created_at) "
                                "VALUES(?,?,NULL,NULL,?,?,?)",
                                (email, name, u.get("avatar_url"), status, time.time())).lastrowid
            c.executemany("INSERT INTO user_groups VALUES(?,?)", [(uid, g) for g in gids])
        return self.get_user(uid)

    def mirror_users(self, users: Sequence[Dict[str, Any]]) -> int:
        """รายชื่อทั้งหมดจาก Web: อัปเดตทุกคน · บัญชีในเครื่องที่ไม่มีบน Web แล้ว = ระงับ"""
        seen = set()
        for u in users or []:
            try:
                seen.add(self.mirror_user(u)["email"].lower())
            except AuthError:
                continue
        with self.db.tx() as c:
            for r in c.execute("SELECT id, email FROM users WHERE status<>'disabled'").fetchall():
                if r["email"].lower() not in seen:
                    c.execute("UPDATE users SET status='disabled' WHERE id=?", (r["id"],))
        return len(seen)

    def export_directory(self) -> Dict[str, Any]:
        """Web -> Desktop: กลุ่ม + ผู้ใช้ (ไม่มีรหัสผ่าน / ข้อมูลการ login)"""
        return {"groups": [{k: g[k] for k in ("name", "label", "description", "is_system", "permissions")}
                           for g in self.list_groups()],
                "users": [{k: u[k] for k in ("email", "name", "status", "group_names", "avatar_url")}
                          for u in self.list_users()]}

    @staticmethod
    def _valid_perms(perms: Sequence[str]) -> List[str]:
        perms = list(dict.fromkeys(perms or []))
        bad = [p for p in perms if p not in PERMISSION_MAP]
        if bad:
            raise AuthError(f"ไม่รู้จักสิทธิ์: {', '.join(bad)}")
        return perms

    # ================================================================== alerts
    def users_with_permission(self, perm: str) -> List[int]:
        return [r["id"] for r in self.db.q(
            "SELECT DISTINCT u.id FROM users u JOIN user_groups ug ON ug.user_id=u.id "
            "JOIN group_permissions gp ON gp.group_id=ug.group_id WHERE gp.permission_code=? AND u.status='active'",
            (perm,))]

    def push_alert(self, user_ids: Sequence[int], title: str, message: str = "", level: str = "info",
                   link: Optional[str] = None) -> int:
        if level not in ("info", "success", "warning", "error"):
            level = "info"
        ids = list(dict.fromkeys(int(u) for u in user_ids if u))
        if not ids:
            return 0
        now = time.time()
        with self.db.tx() as c:
            c.executemany("INSERT INTO alerts(user_id,level,title,message,link,created_at) VALUES(?,?,?,?,?,?)",
                          [(u, level, title[:200], (message or "")[:2000], link, now) for u in ids])
            for u in ids:  # เก็บไว้ไม่เกิน 500 รายการต่อคน
                c.execute("DELETE FROM alerts WHERE user_id=? AND id < (SELECT COALESCE(MIN(id),0) FROM "
                          "(SELECT id FROM alerts WHERE user_id=? ORDER BY id DESC LIMIT 500))", (u, u))
        return len(ids)

    def list_alerts(self, user_id: int, since_id: int = 0, limit: int = 50) -> Dict[str, Any]:
        rows = self.db.q("SELECT * FROM alerts WHERE user_id=? AND id>? ORDER BY id DESC LIMIT ?",
                         (user_id, since_id, max(1, min(200, limit))))
        unread = self.db.q1("SELECT COUNT(*) n FROM alerts WHERE user_id=? AND read_at IS NULL", (user_id,))["n"]
        return {"alerts": [dict(r) for r in rows], "unread": unread}

    def mark_alerts_read(self, user_id: int, ids: Optional[Sequence[int]] = None) -> int:
        with self.db.tx() as c:
            if ids:
                q = "UPDATE alerts SET read_at=? WHERE user_id=? AND read_at IS NULL AND id IN (%s)" % ",".join("?" * len(ids))
                return c.execute(q, (time.time(), user_id, *[int(i) for i in ids])).rowcount
            return c.execute("UPDATE alerts SET read_at=? WHERE user_id=? AND read_at IS NULL",
                             (time.time(), user_id)).rowcount

    # ================================================================== personal prefs
    def get_prefs(self, user_id: int) -> Dict[str, Any]:
        out = {}
        for r in self.db.q("SELECT key, value FROM user_prefs WHERE user_id=?", (user_id,)):
            try:
                out[r["key"]] = json.loads(r["value"])
            except ValueError:
                pass
        return out

    def set_prefs(self, user_id: int, values: Dict[str, Any]) -> None:
        """value None = ลบ (กลับไปใช้ค่ากลาง)"""
        now = time.time()
        with self.db.tx() as c:
            for k, v in values.items():
                if v is None:
                    c.execute("DELETE FROM user_prefs WHERE user_id=? AND key=?", (user_id, k))
                else:
                    c.execute("INSERT INTO user_prefs(user_id,key,value,updated_at) VALUES(?,?,?,?) "
                              "ON CONFLICT(user_id,key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                              (user_id, k, json.dumps(v, ensure_ascii=False), now))

    # ================================================================== audit
    def audit_for_user(self, user_id: int, email: str, limit: int = 30) -> List[Dict[str, Any]]:
        """กิจกรรมที่ผู้ใช้คนนี้ทำ + ที่คนอื่นทำกับบัญชีนี้"""
        return [dict(r) for r in self.db.q(
            "SELECT * FROM audit_log WHERE actor_id=? OR target=? ORDER BY id DESC LIMIT ?", (user_id, email, limit))]

    def audit_tail(self, limit: int = 100) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]
