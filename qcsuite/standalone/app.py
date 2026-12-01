"""
QC Suite Standalone — launcher (หน้าต่างแอปของ OS ผ่าน pywebview)

  python -m qcsuite.standalone [--browser] [--debug] [--port 8775]
  QCSuiteStandalone --self-test        (ตรวจตัวแอปที่ build แล้ว: ffmpeg / PyAV / QC Format / server)

เปิดได้ทีละหน้าต่างต่อเครื่อง · server ภายในฟังเฉพาะ 127.0.0.1 · ปิดหน้าต่างระหว่างตรวจ = ถามก่อน
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import List, Optional

from . import APP_TITLE

log = logging.getLogger("qcsuite.standalone")
DEFAULT_PORT = 8775


def setup_logging(root: Path, debug: bool) -> None:
    d = root / "logs"
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / "standalone.log", maxBytes=5 * 1024 * 1024, backupCount=3,
                                             encoding="utf-8")
    handlers = [h] + ([logging.StreamHandler()] if (sys.stderr and sys.stderr.isatty()) or debug else [])
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class Bridge:
    """เมธอดที่หน้าเว็บเรียกได้ (window.pywebview.api.*)"""

    def __init__(self):
        self._window = None
        self._allow_close = False

    def pick_files(self) -> List[str]:
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        res = self._window.create_file_dialog(
            kind, allow_multiple=True,
            file_types=("Video (*.mxf;*.mp4;*.mov;*.mkv;*.avi;*.ts)", "All files (*.*)"))
        return list(res or [])

    def pick_folder(self, initial: str = "") -> Optional[str]:
        import webview
        start = initial if initial and os.path.isdir(initial) else str(Path.home())
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        res = self._window.create_file_dialog(kind, directory=start)
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else str(res)

    def reveal(self, path: str) -> bool:
        """เปิดโฟลเดอร์ที่มีไฟล์นี้ใน Finder / Explorer"""
        import subprocess
        p = Path(path)
        if not p.exists():
            return False
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(p)])
        elif os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p.parent)])
        return True

    def quit(self) -> None:
        self._allow_close = True
        threading.Thread(target=self._window.destroy, daemon=True, name="quit").start()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=APP_TITLE)
    ap.add_argument("--browser", action="store_true", help="เปิดใน browser แทนหน้าต่างแอป")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--port", type=int, default=int(os.environ.get("QC_STANDALONE_PORT", DEFAULT_PORT)))
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-out")
    a, _unknown = ap.parse_known_args(argv)
    if a.self_test:
        sys.exit(self_test(a.self_test_out))

    from qcsuite.desktop.app import InstanceLock, app_icon
    from qcsuite.desktop.notify import notify
    from .server import create_app
    from .store import Store

    store = Store()
    setup_logging(store.root, a.debug)
    lock = InstanceLock(store.root / "standalone.lock")
    if not lock.acquire():
        notify(APP_TITLE, "โปรแกรมเปิดอยู่แล้วบนเครื่องนี้")
        sys.exit(1)

    from werkzeug.serving import make_server
    from qcsuite.__main__ import _free_port
    app = create_app(store, notifier=notify)
    chk = app.extensions["standalone"]["checker"]
    port = _free_port(a.port)
    server = make_server("127.0.0.1", port, app, threaded=True)
    url = f"http://127.0.0.1:{port}/"
    threading.Thread(target=server.serve_forever, daemon=True, name="http").start()
    log.info("Standalone: %s · data %s", url, store.root)
    try:
        webview = None
        if not a.browser:
            try:
                import webview  # noqa: F811
            except Exception as e:
                log.warning("ไม่มี pywebview (%s) — เปิดใน browser แทน", e)
        if webview is None:
            webbrowser.open(url)
            print(f"{APP_TITLE}: {url}  (Ctrl+C เพื่อปิด)")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            return
        bridge = Bridge()
        window = webview.create_window(APP_TITLE, url, js_api=bridge, width=1280, height=860, min_size=(960, 640),
                                       text_select=True)
        bridge._window = window

        def on_closing():
            if bridge._allow_close or not chk.busy():
                chk.cancel_all()
                return True

            def ask():
                try:
                    shown = window.evaluate_js("typeof window.qcCloseRequest === 'function'"
                                               f" ? (window.qcCloseRequest({chk.busy()}), true) : false")
                except Exception:
                    shown = False
                if not shown:
                    bridge.quit()
            threading.Thread(target=ask, daemon=True).start()
            return False

        window.events.closing += on_closing

        # ลากไฟล์ / โฟลเดอร์มาวางในหน้าต่าง: pywebview ส่ง path เต็มของไฟล์ที่วางมาให้ (browser ไม่ให้ path)
        def on_drop(e):
            files = (e.get("dataTransfer") or {}).get("files") or []
            paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
            window.evaluate_js(f"window.qcDropPaths && window.qcDropPaths({json.dumps(paths)}, {len(files)})")

        def bind_drop():
            try:
                from webview.dom import DOMEventHandler
                window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)
            except Exception as e:     # pywebview รุ่นเก่า (< 5) ไม่มี DOM API — ใช้ปุ่มเลือกไฟล์แทน
                log.warning("ลากไฟล์มาวางใช้ไม่ได้: %s", e)

        window.events.loaded += bind_drop
        webview.start(debug=a.debug, private_mode=False, storage_path=str(store.root / "webview"), icon=app_icon())
    finally:
        chk.cancel_all()
        server.shutdown()
        lock.release()


def run() -> None:
    code = 0
    try:
        main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        logging.shutdown()
    os._exit(code)


def self_test(out_file: Optional[str] = None) -> int:
    """ตรวจแอปที่ build แล้ว: ffmpeg/ffprobe ในตัว · QC Format ในตัวถูกต้อง · ตรวจคลิปทดสอบได้ครบ · หน้าเว็บโหลดได้
    ใช้โฟลเดอร์ข้อมูลชั่วคราว และไม่ติดต่อเครือข่าย"""
    import shutil
    import subprocess
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="qcsa-selftest-"))
    os.environ["QC_STANDALONE_HOME"] = str(tmp / "home")
    res = {"frozen": bool(getattr(sys, "frozen", False)), "platform": sys.platform}
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            res[name] = fn() or "ok"
        except Exception as e:
            res[name] = f"FAIL: {type(e).__name__}: {e}"
            ok = False

    from qcsuite.engine import binaries
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}

    def ver(path):
        out = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=30, **flags)
        if out.returncode != 0:
            raise RuntimeError(out.stderr[:200])
        return f"{path} :: {out.stdout.splitlines()[0][:80]}"

    check("ffmpeg", lambda: ver(binaries.ffmpeg()))
    check("ffprobe", lambda: ver(binaries.ffprobe()))
    from .store import Store
    store = Store()
    store.set_local_settings({"error_shots_dir": str(tmp / "shots")})     # ไม่เขียนลงโฟลเดอร์วิดีโอของผู้ใช้

    def fmt():
        f = store.qc_format()
        if res["frozen"] and f.get("origin") != "bundle":
            raise RuntimeError(f"QC Format ไม่ได้มาจากตัวแอป ({f.get('origin')})")
        return f"format {f['format_version']} ({f['origin']}) from {f['source']}"

    check("qc_format", fmt)
    clip = tmp / "selftest.mxf"

    def qc():
        subprocess.run([binaries.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=2",
                        "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=2", "-c:v", "mpeg2video", "-c:a", "pcm_s16le",
                        "-f", "mxf", str(clip)], check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **flags)
        from . import checker, qcformat
        f = store.qc_format()
        r = checker.run_pipeline(str(clip), qcformat.effective(f, {}), f["metadata_rules"])
        o = checker.outcome(r)
        return f"{r['qc_mode']} · {o['status']} · {len(o['alerts'])} alerts"

    check("qc_pipeline", qc)

    def server():
        from .server import create_app
        app = create_app(store).test_client()
        st = app.get("/api/state", headers={"X-Requested-With": "QCSuite"}).get_json()
        if st.get("signed_in") or not st.get("format"):
            raise RuntimeError(f"unexpected state: {st}")
        for u in ("/", "/app/standalone.js", "/vendor/phosphor/regular.css", "/css/style.css"):
            r = app.get(u)
            if r.status_code != 200 or not r.data:
                raise RuntimeError(f"{u} -> {r.status_code}")
        return "pages + api ok (not signed in, no network)"

    check("server", server)

    def gui():
        import webview  # noqa: F401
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
