"""
ช่องทางเดียวระหว่างหน้าจอกับโปรแกรม — หน้าจอในหน้าต่างแอปเรียก window.pywebview.api.call(method, args)
ไม่มี HTTP server / ไม่เปิด port ใดๆ / ไม่มีโหมด browser · ไฟล์สื่อ (Preview / ภาพนิ่ง) ส่งเป็น file:// ของไฟล์ในเครื่อง

attribute ที่ขึ้นต้นด้วย _ ไม่ถูกส่งให้หน้าจอ (pywebview ไม่ expose)
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import APP_TITLE, __version__, export
from .engine import binaries, compat
from .jobs import Queue
from .media import Media, audio_options
from .notify import notify as os_notify
from .settings import Settings, default_clip_dir
from .store import Store
from .watcher import Watcher, expand

log = logging.getLogger(__name__)
REPORT_SUFFIX = "lumaloud"           # <ชื่อไฟล์>.lumaloud.html / .csv / .json
MEDIA_TYPES = ("Media (*.mxf;*.mov;*.mp4;*.m4v;*.mkv;*.avi;*.ts;*.m2ts;*.mts;*.mpg;*.mpeg;*.webm;*.wav;*.aif;*.aiff;"
               "*.mp3;*.m4a;*.aac;*.flac)", "All files (*.*)")


class ApiError(Exception):
    """ข้อความที่แสดงให้ผู้ใช้เห็นตรงๆ"""


def reveal(path: str) -> bool:
    """เปิด Finder / Explorer ที่ไฟล์นี้"""
    p = Path(path)
    if not p.exists():
        return False
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)])
    elif os.name == "nt":
        subprocess.Popen(["explorer", "/select,", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p if p.is_dir() else p.parent)])
    return True


def open_path(path: str) -> bool:
    p = Path(path)
    if not p.exists():
        return False
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    elif os.name == "nt":
        os.startfile(str(p))  # noqa: S606 — ไฟล์ที่แอปสร้างเอง / ผู้ใช้เลือก
    else:
        subprocess.Popen(["xdg-open", str(p)])
    return True


class Api:
    def __init__(self, store: Optional[Store] = None, notifier: Optional[Callable[[str, str], None]] = os_notify,
                 start: bool = True):
        self._store = store or Store()
        self._settings = Settings(self._store.root / "settings.json")
        self._notifier = notifier
        self._media = Media(self._store.root / "previews")
        self._queue = Queue(self._store, self._settings, self._on_finish, self._on_idle)
        self._watcher = Watcher(self._store, self._settings, self._queue)
        self._settings.listeners.append(self._queue.ensure_workers)
        self._settings.listeners.append(self._watcher.poke)
        self._window = None
        self._allow_close = False
        self._handlers: Dict[str, Callable[..., Any]] = {
            name[3:]: getattr(self, name) for name in dir(self) if name.startswith("_h_")}
        if start:
            self._watcher.start()

    # ================================================================== ทางเข้าเดียวของหน้าจอ
    def call(self, method: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        fn = self._handlers.get(str(method))
        if fn is None:
            return {"ok": False, "error": f"ไม่รู้จักคำสั่ง {method}"}
        try:
            return {"ok": True, "data": fn(**(args or {}))}
        except ApiError as e:
            return {"ok": False, "error": str(e)}
        except (KeyError, ValueError, FileNotFoundError) as e:
            return {"ok": False, "error": str(e).strip("'\"")}
        except Exception as e:      # บั๊กที่ไม่คาดคิด: แจ้งหน้าจอ + log ไว้ดูภายหลัง
            log.exception("api %s", method)
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    # ================================================================== ระบบ
    def _clip_dir(self) -> Path:
        d = self._settings.app()["clip_dir"]
        return Path(d) if d else default_clip_dir()

    def _on_finish(self, job: Dict[str, Any], report: Optional[Dict[str, Any]]) -> None:
        app = self._settings.app()
        if report is not None and app["auto_report"] != "none":
            try:
                body, _mime, ext = export.render(report, app["auto_report"])
                stem = os.path.splitext(job["name"])[0]
                folder = Path(job["path"]).parent if app["auto_report_place"] == "beside" else self._clip_dir()
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{stem}.{REPORT_SUFFIX}.{ext}").write_text(body, encoding="utf-8")
            except OSError as e:
                log.warning("บันทึกรายงานอัตโนมัติไม่ได้: %s", e)
        mode = app["notify_on"]
        if mode == "none" or not self._notifier:
            return
        err = job.get("status") == "error"
        if mode == "all" or err or (mode == "events" and job.get("events")):
            if err:
                self._notifier(f"วิเคราะห์ไม่สำเร็จ · {job['name']}", job.get("error") or "")
                return
            titles = [s["title"] for s in (report or {}).get("summary") or []][:3]
            parts = [" · ".join(titles) if titles else "ไม่พบจุดที่ต้องดู"]
            ok = job.get("compat") or []
            parts.append(f"รองรับ: {', '.join(ok)}" if ok else "ยังไม่รองรับระบบใดในรายการ")
            self._notifier(f"วิเคราะห์เสร็จ · {job['name']}", "\n".join(parts))

    def _on_idle(self, n: int) -> None:
        if n > 1 and self._settings.app()["notify_batch_done"] and self._notifier:
            self._notifier(APP_TITLE, f"วิเคราะห์ครบแล้ว {n} ไฟล์")

    def _busy(self) -> int:
        return self._queue.busy()

    def _shutdown(self) -> None:
        self._watcher.stop()
        self._queue.stop()
        self._media.cancel_all()

    # ================================================================== หน้าต่าง (dialog ของ OS)
    def _dialog(self, kind: str, **kw):
        if self._window is None:
            raise ApiError("ใช้ได้ในหน้าต่างแอปเท่านั้น")
        import webview
        res = self._window.create_file_dialog(getattr(webview.FileDialog, kind), **kw)
        if not res:
            return None
        return list(res) if kw.get("allow_multiple") else (res[0] if isinstance(res, (list, tuple)) else str(res))

    def _h_pick_files(self) -> List[str]:
        return self._dialog("OPEN", allow_multiple=True, file_types=MEDIA_TYPES) or []

    def _h_pick_folder(self, initial: str = "") -> Optional[str]:
        start = initial if initial and os.path.isdir(initial) else str(Path.home())
        return self._dialog("FOLDER", directory=start)

    def _h_reveal(self, path: str) -> bool:
        return reveal(path)

    def _h_quit(self) -> None:
        # ห้าม destroy ใน thread ของ js_api โดยตรง (รอ main thread -> ค้าง) -> สั่งจาก daemon thread
        self._allow_close = True
        if self._window is not None:
            threading.Thread(target=self._window.destroy, daemon=True, name="quit").start()

    # ================================================================== state / คิว
    def _h_state(self) -> Dict[str, Any]:
        return {"app": {"title": APP_TITLE, "version": __version__, "platform": sys.platform,
                        "data": str(self._store.root), "ffmpeg": binaries.ffmpeg()},
                "settings": self._settings.public()}

    def _h_poll(self, v: int = -1) -> Dict[str, Any]:
        """สถานะที่หน้าจอใช้ (เรียกถี่) — ส่งรายการงานเฉพาะเมื่อมีการเปลี่ยนแปลง"""
        ver = self._queue.version
        out = {"v": ver, "paused": self._queue.paused, "busy": self._queue.busy(), "stats": self._store.stats(),
               "workers": self._queue.n_workers()}
        if v != ver:
            out["jobs"] = self._queue.list()
        return out

    def _h_add(self, paths: List[str], profile: Optional[str] = None) -> Dict[str, Any]:
        """Drag & drop / เลือกไฟล์: ตรวจไฟล์ หรือทุกไฟล์ในโฟลเดอร์ ครั้งเดียว (ไม่เฝ้าโฟลเดอร์)"""
        ok, bad = expand([str(p) for p in (paths or []) if p][:5000], self._settings.app())
        if not ok:
            raise ApiError("ไม่พบไฟล์ภาพ/เสียงที่วิเคราะห์ได้ (ดูนามสกุลที่รองรับใน ตั้งค่า › Auto check)")
        jobs = self._queue.add(ok, "drop", None, profile or None)
        return {"added": len(jobs), "skipped": len(ok) - len(jobs), "rejected": bad}

    def _h_job_cancel(self, id: str) -> bool:
        return self._queue.cancel(id)

    def _h_job_retry(self, id: str) -> Dict[str, Any]:
        j = self._queue.retry(id)
        if not j:
            raise ApiError("ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย / ลบ) หรืออยู่ในคิวแล้ว")
        return j

    def _h_job_remove(self, id: str) -> bool:
        return self._queue.remove(id)

    def _h_queue_clear(self) -> int:
        return self._queue.clear_finished()

    def _h_queue_cancel_all(self) -> int:
        return self._queue.cancel_all()

    def _h_queue_pause(self, paused: bool) -> bool:
        self._queue.set_paused(bool(paused))
        return self._queue.paused

    # ================================================================== Auto check (Add folder)
    def _h_folders(self) -> List[Dict[str, Any]]:
        st = self._watcher.status()
        profiles = {p["id"]: p["name"] for p in self._settings.public()["profiles"]}
        out = []
        for f in self._store.folders():
            s = st.get(f["id"], {})
            out.append({"id": f["id"], "path": f["path"], "enabled": f.get("enabled", True),
                        "profile": f.get("profile") or "", "profile_name": profiles.get(f.get("profile") or ""),
                        "added_at": f.get("added_at"), "online": s.get("online"), "files": s.get("files"),
                        "waiting": s.get("waiting"), "last_scan": s.get("last_scan"), "error": s.get("error")})
        return out

    def _h_folder_add(self, path: Optional[str] = None) -> Dict[str, Any]:
        """Add folder = เปิด Auto check · ไม่ส่ง path = เปิดหน้าต่างเลือกโฟลเดอร์"""
        if not path:
            path = self._h_pick_folder()
            if not path:
                return {"folder": None, "folders": self._h_folders()}
        f = self._store.add_folder(str(path))
        self._watcher.on_added(f)
        return {"folder": f, "folders": self._h_folders()}

    def _h_folder_update(self, id: str, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        self._store.update_folder(id, data or {})
        self._watcher.poke()
        return self._h_folders()

    def _h_folder_remove(self, id: str) -> List[Dict[str, Any]]:
        self._store.remove_folder(id)
        return self._h_folders()

    def _h_folder_scan(self, id: str) -> Dict[str, Any]:
        n = self._watcher.scan(only=id)
        return {"added": n, "folders": self._h_folders()}

    # ================================================================== ผลวิเคราะห์
    def _load(self, id: str) -> Dict[str, Any]:
        r = self._store.load_report(id)
        if not r:
            raise ApiError("ไม่พบผลวิเคราะห์")
        if r.get("compat") is None:          # รายงานเวอร์ชันเก่า: คำนวณจากค่าที่วัดไว้
            r["compat"] = [] if r.get("error") else compat.evaluate(r)
        return r

    def _h_reports(self, q: str = "", kind: str = "", limit: int = 300, offset: int = 0) -> Dict[str, Any]:
        rows, total = self._store.list_reports(q, kind, min(2000, int(limit)), int(offset))
        return {"reports": rows, "total": total, "stats": self._store.stats()}

    def _h_report(self, id: str) -> Dict[str, Any]:
        r = self._load(id)
        r["source_ok"] = bool(r.get("path") and os.path.isfile(r["path"]))
        return r

    def _h_meter(self, id: str) -> Optional[Dict[str, Any]]:
        """ค่า Loudness meter ทุก 100 ms ของทุกแทร็กเสียง (None = รายงานรุ่นเก่า ใช้กราฟแทน)"""
        return self._store.load_meter(id)

    def _h_reports_delete(self, ids: List[str]) -> int:
        return self._store.delete_reports([str(i) for i in ids or []])

    def _h_report_recheck(self, id: str, profile: Optional[str] = None) -> int:
        r = self._load(id)
        if not r.get("path") or not os.path.isfile(r["path"]):
            raise ApiError("ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย / ลบ)")
        return len(self._queue.add([r["path"]], "drop", None, profile or None))

    def _h_report_export(self, id: str, fmt: str = "html") -> Optional[str]:
        """Export รายงาน: เลือกที่บันทึก -> เขียนไฟล์ -> เปิด (HTML) / แสดงใน Finder"""
        r = self._load(id)
        text, _mime, ext = export.render(r, fmt)
        name = f"{os.path.splitext(r.get('name') or 'report')[0]}.{REPORT_SUFFIX}.{ext}"
        dest = self._dialog("SAVE", directory=str(Path.home() / "Desktop"), save_filename=name)
        if not dest:
            return None
        Path(dest).write_text(text, encoding="utf-8")
        (open_path if ext == "html" else reveal)(dest)
        return dest

    # ================================================================== สื่อ (file:// ของไฟล์ในเครื่อง)
    def _h_preview(self, id: str, start: bool = False) -> Dict[str, Any]:
        r = self._load(id)
        if start:
            return self._media.start_preview(r["path"], r.get("mtime"))
        return self._media.preview_status(r["path"], r.get("mtime"))

    def _h_preview_channel(self, id: str, ch: int) -> str:
        r = self._load(id)
        try:
            return self._media.channel_variant(r["path"], r.get("mtime"), int(ch))
        except RuntimeError as e:
            raise ApiError(f"เตรียมเสียงไม่สำเร็จ: {e}")

    def _h_channels(self, id: str) -> List[Dict[str, Any]]:
        r = self._load(id)
        return [{"ch": o["ch"], "label": o["label"]} for o in audio_options(r.get("info") or {})]

    def _h_thumb(self, id: str, t: float) -> Optional[str]:
        r = self._load(id)
        if not (r.get("info") or {}).get("video"):
            return None
        try:
            return self._media.thumbnail(r["path"], r.get("mtime"), float(t)).as_uri()
        except (FileNotFoundError, RuntimeError, OSError):
            return None

    def _h_clip(self, id: str, start: float, end: Optional[float] = None, label: str = "clip") -> str:
        r = self._load(id)
        a = self._settings.app()
        s = float(start or 0) - float(a["clip_pre_roll"])
        e = float(end if end is not None else start or 0) + float(a["clip_post_roll"])
        try:
            p = self._media.export_clip(r["path"], s, min(e, s + 600), self._clip_dir(), str(label), int(a["clip_height"]))
        except RuntimeError as err:
            raise ApiError(f"Export ไม่สำเร็จ: {err}")
        reveal(str(p))
        return str(p)

    # ================================================================== ตั้งค่า
    def _h_settings(self) -> Dict[str, Any]:
        return self._settings.public()

    def _h_settings_profile(self, values: Dict[str, Any], id: Optional[str] = None) -> Dict[str, Any]:
        errors = self._settings.update_profile(values or {}, id)
        return {"errors": errors, "settings": self._settings.public()}

    def _h_settings_app(self, values: Dict[str, Any]) -> Dict[str, Any]:
        errors = self._settings.update_app(values or {})
        return {"errors": errors, "settings": self._settings.public()}

    def _h_settings_app_reset(self) -> Dict[str, Any]:
        self._settings.reset_app()
        return self._settings.public()

    def _h_profile_create(self, name: str, copy_from: Optional[str] = None) -> Dict[str, Any]:
        self._settings.create_profile(name, copy_from)
        return self._settings.public()

    def _h_profile_activate(self, id: str) -> Dict[str, Any]:
        self._settings.activate(id)
        return self._settings.public()

    def _h_profile_rename(self, id: str, name: str) -> Dict[str, Any]:
        self._settings.rename_profile(id, name)
        return self._settings.public()

    def _h_profile_reset(self, id: str) -> Dict[str, Any]:
        self._settings.reset_profile(id)
        return self._settings.public()

    def _h_profile_delete(self, id: str) -> Dict[str, Any]:
        self._settings.delete_profile(id)
        return self._settings.public()

    def _h_profile_export(self, id: str) -> Optional[str]:
        data = self._settings.export_profile(id)
        dest = self._dialog("SAVE", directory=str(Path.home() / "Desktop"),
                            save_filename=f"{data['name']}.lumaloud-profile.json")
        if not dest:
            return None
        Path(dest).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        reveal(dest)
        return dest

    def _h_profile_import(self, data: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Import Profile: ไม่ส่ง data = เปิดหน้าต่างเลือกไฟล์ .json"""
        if data is None:
            p = self._dialog("OPEN", file_types=("Lumaloud Profile (*.json)", "All files (*.*)"))
            if not p:
                return None
            if Path(p).stat().st_size > 2 * 1024 * 1024:
                raise ApiError("ไฟล์ใหญ่เกินไป")
            try:
                data = json.loads(Path(p).read_text(encoding="utf-8"))
            except ValueError:
                raise ApiError("ไฟล์นี้ไม่ใช่ JSON")
        self._settings.import_profile(data)
        return self._settings.public()
