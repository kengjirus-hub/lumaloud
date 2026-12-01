"""
AppConfig — จุดเดียวที่โหลด/เก็บค่าพารามิเตอร์ทั้งหมดของระบบ

ลำดับความสำคัญ (ต่ำ → สูง):
  1. ค่า default ใน parameters.py
  2. config/config.yaml           (ค่าที่ผู้ติดตั้งกำหนด)
  3. data/state/settings.json     (ค่าที่ผู้ใช้ปรับจากหน้า Settings — บันทึกอัตโนมัติ)
  4. Environment variables  QC_<KEY>  เช่น QC_INPUT_DIR=/mnt/ftp/in  (ล็อกค่า — ปรับจาก UI ไม่ได้)
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import yaml

from .parameters import PARAM_MAP, PARAMS, PERSONAL_KEYS, QC_KEYS, defaults, schema
from .presets import all_presets

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_NAME = "QCSuite"

# ── บทบาทของเครื่อง (node role) — ตั้งด้วย QC_ROLE / --role หรือ config.yaml หัวข้อ node: role
#   standalone = ระบบเดิม (เครื่องเดียวทำทุกอย่าง) — ค่าเริ่มต้น
#   web        = Web App (Online): Upload / Settings กลาง / ดูผล — **ไม่ตรวจ QC เอง**
#   desktop    = Desktop App (Primary): ตรวจ QC · ใช้บัญชีของ Web · ค่ากลางดึงจาก Web (แก้ในเครื่องไม่ได้)
ROLES = ("standalone", "web", "desktop")
# ค่าที่เป็นของเครื่อง Desktop เอง (ไม่ sync จาก Web และแก้ในเครื่องได้)
LOCAL_KEYS = frozenset({"input_dir", "output_dir", "passed_dir", "failed_dir", "error_shots_dir", "upload_max_gb",
                        "max_workers", "max_log_entries", "loop_interval_seconds", "loop_auto_start"})


def user_data_dir() -> Path:
    """โฟลเดอร์ข้อมูลต่อผู้ใช้ตาม OS (ใช้กับแอปที่ติดตั้งแล้ว)"""
    import sys
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME.lower()


def default_root() -> Path:
    """root ของข้อมูล (config/, data/):
    QC_HOME=<path> -> ใช้ path นั้น | แอปที่ build แล้ว (PyInstaller) -> user_data_dir() | รันจาก source -> โฟลเดอร์โปรเจกต์
    แอปที่ build แล้วจะคัดลอก config/*.yaml ตั้งต้นจากตัวแอปให้ในครั้งแรก"""
    import sys
    env = os.environ.get("QC_HOME")
    if env:
        return Path(os.path.expanduser(env))
    if not getattr(sys, "frozen", False):
        return PROJECT_ROOT
    root = user_data_dir()
    bundled = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) / "config"
    if bundled.is_dir():
        import shutil
        (root / "config").mkdir(parents=True, exist_ok=True)
        for f in bundled.glob("*.yaml"):
            if not (root / "config" / f.name).exists():
                shutil.copy2(f, root / "config" / f.name)
    return root


class AppConfig:
    def __init__(self, root: Optional[Path] = None, config_file: Optional[Path] = None,
                 state_file: Optional[Path] = None):
        self.root = Path(root or default_root()).resolve()
        self.config_file = Path(config_file or self.root / "config" / "config.yaml")
        self.state_file = Path(state_file or self.root / "data" / "state" / "settings.json")
        self._lock = threading.RLock()
        self._values: Dict[str, Any] = defaults()
        self._env_locked: Dict[str, Any] = {}
        self.raw_yaml: Dict[str, Any] = {}
        self._listeners: List[Callable[[Dict[str, Any]], None]] = []
        # key -> fn(value) ที่โยน ValueError ถ้าค่าใช้ไม่ได้ (ตรวจกับสถานะจริง เช่น กลุ่มต้องมีอยู่)
        self._validators: Dict[str, Callable[[Any], None]] = {}
        from ..engine.phase import validate_pairs_spec
        from ..services.sources import validate_mappings
        self._validators["phase_pairs"] = validate_pairs_spec
        self._validators["online_sources"] = validate_mappings
        self._load()
        node = self.section("node")
        self.role = str(os.environ.get("QC_ROLE") or node.get("role") or "standalone").strip().lower()
        if self.role not in ROLES:
            raise ValueError(f"QC_ROLE ต้องเป็นหนึ่งใน {ROLES} (ได้ '{self.role}')")
        self.web_url = str(os.environ.get("QC_WEB_URL") or node.get("web_url") or "").strip().rstrip("/")
        # token ของ node (Web กับ Desktop ใช้ค่าเดียวกัน) — ใส่ใน env เท่านั้น ห้ามเก็บในไฟล์ config
        self.node_token = os.environ.get("QC_NODE_TOKEN") or ""

    @property
    def is_web(self) -> bool:
        return self.role == "web"

    @property
    def is_desktop(self) -> bool:
        return self.role == "desktop"

    def managed_keys(self) -> List[str]:
        """Desktop: ค่ากลางที่จัดการจาก Web App (แสดงแบบอ่านอย่างเดียว)"""
        return sorted(k for k in PARAM_MAP if k not in LOCAL_KEYS) if self.is_desktop else []

    def sync_payload(self) -> Dict[str, Any]:
        """Web -> Desktop: ค่ากลางทั้งหมด (ยกเว้นค่าของเครื่อง)"""
        with self._lock:
            return {k: v for k, v in self._values.items() if k not in LOCAL_KEYS}

    def apply_synced(self, values: Dict[str, Any]) -> Dict[str, Any]:
        """Desktop: รับค่ากลางจาก Web (ข้ามค่าของเครื่อง / ค่าที่ล็อกด้วย env) -> บันทึก + แจ้ง listener เฉพาะค่าที่เปลี่ยน"""
        changes = {}
        with self._lock:
            for k, v in (values or {}).items():
                p = PARAM_MAP.get(k)
                if not p or k in LOCAL_KEYS or k in self._env_locked:
                    continue
                try:
                    v = p.coerce(v)
                except (TypeError, ValueError):
                    continue
                if self._values.get(k) != v:
                    changes[k] = v
        if not changes:
            return {"applied": {}, "rejected": {}}
        return self.update(changes, allow_advanced=True, _synced=True)

    # ------------------------------------------------------------------ load / save
    def _load(self) -> None:
        if self.config_file.exists():
            with open(self.config_file, "r", encoding="utf-8") as f:
                self.raw_yaml = yaml.safe_load(f) or {}
            # หัวข้อ auth: (เดิม) -> พารามิเตอร์ auth_* (ปรับต่อจากหน้า Settings ได้)
            for k, v in (self.raw_yaml.get("auth") or {}).items():
                if f"auth_{k}" in PARAM_MAP:
                    self._set_one(f"auth_{k}", ", ".join(v) if isinstance(v, list) else v, source="config.yaml:auth")
            for k, v in (self.raw_yaml.get("parameters") or {}).items():
                self._set_one(k, v, source="config.yaml")
        if self.state_file.exists():
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    saved = json.load(f) or {}
                for k, v in saved.items():
                    self._set_one(k, v, source="settings.json")
                self._migrate(saved)
            except Exception as e:
                log.warning("อ่าน %s ไม่ได้: %s", self.state_file, e)
        for p in PARAMS:
            env = os.environ.get(f"QC_{p.key.upper()}")
            if env is not None:
                self._set_one(p.key, env, source="env")
                self._env_locked[p.key] = self._values[p.key]

    SCHEMA = 2   # เวอร์ชันของ settings.json (ใช้ตัดสินว่าต้อง migrate ค่าเก่าหรือไม่)

    def _migrate(self, saved: Dict[str, Any]) -> None:
        """settings.json ที่บันทึกก่อน schema 2 (ไม่มี "_schema"):
        - expected_audio_tracks เดิมนับ channel -> ย้ายไป expected_audio_channels (ผลตรวจเหมือนเดิม)
        - rule_silent_channel แยกจาก rule_silent_track -> ใช้ระดับเดียวกับที่เคยตั้ง"""
        if int(saved.get("_schema", 1)) >= self.SCHEMA:
            return
        moved = []
        if saved.get("expected_audio_tracks") not in (None, "", "auto") and "expected_audio_channels" not in saved:
            self._set_one("expected_audio_channels", saved["expected_audio_tracks"], source="migration")
            self._values["expected_audio_tracks"] = None
            moved.append("expected_audio_tracks -> expected_audio_channels")
        if "rule_silent_track" in saved and "rule_silent_channel" not in saved:
            self._set_one("rule_silent_channel", saved["rule_silent_track"], source="migration")
            moved.append("rule_silent_track -> rule_silent_channel")
        if moved:
            log.info("migrate settings.json: %s", ", ".join(moved))

    def _set_one(self, key: str, value: Any, source: str = "") -> bool:
        p = PARAM_MAP.get(key)
        if not p:
            if source:
                log.debug("ข้ามคีย์ที่ไม่รู้จัก %s (%s)", key, source)
            return False
        try:
            self._values[key] = p.coerce(value)
            return True
        except (TypeError, ValueError) as e:
            log.warning("ค่า %s=%r ไม่ถูกต้อง (%s): %s", key, value, source, e)
            return False

    def _persist(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        # เก็บเฉพาะค่าที่ต่างจาก default (อ่านง่าย + เปลี่ยน default ใน code แล้วมีผล)
        base = defaults()
        out = {k: v for k, v in self._values.items() if v != base.get(k) and k not in self._env_locked}
        out["_schema"] = self.SCHEMA
        tmp = self.state_file.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.state_file)

    # ------------------------------------------------------------------ access
    def get(self, key: str) -> Any:
        with self._lock:
            return self._values[key]

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def qc_settings(self) -> Dict[str, Any]:
        with self._lock:
            return {k: self._values[k] for k in QC_KEYS}

    def visible_values(self, include_advanced: bool) -> Dict[str, Any]:
        with self._lock:
            return {p.key: self._values[p.key] for p in PARAMS if include_advanced or p.level != "advanced"}

    def coerce_qc(self, partial: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """ค่า QC ปัจจุบัน + ค่าที่ส่งมา (ใช้ตอนสั่งตรวจด้วยค่าเฉพาะงาน — ไม่บันทึก)"""
        s = self.qc_settings()
        for k, v in (partial or {}).items():
            p = PARAM_MAP.get(k)
            if p and p.scope == "qc":
                try:
                    s[k] = p.coerce(v)
                except (TypeError, ValueError):
                    pass
        return s

    def path(self, key: str) -> Path:
        """resolve path parameter -> absolute Path (relative = นับจาก project root)"""
        v = Path(os.path.expanduser(self.get(key)))
        return v if v.is_absolute() else (self.root / v)

    # ------------------------------------------------------------------ update
    def update(self, changes: Dict[str, Any], allow_advanced: bool, _synced: bool = False) -> Dict[str, Any]:
        """อัปเดตค่าหลายตัว; คืน {"applied": {...}, "rejected": {key: reason}}"""
        applied, rejected = {}, {}
        with self._lock:
            for k, v in (changes or {}).items():
                p = PARAM_MAP.get(k)
                if not p:
                    rejected[k] = "unknown parameter"
                    continue
                if getattr(self, "role", "") == "desktop" and not _synced and k not in LOCAL_KEYS:
                    rejected[k] = "ค่ากลาง — แก้ได้ที่ Web App (Desktop ดึงค่าให้อัตโนมัติ)"
                    continue
                if p.level == "advanced" and not allow_advanced:
                    rejected[k] = "ต้องเป็น Administrator"
                    continue
                if p.level == "personal" and not allow_advanced:
                    rejected[k] = "ค่าส่วนตัว — ปรับได้ที่ \"ค่าส่วนตัวของฉัน\" (ค่าเริ่มต้นของทุกคน: Administrator)"
                    continue
                if k in self._env_locked:
                    rejected[k] = "ถูกล็อกด้วย environment variable"
                    continue
                try:
                    applied[k] = p.coerce(v)
                    if k in self._validators:
                        self._validators[k](applied[k])
                except (TypeError, ValueError) as e:
                    applied.pop(k, None)
                    rejected[k] = str(e)
            self._values.update(applied)
            if applied:
                self._persist()
        if applied:
            for fn in list(self._listeners):
                try:
                    fn(applied)
                except Exception as e:  # listener ห้ามทำให้การบันทึกล้ม
                    log.error("settings listener error: %s", e)
        return {"applied": applied, "rejected": rejected}

    def on_change(self, fn: Callable[[Dict[str, Any]], None]) -> None:
        self._listeners.append(fn)

    def add_validator(self, key: str, fn: Callable[[Any], None]) -> None:
        self._validators[key] = fn

    def auth_policy(self) -> Dict[str, Any]:
        """นโยบายบัญชีผู้ใช้ (AuthService) จากพารามิเตอร์ auth_*"""
        with self._lock:
            doms = [d.strip().lower().lstrip("@") for d in str(self._values["auth_allowed_email_domains"]).split(",")]
            return {"registration": self._values["auth_registration"],
                    "default_group": self._values["auth_default_group"],
                    "allowed_email_domains": [d for d in doms if d],
                    "password_min_length": int(self._values["auth_password_min_length"]),
                    "session_hours": float(self._values["auth_session_hours"])}

    # ------------------------------------------------------------------ UI payload
    def ui_payload(self, include_advanced: bool) -> Dict[str, Any]:
        return {
            "current": self.visible_values(include_advanced),
            "schema": schema(include_advanced),
            "presets": all_presets(),
            "locked": sorted(k for k in self._env_locked if include_advanced or PARAM_MAP[k].level != "advanced"),
            "managed": [k for k in self.managed_keys() if include_advanced or PARAM_MAP[k].level != "advanced"],
            "role": self.role,
            "is_admin_view": include_advanced,
        }

    # ------------------------------------------------------------------ personal (ต่อผู้ใช้)
    def personal_defaults(self) -> Dict[str, Any]:
        with self._lock:
            return {k: self._values[k] for k in PERSONAL_KEYS}

    @staticmethod
    def coerce_personal(changes: Dict[str, Any]) -> Dict[str, Any]:
        """ตรวจค่าส่วนตัว -> {"applied": {key: value|None(=ใช้ค่ากลาง)}, "rejected": {...}}"""
        applied, rejected = {}, {}
        for k, v in (changes or {}).items():
            p = PARAM_MAP.get(k)
            if not p or p.level != "personal":
                rejected[k] = "ไม่ใช่ค่าส่วนตัว" if p else "unknown parameter"
                continue
            if v is None:
                applied[k] = None
                continue
            try:
                applied[k] = p.coerce(v)
            except (TypeError, ValueError) as e:
                rejected[k] = str(e)
        return {"applied": applied, "rejected": rejected}

    # ------------------------------------------------------------------ raw yaml sections
    def section(self, name: str) -> Dict[str, Any]:
        return dict(self.raw_yaml.get(name) or {})
