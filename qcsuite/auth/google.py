"""
Google Sign-In (OAuth 2.0 Authorization Code + PKCE) — ไม่ต้องพึ่ง library เพิ่ม (ใช้ requests)

ตั้งค่าด้วย environment:
  QC_GOOGLE_CLIENT_ID, QC_GOOGLE_CLIENT_SECRET
  QC_PUBLIC_URL (ไม่บังคับ) เช่น https://qc.example.com  — ใช้สร้าง redirect_uri ถ้าอยู่หลัง reverse proxy
Redirect URI ที่ต้องลงทะเบียนใน Google Cloud Console:  <base>/auth/google/callback
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import requests

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleOAuth:
    def __init__(self, client_id: Optional[str] = None, client_secret: Optional[str] = None,
                 public_url: Optional[str] = None):
        self.client_id = client_id or os.environ.get("QC_GOOGLE_CLIENT_ID", "")
        self.client_secret = client_secret or os.environ.get("QC_GOOGLE_CLIENT_SECRET", "")
        self.public_url = (public_url or os.environ.get("QC_PUBLIC_URL", "")).rstrip("/")

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def redirect_uri(self, host_url: str) -> str:
        base = self.public_url or host_url.rstrip("/")
        return f"{base}/auth/google/callback"

    def begin(self, host_url: str) -> Dict[str, str]:
        """returns {"url", "state", "verifier", "nonce"} — caller stores state/verifier in session"""
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(16)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = {
            "client_id": self.client_id, "response_type": "code", "scope": "openid email profile",
            "redirect_uri": self.redirect_uri(host_url), "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
        }
        return {"url": f"{AUTH_URL}?{urlencode(params)}", "state": state, "verifier": verifier, "nonce": nonce}

    def finish(self, code: str, verifier: str, host_url: str) -> Dict[str, Any]:
        """exchange code → access token → userinfo. Returns {sub,email,email_verified,name,picture}"""
        r = requests.post(TOKEN_URL, data={
            "code": code, "client_id": self.client_id, "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri(host_url), "grant_type": "authorization_code",
            "code_verifier": verifier,
        }, timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f"Google token exchange failed ({r.status_code}): {r.text[:200]}")
        token = r.json().get("access_token")
        u = requests.get(USERINFO_URL, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        if u.status_code != 200:
            raise RuntimeError(f"Google userinfo failed ({u.status_code})")
        info = u.json()
        if not info.get("sub") or not info.get("email"):
            raise RuntimeError("Google ไม่ส่งข้อมูลอีเมลกลับมา")
        return info
