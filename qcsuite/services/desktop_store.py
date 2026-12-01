"""
การเชื่อมต่อของ Desktop App กับ Web App (ตั้งจากหน้า "การเชื่อมต่อ Desktop" ครั้งแรก)

  web_url : data/state/desktop.json
  token   : OS keychain (macOS Keychain / Windows Credential Manager) ผ่าน `keyring`
            ถ้าเครื่องไม่มี keyring backend -> data/state/node_token (สิทธิ์ 600)
Environment QC_WEB_URL / QC_NODE_TOKEN มาก่อนค่าที่บันทึกไว้เสมอ (ใช้กับการติดตั้งแบบกำหนดจากส่วนกลาง)
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

log = logging.getLogger(__name__)

SERVICE = "QCSuite"


def normalize_url(url: str) -> str:
    """ตรวจ + ตัด / ท้าย — ValueError ถ้าไม่ใช่ http(s)://host[:port][/path]"""
    url = (url or "").strip().rstrip("/")
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.query or u.fragment or u.username:
        raise ValueError("URL ต้องเป็น http(s)://<host>[:port] เช่น https://qc.example.com")
    return url


class DesktopStore:
    def __init__(self, root: Path):
        self.state = Path(root) / "data" / "state"
        self.file = self.state / "desktop.json"
        self.token_file = self.state / "node_token"
        self.account = f"node_token:{Path(root).resolve()}"     # แยกตาม data root (หลาย profile ในเครื่องเดียว)

    # ------------------------------------------------------------------ token
    @staticmethod
    def _keyring():
        try:
            import keyring
            from keyring.backends import fail
            kr = keyring.get_keyring()
            return None if isinstance(kr, fail.Keyring) else keyring
        except Exception:
            return None

    def _get_token(self) -> str:
        kr = self._keyring()
        if kr:
            try:
                t = kr.get_password(SERVICE, self.account)
                if t:
                    return t
            except Exception as e:
                log.warning("อ่าน token จาก keychain ไม่ได้: %s", e)
        try:
            return self.token_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _set_token(self, token: str) -> str:
        kr = self._keyring()
        if kr:
            try:
                kr.set_password(SERVICE, self.account, token)
                if self.token_file.exists():
                    self.token_file.unlink()
                return "keychain"
            except Exception as e:
                log.warning("บันทึก token ลง keychain ไม่ได้ (%s) — ใช้ไฟล์แทน", e)
        self.state.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token)
        return "file"

    # ------------------------------------------------------------------ public
    def load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            data = {}
        return {"web_url": data.get("web_url") or "", "token": self._get_token()}

    def save(self, web_url: str, token: Optional[str]) -> str:
        """token=None = ใช้ token เดิม"""
        self.state.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"web_url": web_url}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.file)
        return self._set_token(token) if token else "unchanged"

    def apply(self, config) -> None:
        """ใส่ค่าที่บันทึกไว้ลง AppConfig (env มาก่อน)"""
        d = self.load()
        if not os.environ.get("QC_WEB_URL") and d["web_url"]:
            config.web_url = d["web_url"]
        if not os.environ.get("QC_NODE_TOKEN") and d["token"]:
            config.node_token = d["token"]

    @staticmethod
    def env_locked() -> Dict[str, bool]:
        return {"web_url": bool(os.environ.get("QC_WEB_URL")), "token": bool(os.environ.get("QC_NODE_TOKEN"))}
