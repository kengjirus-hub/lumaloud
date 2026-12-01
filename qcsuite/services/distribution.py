"""
Distribution — ไฟล์ติดตั้งแอป Standalone สำหรับหน้า /download และปุ่มอัปเดตในแอป Standalone

ที่เก็บไฟล์ = โฟลเดอร์ Snapshot (ค่าเริ่มต้น <Server>/Snapshot หรือ Map Drive / SMB) ตั้งที่ Settings → standalone_dist_dir
แยกโฟลเดอร์ย่อยตามเวอร์ชัน — build.py --publish สร้างให้ (ทุกเวอร์ชันเก็บไว้ ดาวน์โหลดย้อนหลังได้):
  Snapshot/
    4.0.0/
      QCSuite-Standalone-4.0.0-macOS-arm64.dmg
      QCSuite-Standalone-4.0.0-Windows-x64-Setup.exe
      release.json          (ไม่บังคับ) {"built_at": epoch, "notes": "สิ่งที่เปลี่ยน"}
    4.1.0/ …
ไฟล์ที่วางตรงๆ ใน Snapshot/ (แบบเดิม ไม่มีโฟลเดอร์เวอร์ชัน) ยังแสดงด้วย
ภายหลังเปลี่ยนเป็น Google Drive ได้: ทำคลาสที่มีเมธอด list() / open_path() แบบเดียวกับ FolderStore
แล้วเลือกใช้ใน store_for()

แสดงเฉพาะไฟล์ที่ชื่อตรงรูปแบบ (ไฟล์อื่นในโฟลเดอร์ไม่ถูกเปิดเผย):
  QCSuite-Standalone-<เวอร์ชัน>-macOS-<arm64|x64>.dmg
  QCSuite-Standalone-<เวอร์ชัน>-Windows-x64-Setup.exe
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

FILE_RE = re.compile(r"^QCSuite-Standalone-(?P<version>\d+(?:\.\d+){1,3})-(?P<os>macOS|Windows)-(?P<arch>arm64|x64)"
                     r"(?:-Setup)?\.(?P<ext>dmg|exe|pkg|msi|zip)$")
OS_LABEL = {"macOS": "macOS", "Windows": "Windows"}
ARCH_LABEL = {("macOS", "arm64"): "Apple Silicon (M1 ขึ้นไป)", ("macOS", "x64"): "Intel",
              ("Windows", "x64"): "64-bit", ("Windows", "arm64"): "ARM64"}


def version_key(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in str(v).split(".") if x.isdigit())


VERSION_DIR_RE = re.compile(r"^\d+(?:\.\d+){1,3}$")


def read_release(d: Path) -> Dict[str, Any]:
    """release.json ของโฟลเดอร์เวอร์ชัน — อ่านไม่ได้ / ไม่มี = {}"""
    try:
        data = json.loads((d / "release.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: Dict[str, Any] = {}
    if isinstance(data.get("notes"), str):
        out["notes"] = data["notes"][:4000]
    if isinstance(data.get("built_at"), (int, float)):
        out["built_at"] = float(data["built_at"])
    return out


class FolderStore:
    """ไฟล์ติดตั้งใน Snapshot/<เวอร์ชัน>/ (และไฟล์ที่วางตรงๆ ใน Snapshot/) — ไฟล์ต้องอยู่ในโฟลเดอร์ของเวอร์ชันตัวเอง
    คำนวณ SHA-256 ครั้งเดียวต่อไฟล์ (cache ตามขนาด + เวลาแก้ไข)"""

    kind = "folder"
    _sha_cache: Dict[Tuple[str, int, float], str] = {}
    _lock = threading.Lock()

    def __init__(self, root: Path):
        self.root = Path(root)

    def available(self) -> bool:
        return self.root.is_dir()

    def _sha256(self, p: Path, size: int, mtime: float) -> str:
        key = (str(p), size, mtime)
        with self._lock:
            if key in self._sha_cache:
                return self._sha_cache[key]
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        with self._lock:
            self._sha_cache[key] = h.hexdigest()
        return self._sha_cache[key]

    def _candidates(self):
        """(path, release info) ของไฟล์ทั้งหมด — โฟลเดอร์เวอร์ชันมาก่อน (ชื่อซ้ำกับไฟล์ตรงๆ = ใช้ในโฟลเดอร์เวอร์ชัน)"""
        seen = set()
        for d in sorted(self.root.iterdir()):
            if not (VERSION_DIR_RE.match(d.name) and d.is_dir() and not d.is_symlink()):
                continue
            rel = read_release(d)
            for p in sorted(d.iterdir()):
                m = FILE_RE.match(p.name)
                if m and m["version"] == d.name and p.name not in seen:
                    seen.add(p.name)
                    yield p, rel
        for p in sorted(self.root.iterdir()):
            if FILE_RE.match(p.name) and p.name not in seen:
                seen.add(p.name)
                yield p, {}

    def list(self) -> List[Dict[str, Any]]:
        if not self.available():
            return []
        out = []
        for p, rel in self._candidates():
            m = FILE_RE.match(p.name)
            if not self._inside(p):
                continue
            try:
                st = p.stat()
                sha = self._sha256(p, st.st_size, st.st_mtime)
            except OSError:
                continue
            os_, arch = m["os"], m["arch"]
            out.append({"name": p.name, "version": m["version"], "os": os_, "arch": arch, "ext": m["ext"],
                        "os_label": OS_LABEL[os_], "arch_label": ARCH_LABEL.get((os_, arch), arch),
                        "size": st.st_size, "modified": round(rel.get("built_at") or st.st_mtime, 3), "sha256": sha,
                        "notes": rel.get("notes") or None})
        out.sort(key=lambda e: (e["os"], e["arch"], version_key(e["version"])), reverse=True)
        return out

    def open_path(self, name: str) -> Optional[Path]:
        """path ของไฟล์ตามชื่อ — เฉพาะชื่อที่ตรงรูปแบบ และอยู่ในโฟลเดอร์นี้จริง (กัน ../ และ symlink ออกนอกโฟลเดอร์)"""
        m = FILE_RE.match(name or "")
        if not m or not self.available():
            return None
        for p in (self.root / m["version"] / name, self.root / name):
            if self._inside(p):
                return p
        return None

    def _inside(self, p: Path) -> bool:
        """ไฟล์จริงที่อยู่ใน Snapshot/ หรือ Snapshot/<เวอร์ชันของไฟล์>/ (กัน ../ และ symlink ออกนอกโฟลเดอร์)"""
        try:
            if not p.is_file():
                return False
            parent, root = p.resolve().parent, self.root.resolve()
            m = FILE_RE.match(p.name)
            return parent == root or (m is not None and parent == root / m["version"])
        except OSError:
            return False


def store_for(config) -> FolderStore:
    return FolderStore(config.path("standalone_dist_dir"))


def latest_by_platform(items: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{"macOS-arm64": item ใหม่สุด, ...}"""
    out: Dict[str, Dict[str, Any]] = {}
    for e in items:
        k = f"{e['os']}-{e['arch']}"
        if k not in out or version_key(e["version"]) > version_key(out[k]["version"]):
            out[k] = e
    return out


def platform_key(os_name: str, arch: str) -> str:
    os_name = "macOS" if str(os_name).lower() in ("macos", "darwin", "mac") else (
        "Windows" if str(os_name).lower() in ("windows", "win32", "nt") else str(os_name))
    arch = "arm64" if str(arch).lower() in ("arm64", "aarch64") else "x64"
    return f"{os_name}-{arch}"
