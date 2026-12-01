# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec — เรียกผ่าน packaging/build.py (ตั้ง env ให้):
#   QC_BUILD_FFMPEG  โฟลเดอร์ ffmpeg/ffprobe แบบ static (packaging/fetch_ffmpeg.py)
#   QC_BUILD_ICONS   โฟลเดอร์ icon.icns / icon.ico (packaging/make_icons.py)
#   QC_MAC_SIGN_IDENTITY (ไม่บังคับ) Developer ID Application: ... -> sign แบบ Hardened Runtime
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(ROOT))
from qcsuite import __version__  # noqa: E402

FFMPEG = Path(os.environ["QC_BUILD_FFMPEG"])
ICONS = Path(os.environ["QC_BUILD_ICONS"])
MAC = sys.platform == "darwin"
WIN = os.name == "nt"
exe_ext = ".exe" if WIN else ""

datas = [
    (str(ROOT / "qcsuite" / "web" / "static"), "qcsuite/web/static"),
    (str(ROOT / "qcsuite" / "web" / "templates"), "qcsuite/web/templates"),
    (str(ROOT / "qcsuite" / "desktop" / "assets"), "qcsuite/desktop/assets"),
    (str(ROOT / "config" / "config.yaml"), "config"),
    (str(ROOT / "config" / "metadata_rules.yaml"), "config"),
    (str(FFMPEG / "FFMPEG-NOTICE.txt"), "bin"),
]
if (FFMPEG / "FFMPEG-LICENSE.txt").exists():
    datas.append((str(FFMPEG / "FFMPEG-LICENSE.txt"), "bin"))
# ffmpeg / ffprobe = โปรแกรมแยก -> qcsuite/engine/binaries.py หาที่ <bundle>/bin/
binaries = [(str(FFMPEG / f"ffmpeg{exe_ext}"), "bin"), (str(FFMPEG / f"ffprobe{exe_ext}"), "bin")]

hidden = collect_submodules("qcsuite") + ["keyring.backends"]
if WIN:
    hidden += ["pystray._win32", "keyring.backends.Windows"]
if MAC:
    hidden += ["keyring.backends.macOS"]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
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
    name="QCSuite",
    console=False,
    icon=str(ICONS / ("icon.ico" if WIN else "icon.icns")),
    codesign_identity=sign_id,
    entitlements_file=str(ROOT / "packaging" / "macos" / "entitlements.plist") if sign_id else None,
    version=os.environ.get("QC_BUILD_VERSION_FILE") if WIN else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="QCSuite")

if MAC:
    app = BUNDLE(
        coll,
        name="QC Suite.app",
        icon=str(ICONS / "icon.icns"),
        bundle_identifier="com.qcsuite.desktop",
        version=__version__,
        info_plist={
            "CFBundleName": "QC Suite",
            "CFBundleDisplayName": "QC Suite",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.video",
            # หน้าต่างโหลดหน้าเว็บจากเซิร์ฟเวอร์ภายในเครื่อง (http://127.0.0.1)
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "NSHumanReadableCopyright": "Broadcast Media QC Suite",
        },
    )
