"""
ข้อมูลในเครื่อง (ไม่มีอะไรถูกส่งออกนอกเครื่อง)
โฟลเดอร์ข้อมูล: LUMALOUD_HOME หรือ
  macOS ~/Library/Application Support/Lumaloud · Windows %APPDATA%\\Lumaloud · Linux ~/.local/share/lumaloud
  ├── settings.json      Profile เกณฑ์ตรวจ + ค่าของโปรแกรม (settings.py)
  ├── folders.json       โฟลเดอร์ Auto check
  ├── jobs.json          คิว (งานที่ยังไม่เสร็จตอนปิดโปรแกรม จะตรวจต่อเมื่อเปิดใหม่)
  ├── reports/<id>.json  ผลตรวจเต็ม
  ├── reports/index.json สรุปของทุกผลตรวจ (สร้างใหม่จากไฟล์ได้เสมอ)
  ├── previews/          Preview ที่หน้าต่างแอปเล่นได้ (เก็บ 10 ไฟล์ล่าสุด)
  └── logs/lumaloud.log
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import APP_NAME

INDEX_KEYS = ("id", "path", "name", "size", "mtime", "verdict", "checked_at", "duration", "profile", "profile_name",
              "fails", "warns", "source", "elapsed", "error", "top")


def data_root() -> Path:
    env = os.environ.get("LUMALOUD_HOME")
    if env:
        return Path(os.path.expanduser(env))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME.lower()


def read_json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(p: Path, data: Any) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, p)


def valid_id(rid: str) -> bool:
    return bool(rid) and len(rid) <= 40 and all(c.isalnum() or c in "-_" for c in rid)


class Store:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root) if root else data_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.reports_dir = self.root / "reports"
        self.reports_dir.mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self._index: Optional[List[Dict[str, Any]]] = None

    # ------------------------------------------------------------------ reports
    def _index_file(self) -> Path:
        return self.reports_dir / "index.json"

    def index(self) -> List[Dict[str, Any]]:
        with self.lock:
            if self._index is None:
                data = read_json(self._index_file())
                if not isinstance(data, list):
                    data = self._rebuild()
                self._index = [d for d in data if isinstance(d, dict) and valid_id(str(d.get("id")))]
            return self._index

    def _rebuild(self) -> List[Dict[str, Any]]:
        out = []
        for f in self.reports_dir.glob("*.json"):
            if f.name == "index.json":
                continue
            r = read_json(f)
            if isinstance(r, dict) and r.get("id"):
                out.append(self.summary(r))
        out.sort(key=lambda d: d.get("checked_at") or 0)
        write_json(self._index_file(), out)
        return out

    @staticmethod
    def summary(r: Dict[str, Any]) -> Dict[str, Any]:
        summ = r.get("summary") or []
        top = [s["title"] for s in summ][:4]
        return {
            "id": r["id"], "path": r.get("path"), "name": r.get("name"), "size": r.get("size"), "mtime": r.get("mtime"),
            "verdict": r.get("verdict"), "checked_at": r.get("checked_at"),
            "duration": (r.get("info") or {}).get("duration"), "profile": r.get("profile"),
            "profile_name": r.get("profile_name"),
            "fails": sum(s["count"] for s in summ if s["level"] == "fail"),
            "warns": sum(s["count"] for s in summ if s["level"] == "warn"),
            "source": r.get("source"), "elapsed": r.get("elapsed"), "error": r.get("error"), "top": top,
        }

    def save_report(self, r: Dict[str, Any], keep: int = 1000) -> Dict[str, Any]:
        with self.lock:
            write_json(self.reports_dir / f"{r['id']}.json", r)
            idx = self.index()
            s = self.summary(r)
            idx[:] = [d for d in idx if d["id"] != r["id"]] + [s]
            drop = idx[:-keep] if len(idx) > keep else []
            for d in drop:
                (self.reports_dir / f"{d['id']}.json").unlink(missing_ok=True)
            if drop:
                idx[:] = idx[-keep:]
            write_json(self._index_file(), idx)
            return s

    def load_report(self, rid: str) -> Optional[Dict[str, Any]]:
        if not valid_id(rid):
            return None
        r = read_json(self.reports_dir / f"{rid}.json")
        return r if isinstance(r, dict) else None

    def delete_reports(self, ids: List[str]) -> int:
        with self.lock:
            ids = {i for i in ids if valid_id(i)}
            idx = self.index()
            n = sum(1 for d in idx if d["id"] in ids)
            idx[:] = [d for d in idx if d["id"] not in ids]
            for i in ids:
                (self.reports_dir / f"{i}.json").unlink(missing_ok=True)
            write_json(self._index_file(), idx)
            return n

    def list_reports(self, q: str = "", verdict: str = "", limit: int = 500, offset: int = 0) -> Tuple[List[Dict[str, Any]], int]:
        q = (q or "").strip().lower()
        with self.lock:
            rows = list(reversed(self.index()))
        if verdict:
            rows = [r for r in rows if r.get("verdict") in verdict.split(",")]
        if q:
            rows = [r for r in rows if q in (r.get("name") or "").lower() or q in (r.get("path") or "").lower()]
        return rows[offset:offset + limit], len(rows)

    def checked(self) -> Dict[str, Tuple[Any, Any]]:
        """path -> (size, mtime) ของผลตรวจล่าสุด (ใช้กับ Auto check: ไม่ตรวจไฟล์เดิมซ้ำ)"""
        with self.lock:
            return {d["path"]: (d.get("size"), d.get("mtime")) for d in self.index() if d.get("path")}

    def stats(self) -> Dict[str, int]:
        with self.lock:
            idx = self.index()
            out = {"total": len(idx), "pass": 0, "warn": 0, "fail": 0, "error": 0}
            for d in idx:
                v = d.get("verdict")
                if v in out:
                    out[v] += 1
            return out

    # ------------------------------------------------------------------ folders (Auto check)
    def folders(self) -> List[Dict[str, Any]]:
        data = read_json(self.root / "folders.json")
        return [f for f in data if isinstance(f, dict) and f.get("id") and f.get("path")] if isinstance(data, list) else []

    def save_folders(self, folders: List[Dict[str, Any]]) -> None:
        with self.lock:
            write_json(self.root / "folders.json", folders)

    def add_folder(self, path: str) -> Dict[str, Any]:
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            raise ValueError("ไม่พบโฟลเดอร์นี้")
        with self.lock:
            fs = self.folders()
            for f in fs:
                if os.path.normcase(f["path"]) == os.path.normcase(path):
                    return f
            if len(fs) >= 50:
                raise ValueError("เพิ่มโฟลเดอร์ได้สูงสุด 50 โฟลเดอร์")
            f = {"id": uuid.uuid4().hex[:10], "path": path, "enabled": True, "profile": "", "added_at": time.time()}
            fs.append(f)
            self.save_folders(fs)
            return f

    def update_folder(self, fid: str, d: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            fs = self.folders()
            for f in fs:
                if f["id"] == fid:
                    if "enabled" in d:
                        f["enabled"] = bool(d["enabled"])
                    if "profile" in d:
                        f["profile"] = str(d["profile"] or "")[:60]
                    self.save_folders(fs)
                    return f
        raise KeyError("ไม่พบโฟลเดอร์")

    def remove_folder(self, fid: str) -> None:
        with self.lock:
            fs = self.folders()
            if not any(f["id"] == fid for f in fs):
                raise KeyError("ไม่พบโฟลเดอร์")
            self.save_folders([f for f in fs if f["id"] != fid])

    # ------------------------------------------------------------------ jobs
    def load_jobs(self) -> List[Dict[str, Any]]:
        data = read_json(self.root / "jobs.json")
        return [j for j in data if isinstance(j, dict) and j.get("id")] if isinstance(data, list) else []

    def save_jobs(self, jobs: List[Dict[str, Any]]) -> None:
        try:
            write_json(self.root / "jobs.json", jobs)
        except OSError:
            pass
