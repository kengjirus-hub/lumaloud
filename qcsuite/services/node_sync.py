"""
Node Sync — Desktop App (Primary) <-> Web App (Online)

Desktop (QC_ROLE=desktop) ต้องตั้ง:
  QC_WEB_URL    = URL ของ Web App เช่น https://qc.example.com   (หรือ config.yaml -> node: web_url)
  QC_NODE_TOKEN = token เดียวกับที่ตั้งบน Web App (env เท่านั้น)

สิ่งที่ทำ:
  - login: ส่งอีเมล/รหัสผ่านไปตรวจที่ Web (/auth/login) -> สำเร็จแล้วสร้าง/อัปเดตบัญชีในเครื่อง (ไม่เก็บรหัสผ่าน)
  - ทุก 60 วินาที ดึง /api/node/sync จาก Web:
      ค่ากลาง (เกณฑ์ QC, Rules, Mapping Path, auth policy ...) · Metadata Rules · กลุ่ม/สิทธิ์ · รายชื่อผู้ใช้
    บันทึกลงเครื่อง (ใช้ต่อได้ถ้าเน็ตหลุดชั่วคราว) · ผู้ใช้ที่ถูกระงับ/ลบบน Web ถูกระงับในเครื่องภายใน 1 รอบ
  - ค่าของเครื่อง (LOCAL_KEYS: path ในเครื่อง, max_workers, ความถี่สแกน Offline ...) ไม่ถูก sync
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Dict, Optional

import requests

from qcsuite.auth import AuthError

log = logging.getLogger(__name__)

SYNC_INTERVAL_SECONDS = 60
TIMEOUT = (5, 20)        # connect, read


class NodeSync:
    def __init__(self, config, auth, manager, node: str):
        self.config = config
        self.auth = auth
        self.manager = manager
        self.node = node
        self.status: Dict[str, Any] = {"last_ok": None, "last_try": None, "last_error": None, "applied": 0}
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.http = requests.Session()
        self.http.headers.update({"X-Requested-With": "QCSuite", "User-Agent": f"QCSuite-Desktop/{node}"})

    # ------------------------------------------------------------------ login
    def remote_login(self, email: str, password: str) -> Dict[str, Any]:
        """ตรวจรหัสผ่านที่ Web -> คืนผู้ใช้ในเครื่อง (สร้าง/อัปเดตตามข้อมูลบน Web)"""
        if not self.config.web_url:
            raise AuthError("ยังไม่ได้ตั้งค่า Web App (QC_WEB_URL) — ติดต่อผู้ดูแลระบบ", 503)
        try:
            r = requests.post(f"{self.config.web_url}/auth/login", json={"email": email, "password": password},
                              headers={"X-Requested-With": "QCSuite", "X-QC-Node": self.node}, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise AuthError(f"เชื่อมต่อ Web App ไม่ได้: {type(e).__name__}", 503)
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code != 200 or not isinstance(data.get("user"), dict):
            raise AuthError(data.get("error") or f"Web App ตอบกลับ {r.status_code}", r.status_code if r.status_code in (
                401, 403, 429) else 502)
        user = data["user"]
        if self.config.node_token:      # ให้กลุ่ม/สิทธิ์ล่าสุดก่อนสร้างบัญชี (กลุ่มใหม่บน Web)
            try:
                self.pull()
            except Exception as e:
                log.warning("sync ก่อน login ไม่สำเร็จ: %s", e)
        local = self.auth.mirror_user(user)
        if local["status"] != "active":
            raise AuthError("บัญชีนี้ยังใช้งานไม่ได้บน Web App", 403)
        return local

    # ------------------------------------------------------------------ settings / directory
    def pull(self) -> Dict[str, Any]:
        self.status["last_try"] = time.time()
        if not (self.config.web_url and self.config.node_token):
            raise RuntimeError("ต้องตั้ง QC_WEB_URL และ QC_NODE_TOKEN")
        try:
            r = self.http.get(f"{self.config.web_url}/api/node/sync",
                              headers={"Authorization": f"Bearer {self.config.node_token}", "X-QC-Node": self.node},
                              timeout=TIMEOUT)
            if r.status_code != 200:
                raise RuntimeError(f"Web App ตอบกลับ {r.status_code}: {r.text[:200]}")
            d = r.json()
            res = self.config.apply_synced(d.get("settings") or {})
            rules = d.get("metadata_rules")
            if isinstance(rules, dict) and self._rules_differ(rules):
                self.manager.meta_rules.save(rules)
                log.info("sync: อัปเดต Metadata Rules จาก Web")
            if d.get("groups"):
                self.auth.mirror_groups(d["groups"])
            if isinstance(d.get("users"), list) and d["users"]:
                self.auth.mirror_users(d["users"])
        except Exception as e:
            self.status["last_error"] = str(e)
            raise
        self.status.update(last_ok=time.time(), last_error=None, applied=len(res["applied"]))
        if res["applied"]:
            log.info("sync: ค่ากลางเปลี่ยน %s", ", ".join(res["applied"]))
        return res

    def _rules_differ(self, incoming: Dict[str, Any]) -> bool:
        cur = self.manager.meta_rules.load()
        pick = lambda d: json.dumps({k: d.get(k) for k in ("enabled", "on_pass", "rules")}, sort_keys=True,
                                    ensure_ascii=False, default=str)
        return pick(cur) != pick(incoming)

    # ------------------------------------------------------------------ background
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="node-sync")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.pull()
            except Exception as e:
                log.warning("sync กับ Web App ไม่สำเร็จ: %s", e)
            self._stop.wait(SYNC_INTERVAL_SECONDS)

    def public(self) -> Dict[str, Any]:
        st = dict(self.status)
        st.update(web_url=self.config.web_url, configured=bool(self.config.web_url and self.config.node_token),
                  token=bool(self.config.node_token), node=self.node)
        return st

    @staticmethod
    def test_connection(web_url: str, token: str, node: str = "") -> Dict[str, Any]:
        """ลองเรียก /api/node/sync ด้วย URL + token ที่จะบันทึก -> {"ok", "error"?, "users", "role"}"""
        try:
            r = requests.get(f"{web_url}/api/node/sync", timeout=TIMEOUT,
                             headers={"Authorization": f"Bearer {token}", "X-QC-Node": node,
                                      "X-Requested-With": "QCSuite"})
        except requests.exceptions.SSLError as e:
            return {"ok": False, "error": f"ใบรับรอง HTTPS ไม่ถูกต้อง: {e}"}
        except requests.RequestException as e:
            return {"ok": False, "error": f"เชื่อมต่อ {web_url} ไม่ได้ ({type(e).__name__})"}
        if r.status_code == 401:
            return {"ok": False, "error": "Token ไม่ถูกต้อง"}
        if r.status_code == 404:
            return {"ok": False, "error": "ปลายทางไม่ใช่ Web App ของ QC Suite หรือยังไม่ได้ตั้ง QC_NODE_TOKEN บน Web"}
        if r.status_code != 200:
            return {"ok": False, "error": f"Web App ตอบกลับ {r.status_code}"}
        try:
            d = r.json()
        except ValueError:
            return {"ok": False, "error": "ปลายทางไม่ได้ตอบเป็น JSON (ไม่ใช่ QC Suite?)"}
        if d.get("role") != "web":
            return {"ok": False, "error": f"ปลายทางทำงานเป็น '{d.get('role')}' — ต้องเป็น Web App (--role web)"}
        return {"ok": True, "role": d["role"], "users": len(d.get("users") or []),
                "insecure": web_url.startswith("http://")}
