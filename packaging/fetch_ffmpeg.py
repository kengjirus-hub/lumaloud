"""ดาวน์โหลด ffmpeg + ffprobe แบบ static (ไม่พึ่ง library ในเครื่อง) สำหรับแนบไปกับแอป — ตรวจ SHA-256 ทุกไฟล์

  python packaging/fetch_ffmpeg.py [out_dir]     # ค่าเริ่มต้น build/ffmpeg/<platform>

แหล่ง (FFmpeg 9.0.2 — GPL build; ใบอนุญาตถูกคัดลอกไปพร้อมกัน):
  macOS arm64 / x86_64 : https://ffmpeg.martin-riedl.de  (release builds)
  Windows x64          : https://github.com/GyanD/codexffmpeg  (essentials build)
เปลี่ยนเวอร์ชัน: แก้ URL + sha256 ในตาราง SOURCES (ค่า sha256 เผยแพร่คู่กับไฟล์ที่แหล่งต้นทาง)
"""
from __future__ import annotations

import hashlib
import io
import os
import platform
import shutil
import stat
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MR = "https://ffmpeg.martin-riedl.de/download/macos"
SOURCES = {
    "macos-arm64": [
        (f"{MR}/arm64/1789931890_9.0.2/ffmpeg.zip", "c8ed4c4e6978a03c485edbfe4e0a5dc2380f8a30bba5150531b31b094492d924",
         {"ffmpeg": "ffmpeg"}),
        (f"{MR}/arm64/1789931890_9.0.2/ffprobe.zip", "fcbe839537485eaee7a7a8bc5cbc0f90d53617e80943e8a5b2e31cb851197ea6",
         {"ffprobe": "ffprobe"}),
    ],
    "macos-x86_64": [
        (f"{MR}/amd64/1789931006_9.0.2/ffmpeg.zip", "7c6b4125b191cbf773832dc51f424cf2b6bb7da43007d1e066f95909e47cacd4",
         {"ffmpeg": "ffmpeg"}),
        (f"{MR}/amd64/1789931006_9.0.2/ffprobe.zip", "2322438ed2f6319a691291b247d09c69dcaa3a982460d1f269a7e1af335cfdfd",
         {"ffprobe": "ffprobe"}),
    ],
    "windows-x86_64": [
        ("https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip",
         "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba",
         {"ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe": "ffmpeg.exe",
          "ffmpeg-9.0.2-essentials_build/bin/ffprobe.exe": "ffprobe.exe",
          "ffmpeg-9.0.2-essentials_build/LICENSE": "FFMPEG-LICENSE.txt"}),
    ],
}
GPL_NOTE = ("ffmpeg / ffprobe in this folder are unmodified FFmpeg 9.0.2 GPL builds.\n"
            "FFmpeg is licensed under the GNU GPL v3 — source: https://ffmpeg.org/download.html "
            "(tag n9.0.2). Build sources: https://ffmpeg.martin-riedl.de (macOS), "
            "https://github.com/GyanD/codexffmpeg (Windows).\n")


def platform_key() -> str:
    m = platform.machine().lower()
    arch = "arm64" if m in ("arm64", "aarch64") else "x86_64"
    if sys.platform == "darwin":
        return f"macos-{arch}"
    if os.name == "nt":
        return "windows-x86_64"
    raise SystemExit("รองรับเฉพาะ macOS / Windows (Linux ใช้ ffmpeg ของระบบ)")


def fetch(url: str, sha: str, cache: Path) -> bytes:
    f = cache / hashlib.sha1(url.encode()).hexdigest()
    if f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() == sha:
        return f.read_bytes()
    print(f"download {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "lumaloud-build"})
    ctx = None
    try:                     # Python จาก python.org บน macOS ไม่มีชุด CA ของระบบ -> ใช้ certifi (มากับ requests)
        import certifi
        import ssl
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    with urllib.request.urlopen(req, timeout=300, context=ctx) as r:
        data = r.read()
    got = hashlib.sha256(data).hexdigest()
    if got != sha:
        raise SystemExit(f"SHA-256 ไม่ตรง: {url}\n  ต้องการ {sha}\n  ได้รับ  {got}")
    cache.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return data


def main(out: Path | None = None) -> Path:
    key = platform_key()
    out = Path(out or ROOT / "build" / "ffmpeg" / key)
    out.mkdir(parents=True, exist_ok=True)
    for url, sha, members in SOURCES[key]:
        with zipfile.ZipFile(io.BytesIO(fetch(url, sha, ROOT / "build" / "cache"))) as z:
            for member, dest in members.items():
                with z.open(member) as src, open(out / dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                p = out / dest
                if not dest.endswith(".txt"):
                    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    (out / "FFMPEG-NOTICE.txt").write_text(GPL_NOTE, encoding="utf-8")
    print(f"ffmpeg ({key}) -> {out}")
    return out


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
