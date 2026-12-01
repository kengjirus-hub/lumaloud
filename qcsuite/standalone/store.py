"""
ข้อมูลในเครื่องของแอป Standalone (ไม่มีอะไรถูกส่งออกจากเครื่อง)

โฟลเดอร์ข้อมูล: QC_STANDALONE_HOME หรือ
  macOS ~/Library/Application Support/QCSuiteStandalone · Windows %APPDATA%\\QCSuiteStandalone
  ├── session.json        Server URL + ผู้ใช้ + เวลาหมดอายุ (token อยู่ใน OS keychain — ไม่มี keychain = ไฟล์ token สิทธิ์ 600)
  ├── adjustments.json    ค่าความละเอียดการตรวจที่ผู้ใช้ปรับ (เฉพาะ qcformat.ADJUSTABLE)
  ├── local_settings.json ค่าของเครื่องนี้: Export Error Shot (ก่อน/หลัง, ความสูง) + โฟลเดอร์ปลายทาง
  │                       + คิวตรวจหลายไฟล์ (ตรวจพร้อมกันกี่ไฟล์ · ลำดับ: ไฟล์เล็กก่อน / ตามลำดับที่เพิ่ม)
  ├── previews/           Preview ทั้งไฟล์ (preview.py) เก็บ 10 ไฟล์ล่าสุด
  ├── scope.json          ขอบเขตการตรวจที่เลือกไว้ (ภาพ / เสียง + Track / หัวข้อเสียง / Metadata) — scope.py
  ├── qc_format.json      QC Format ที่ได้จากการอัปเดต (ไม่มี = ใช้ชุดที่มากับตัวแอป)
  ├── workspaces.json     Workspace (ชุดงาน): ชื่อ · โฟลเดอร์ที่ปักหมุด · โฟลเดอร์ Export ของตัวเอง
  ├── reports/            ผลตรวจย้อนหลัง (JSON) เก็บ 200 ไฟล์ล่าสุด ต่อ Workspace
  │   └── index.json      สรุปของทุกผลตรวจ (workspace / ไฟล์ / ผล / ขนาด / เวลาแก้ไข) — สร้างใหม่จากไฟล์ได้เสมอ
  └── logs/standalone.log

ชุดที่มากับตัวแอป (สร้างตอน build — packaging/build.py --target standalone):
  qcsuite/standalone/bundle/qc_format.json   QC Format ของ Server หลัก ณ เวลา build
  qcsuite/standalone/bundle/standalone.json  {"server_url": "..."} Server หลักที่ใช้ Sign in
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from . import APP_NAME, qcformat

log = logging.getLogger(__name__)
KEYRING_SERVICE = "QCSuiteStandalone"
BUNDLE = Path(__file__).resolve().parent / "bundle"
MAX_REPORTS = 200                 # ต่อ Workspace
DEFAULT_WS = "default"
DEFAULT_WS_NAME = "ทั่วไป"
MAX_WORKSPACES = 50
MAX_PINNED = 30


def data_root() -> Path:
    env = os.environ.get("QC_STANDALONE_HOME")
    if env:
        return Path(os.path.expanduser(env))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME.lower()


# ค่าของเครื่องนี้ (ไม่ใช่เกณฑ์ตรวจ — ไม่อยู่ใน QC Format) · ชนิด/ช่วงตาม parameters.py ของ Server
LOCAL_KEYS = ("error_shot_pre_roll", "error_shot_post_roll", "error_shot_height")
# คิวตรวจหลายไฟล์ (ค่าของเครื่องนี้)
QUEUE_ORDERS = ("size_asc", "added")          # ไฟล์เล็กก่อน (ค่าเริ่มต้น) · ตามลำดับที่เพิ่ม
MAX_WORKERS = 4


def auto_workers() -> int:
    """ตรวจพร้อมกันกี่ไฟล์ (Auto): ถอดรหัสภาพใช้หลาย core อยู่แล้ว แต่ขั้นวัดค่า/Loudness ใช้ core เดียว
    -> เครื่อง core เยอะตรวจ 2–3 ไฟล์พร้อมกันได้งานรวมเร็วขึ้น"""
    n = os.cpu_count() or 4
    return 1 if n <= 4 else 2 if n <= 8 else 3


def default_shots_dir() -> Path:
    """โฟลเดอร์ Export Error Shot เริ่มต้น = โฟลเดอร์วิดีโอของผู้ใช้ (macOS ~/Movies · Windows/Linux ~/Videos)"""
    base = Path.home() / ("Movies" if sys.platform == "darwin" else "Videos")
    return base / "QC Suite Error Shots"


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.query or u.fragment or u.username:
        raise ValueError("Server URL ต้องเป็น http(s)://<host>[:port] เช่น https://qc.example.com")
    return url


def _read_json(p: Path) -> Optional[Any]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(p: Path, data: Any, private: bool = False) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, p)


def check_dir(raw: str) -> Path:
    """โฟลเดอร์ปลายทางที่ผู้ใช้ตั้ง: path เต็ม · เป็นโฟลเดอร์ · สร้าง/เขียนได้ (ValueError ถ้าไม่ได้)"""
    d = Path(os.path.expanduser(str(raw or "").strip()))
    if not d.is_absolute():
        raise ValueError("โฟลเดอร์ต้องเป็น path เต็ม เช่น /Users/<ชื่อ>/Movies/QC หรือ D:\\QC")
    if d.exists() and not d.is_dir():
        raise ValueError(f"{d} ไม่ใช่โฟลเดอร์")
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".qcsuite-write-test"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as e:
        raise ValueError(f"ใช้โฟลเดอร์นี้ไม่ได้: {e}")
    return d


class Store:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root) if root else data_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.reports = self.root / "reports"
        self._lock = threading.Lock()
        self._fmt: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------ bundle
    @staticmethod
    def bundled_config() -> Dict[str, Any]:
        return _read_json(BUNDLE / "standalone.json") or {}

    def default_server_url(self) -> str:
        return os.environ.get("QC_STANDALONE_SERVER") or self.bundled_config().get("server_url") or ""

    # ------------------------------------------------------------------ QC Format (อ่านอย่างเดียว)
    def qc_format(self) -> Dict[str, Any]:
        """QC Format ที่ใช้อยู่: ฉบับที่อัปเดตล่าสุด (ถ้าถูกต้อง) ไม่งั้นฉบับที่มากับตัวแอป"""
        with self._lock:
            if self._fmt is not None:
                return self._fmt
            for p in (self.root / "qc_format.json", BUNDLE / "qc_format.json"):
                data = _read_json(p)
                if data is None:
                    continue
                try:
                    self._fmt = dict(qcformat.validate(data), origin="update" if p.parent == self.root else "bundle")
                    return self._fmt
                except qcformat.FormatError as e:
                    log.error("QC Format %s ใช้ไม่ได้: %s", p, e)
            if not getattr(sys, "frozen", False):     # รันจาก source: ใช้ config ของโปรเจกต์ (สำหรับพัฒนา)
                self._fmt = dict(dev_format(), origin="dev")
                return self._fmt
            raise qcformat.FormatError("ไม่พบ QC Format ในตัวแอป — ติดตั้งแอปใหม่จากหน้าดาวน์โหลด")

    def apply_format(self, data: Dict[str, Any]) -> Dict[str, Any]:
        fmt = qcformat.validate(data)            # ผิดรูปแบบ / ถูกแก้ = ไม่บันทึก
        _write_json(self.root / "qc_format.json", data)
        with self._lock:
            self._fmt = dict(fmt, origin="update")
        return self._fmt

    # ------------------------------------------------------------------ ค่าที่ผู้ใช้ปรับ
    def adjustments(self) -> Dict[str, Any]:
        return qcformat.clean_adjustments(_read_json(self.root / "adjustments.json"))

    def set_adjustments(self, values: Dict[str, Any]) -> Dict[str, Any]:
        adj = qcformat.clean_adjustments(values)
        std = self.qc_format()["settings"]
        adj = {k: v for k, v in adj.items() if v != std[k]}      # เท่ากับมาตรฐาน = ไม่ต้องเก็บ
        _write_json(self.root / "adjustments.json", adj)
        return adj

    # ------------------------------------------------------------------ ค่าของเครื่อง (Error Shot)
    def local_settings(self) -> Dict[str, Any]:
        from qcsuite.settings.parameters import PARAM_MAP
        saved = _read_json(self.root / "local_settings.json") or {}
        out: Dict[str, Any] = {}
        for k in LOCAL_KEYS:
            p = PARAM_MAP[k]
            try:
                out[k] = p.coerce(saved[k]) if k in saved else p.default
            except (TypeError, ValueError):
                out[k] = p.default
        w = saved.get("queue_workers", 0)
        out["queue_workers"] = w if isinstance(w, int) and 0 <= w <= MAX_WORKERS else 0     # 0 = Auto
        out["queue_workers_auto"] = auto_workers()
        out["workspace"] = saved.get("workspace") or DEFAULT_WS
        o = saved.get("queue_order")
        out["queue_order"] = o if o in QUEUE_ORDERS else "size_asc"
        d = saved.get("error_shots_dir")
        out["error_shots_dir"] = str(Path(d)) if isinstance(d, str) and d and Path(d).is_absolute() else str(default_shots_dir())
        out["error_shots_dir_default"] = str(default_shots_dir())
        return out

    def set_local_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        """บันทึกค่าของเครื่อง — โฟลเดอร์ต้องเป็น path เต็ม และสร้าง/เขียนได้ (ValueError ถ้าไม่ได้)"""
        from qcsuite.settings.parameters import PARAM_MAP
        cur = self.local_settings()
        for k in LOCAL_KEYS:
            if k in (values or {}):
                cur[k] = PARAM_MAP[k].coerce(values[k])
        if "queue_workers" in (values or {}):
            w = int(values["queue_workers"] or 0)
            if not 0 <= w <= MAX_WORKERS:
                raise ValueError(f"ตรวจพร้อมกันได้ 1–{MAX_WORKERS} ไฟล์ (0 = Auto)")
            cur["queue_workers"] = w
        if "queue_order" in (values or {}):
            if values["queue_order"] not in QUEUE_ORDERS:
                raise ValueError("ลำดับการตรวจไม่ถูกต้อง")
            cur["queue_order"] = values["queue_order"]
        if "error_shots_dir" in (values or {}):
            raw = str(values["error_shots_dir"] or "").strip()
            d = Path(os.path.expanduser(raw)) if raw else default_shots_dir()
            if d == default_shots_dir():         # ค่าเริ่มต้น: สร้างโฟลเดอร์ตอนตัดคลิปแรก (ไม่สร้างทิ้งไว้)
                cur["error_shots_dir"] = str(d)
                _write_json(self.root / "local_settings.json", {k: cur.get(k) for k in (*LOCAL_KEYS, "error_shots_dir", "queue_workers", "queue_order", "workspace")})
                return self.local_settings()
            cur["error_shots_dir"] = str(check_dir(raw))
        _write_json(self.root / "local_settings.json", {k: cur.get(k) for k in (*LOCAL_KEYS, "error_shots_dir", "queue_workers", "queue_order", "workspace")})
        return self.local_settings()

    # ------------------------------------------------------------------ Workspace (ชุดงาน)
    def workspaces(self) -> List[Dict[str, Any]]:
        data = _read_json(self.root / "workspaces.json")
        items = [w for w in (data if isinstance(data, list) else []) if isinstance(w, dict) and w.get("id")]
        if not any(w["id"] == DEFAULT_WS for w in items):          # ทั่วไป = มีเสมอ (งานเดิมก่อนมี Workspace อยู่ที่นี่)
            items.insert(0, {"id": DEFAULT_WS, "name": DEFAULT_WS_NAME, "folders": [], "export_dir": None, "created_at": 0})
        for w in items:
            w.setdefault("folders", [])
            w.setdefault("export_dir", None)
        return items

    def _save_workspaces(self, items: List[Dict[str, Any]]) -> None:
        _write_json(self.root / "workspaces.json", items)

    def workspace(self, wid: Optional[str]) -> Optional[Dict[str, Any]]:
        return next((w for w in self.workspaces() if w["id"] == (wid or DEFAULT_WS)), None)

    def current_workspace(self) -> str:
        wid = self.local_settings()["workspace"]
        return wid if self.workspace(wid) else DEFAULT_WS

    def set_current_workspace(self, wid: str) -> None:
        if not self.workspace(wid):
            raise KeyError("ไม่พบ Workspace")
        saved = _read_json(self.root / "local_settings.json") or {}
        saved["workspace"] = wid
        _write_json(self.root / "local_settings.json", saved)

    @staticmethod
    def _clean_name(name: Any, items: List[Dict[str, Any]], skip: Optional[str] = None) -> str:
        n = " ".join(str(name or "").split())[:60]
        if not n:
            raise ValueError("ตั้งชื่อ Workspace")
        if any(w["name"].casefold() == n.casefold() and w["id"] != skip for w in items):
            raise ValueError(f"มี Workspace ชื่อ “{n}” แล้ว")
        return n

    def create_workspace(self, name: str) -> Dict[str, Any]:
        import uuid
        items = self.workspaces()
        if len(items) >= MAX_WORKSPACES:
            raise ValueError(f"สร้างได้สูงสุด {MAX_WORKSPACES} Workspace")
        w = {"id": uuid.uuid4().hex[:10], "name": self._clean_name(name, items), "folders": [], "export_dir": None,
             "created_at": round(time.time(), 3)}
        items.append(w)
        self._save_workspaces(items)
        return w

    def update_workspace(self, wid: str, values: Dict[str, Any]) -> Dict[str, Any]:
        items = self.workspaces()
        w = next((x for x in items if x["id"] == wid), None)
        if not w:
            raise KeyError("ไม่พบ Workspace")
        if "name" in values:
            w["name"] = self._clean_name(values["name"], items, skip=wid)
        if "folders" in values:
            folders: List[str] = []
            for f in values["folders"] or []:
                f = str(f or "").strip()
                if not f:
                    continue
                if not Path(os.path.expanduser(f)).is_absolute():
                    raise ValueError(f"โฟลเดอร์ “{f}” ต้องเป็น path เต็ม")
                f = str(Path(os.path.expanduser(f)))
                if f not in folders:
                    folders.append(f)             # ยังไม่ต้องมีอยู่จริง (Map Drive อาจยังไม่ได้เชื่อม)
            if len(folders) > MAX_PINNED:
                raise ValueError(f"ปักหมุดได้สูงสุด {MAX_PINNED} โฟลเดอร์")
            w["folders"] = folders
        if "export_dir" in values:
            raw = values["export_dir"]
            w["export_dir"] = str(check_dir(raw)) if raw not in (None, "") else None   # ว่าง = ใช้ค่าใน ตั้งค่า
        self._save_workspaces(items)
        return w

    def delete_workspace(self, wid: str) -> int:
        """ลบ Workspace — ผลตรวจของมันย้ายไปอยู่ที่ ทั่วไป (ไม่ลบผลตรวจ / คลิปที่ export) · คืนจำนวนผลตรวจที่ย้าย"""
        if wid == DEFAULT_WS:
            raise ValueError("ลบ Workspace ทั่วไป ไม่ได้")
        items = self.workspaces()
        if not any(w["id"] == wid for w in items):
            raise KeyError("ไม่พบ Workspace")
        self._save_workspaces([w for w in items if w["id"] != wid])
        moved = 0
        with self._lock:
            idx = self._index_locked()
            for name, e in idx.items():
                if e.get("workspace") == wid:
                    e["workspace"] = DEFAULT_WS
                    d = _read_json(self.reports / name)
                    if isinstance(d, dict) and isinstance(d.get("standalone"), dict):
                        d["standalone"]["workspace"] = DEFAULT_WS
                        _write_json(self.reports / name, d)
                    moved += 1
            self._write_index_locked(idx)
        if self.local_settings()["workspace"] == wid:
            self.set_current_workspace(DEFAULT_WS)
        return moved

    def export_dir(self, wid: Optional[str]) -> str:
        w = self.workspace(wid)
        return (w or {}).get("export_dir") or self.local_settings()["error_shots_dir"]

    # ------------------------------------------------------------------ ขอบเขตการตรวจ
    def scope(self) -> Dict[str, Any]:
        from qcsuite.engine import scope as sc
        try:
            return sc.clean(_read_json(self.root / "scope.json"))
        except sc.ScopeError:
            return dict(sc.DEFAULT)

    def set_scope(self, values: Dict[str, Any]) -> Dict[str, Any]:
        from qcsuite.engine import scope as sc
        d = sc.clean(values)                      # ScopeError ถ้าไม่ถูกต้อง
        _write_json(self.root / "scope.json", d)
        return d

    # ------------------------------------------------------------------ session
    @staticmethod
    def _keyring():
        try:
            import keyring
            from keyring.backends import fail
            kr = keyring.get_keyring()
            return None if isinstance(kr, fail.Keyring) else keyring
        except Exception:
            return None

    @property
    def _account(self) -> str:
        return f"token:{self.root.resolve()}"

    def _set_token(self, token: Optional[str]) -> None:
        tf = self.root / "token"
        kr = self._keyring()
        if kr:
            try:
                if token:
                    kr.set_password(KEYRING_SERVICE, self._account, token)
                else:
                    try:
                        kr.delete_password(KEYRING_SERVICE, self._account)
                    except Exception:
                        pass
                tf.unlink(missing_ok=True)
                return
            except Exception as e:
                log.warning("ใช้ keychain ไม่ได้ (%s) — เก็บ token เป็นไฟล์", e)
        if token:
            fd = os.open(tf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(token)
        else:
            tf.unlink(missing_ok=True)

    def _get_token(self) -> str:
        kr = self._keyring()
        if kr:
            try:
                t = kr.get_password(KEYRING_SERVICE, self._account)
                if t:
                    return t
            except Exception:
                pass
        try:
            return (self.root / "token").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def save_session(self, server_url: str, token: str, user: Dict[str, Any], expires_in: int) -> Dict[str, Any]:
        s = {"server_url": server_url, "user": {k: user.get(k) for k in ("id", "name", "email")},
             "signed_in_at": round(time.time(), 3), "expires_at": round(time.time() + int(expires_in), 3)}
        self._set_token(token)
        _write_json(self.root / "session.json", s, private=True)
        return s

    def session(self) -> Optional[Dict[str, Any]]:
        """session ที่ยังไม่หมดอายุ (ใช้ได้แบบ offline) — หมดอายุ / ไม่มี token = None"""
        s = _read_json(self.root / "session.json")
        if not isinstance(s, dict) or float(s.get("expires_at") or 0) <= time.time():
            return None
        token = self._get_token()
        return dict(s, token=token) if token else None

    def last_server_url(self) -> str:
        s = _read_json(self.root / "session.json")
        return (s or {}).get("server_url") or self.default_server_url()

    def last_email(self) -> str:
        s = _read_json(self.root / "session.json")
        return ((s or {}).get("user") or {}).get("email") or ""

    def clear_session(self) -> None:
        self._set_token(None)
        s = _read_json(self.root / "session.json")
        if isinstance(s, dict):           # จำ Server URL / อีเมลไว้ให้ Sign in ครั้งถัดไป แต่ session หมดอายุทันที
            s["expires_at"] = 0
            _write_json(self.root / "session.json", s, private=True)

    # ------------------------------------------------------------------ reports
    def report_path(self, name: str) -> Optional[Path]:
        p = self.reports / Path(name or "").name
        return p if p.suffix == ".json" and p.name != "index.json" and p.is_file() else None

    @staticmethod
    def _summary(data: Dict[str, Any]) -> Dict[str, Any]:
        r = data.get("standalone") or {}
        return {"workspace": r.get("workspace") or DEFAULT_WS, "filename": r.get("filename"), "status": r.get("status"),
                "alerts": len(r.get("alerts") or []), "checked_at": r.get("finished_at"), "path": r.get("path"),
                "size": r.get("size"), "mtime": r.get("mtime")}

    def _index_locked(self) -> Dict[str, Dict[str, Any]]:
        """index.json ตรงกับไฟล์ในโฟลเดอร์เสมอ: ไฟล์ที่ไม่มีใน index = อ่านเพิ่ม · index ที่ไม่มีไฟล์ = ตัดทิ้ง"""
        self.reports.mkdir(parents=True, exist_ok=True)
        idx = _read_json(self.reports / "index.json")
        idx = idx if isinstance(idx, dict) else {}
        names = {f.name for f in self.reports.glob("*.json") if f.name != "index.json"}
        changed = False
        for n in names - idx.keys():
            d = _read_json(self.reports / n)
            if isinstance(d, dict):
                idx[n] = self._summary(d)
                changed = True
        for n in set(idx) - names:
            idx.pop(n)
            changed = True
        if changed:
            self._write_index_locked(idx)
        return idx

    def _write_index_locked(self, idx: Dict[str, Dict[str, Any]]) -> None:
        _write_json(self.reports / "index.json", idx)

    def save_report(self, name: str, data: Dict[str, Any]) -> Path:
        p = self.reports / name
        _write_json(p, data)
        with self._lock:
            idx = self._index_locked()
            idx[name] = self._summary(data)
            ws = idx[name]["workspace"]
            mine = sorted((n for n, e in idx.items() if e.get("workspace") == ws),
                          key=lambda n: idx[n].get("checked_at") or 0, reverse=True)
            for old in mine[MAX_REPORTS:]:                     # เก็บ MAX_REPORTS ล่าสุดต่อ Workspace
                (self.reports / old).unlink(missing_ok=True)
                idx.pop(old, None)
            self._write_index_locked(idx)
        return p

    def list_reports(self, limit: int = 100, workspace: Optional[str] = None) -> List[Dict[str, Any]]:
        """ผลตรวจล่าสุดก่อน · workspace=None = ทุก Workspace"""
        with self._lock:
            idx = self._index_locked()
        items = [dict(e, report=n) for n, e in idx.items() if workspace is None or e.get("workspace") == workspace]
        items.sort(key=lambda e: e.get("checked_at") or 0, reverse=True)
        return items[:limit]

    def checked_files(self, workspace: str) -> Dict[str, Tuple[Any, Any]]:
        """path -> (size, mtime) ของไฟล์ที่ตรวจเสร็จใน Workspace นี้ (ผลล่าสุดของแต่ละ path) — ใช้หา "ไฟล์ใหม่" """
        out: Dict[str, Tuple[Any, Any]] = {}
        for e in reversed(self.list_reports(10 ** 6, workspace)):
            if e.get("path") and e.get("status") in ("conform", "nonconform"):
                out[e["path"]] = (e.get("size"), e.get("mtime"))
        return out

    def load_report(self, name: str) -> Optional[Dict[str, Any]]:
        p = self.reports / Path(name).name
        return _read_json(p) if p.suffix == ".json" and p.name != "index.json" else None


def dev_format() -> Dict[str, Any]:
    """รันจาก source โดยไม่มี bundle: สร้าง QC Format จาก config/ ของโปรเจกต์ (เหมือนที่ build จะทำ)"""
    from qcsuite.engine.metadata_rules import MetadataRules
    from qcsuite.settings import AppConfig
    from qcsuite.settings.config import PROJECT_ROOT
    cfg = AppConfig(root=PROJECT_ROOT)
    return qcformat.validate(qcformat.from_server(cfg, MetadataRules(PROJECT_ROOT / "config" / "metadata_rules.yaml"),
                                                  source="dev (config/ ของโปรเจกต์)"))
