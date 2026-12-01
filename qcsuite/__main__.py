"""python -m qcsuite [--port 8080] [--host 0.0.0.0] [--no-browser]"""
import argparse
import logging
import os
import socket
import threading
import time
import webbrowser


def _free_port(start: int, tries: int = 20) -> int:
    for p in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


def main() -> None:
    from qcsuite.settings import AppConfig
    from qcsuite.settings.config import ROLES
    from qcsuite.web.app import create_app

    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--role", choices=ROLES)
    known, _ = pre.parse_known_args()
    if known.role:
        os.environ["QC_ROLE"] = known.role       # AppConfig อ่าน QC_ROLE
    cfg = AppConfig()
    web = cfg.section("web")
    # Desktop: ฟังเฉพาะเครื่องตัวเอง (ไม่เปิดให้เครื่องอื่นใน LAN เข้า)
    default_host = "127.0.0.1" if cfg.is_desktop else web.get("host", "0.0.0.0")
    ap = argparse.ArgumentParser(description="Broadcast Media QC Suite")
    ap.add_argument("--role", choices=ROLES, help="standalone (ค่าเริ่มต้น) | web = Web App ไม่ตรวจ QC | desktop = Desktop App")
    ap.add_argument("--host", default=os.environ.get("QC_HOST", default_host))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", web.get("port", 8080))))
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = _free_port(a.port)
    url = f"http://127.0.0.1:{port}"
    print("\n" + "=" * 60)
    print(" 📡 BROADCAST MEDIA QC SUITE")
    print(f" 🚀 {url}")
    print(f" 🖥  Role   : {cfg.role}" + (f"  (Web App: {cfg.web_url or 'ยังไม่ได้ตั้ง QC_WEB_URL'})" if cfg.is_desktop else ""))
    print(f" 📁 Project: {cfg.root}")
    print(f" 📥 Input  : {cfg.path('input_dir')}")
    print("=" * 60 + "\n")
    app = create_app(cfg)
    if not a.no_browser:
        threading.Thread(target=lambda: (time.sleep(1.2), webbrowser.open(url)), daemon=True).start()
    app.run(host=a.host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
