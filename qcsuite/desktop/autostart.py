"""เปิด Desktop App อัตโนมัติเมื่อผู้ใช้เข้าเครื่อง (ต่อบัญชีผู้ใช้ของ OS — ไม่ต้องใช้สิทธิ์ admin)

macOS   : ~/Library/LaunchAgents/com.qcsuite.desktop.plist (RunAtLoad)
Windows : HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run  ค่า "QCSuite" (ตัวติดตั้งใช้ชื่อเดียวกัน)
Linux   : ~/.config/autostart/qcsuite-desktop.desktop

เปิดแบบย่อหน้าต่าง (--minimized) — งาน Auto / sync ทำงานทันทีหลังเข้าเครื่อง
"""
from __future__ import annotations

import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path
from typing import List

LABEL = "com.qcsuite.desktop"
RUN_VALUE = "QCSuite"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command() -> List[str]:
    """คำสั่งเปิดแอปของการติดตั้งนี้ (แอปที่ build แล้ว = ตัวโปรแกรมเอง · จาก source = python -m qcsuite.desktop)"""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--minimized"]
    exe = sys.executable
    if os.name == "nt":                          # ไม่ให้มีหน้าต่าง console ค้าง
        w = Path(exe).with_name("pythonw.exe")
        exe = str(w) if w.exists() else exe
    return [exe, "-m", "qcsuite.desktop", "--minimized"]


def _plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _linux_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "qcsuite-desktop.desktop"


def is_enabled() -> bool:
    if sys.platform == "darwin":
        return _plist().exists()
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, RUN_VALUE)
            return True
        except OSError:
            return False
    return _linux_file().exists()


def enable() -> None:
    cmd = launch_command()
    from qcsuite.settings.config import PROJECT_ROOT
    env = {k: os.environ[k] for k in ("QC_HOME",) if os.environ.get(k)}
    if sys.platform == "darwin":
        p = _plist()
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {"Label": LABEL, "ProgramArguments": cmd, "RunAtLoad": True, "ProcessType": "Interactive",
                "LimitLoadToSessionType": "Aqua"}
        if not getattr(sys, "frozen", False):
            data["WorkingDirectory"] = str(PROJECT_ROOT)
        if env:
            data["EnvironmentVariables"] = env
        with open(p, "wb") as f:
            plistlib.dump(data, f)
        return
    if os.name == "nt":
        import winreg
        line = subprocess.list2cmdline(cmd)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, line)
        return
    f = _linux_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("[Desktop Entry]\nType=Application\nName=QC Suite\n"
                 f"Exec={' '.join(shlex.quote(c) for c in cmd)}\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")


def disable() -> None:
    if sys.platform == "darwin":
        try:
            _plist().unlink()
        except FileNotFoundError:
            pass
        return
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, RUN_VALUE)
        except OSError:
            pass
        return
    try:
        _linux_file().unlink()
    except FileNotFoundError:
        pass


def set_enabled(on: bool) -> bool:
    enable() if on else disable()
    return is_enabled()
