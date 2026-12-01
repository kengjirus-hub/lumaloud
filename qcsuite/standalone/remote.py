"""
การติดต่อ Server หลัก — ที่เดียวในแอป Standalone ที่ส่ง request ออกจากเครื่อง

  signin()          POST /api/standalone/signin   (เรียกเมื่อผู้ใช้ใช้บริการที่ต้องติดต่อ Server — ตรวจไฟล์ไม่เรียก)
  check_update()    GET  /api/standalone/update   (ต้องมี token จาก signin)
  download()        GET  /download/files/<name>   (ตัวติดตั้งใหม่ — ตรวจ SHA-256 ก่อนเปิด)
"""
from __future__ import annotations

import hashlib
import json
import platform
import socket
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from . import STANDALONE_VERSION

TIMEOUT = 20
HEADERS = {"X-Requested-With": "QCSuite", "User-Agent": f"QCSuiteStandalone/{STANDALONE_VERSION}"}


class RemoteError(RuntimeError):
    def __init__(self, message: str, status: int = 0, code: str = ""):
        super().__init__(message)
        self.status, self.code = status, code


def client_platform() -> Dict[str, str]:
    os_name = "macOS" if sys.platform == "darwin" else ("Windows" if sys.platform.startswith("win") else sys.platform)
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    return {"os": os_name, "arch": arch}


def _call(method: str, url: str, body: Optional[Dict[str, Any]] = None,
          token: Optional[str] = None) -> Dict[str, Any]:
    h = dict(HEADERS)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    if token:
        h["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, data=data, headers=h, method=method), timeout=TIMEOUT) as r:
            return json.loads(r.read() or b"{}")
    except HTTPError as e:
        try:
            d = json.loads(e.read() or b"{}")
        except ValueError:
            d = {}
        if e.code == 404 and not d.get("error"):
            raise RemoteError("Server นี้ไม่รองรับแอป Standalone (ต้องเป็น Server หลักของ QC Suite)", 404)
        raise RemoteError(d.get("error") or f"Server ตอบกลับ {e.code}", e.code, d.get("code") or "")
    except (URLError, socket.timeout, ConnectionError) as e:
        reason = getattr(e, "reason", e)
        raise RemoteError(f"ติดต่อ Server ไม่ได้: {reason}")
    except ValueError:
        raise RemoteError("Server ตอบกลับไม่ใช่ JSON (URL ถูกต้องหรือไม่?)")


def signin(server_url: str, email: str, password: str, format_version: str) -> Dict[str, Any]:
    return _call("POST", f"{server_url}/api/standalone/signin", {
        "email": email, "password": password, "app_version": STANDALONE_VERSION, "format_version": format_version,
        "device": socket.gethostname()[:80], **client_platform()})


def check_update(server_url: str, token: str, format_version: str) -> Dict[str, Any]:
    q = urlencode({"app_version": STANDALONE_VERSION, "format_version": format_version, **client_platform()})
    return _call("GET", f"{server_url}/api/standalone/update?{q}", token=token)


def download(server_url: str, item: Dict[str, Any], dest_dir: Path,
             progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """ดาวน์โหลดตัวติดตั้งไปที่ dest_dir แล้วตรวจ SHA-256 กับค่าที่ Server แจ้ง — ไม่ตรง = ลบทิ้ง"""
    name = Path(item["name"]).name
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    part = dest.with_name(name + ".part")
    h = hashlib.sha256()
    try:
        with urlopen(Request(f"{server_url}/download/files/{quote(name)}", headers=HEADERS), timeout=TIMEOUT) as r, \
                open(part, "wb") as f:
            total, done = int(r.headers.get("Content-Length") or item.get("size") or 0), 0
            for chunk in iter(lambda: r.read(1024 * 1024), b""):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except (HTTPError, URLError, socket.timeout, ConnectionError) as e:
        part.unlink(missing_ok=True)
        raise RemoteError(f"ดาวน์โหลดไม่สำเร็จ: {getattr(e, 'reason', e)}")
    if h.hexdigest() != item.get("sha256"):
        part.unlink(missing_ok=True)
        raise RemoteError("ไฟล์ที่ดาวน์โหลดไม่ตรงกับ SHA-256 ที่ Server แจ้ง — ไม่เปิดไฟล์นี้")
    part.replace(dest)
    return dest
