"""
Desktop App launcher — ระบบ QC เดิม (Flask) ในหน้าต่างแอปของ OS (pywebview: WKWebView / Edge WebView2)

  python -m qcsuite.desktop [--browser] [--debug] [--port 8765]

- บทบาท = desktop เสมอ (ใช้บัญชี / ค่ากลางจาก Web App · ตรวจ Offline + Online Folder)
- ข้อมูลอยู่ในโฟลเดอร์ผู้ใช้: macOS ~/Library/Application Support/QCSuite · Windows %APPDATA%\\QCSuite
  (ตั้ง QC_HOME เพื่อใช้ที่อื่น)
- เปิดได้ทีละ 1 หน้าต่างต่อเครื่อง (กันสองโปรเซสตรวจไฟล์ / เขียน state ชนกัน)
- เซิร์ฟเวอร์ภายในฟังเฉพาะ 127.0.0.1
- ปิดหน้าต่างระหว่างมีงาน / Auto เปิดอยู่ -> ถามก่อน (ย่อหน้าต่าง = ทำงานต่อ)
- งานไม่ผ่าน / ตรวจไม่สำเร็จ -> แจ้งเตือนของ OS
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

log = logging.getLogger("qcsuite.desktop")
APP_TITLE = "Broadcast QC Suite"
DEFAULT_PORT = 8765


# ---------------------------------------------------------------------- data root
def prepare_root() -> Path:
    """QC_HOME (ถ้าตั้ง) หรือโฟลเดอร์ข้อมูลผู้ใช้ + คัดลอก config/*.yaml ตั้งต้นครั้งแรก"""
    from qcsuite.settings.config import PROJECT_ROOT, user_data_dir
    os.environ["QC_ROLE"] = "desktop"
    root = Path(os.path.expanduser(os.environ.get("QC_HOME") or user_data_dir()))
    src = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) / "config"
    (root / "config").mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        for f in src.glob("*.yaml"):
            if not (root / "config" / f.name).exists():
                shutil.copy2(f, root / "config" / f.name)
    os.environ["QC_HOME"] = str(root)
    return root


def setup_logging(root: Path, debug: bool) -> None:
    d = root / "data" / "state"
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / "desktop.log", maxBytes=5 * 1024 * 1024, backupCount=3,
                                             encoding="utf-8")
    handlers = [h] + ([logging.StreamHandler()] if sys.stderr and sys.stderr.isatty() or debug else [])
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def app_icon() -> Optional[str]:
    """ไอคอนของหน้าต่าง / Dock / แถบงาน (แอปที่ build แล้วมีไอคอนในตัวอยู่แล้ว ตัวนี้ทำให้รันจาก source มีไอคอนด้วย)
    macOS ใช้ PNG · Windows ใช้ ICO"""
    assets = Path(__file__).resolve().parent / "assets"
    p = assets / ("app_icon.ico" if os.name == "nt" else "app_icon.png")
    return str(p) if p.is_file() else None


# ---------------------------------------------------------------------- single instance
class InstanceLock:
    """ล็อกไฟล์แบบ OS (หลุดเองเมื่อโปรเซสตาย — ไม่มีไฟล์ค้าง)"""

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


# ---------------------------------------------------------------------- JS bridge (window.pywebview.api)
class Bridge:
    """เมธอดที่หน้าเว็บเรียกได้ — attribute ที่ขึ้นต้นด้วย _ ไม่ถูกส่งให้ JS"""

    def __init__(self, root: Path):
        self._root = root
        self._window = None
        self._allow_close = False
        self._tray = None

    def pick_folder(self, initial: str = "", title: str = "") -> Optional[str]:
        import webview
        start = initial or ""
        if start and not os.path.isabs(start):
            start = str(self._root / start)
        if not os.path.isdir(start):
            start = str(Path.home())
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
        if kind is None:
            kind = webview.FOLDER_DIALOG
        res = self._window.create_file_dialog(kind, directory=start)
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else str(res)

    def minimize(self) -> None:
        """ทำงานต่อเบื้องหลัง: Windows + tray = ซ่อนไปที่ถาด · อื่นๆ = ย่อหน้าต่าง"""
        if self._tray is not None:
            self._window.hide()
            from qcsuite.desktop.notify import notify
            notify(APP_TITLE, "ยังทำงานอยู่ — เปิดหน้าต่างได้จากไอคอนที่ถาดระบบ")
        else:
            self._window.minimize()

    def show(self) -> None:
        self._window.show()
        self._window.restore()

    def quit(self) -> None:
        # ห้าม destroy ใน thread ของ js_api โดยตรง: destroy รอ main thread ที่กำลังปิด -> thread ค้าง (non-daemon)
        #   และโปรเซสไม่ยอมจบ -> สั่งจาก daemon thread แล้วคืนค่าทันที
        self._allow_close = True
        threading.Thread(target=self._window.destroy, daemon=True, name="quit").start()

    # ---- ตั้งค่าของเครื่อง (ต่อบัญชีผู้ใช้ของ OS)
    def app_info(self) -> dict:
        from qcsuite import __version__
        from qcsuite.desktop import autostart
        return {"version": __version__, "platform": sys.platform, "frozen": bool(getattr(sys, "frozen", False)),
                "tray": self._tray is not None, "autostart": autostart.is_enabled()}

    def set_autostart(self, on: bool) -> bool:
        from qcsuite.desktop import autostart
        try:
            return autostart.set_enabled(bool(on))
        except Exception as e:
            log.error("ตั้งค่าเปิดอัตโนมัติไม่ได้: %s", e)
            return autostart.is_enabled()


# ---------------------------------------------------------------------- shutdown
_stopped = threading.Event()


def graceful_stop(svc, timeout: float = 8.0) -> None:
    """หยุด Loop / sync · ยกเลิกงานที่ค้าง · คืน claim บน NAS ให้เครื่องอื่นตรวจต่อได้ทันที (เรียกซ้ำได้ ทำครั้งเดียว)"""
    if _stopped.is_set():
        return
    _stopped.set()
    try:
        svc.loop.stop()
        if svc.sync is not None:
            svc.sync.stop()
        m = svc.manager
        n = m.cancel_all()
        t0 = time.time()
        while n and time.time() - t0 < timeout:
            with m.lock:
                if not any(j["status"] in m.ACTIVE for j in m.jobs.values()):
                    break
            time.sleep(0.2)
        released = m.claims.release_all()
        log.info("ปิดโปรแกรม: ยกเลิก %d งาน · คืน claim %d ไฟล์", n, released)
    except Exception as e:
        log.error("graceful stop: %s", e)


def busy_state(svc):
    m = svc.manager
    with m.lock:
        active = sum(1 for j in m.jobs.values() if j["status"] in m.ACTIVE)
    return active, bool(svc.loop.is_running)


# ---------------------------------------------------------------------- main
def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=f"{APP_TITLE} — Desktop App")
    ap.add_argument("--browser", action="store_true", help="เปิดใน browser แทนหน้าต่างแอป")
    ap.add_argument("--debug", action="store_true", help="เปิด DevTools + log ละเอียด")
    ap.add_argument("--port", type=int, default=int(os.environ.get("QC_DESKTOP_PORT", DEFAULT_PORT)))
    ap.add_argument("--minimized", action="store_true", help="เปิดแบบย่อหน้าต่าง (ใช้ตอนเปิดอัตโนมัติเมื่อเข้าเครื่อง)")
    ap.add_argument("--self-test", action="store_true", help="ตรวจว่าแอปที่ติดตั้งทำงานได้ (ffmpeg / PyAV / server) แล้วออก")
    ap.add_argument("--self-test-out", help="เขียนผล self-test (JSON) ลงไฟล์นี้ด้วย — Windows แอปแบบหน้าต่างไม่มี stdout")
    a, _unknown = ap.parse_known_args(argv)     # macOS อาจส่ง -psn_xxx มาตอนเปิดจาก Finder

    if a.self_test:
        sys.exit(self_test(a.self_test_out))

    root = prepare_root()
    setup_logging(root, a.debug)
    from qcsuite.desktop.notify import notify, qc_event_notifier

    lock = InstanceLock(root / "data" / "state" / "desktop.lock")
    if not lock.acquire():
        notify(APP_TITLE, "โปรแกรมเปิดอยู่แล้วบนเครื่องนี้")
        print("QC Suite Desktop เปิดอยู่แล้วบนเครื่องนี้", file=sys.stderr)
        sys.exit(1)

    from werkzeug.serving import make_server
    from qcsuite.__main__ import _free_port
    from qcsuite.settings import AppConfig
    from qcsuite.web.app import create_app

    cfg = AppConfig()
    app = create_app(cfg)
    svc = app.extensions["qcsuite"]
    base_notifier = svc.manager.notifier

    def notifier(event, **d):
        if base_notifier:
            base_notifier(event, **d)
        qc_event_notifier(event, d)
    svc.manager.notifier = notifier

    port = _free_port(a.port)
    server = make_server("127.0.0.1", port, app, threaded=True)
    url = f"http://127.0.0.1:{port}/"
    threading.Thread(target=server.serve_forever, daemon=True, name="http").start()
    log.info("Desktop App: %s · data %s · node %s · web %s", url, root, svc.manager.node, cfg.web_url or "-")

    bridge = None
    try:
        webview = None
        if not a.browser:
            try:
                import webview  # noqa: F811
            except Exception as e:
                log.warning("ไม่มี pywebview (%s) — เปิดใน browser แทน", e)
        if webview is None:
            webbrowser.open(url)
            print(f"QC Suite Desktop: {url}  (Ctrl+C เพื่อปิด)")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            return

        bridge = Bridge(root)
        window = webview.create_window(APP_TITLE, url, js_api=bridge, width=1440, height=900, min_size=(1100, 700),
                                       text_select=True, minimized=a.minimized)
        bridge._window = window
        from qcsuite.desktop import tray

        def tray_quit():      # เมนู "ปิดโปรแกรม" ที่ถาด: เปิดหน้าต่างก่อน (ถ้ามีงานค้างจะถามในหน้าต่าง)
            bridge.show()
            if on_closing():
                bridge.quit()
        bridge._tray = tray.start(APP_TITLE, bridge.show,
                                  lambda: threading.Thread(target=tray_quit, daemon=True).start())

        def on_closing():
            # macOS: Cmd+Q / Quit จาก Dock เรียกตัวนี้ด้วย แล้ว Cocoa จบโปรเซสทันที (ไม่กลับมาที่ finally)
            #   -> หยุดงาน + คืน claim ที่นี่ก่อนอนุญาตให้ปิด
            if bridge._allow_close:
                graceful_stop(svc)
                return True
            active, auto = busy_state(svc)
            if not active and not auto:
                graceful_stop(svc)
                return True

            def ask():   # ถามผ่านหน้าเว็บ (หน้าที่ไม่มีตัวถาม เช่นหน้า login = ปิดได้เลย)
                try:
                    shown = window.evaluate_js(
                        "typeof window.qcDesktopCloseRequest === 'function'"
                        f" ? (window.qcDesktopCloseRequest({active}, {'true' if auto else 'false'}), true) : false")
                except Exception:
                    shown = False
                if not shown:
                    bridge.quit()
            threading.Thread(target=ask, daemon=True).start()
            return False

        window.events.closing += on_closing
        webview.start(debug=a.debug, private_mode=False, storage_path=str(root / "data" / "state" / "webview"),
                      icon=app_icon())
    finally:
        if bridge is not None:
            from qcsuite.desktop import tray
            tray.stop(bridge._tray)
        graceful_stop(svc)
        server.shutdown()
        lock.release()


def run() -> None:
    """จุดเริ่มของโปรแกรม: main() แล้วจบโปรเซสทันที
    thread ของ pywebview (ส่งค่ากลับให้ JS) อาจค้างรอหน้าต่างที่ปิดไปแล้ว -> ไม่รอ thread เหล่านั้น
    (งานทั้งหมดหยุด / claim ถูกคืน / log ถูก flush ก่อนถึงตรงนี้แล้ว)"""
    code = 0
    try:
        main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        logging.shutdown()
        sys.stdout and sys.stdout.flush()
        sys.stderr and sys.stderr.flush()
    os._exit(code)


# ---------------------------------------------------------------------- self test (CI / หลังติดตั้ง)
def self_test(out_file: Optional[str] = None) -> int:
    """ตรวจตัวแอปที่ติดตั้ง/บิลด์แล้ว: ffmpeg + ffprobe ที่แนบมา · PyAV ถอดไฟล์ได้ · server ตอบ — ใช้โฟลเดอร์ข้อมูลชั่วคราว
    พิมพ์ผลเป็น JSON · exit 0 = ผ่านทั้งหมด"""
    import json
    import subprocess
    import tempfile
    from urllib.request import urlopen

    tmp = Path(tempfile.mkdtemp(prefix="qcsuite-selftest-"))
    os.environ["QC_HOME"] = str(tmp)
    for k in ("QC_WEB_URL", "QC_NODE_TOKEN"):
        os.environ.pop(k, None)
    res = {"frozen": bool(getattr(sys, "frozen", False)), "platform": sys.platform}
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            res[name] = fn() or "ok"
        except Exception as e:
            res[name] = f"FAIL: {type(e).__name__}: {e}"
            ok = False

    root = prepare_root()
    from qcsuite.engine import binaries
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}

    def ver(path):
        out = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=30, **flags)
        if out.returncode != 0:
            raise RuntimeError(out.stderr[:200])
        return f"{path} :: {out.stdout.splitlines()[0][:80]}"

    check("ffmpeg", lambda: ver(binaries.ffmpeg()))
    check("ffprobe", lambda: ver(binaries.ffprobe()))
    clip = tmp / "selftest.mxf"

    def make_clip():
        subprocess.run([binaries.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=1",
                        "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=1", "-c:v", "mpeg2video", "-c:a", "pcm_s16le",
                        "-f", "mxf", str(clip)], check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **flags)

    check("make_clip", make_clip)

    def probe():
        from qcsuite.engine.metadata import FFprobeMetadataExtractor
        m = FFprobeMetadataExtractor.extract_metadata(str(clip))
        if m.get("error"):
            raise RuntimeError(m["error"])
        return f"duration={m.get('duration_sec')}"

    def decode():
        import av
        with av.open(str(clip)) as c:
            n = sum(1 for _ in c.decode(video=0))
        if n < 20:
            raise RuntimeError(f"decoded {n} frames")
        return f"av {av.__version__} decoded {n} frames"

    check("ffprobe_metadata", probe)
    check("pyav_decode", decode)

    def server():
        from werkzeug.serving import make_server
        from qcsuite.settings import AppConfig
        from qcsuite.web.app import create_app
        app = create_app(AppConfig(), start_workers=False)
        srv = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with urlopen(f"http://127.0.0.1:{srv.server_port}/auth/config", timeout=10) as r:
                cfg = json.loads(r.read())
            with urlopen(f"http://127.0.0.1:{srv.server_port}/desktop.html", timeout=10) as r:
                page = r.read().decode("utf-8")
            for u in ("/vendor/phosphor/regular.css", "/img/app-icon.png", "/favicon.ico"):
                with urlopen(f"http://127.0.0.1:{srv.server_port}{u}", timeout=10) as r:
                    if r.status != 200 or not r.read():
                        raise RuntimeError(f"{u} -> {r.status}")
            if not app_icon():
                raise RuntimeError("ไม่พบไฟล์ไอคอนของหน้าต่าง (qcsuite/desktop/assets)")
        finally:
            srv.shutdown()
        if cfg.get("role") != "desktop" or "dForm" not in page:
            raise RuntimeError(f"unexpected: {cfg}")
        return "role=desktop, pages + vendored assets + icons served"

    check("server", server)

    def gui():
        import webview  # noqa: F401
        return "pywebview import ok"

    check("webview", gui)
    res["data_root"] = str(root)
    res["ok"] = ok
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if sys.stdout:
        print(text)
    if out_file:
        Path(out_file).write_text(text, encoding="utf-8")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    run()
