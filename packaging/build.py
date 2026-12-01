"""สร้างตัวติดตั้ง Desktop App / Standalone — รันบน OS ปลายทาง (macOS -> .dmg · Windows -> Setup .exe)

  pip install -r requirements-build.txt
  python packaging/build.py              # Desktop App -> dist/
  python packaging/build.py --skip-test  # ไม่รัน self-test หลัง build
  python packaging/build.py --target standalone --server-url https://qc.example.com [--publish]
      แอป Standalone: ฝัง QC Format ของ Server หลัก (อ่านจาก --server-root = โฟลเดอร์ที่ Server รันอยู่
      ค่าเริ่มต้น = โปรเจกต์นี้) · --publish [--notes "…"] = คัดลอกตัวติดตั้งไป Snapshot/<เวอร์ชัน>/ (standalone_dist_dir)

ขั้นตอน: ไอคอน -> ffmpeg static (ตรวจ SHA-256) -> PyInstaller -> self-test ตัวแอปที่ได้ -> แพ็กเป็น .dmg / Setup .exe

Signing (ไม่บังคับ — ไม่ตั้ง = ได้ไฟล์ที่ยังไม่ sign; macOS ได้ ad-hoc signature):
  macOS   QC_MAC_SIGN_IDENTITY="Developer ID Application: <ชื่อ> (<TEAMID>)"
          QC_NOTARY_PROFILE=<ชื่อ profile จาก `xcrun notarytool store-credentials`>   -> notarize + staple .dmg
  Windows QC_WIN_CERT_FILE=<cert.pfx>  QC_WIN_CERT_PASSWORD=<รหัส>                 -> signtool sign exe + Setup
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "packaging"))

from qcsuite import __version__  # noqa: E402

MAC = sys.platform == "darwin"
WIN = os.name == "nt"
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"   # Evergreen bootstrapper (Microsoft)


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def arch() -> str:
    return "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"


class Target:
    """ชื่อไฟล์ / bundle ของแต่ละแอป"""

    def __init__(self, kind: str):
        self.kind = kind
        sa = kind == "standalone"
        self.spec = ROOT / "packaging" / ("standalone.spec" if sa else "qcsuite.spec")
        self.app_name = "QC Suite Standalone" if sa else "QC Suite"       # ชื่อ .app / volume / ชื่อที่แสดง
        self.exe = "QCSuiteStandalone" if sa else "QCSuite"
        self.file_prefix = "QCSuite-Standalone" if sa else "QCSuite"    # distribution.FILE_RE ต้องตรงกับชื่อนี้
        self.iss = ROOT / "packaging" / "windows" / ("standalone.iss" if sa else "qcsuite.iss")
        self.description = "QC Suite Standalone" if sa else "QC Suite Desktop"


T = Target("desktop")


def win_version_file() -> Path:
    v = tuple(int(x) for x in (__version__.split(".") + ["0", "0", "0"])[:4])
    f = BUILD / "version_info.txt"
    f.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Broadcast Media QC Suite'),
    StringStruct('FileDescription', '{T.description}'),
    StringStruct('FileVersion', '{__version__}'),
    StringStruct('ProductName', '{T.app_name}'),
    StringStruct('ProductVersion', '{__version__}'),
    StringStruct('OriginalFilename', '{T.exe}.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    return f


def pyinstaller(ffmpeg: Path, icons: Path, bundle: Path = None) -> None:
    env = {**os.environ, "QC_BUILD_FFMPEG": str(ffmpeg), "QC_BUILD_ICONS": str(icons)}
    if bundle:
        env["QC_BUILD_BUNDLE"] = str(bundle)
    if WIN:
        env["QC_BUILD_VERSION_FILE"] = str(win_version_file())
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST,
         "--workpath", BUILD / "pyinstaller", T.spec], env=env)


def app_exe() -> Path:
    if MAC:
        return DIST / f"{T.app_name}.app" / "Contents" / "MacOS" / T.exe
    return DIST / T.exe / (f"{T.exe}.exe" if WIN else T.exe)


def self_test() -> None:
    """รันตัวแอปที่ build แล้วด้วย --self-test (ffmpeg ที่แนบมา / PyAV / server / หน้าเว็บ)"""
    import json
    exe = app_exe()
    report = BUILD / "selftest.json"
    report.unlink(missing_ok=True)
    out = subprocess.run([str(exe), "--self-test", "--self-test-out", str(report)], capture_output=True, text=True,
                         timeout=300)
    text = report.read_text(encoding="utf-8") if report.exists() else ""
    print(text or out.stdout[-4000:])
    if out.returncode != 0 or not text:
        print(out.stderr[-4000:], file=sys.stderr)
        raise SystemExit("self-test ของตัวแอปที่ build ไม่ผ่าน")
    res = json.loads(text)
    for k in ("ffmpeg", "ffprobe"):          # ต้องเป็นตัวที่แนบมากับแอป ไม่ใช่ของเครื่องที่ build
        path = res[k].split(" :: ")[0]
        bundle = exe.parent.parent if MAC else exe.parent
        if not Path(path).resolve().is_relative_to(bundle.resolve()):
            raise SystemExit(f"ตัวแอปใช้ {k} นอก bundle: {path}")


# ---------------------------------------------------------------------- macOS
def mac_sign(app: Path) -> None:
    ident = os.environ.get("QC_MAC_SIGN_IDENTITY")
    if not ident:
        print("ไม่ได้ตั้ง QC_MAC_SIGN_IDENTITY -> ใช้ ad-hoc signature (Gatekeeper จะเตือนตอนเปิดครั้งแรก)")
        run(["codesign", "--force", "--deep", "--sign", "-", app])
        return
    ent = ROOT / "packaging" / "macos" / "entitlements.plist"
    # sign ffmpeg / ffprobe ที่แนบมาก่อน แล้วจึง sign ทั้ง bundle (Hardened Runtime + timestamp = ต้องใช้กับ notarize)
    for b in (app / "Contents" / "Frameworks" / "bin").glob("ff*"):
        if b.is_file() and not b.is_symlink() and not b.suffix:
            run(["codesign", "--force", "--options", "runtime", "--timestamp", "--sign", ident, b])
    run(["codesign", "--force", "--deep", "--options", "runtime", "--timestamp", "--entitlements", ent,
         "--sign", ident, app])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])


def _retry(cmd, tries: int = 4) -> None:
    """hdiutil ล้มด้วย "Resource busy" ได้เป็นครั้งคราว (Spotlight / XProtect สแกนไฟล์ใหม่)"""
    import time
    for attempt in range(1, tries + 1):
        try:
            run(cmd)
            return
        except subprocess.CalledProcessError:
            if attempt == tries:
                raise
            print(f"hdiutil ไม่สำเร็จ — ลองใหม่ ({attempt}/{tries - 1})")
            time.sleep(5 * attempt)


FINDER_LAYOUT = """
on run argv
  tell application "Finder"
    tell disk (item 1 of argv)
      open
      set current view of container window to icon view
      set toolbar visible of container window to false
      set statusbar visible of container window to false
      set the bounds of container window to {200, 120, 760, 480}
      set opts to the icon view options of container window
      set arrangement of opts to not arranged
      set icon size of opts to 128
      set position of item (item 2 of argv) of container window to {150, 170}
      set position of item "Applications" of container window to {410, 170}
      update without registering applications
      delay 1
      close
    end tell
  end tell
end run
"""


def mac_dmg(app: Path, icons: Path) -> Path:
    """.dmg ที่มีไอคอนของ volume + หน้าต่าง Finder จัดวาง (ลาก QC Suite -> Applications)"""
    stage = BUILD / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    run(["ditto", app, stage / app.name])
    (stage / "Applications").symlink_to("/Applications")
    dmg = DIST / f"{T.file_prefix}-{__version__}-macOS-{arch()}.dmg"
    rw = BUILD / "qcsuite-rw.dmg"
    for f in (dmg, rw):
        f.unlink(missing_ok=True)
    _retry(["hdiutil", "create", "-volname", T.app_name, "-srcfolder", stage, "-ov", "-format", "UDRW", "-fs", "HFS+", rw])
    import plistlib
    # mount ที่ /Volumes ตามปกติ (Finder ต้องมองเห็นเป็น disk จึงจัดหน้าต่างได้)
    out = subprocess.run(["hdiutil", "attach", str(rw), "-readwrite", "-noverify", "-noautoopen", "-plist"],
                         check=True, capture_output=True)
    mnt = Path(next(e["mount-point"] for e in plistlib.loads(out.stdout)["system-entities"] if e.get("mount-point")))
    print(f"mounted {mnt}")
    try:
        # จัดหน้าต่าง Finder (ต้องมีสิทธิ์ควบคุม Finder — ไม่ได้ก็ข้าม ได้ .dmg ที่ใช้งานได้เหมือนเดิม)
        #   ครั้งแรก macOS จะถามสิทธิ์ "ควบคุม Finder" (Automation) — ไม่ตอบใน 60 วินาที = ข้าม · QC_DMG_LAYOUT=0 = ไม่จัดเลย
        if os.environ.get("QC_DMG_LAYOUT", "1") != "0":
            try:
                lay = subprocess.run(["osascript", "-e", FINDER_LAYOUT, mnt.name, app.name], capture_output=True, text=True,
                                     timeout=60)
                if lay.returncode != 0:
                    print(f"ข้ามการจัดหน้าต่าง Finder: {lay.stderr.strip()[:200]}")
            except subprocess.TimeoutExpired:
                print("ข้ามการจัดหน้าต่าง Finder: รอสิทธิ์ควบคุม Finder นานเกินไป")
        # ไอคอนของ volume (เห็นตอน mount) = .VolumeIcon.icns + attribute "custom icon" ที่ root ของ volume
        #   ต้องทำหลังจัดหน้าต่าง: Finder ลบ .VolumeIcon.icns ทิ้งตอนจัดหน้าต่าง (พบตอนทดสอบบน macOS 26)
        shutil.copy2(icons / "icon.icns", mnt / ".VolumeIcon.icns")
        if shutil.which("SetFile"):
            run(["SetFile", "-a", "C", mnt])
        else:
            run(["xattr", "-wx", "com.apple.FinderInfo",
                 "0000000000000000040000000000000000000000000000000000000000000000", mnt])
        if shutil.which("GetFileInfo"):
            attrs = subprocess.run(["GetFileInfo", "-a", str(mnt)], capture_output=True, text=True).stdout.strip()
            print(f"volume attributes: {attrs} (C = มีไอคอนของ volume)")
        if not (mnt / ".VolumeIcon.icns").is_file():
            raise SystemExit("ใส่ไอคอนของ volume ไม่สำเร็จ")
        run(["sync"])
    finally:
        _retry(["hdiutil", "detach", mnt])
    _retry(["hdiutil", "convert", rw, "-format", "UDZO", "-imagekey", "zlib-level=9", "-o", dmg])
    rw.unlink(missing_ok=True)
    ident, profile = os.environ.get("QC_MAC_SIGN_IDENTITY"), os.environ.get("QC_NOTARY_PROFILE")
    if ident:
        run(["codesign", "--force", "--timestamp", "--sign", ident, dmg])
    if ident and profile:
        run(["xcrun", "notarytool", "submit", dmg, "--keychain-profile", profile, "--wait"])
        run(["xcrun", "stapler", "staple", dmg])
    elif ident:
        print("ไม่ได้ตั้ง QC_NOTARY_PROFILE -> ข้ามการ notarize")
    return dmg


# ---------------------------------------------------------------------- Windows
def win_sign(*files: Path) -> None:
    cert, pw = os.environ.get("QC_WIN_CERT_FILE"), os.environ.get("QC_WIN_CERT_PASSWORD")
    if not cert:
        print("ไม่ได้ตั้ง QC_WIN_CERT_FILE -> ไม่ sign (SmartScreen จะเตือนตอนติดตั้ง)")
        return
    tool = shutil.which("signtool") or next(iter(sorted(Path(r"C:\Program Files (x86)\Windows Kits\10\bin").glob(
        "*/x64/signtool.exe"), reverse=True)), None)
    if not tool:
        raise SystemExit("ไม่พบ signtool.exe (ติดตั้ง Windows SDK)")
    for f in files:
        run([tool, "sign", "/f", cert, "/p", pw or "", "/fd", "sha256", "/tr", "http://timestamp.digicert.com",
             "/td", "sha256", f])


def win_installer(icons: Path) -> Path:
    import urllib.request
    # Evergreen bootstrapper ของ Microsoft (ไฟล์เปลี่ยนตามรุ่น จึงไม่ pin sha — ตรวจ Authenticode ของ Microsoft แทน)
    wv2 = BUILD / "webview2" / "MicrosoftEdgeWebview2Setup.exe"
    if not wv2.exists():
        wv2.parent.mkdir(parents=True, exist_ok=True)
        print(f"download {WEBVIEW2_URL}")
        urllib.request.urlretrieve(WEBVIEW2_URL, wv2)
    sig = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"(Get-AuthenticodeSignature -LiteralPath '{wv2}') | "
                          "ForEach-Object { $_.Status.ToString() + '|' + $_.SignerCertificate.Subject }"],
                         capture_output=True, text=True)
    if not sig.stdout.startswith("Valid|") or "Microsoft Corporation" not in sig.stdout:
        wv2.unlink(missing_ok=True)
        raise SystemExit(f"WebView2 bootstrapper signature ไม่ถูกต้อง: {sig.stdout.strip()}")
    iscc = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if not Path(iscc).exists() and not shutil.which("iscc"):
        raise SystemExit("ไม่พบ Inno Setup 6 (choco install innosetup)")
    run([iscc, f"/DAppVersion={__version__}", f"/DSourceDir={DIST / T.exe}", f"/DOutputDir={DIST}",
         f"/DIconFile={icons / 'icon.ico'}", f"/DWebView2={wv2}", T.iss])
    return DIST / f"{T.file_prefix}-{__version__}-Windows-x64-Setup.exe"


# ---------------------------------------------------------------------- Standalone: QC Format ของ Server หลัก
def standalone_bundle(server_root: Path, server_url: str) -> Path:
    """build/standalone_bundle/{qc_format.json, standalone.json} — ฝังในตัวแอป (อ่านอย่างเดียว เปลี่ยนได้ด้วยการอัปเดต)"""
    import json
    from qcsuite.engine.metadata_rules import MetadataRules
    from qcsuite.settings import AppConfig
    from qcsuite.standalone import qcformat
    from qcsuite.standalone.store import normalize_url
    url = normalize_url(server_url)
    cfg = AppConfig(root=server_root)
    fmt = qcformat.from_server(cfg, MetadataRules(server_root / "config" / "metadata_rules.yaml"),
                               source=url.split("//", 1)[1])
    qcformat.validate(fmt)
    out = BUILD / "standalone_bundle"
    out.mkdir(parents=True, exist_ok=True)
    (out / "qc_format.json").write_text(json.dumps(fmt, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "standalone.json").write_text(json.dumps({"server_url": url}), encoding="utf-8")
    print(f"QC Format {fmt['format_version']} จาก {server_root} · Server {url}")
    return out


def publish(installer: Path, server_root: Path, notes: str = "") -> Path:
    """คัดลอกตัวติดตั้งไป Snapshot/<เวอร์ชัน>/ ของ Server (standalone_dist_dir) — หน้า /download และปุ่มอัปเดตเห็นทันที
    เวอร์ชันเก่าเก็บไว้ (ดาวน์โหลดย้อนหลังได้) · publish เวอร์ชันเดิมซ้ำ = แทนไฟล์ของ OS นั้นในเวอร์ชันนั้น"""
    import time
    from qcsuite.services.distribution import FILE_RE
    from qcsuite.settings import AppConfig
    m = FILE_RE.match(installer.name)
    if not m:
        raise SystemExit(f"ชื่อไฟล์ไม่ตรงรูปแบบของหน้าดาวน์โหลด: {installer.name}")
    dest_dir = AppConfig(root=server_root).path("standalone_dist_dir") / m["version"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / installer.name
    if dest.exists():
        print(f"⚠ มี {dest.name} ใน Snapshot/{m['version']} แล้ว — แทนด้วยไฟล์ที่ build ใหม่")
    tmp = dest_dir / (installer.name + ".part")          # คัดลอกเสร็จแล้วค่อยเปลี่ยนชื่อ (ไม่มีไฟล์ครึ่งๆ บนหน้าเว็บ)
    shutil.copy2(installer, tmp)
    os.replace(tmp, dest)
    rel_file = dest_dir / "release.json"
    try:
        rel = json.loads(rel_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rel = {}
    rel["version"] = m["version"]
    rel["built_at"] = time.time()
    if notes:
        rel["notes"] = notes
    rel_file.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding="utf-8")
    return dest


# ---------------------------------------------------------------------- main
def main() -> None:
    global T
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-test", action="store_true")
    ap.add_argument("--target", choices=("desktop", "standalone"), default="desktop")
    ap.add_argument("--server-url", default=os.environ.get("QC_STANDALONE_SERVER", ""),
                    help="Standalone: URL ของ Server หลักที่ใช้ Sign in / อัปเดต")
    ap.add_argument("--server-root", default=str(ROOT),
                    help="Standalone: โฟลเดอร์ของ Server หลัก (มี config/ และ data/state/settings.json)")
    ap.add_argument("--publish", action="store_true", help="Standalone: คัดลอกตัวติดตั้งไป Snapshot/<เวอร์ชัน>/ ของ Server")
    ap.add_argument("--notes", default="", help="Standalone + --publish: สิ่งที่เปลี่ยนในเวอร์ชันนี้ (แสดงบนหน้าดาวน์โหลด)")
    a = ap.parse_args()
    T = Target(a.target)
    bundle = None
    if a.target == "standalone":
        if not a.server_url:
            raise SystemExit("--target standalone ต้องระบุ --server-url (หรือ QC_STANDALONE_SERVER)")
        BUILD.mkdir(exist_ok=True)
        bundle = standalone_bundle(Path(a.server_root).resolve(), a.server_url)
    if not (MAC or WIN):
        raise SystemExit("build ได้บน macOS หรือ Windows เท่านั้น")
    import fetch_ffmpeg
    import make_icons
    BUILD.mkdir(exist_ok=True)
    icons = BUILD / "icons"
    make_icons.main(icons)
    ffmpeg = fetch_ffmpeg.main()
    pyinstaller(ffmpeg, icons, bundle)
    if not a.skip_test:
        self_test()
    if MAC:
        app = DIST / f"{T.app_name}.app"
        mac_sign(app)
        if not a.skip_test:
            self_test()                  # ตรวจซ้ำหลัง sign (signature เสีย = เปิดไม่ได้)
        out = mac_dmg(app, icons)
    else:
        win_sign(DIST / T.exe / f"{T.exe}.exe")
        out = win_installer(icons)
        win_sign(out)
    print(f"\n✅ {out}  ({out.stat().st_size / 1024 / 1024:.1f} MB)")
    if a.publish and a.target == "standalone":
        print(f"📦 เผยแพร่ที่ {publish(out, Path(a.server_root).resolve(), a.notes)}")


if __name__ == "__main__":
    main()
