# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec — แอป Standalone · เรียกผ่าน `python packaging/build.py --target standalone` (ตั้ง env ให้):
#   QC_BUILD_FFMPEG / QC_BUILD_ICONS   เหมือน qcsuite.spec
#   QC_BUILD_BUNDLE   โฟลเดอร์ที่มี qc_format.json + standalone.json (สร้างโดย build.py จาก Server หลัก)
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(ROOT))
from qcsuite import __version__  # noqa: E402

FFMPEG = Path(os.environ["QC_BUILD_FFMPEG"])
ICONS = Path(os.environ["QC_BUILD_ICONS"])
BUNDLE_DIR = Path(os.environ["QC_BUILD_BUNDLE"])
MAC = sys.platform == "darwin"
WIN = os.name == "nt"
exe_ext = ".exe" if WIN else ""
WEB = ROOT / "qcsuite" / "web" / "static"

datas = [
    (str(ROOT / "qcsuite" / "standalone" / "static"), "qcsuite/standalone/static"),
    (str(BUNDLE_DIR / "qc_format.json"), "qcsuite/standalone/bundle"),
    (str(BUNDLE_DIR / "standalone.json"), "qcsuite/standalone/bundle"),
    # ฟอนต์ / ไอคอน / ธีม ชุดเดียวกับ Server หลัก (ไม่ต้องใช้เน็ต)
    (str(WEB / "vendor"), "qcsuite/web/static/vendor"),
    (str(WEB / "css"), "qcsuite/web/static/css"),
    (str(WEB / "img"), "qcsuite/web/static/img"),
    (str(ROOT / "qcsuite" / "desktop" / "assets"), "qcsuite/desktop/assets"),
    (str(FFMPEG / "FFMPEG-NOTICE.txt"), "bin"),
]
if (FFMPEG / "FFMPEG-LICENSE.txt").exists():
    datas.append((str(FFMPEG / "FFMPEG-LICENSE.txt"), "bin"))
binaries = [(str(FFMPEG / f"ffmpeg{exe_ext}"), "bin"), (str(FFMPEG / f"ffprobe{exe_ext}"), "bin")]

hidden = collect_submodules("qcsuite.standalone") + collect_submodules("qcsuite.engine") + [
    "qcsuite.services.qc_manager", "qcsuite.services.uploads", "qcsuite.services.previews", "qcsuite.desktop.app", "qcsuite.desktop.notify",
    "keyring.backends"]
if WIN:
    hidden += ["keyring.backends.Windows"]
if MAC:
    hidden += ["keyring.backends.macOS"]

a = Analysis(
    [str(ROOT / "packaging" / "standalone_launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

sign_id = os.environ.get("QC_MAC_SIGN_IDENTITY") or None
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="QCSuiteStandalone",
    console=False,
    icon=str(ICONS / ("icon.ico" if WIN else "icon.icns")),
    codesign_identity=sign_id,
    entitlements_file=str(ROOT / "packaging" / "macos" / "entitlements.plist") if sign_id else None,
    version=os.environ.get("QC_BUILD_VERSION_FILE") if WIN else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="QCSuiteStandalone")

if MAC:
    app = BUNDLE(
        coll,
        name="QC Suite Standalone.app",
        icon=str(ICONS / "icon.icns"),
        bundle_identifier="com.qcsuite.standalone",
        version=__version__,
        info_plist={
            "CFBundleName": "QC Suite Standalone",
            "CFBundleDisplayName": "QC Suite Standalone",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.video",
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "NSHumanReadableCopyright": "Broadcast Media QC Suite",
        },
    )
