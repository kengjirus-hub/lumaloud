# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec — Lumaloud · เรียกผ่าน `python packaging/build.py` (ตั้ง env ให้):
#   QC_BUILD_FFMPEG   โฟลเดอร์ที่มี ffmpeg / ffprobe (fetch_ffmpeg.py)
#   QC_BUILD_ICONS    โฟลเดอร์ที่มี icon.icns / icon.ico (make_icons.py)
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(ROOT))
from lumaloud import __version__  # noqa: E402

FFMPEG = Path(os.environ["QC_BUILD_FFMPEG"])
ICONS = Path(os.environ["QC_BUILD_ICONS"])
MAC = sys.platform == "darwin"
WIN = os.name == "nt"
exe_ext = ".exe" if WIN else ""

datas = [
    (str(ROOT / "lumaloud" / "static"), "lumaloud/static"),       # หน้าจอ + ฟอนต์ + ไอคอน (ไม่ต้องใช้เน็ต)
    (str(ROOT / "lumaloud" / "assets"), "lumaloud/assets"),
    (str(FFMPEG / "FFMPEG-NOTICE.txt"), "bin"),
]
if (FFMPEG / "FFMPEG-LICENSE.txt").exists():
    datas.append((str(FFMPEG / "FFMPEG-LICENSE.txt"), "bin"))
binaries = [(str(FFMPEG / f"ffmpeg{exe_ext}"), "bin"), (str(FFMPEG / f"ffprobe{exe_ext}"), "bin")]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=collect_submodules("lumaloud"),
    excludes=["tkinter", "pytest", "matplotlib", "IPython", "numpy", "av", "flask", "werkzeug", "jinja2"],
    noarchive=False,
)
pyz = PYZ(a.pure)
sign_id = os.environ.get("QC_MAC_SIGN_IDENTITY") or None
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Lumaloud",
    console=False,
    icon=str(ICONS / ("icon.ico" if WIN else "icon.icns")),
    codesign_identity=sign_id,
    entitlements_file=str(ROOT / "packaging" / "macos" / "entitlements.plist") if sign_id else None,
    version=os.environ.get("QC_BUILD_VERSION_FILE") if WIN else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Lumaloud")
if MAC:
    app = BUNDLE(
        coll,
        name="Lumaloud.app",
        icon=str(ICONS / "icon.icns"),
        bundle_identifier="com.lumaloud.app",
        version=__version__,
        info_plist={
            "CFBundleName": "Lumaloud",
            "CFBundleDisplayName": "Lumaloud",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.video",
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "NSHumanReadableCopyright": "Lumaloud",
        },
    )
