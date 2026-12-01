"""
Maintenance — ล้างไฟล์ Cache / ไฟล์ชั่วคราว (หน้า Settings → ระบบ / Cache, Administrator)

หมวด (สร้างใหม่ได้ ไม่ใช่ข้อมูลหลัก — ไฟล์วิดีโอและรายงานไม่ถูกแตะ):
  orphan_shots  Error Shot ที่ไม่มีรายงานอ้างถึงแล้ว
  all_shots     Error Shot ทั้งหมด (ตัดใหม่ได้จากหน้า Monitoring — รายงานจะถูกล้างรายการคลิปออก)
  replaced      ไฟล์รุ่นเก่าใน failed/_replaced/ (เก็บไว้ตอน Update ด้วยไฟล์ใหม่)
  temp          ไฟล์ *.tmp ที่ค้างจากการบันทึกไม่สำเร็จ
  finished_jobs งานที่เสร็จแล้วในคิว (หน่วยความจำ — รายงานยังอยู่)
  logs          System Log ในหน่วยความจำ
  pycache       __pycache__ ของโปรแกรม (Python สร้างใหม่เองอัตโนมัติ)
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set, Tuple

from qcsuite.engine.error_shots import _safe

CATEGORIES = [
    ("orphan_shots", "Error Shot ที่ไม่มีรายงานอ้างถึง", "คลิปที่รายงานถูกลบไปแล้ว — ไม่มีใครเปิดดูได้", False),
    ("all_shots", "Error Shot ทั้งหมด", "ลบคลิปทุกไฟล์ — กด \"ตัดใหม่\" ที่หน้า Monitoring เพื่อสร้างใหม่ได้", True),
    ("replaced", "ไฟล์รุ่นเก่า (failed/_replaced)", "วิดีโอรุ่นเก่าที่ถูกแทนด้วยไฟล์แก้ไขตอน Update — ลบแล้วกู้คืนไม่ได้", True),
    ("previews", "Preview ทั้งไฟล์", "สำเนาเบาสำหรับดูทั้งไฟล์ในหน้า Monitoring (และเสียงทีละ channel) — สร้างใหม่อัตโนมัติเมื่อเปิดดู", False),
    ("temp", "ไฟล์ชั่วคราว (*.tmp)", "ไฟล์ที่ค้างจากการบันทึกไม่สำเร็จ และไฟล์อัปโหลดที่ค้างไม่ครบ", False),
    ("finished_jobs", "งานที่เสร็จแล้วในคิว", "ล้างรายการในหน่วยความจำ — รายงานและผลยังอยู่ครบ", False),
    ("logs", "System Log ในหน่วยความจำ", "ล้าง Log ที่แสดงในหน้า Logs (ไม่กระทบรายงาน)", False),
    ("pycache", "Python cache (__pycache__)", "ไฟล์ compile ของโปรแกรม — สร้างใหม่อัตโนมัติ", False),
]
KEYS = [c[0] for c in CATEGORIES]
RECENT_SEC = 120          # ไม่แตะไฟล์ที่เพิ่งสร้าง (อาจกำลังเขียนอยู่)


def _size(paths: Iterable[Path]) -> Tuple[int, int]:
    n = b = 0
    for p in paths:
        try:
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file():
                        n += 1
                        b += f.stat().st_size
            elif p.is_file():
                n += 1
                b += p.stat().st_size
        except OSError:
            pass
    return n, b


def _rm(p: Path) -> None:
    if p.is_dir():
        shutil.rmtree(p, ignore_errors=True)
    else:
        try:
            p.unlink()
        except OSError:
            pass


class Maintenance:
    def __init__(self, manager, root: Path):
        self.m = manager
        self.root = Path(root)

    # ------------------------------------------------------------------ discovery
    def _reports(self) -> List[Path]:
        out = Path(self.m.output_dir)
        return sorted(out.glob("*_qc_report.json")) if out.is_dir() else []

    def _referenced_shots(self) -> Set[str]:
        refs: Set[str] = set()
        for rp in self._reports():
            try:
                rep = json.loads(rp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for s in (rep.get("error_shots") or {}).get("shots", []):
                if s.get("file"):
                    refs.add(os.path.normpath(s["file"]))
        return refs

    def _busy_shot_dirs(self) -> Set[str]:
        with self.m.lock:
            return {_safe(os.path.splitext(j["filename"])[0]) for j in self.m.jobs.values() if j["status"] in self.m.ACTIVE}

    def _shot_files(self) -> List[Path]:
        d = Path(self.m.error_shots_dir)
        if not d.is_dir():
            return []
        busy, now = self._busy_shot_dirs(), time.time()
        out = []
        for f in d.rglob("*"):
            if not f.is_file() or f.name.startswith("."):
                continue
            rel = f.relative_to(d)
            if rel.parts and rel.parts[0] in busy:
                continue
            try:
                if now - f.stat().st_mtime < RECENT_SEC:
                    continue
            except OSError:
                continue
            out.append(f)
        return out

    def _targets(self, key: str) -> List[Path]:
        if key == "all_shots":
            return self._shot_files()
        if key == "orphan_shots":
            refs, base = self._referenced_shots(), Path(self.m.error_shots_dir)
            return [f for f in self._shot_files() if os.path.normpath(str(f.relative_to(base))) not in refs]
        if key == "replaced":
            d = Path(self.m.failed_dir) / "_replaced"
            return [d] if d.is_dir() and any(d.iterdir()) else []
        if key == "temp":
            now, out = time.time(), []
            for d in {Path(self.m.output_dir), Path(self.m.error_shots_dir), self.root / "data" / "state",
                      self.root / "config"}:
                if d.is_dir():
                    out += [f for f in d.rglob("*.tmp") if f.is_file() and now - f.stat().st_mtime > RECENT_SEC]
            inp = Path(self.m.input_dir)      # อัปโหลดที่ค้าง (เซิร์ฟเวอร์ดับ / ปิดเบราว์เซอร์กลางทาง) — ไม่มีการเขียนเกิน 2 นาที
            if inp.is_dir():
                out += [f for f in inp.glob(".upload-*.part") if f.is_file() and now - f.stat().st_mtime > RECENT_SEC]
            return out
        if key == "previews":
            d, now = self.root / "data" / "previews", time.time()
            return [p for p in d.iterdir() if p.is_dir() and now - p.stat().st_mtime > RECENT_SEC] if d.is_dir() else []
        if key == "pycache":
            return [p for sub in ("qcsuite", "tests", "tools") for p in (self.root / sub).rglob("__pycache__")
                    if p.is_dir()] if self.root.is_dir() else []
        return []

    # ------------------------------------------------------------------ API
    def scan(self) -> List[Dict[str, Any]]:
        out = []
        for key, label, desc, danger in CATEGORIES:
            if key == "finished_jobs":
                with self.m.lock:
                    n = sum(1 for j in self.m.jobs.values() if j["status"] in self.m.FINISHED)
                b = 0
            elif key == "logs":
                with self.m.lock:
                    n = len(self.m.logs)
                b = 0
            else:
                n, b = _size(self._targets(key))
            out.append({"key": key, "label": label, "description": desc, "danger": danger,
                        "count": n, "bytes": b, "memory": key in ("finished_jobs", "logs")})
        return out

    def clear(self, keys: List[str]) -> Dict[str, Any]:
        bad = [k for k in keys if k not in KEYS]
        if bad:
            raise ValueError(f"ไม่รู้จักหมวด: {', '.join(bad)}")
        done: Dict[str, Dict[str, int]] = {}
        for key in keys:
            if key == "finished_jobs":
                done[key] = {"count": self.m.clear_finished(), "bytes": 0}
                continue
            if key == "logs":
                with self.m.lock:
                    n = len(self.m.logs)
                    self.m.logs = []
                done[key] = {"count": n, "bytes": 0}
                continue
            targets = self._targets(key)
            n, b = _size(targets)
            for p in targets:
                _rm(p)
            if key in ("all_shots", "orphan_shots"):
                self._prune_empty(Path(self.m.error_shots_dir))
            if key == "all_shots":
                self._forget_shots_in_reports()
            done[key] = {"count": n, "bytes": b}
        return {"cleared": done, "freed_bytes": sum(v["bytes"] for v in done.values()), "scan": self.scan()}

    @staticmethod
    def _prune_empty(d: Path) -> None:
        if not d.is_dir():
            return
        for sub in sorted((p for p in d.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
            try:
                sub.rmdir()
            except OSError:
                pass

    def _forget_shots_in_reports(self) -> None:
        """รายงานที่คลิปถูกลบ -> ลบรายการ error_shots ออก (UI จะแสดงปุ่ม "ตัดใหม่" แทนคลิปเสีย)"""
        base = Path(self.m.error_shots_dir)
        for rp in self._reports():
            try:
                rep = json.loads(rp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            shots = (rep.get("error_shots") or {}).get("shots")
            if shots and not any(s.get("file") and (base / s["file"]).exists() for s in shots):
                rep.pop("error_shots", None)
                tmp = rp.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(rep, indent=4, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, rp)
