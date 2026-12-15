"""
Lumaloud — Desktop app (หน้าต่างของ OS ผ่าน pywebview: macOS WKWebView · Windows Edge WebView2)
  python -m lumaloud [--debug]
  Lumaloud --self-test [--self-test-out ผล.json]      ตรวจตัวแอปที่ build แล้ว (ffmpeg / engine / หน้าจอ)
หน้าจอโหลดจากไฟล์ในตัวแอป (file://) และคุยกับโปรแกรมผ่าน bridge ของ pywebview — ไม่มี HTTP server ไม่เปิด port
เปิดได้ทีละหน้าต่างต่อเครื่อง · ปิดหน้าต่างระหว่างตรวจ = ถามก่อน
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import List, Optional

from . import APP_TITLE, __version__

log = logging.getLogger("lumaloud")
INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def setup_logging(root: Path, debug: bool) -> None:
    d = root / "logs"
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / "lumaloud.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handlers: List[logging.Handler] = [h]
    if debug or (sys.stderr and sys.stderr.isatty()):
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def app_icon() -> Optional[str]:
    p = Path(__file__).resolve().parent / "assets" / ("app_icon.ico" if os.name == "nt" else "app_icon.png")
    return str(p) if p.is_file() else None


class InstanceLock:
    """ล็อกไฟล์แบบ OS (หลุดเองเมื่อโปรเซสจบ — ไม่มีไฟล์ค้าง)"""

    def __init__(self, path: Path):
        self.path = path
        self.f = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            self.f = None
            return False
        return True

    def release(self) -> None:
        if self.f:
            try:
                self.f.close()
            except OSError:
                pass
            self.f = None


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=APP_TITLE)
    ap.add_argument("--debug", action="store_true", help="เปิด DevTools + log ละเอียด")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-out")
    a, _unknown = ap.parse_known_args(argv)          # macOS อาจส่ง -psn_xxx มาตอนเปิดจาก Finder
    if a.self_test:
        sys.exit(self_test(a.self_test_out))

    import webview
    from .api import Api
    from .notify import notify
    from .store import Store
    store = Store()
    setup_logging(store.root, a.debug)
    lock = InstanceLock(store.root / "lumaloud.lock")
    if not lock.acquire():
        notify(APP_TITLE, "โปรแกรมเปิดอยู่แล้วบนเครื่องนี้")
        sys.exit(1)
    api = Api(store, notify)
    log.info("%s %s · data %s", APP_TITLE, __version__, store.root)
    try:
        theme = api._settings.app()["theme"]
        window = webview.create_window(APP_TITLE, INDEX.as_uri(), js_api=api, width=1360, height=880,
                                       min_size=(1000, 660), text_select=True,
                                       background_color="#F4F3EF" if theme == "light" else "#0E0E12")
        api._window = window

        def on_closing():
            # macOS: Cmd+Q / Quit จาก Dock เรียกตัวนี้ด้วย แล้ว Cocoa จบโปรเซสทันที -> หยุดงานที่นี่ก่อนอนุญาตให้ปิด
            busy = api._busy()
            if api._allow_close or not busy:
                api._shutdown()
                return True

            def ask():
                try:
                    shown = window.evaluate_js("typeof window.qcCloseRequest === 'function'"
                                               f" ? (window.qcCloseRequest({int(busy)}), true) : false")
                except Exception:
                    shown = False
                if not shown:
                    api._h_quit()
            threading.Thread(target=ask, daemon=True).start()
            return False

        window.events.closing += on_closing

        # ลากไฟล์ / โฟลเดอร์มาวาง: pywebview ส่ง path เต็มของสิ่งที่วางมาให้
        def on_drop(e):
            files = (e.get("dataTransfer") or {}).get("files") or []
            paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
            window.evaluate_js(f"window.qcDropPaths && window.qcDropPaths({json.dumps(paths)}, {len(files)})")

        def bind_drop():
            try:
                from webview.dom import DOMEventHandler
                window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)
            except Exception as e:
                log.warning("ลากไฟล์มาวางใช้ไม่ได้: %s", e)
        window.events.loaded += bind_drop

        from webview.menu import Menu, MenuAction, MenuSeparator
        js = lambda code: (lambda: window.evaluate_js(code))
        menu = [Menu("ไฟล์", [MenuAction("เพิ่มไฟล์…", js("window.qcMenu && qcMenu('files')")),
                              MenuAction("Add folder (Auto check)…", js("window.qcMenu && qcMenu('folder')")),
                              MenuSeparator(),
                              MenuAction("ตั้งค่า", js("window.qcMenu && qcMenu('settings')"))]),
                Menu("มุมมอง", [MenuAction("ตรวจไฟล์", js("window.qcMenu && qcMenu('home')")),
                                MenuAction("โฟลเดอร์ Auto check", js("window.qcMenu && qcMenu('folders')")),
                                MenuAction("ประวัติ", js("window.qcMenu && qcMenu('history')"))])]
        webview.start(debug=a.debug, private_mode=False, storage_path=str(store.root / "webview"), icon=app_icon(),
                      menu=menu)
    finally:
        api._shutdown()
        lock.release()


def run() -> None:
    """จบโปรเซสทันทีหลัง main() — thread ของ pywebview อาจค้างรอหน้าต่างที่ปิดไปแล้ว"""
    code = 0
    try:
        main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        logging.shutdown()
        for s in (sys.stdout, sys.stderr):
            if s:
                s.flush()
    os._exit(code)


def self_test(out_file: Optional[str] = None) -> int:
    """ตรวจแอปที่ build แล้ว: ffmpeg/ffprobe ในตัว · ตรวจคลิปทดสอบได้ครบ · หน้าจอโหลดได้ (โฟลเดอร์ข้อมูลชั่วคราว)"""
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="lumaloud-selftest-"))
    os.environ["LUMALOUD_HOME"] = str(tmp / "home")
    res = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "platform": sys.platform}
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            res[name] = fn() or "ok"
        except Exception as e:
            res[name] = f"FAIL: {type(e).__name__}: {e}"
            ok = False

    from .engine import binaries
    from .engine.proc import NO_WINDOW

    def ver(path):
        out = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=30, **NO_WINDOW)
        if out.returncode != 0:
            raise RuntimeError(out.stderr[:200])
        return f"{path} :: {out.stdout.splitlines()[0][:80]}"
    check("ffmpeg", lambda: ver(binaries.ffmpeg()))
    check("ffprobe", lambda: ver(binaries.ffprobe()))
    clip = tmp / "selftest.mxf"

    def analyze_clip():
        subprocess.run([binaries.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=3",
                        "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=3", "-c:v", "mpeg2video", "-c:a", "pcm_s16le",
                        "-f", "mxf", str(clip)], check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                       **NO_WINDOW)
        from .engine.analyze import analyze
        from .engine.compat import supported
        from .settings import PROFILE_DEFAULTS
        r = analyze(str(clip), dict(PROFILE_DEFAULTS))
        p = r["audio"]["programs"][0]
        return (f"{len(r['findings'])} events · I={p['integrated']} TP={p['true_peak']} · "
                f"compat={','.join(supported(r['compat'])) or '-'} · {r['elapsed']} s")
    check("analyze", analyze_clip)

    def ui():
        from .api import Api
        from .store import Store
        api = Api(Store(), notifier=None, start=False)
        st = api.call("state")
        if not st["ok"] or not st["data"]["settings"]:
            raise RuntimeError(f"state ไม่ถูกต้อง: {st}")
        static = INDEX.parent
        for f in ("index.html", "app.js", "app.css", "vendor/phosphor/regular.css", "vendor/fonts/fonts.css",
                  "vendor/fonts/anuphan-thai.woff2"):
            if not (static / f).is_file():
                raise RuntimeError(f"ไม่พบ {f} ในตัวแอป")
        api._shutdown()
        return "ui files + bridge ok"
    check("ui", ui)

    def gui():
        import webview  # noqa: F401
        if not app_icon():
            raise RuntimeError("ไม่พบไอคอนของหน้าต่าง (lumaloud/assets)")
        return "pywebview import ok"
    check("webview", gui)
    res["ok"] = ok
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if sys.stdout:
        print(text)
    if out_file:
        Path(out_file).write_text(text, encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1
