"""
User Management — Edit User / Edit Group (ทุก role)
รัน:  .venv/bin/python -m pytest tests/test_user_management.py -q
ใช้ Env จาก test_system_roles (project root ชั่วคราว ไม่แตะ data/ จริง)
"""
import json
import time

import pytest

from test_system_roles import H, PW, ROLES, ROLE_PERMS, Env, client, login, make_user


@pytest.fixture()
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def gid(c, name):
    return next(g["id"] for g in c.get("/api/admin/groups").json["groups"] if g["name"] == name)


def user(c, email):
    return next(u for u in c.get("/api/admin/users").json["users"] if u["email"] == email)


def audit(c, action):
    return [e for e in c.get("/api/admin/audit").json["entries"] if e["action"] == action]


# ======================================================================= Edit User
def test_user_detail_and_activity(env):
    a, vid = env.c["admin"], env.users["viewer"]["id"]
    r = a.get(f"/api/admin/users/{vid}")
    assert r.status_code == 200
    d = r.json
    assert d["user"]["email"] == "viewer@test.com"
    assert {"locked_until", "failed_logins", "created_at", "permissions"} <= set(d["user"])
    assert any(e["action"] == "user.create" and e["target"] == "viewer@test.com" for e in d["activity"])
    assert a.get("/api/admin/users/99999").status_code == 404


def test_edit_email(env):
    a, vid = env.c["admin"], env.users["viewer"]["id"]
    r = a.patch(f"/api/admin/users/{vid}", json={"email": "  New.Viewer@Test.com "}, headers=H)
    assert r.status_code == 200, r.json
    assert r.json["user"]["email"] == "new.viewer@test.com"
    # login ด้วยอีเมลใหม่ได้ อีเมลเก่าไม่ได้
    assert login(client(env.app), "new.viewer@test.com").status_code == 200
    assert login(client(env.app), "viewer@test.com").status_code == 401
    e = audit(a, "user.update")[0]
    assert "viewer@test.com -> new.viewer@test.com" in e["detail"]
    # ซ้ำกับคนอื่น -> 409 / รูปแบบผิด -> 400 / อีเมลเดิม (ตัวพิมพ์ต่าง) -> ไม่เปลี่ยน ไม่ error
    assert a.patch(f"/api/admin/users/{vid}", json={"email": "operator@test.com"}, headers=H).status_code == 409
    assert a.patch(f"/api/admin/users/{vid}", json={"email": "not-an-email"}, headers=H).status_code == 400
    assert a.patch(f"/api/admin/users/{vid}", json={"email": "NEW.VIEWER@test.com"}, headers=H).status_code == 200


def test_edit_email_domain_policy(env):
    a, vid = env.c["admin"], env.users["viewer"]["id"]
    assert a.post("/api/settings", json={"auth_allowed_email_domains": "test.com"}, headers=H).status_code == 200
    r = a.patch(f"/api/admin/users/{vid}", json={"email": "v@other.org"}, headers=H)
    assert r.status_code == 403, r.json
    assert user(a, "viewer@test.com")["email"] == "viewer@test.com"


def test_bad_password_is_atomic(env):
    """รหัสผ่านไม่ผ่านนโยบาย -> ไม่มีอะไรถูกบันทึก (ชื่อ / กลุ่ม / สถานะ เหมือนเดิม)"""
    a, vid = env.c["admin"], env.users["viewer"]["id"]
    r = a.patch(f"/api/admin/users/{vid}", json={"name": "Changed Name", "groups": ["operator"], "password": "short"},
                headers=H)
    assert r.status_code == 400
    u = user(a, "viewer@test.com")
    assert u["name"] == "viewer" and u["group_names"] == ["viewer"]
    r = a.patch(f"/api/admin/users/{vid}", json={"password": "NewPassw0rd99"}, headers=H)
    assert r.status_code == 200
    assert login(client(env.app), "viewer@test.com", "NewPassw0rd99").status_code == 200
    e = audit(a, "user.update")[0]
    assert "NewPassw0rd99" not in e["detail"] and json.loads(e["detail"])["password"] == "reset"


def test_unlock(env):
    a, vid = env.c["admin"], env.users["viewer"]["id"]
    anon = client(env.app)
    for _ in range(6):
        login(anon, "viewer@test.com", "wrong-pass1")
    u = user(a, "viewer@test.com")
    assert u["locked_until"] and u["locked_until"] > time.time()
    assert login(client(env.app), "viewer@test.com").status_code != 200
    r = a.patch(f"/api/admin/users/{vid}", json={"unlock": True}, headers=H)
    assert r.status_code == 200
    assert r.json["user"]["locked_until"] is None and r.json["user"]["failed_logins"] == 0
    assert login(client(env.app), "viewer@test.com").status_code == 200


def test_bad_types_do_not_500(env):
    a, vid = env.c["admin"], env.users["viewer"]["id"]
    assert a.patch(f"/api/admin/users/{vid}", json={"email": 12345}, headers=H).status_code == 400
    g = gid(a, "operator")
    assert a.put(f"/api/admin/groups/{g}/members", json={"user_ids": "x"}, headers=H).status_code == 400
    assert a.put(f"/api/admin/groups/{g}/members", json={"user_ids": ["abc"]}, headers=H).status_code == 400
    assert a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [99999]}, headers=H).status_code == 404
    assert a.put("/api/admin/groups/99999/members", json={"user_ids": []}, headers=H).status_code == 404


# ======================================================================= Edit Group: members
def test_members_add_remove(env):
    a = env.c["admin"]
    assert a.post("/api/admin/groups", json={"name": "night", "label": "Night shift", "permissions": ["qc.view"]},
                  headers=H).status_code == 201
    g = gid(a, "night")
    op, vw = env.users["operator"]["id"], env.users["viewer"]["id"]
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [op, vw]}, headers=H)
    assert r.status_code == 200, r.json
    assert r.json["group"]["member_count"] == 2 and not r.json["errors"]
    assert {c["action"] for c in r.json["changed"]} == {"add"}
    assert set(user(a, "operator@test.com")["group_names"]) == {"operator", "night"}
    # ผู้ใช้ได้รับแจ้งเตือน + audit
    assert any("Night shift" in x["message"] for x in env.c["operator"].get("/api/alerts").json["alerts"])
    assert audit(a, "group.members")
    # นำออก 1 คน / ส่งชุดเดิมซ้ำ = ไม่มีอะไรเปลี่ยน
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [vw]}, headers=H)
    assert r.json["changed"] == [{"user_id": op, "email": "operator@test.com", "action": "remove"}]
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [vw]}, headers=H)
    assert r.status_code == 200 and r.json["changed"] == []
    # สมาชิกได้สิทธิ์ใหม่จริง
    assert set(user(a, "viewer@test.com")["group_names"]) == {"viewer", "night"}


def test_members_keep_one_group(env):
    """นำออกจากกลุ่มเดียวที่มี -> 207 + errors คนอื่นยังเปลี่ยนตามปกติ"""
    a = env.c["admin"]
    g = gid(a, "viewer")
    op = env.users["operator"]["id"]
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [op]}, headers=H)
    assert r.status_code == 207
    assert [e["email"] for e in r.json["errors"]] == ["viewer@test.com"]
    assert [c["email"] for c in r.json["changed"]] == ["operator@test.com"]
    assert user(a, "viewer@test.com")["group_names"] == ["viewer"]


def test_members_last_admin_and_self(env):
    a = env.c["admin"]
    g, me = gid(a, "admin"), env.users["admin"]["id"]
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": []}, headers=H)
    assert r.status_code == 207 and r.json["errors"][0]["user_id"] == me
    assert user(a, "admin@test.com")["is_admin"]
    # เพิ่ม admin คนที่ 2 ได้ แต่ถอดตัวเองยังไม่ได้
    sup = env.users["supervisor"]["id"]
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [me, sup]}, headers=H)
    assert r.status_code == 200 and user(a, "supervisor@test.com")["is_admin"]
    r = a.put(f"/api/admin/groups/{g}/members", json={"user_ids": [sup]}, headers=H)
    assert r.status_code == 207 and user(a, "admin@test.com")["is_admin"]


def test_members_non_admin_manager(env):
    """ผู้จัดการที่ไม่ใช่ admin (users.manage + groups.manage): แตะกลุ่ม/บัญชี admin ไม่ได้"""
    a = env.c["admin"]
    a.post("/api/admin/groups", json={"name": "hr", "permissions": ["users.manage", "groups.manage"]}, headers=H)
    hr, hr_u = make_user(env.app, a, "hr@test.com", ["hr"])
    admin_g, op_g = gid(a, "admin"), gid(a, "operator")
    me_admin = env.users["admin"]["id"]
    # กลุ่ม admin -> 403 ทั้งชุด
    r = hr.put(f"/api/admin/groups/{admin_g}/members", json={"user_ids": [me_admin, hr_u["id"]]}, headers=H)
    assert r.status_code == 403
    assert not user(a, "hr@test.com")["is_admin"]
    # บัญชี admin ในกลุ่มอื่น -> error รายคน คนอื่นผ่าน
    r = hr.put(f"/api/admin/groups/{op_g}/members",
               json={"user_ids": [env.users["operator"]["id"], me_admin, env.users["viewer"]["id"]]}, headers=H)
    assert r.status_code == 207
    assert [e["email"] for e in r.json["errors"]] == ["admin@test.com"]
    assert [c["email"] for c in r.json["changed"]] == ["viewer@test.com"]
    # ดูรายละเอียดบัญชี admin ได้ แต่แก้ไม่ได้
    assert hr.get(f"/api/admin/users/{me_admin}").status_code == 200
    assert hr.patch(f"/api/admin/users/{me_admin}", json={"email": "x@test.com"}, headers=H).status_code == 403
    assert hr.patch(f"/api/admin/users/{me_admin}", json={"unlock": True}, headers=H).status_code == 403
    # แก้อีเมลผู้ใช้ทั่วไปได้
    assert hr.patch(f"/api/admin/users/{env.users['viewer']['id']}", json={"email": "vv@test.com"},
                    headers=H).status_code == 200


def test_members_needs_both_perms(env):
    a = env.c["admin"]
    a.post("/api/admin/groups", json={"name": "um", "permissions": ["users.manage"]}, headers=H)
    a.post("/api/admin/groups", json={"name": "gm", "permissions": ["groups.manage"]}, headers=H)
    um, _ = make_user(env.app, a, "um@test.com", ["um"])
    gm, _ = make_user(env.app, a, "gm@test.com", ["gm"])
    g = gid(a, "operator")
    for c in (um, gm):
        assert c.put(f"/api/admin/groups/{g}/members", json={"user_ids": []}, headers=H).status_code == 403
    # users.manage อย่างเดียว: ดูรายละเอียดผู้ใช้ได้ / groups.manage อย่างเดียว: ไม่ได้
    assert um.get(f"/api/admin/users/{env.users['viewer']['id']}").status_code == 200
    assert gm.get(f"/api/admin/users/{env.users['viewer']['id']}").status_code == 403


@pytest.mark.parametrize("role", ROLES)
def test_edit_endpoints_by_role(env, role):
    """default roles: เฉพาะคนที่มีสิทธิ์ตรงตาม ROLE_PERMS"""
    c, have = env.c[role], ROLE_PERMS[role]
    vid, g = env.users["viewer"]["id"], gid(env.c["admin"], "viewer")
    r = c.get(f"/api/admin/users/{vid}")
    assert r.status_code == (200 if "users.manage" in have else 403)
    r = c.patch(f"/api/admin/users/{vid}", json={"unlock": True}, headers=H)
    assert r.status_code == (200 if "users.manage" in have else 403)
    r = c.put(f"/api/admin/groups/{g}/members", json={"user_ids": [vid]}, headers=H)
    assert r.status_code == (200 if {"users.manage", "groups.manage"} <= have else 403)


# ======================================================================= Edit Group: label / description / perms
def test_group_edit_label_desc_perms(env):
    a = env.c["admin"]
    g = gid(a, "operator")
    r = a.patch(f"/api/admin/groups/{g}", json={"label": "Operators", "description": "กะเช้า",
                                                "permissions": ["qc.view", "qc.run"], "name": "hacked"}, headers=H)
    assert r.status_code == 200
    assert r.json["group"]["name"] == "operator"   # รหัสกลุ่มเปลี่ยนไม่ได้
    assert r.json["group"]["label"] == "Operators" and r.json["group"]["permissions"] == ["qc.run", "qc.view"]
    assert set(env.c["operator"].get("/auth/me").json["user"]["permissions"]) == {"qc.view", "qc.run"}


# ======================================================================= UI
def test_page_has_edit_modals(env):
    html = env.c["admin"].get("/").get_data(as_text=True)
    for i in ("userModal", "umName", "umEmail", "umStatus", "umGroups", "umPerms", "umPw", "umPwGen", "umUnlock",
              "umActivity", "umSave", "groupModal", "gmLabel", "gmDesc", "gmPerms", "gmMembers", "gmAddUser",
              "gmSave", "gmDelete", "userSearch", "userFilterStatus", "userFilterGroup"):
        assert f'id="{i}"' in html, i
    js = env.c["admin"].get("/js/admin.js").get_data(as_text=True)
    assert "prompt(" not in js   # รีเซ็ตรหัสผ่านผ่านหน้าต่างแก้ไข ไม่ใช้ prompt()
