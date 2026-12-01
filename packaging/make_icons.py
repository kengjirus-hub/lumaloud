"""สร้างไอคอนแอปจากโค้ด (ไม่ต้องมีไฟล์ภาพต้นฉบับ)

  python packaging/make_icons.py <out_dir>

ได้: <out_dir>/icon.png (1024) · icon.icns (macOS, ครบ 16–1024) · icon.ico (Windows, 16–256)
     qcsuite/desktop/assets/app_icon.png / .ico   — Dock / แถบงาน / ถาดระบบ ตอนแอปทำงาน
     qcsuite/web/static/img/                       — favicon + โลโก้ในหน้าเว็บ
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
S = 1024


def draw(size: int = S) -> Image.Image:
    k = size / S
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # พื้นหลังไล่สี cyan -> violet ในกรอบมุมมน (ขอบเว้นตามแนวทางไอคอน macOS)
    grad = Image.new("RGBA", (size, size))
    top, bot = (6, 182, 212), (139, 92, 246)
    gd = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / (size - 1)
        gd.line([(0, y), (size, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
    mask = Image.new("L", (size, size), 0)
    m = int(100 * k)
    ImageDraw.Draw(mask).rounded_rectangle([m, m, size - m, size - m], radius=int(185 * k), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    cx, cy = size // 2, int(560 * k)
    # คลื่นสัญญาณ (broadcast) 2 วง
    for r, w in ((300, 58), (190, 58)):
        r, w = int(r * k), int(w * k)
        d.arc([cx - r, cy - r, cx + r, cy + r], start=205, end=335, fill=white, width=w)
    # เสาอากาศ
    d.ellipse([cx - int(52 * k), cy - int(52 * k), cx + int(52 * k), cy + int(52 * k)], fill=white)
    d.rounded_rectangle([cx - int(22 * k), cy, cx + int(22 * k), int(800 * k)], radius=int(22 * k), fill=white)
    # เครื่องหมายถูก (QC ผ่าน)
    g = (16, 185, 129, 255)
    pts = [(int(x * k), int(y * k)) for x, y in ((640, 760), (705, 825), (830, 690))]
    d.line(pts, fill=g, width=int(64 * k), joint="curve")
    return img


ICO_SIZES = [(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)]


def icns(big: Image.Image, out: Path) -> None:
    """macOS: iconset ครบทุกขนาด (16–512 @1x/@2x) -> iconutil · เครื่องที่ไม่มี iconutil ใช้ Pillow แทน"""
    import shutil
    import subprocess
    iconutil = shutil.which("iconutil")
    if not iconutil:
        big.save(out / "icon.icns")
        return
    iset = out / "icon.iconset"
    shutil.rmtree(iset, ignore_errors=True)
    iset.mkdir()
    for s in (16, 32, 128, 256, 512):
        big.resize((s, s), Image.LANCZOS).save(iset / f"icon_{s}x{s}.png")
        big.resize((s * 2, s * 2), Image.LANCZOS).save(iset / f"icon_{s}x{s}@2x.png")
    subprocess.run([iconutil, "-c", "icns", "-o", str(out / "icon.icns"), str(iset)], check=True)
    shutil.rmtree(iset)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    big = draw(S)
    big.save(out / "icon.png")
    icns(big, out)
    big.save(out / "icon.ico", sizes=ICO_SIZES)
    # ไอคอนที่แอปใช้ตอนรัน: Dock / แถบงาน / ถาดระบบ (รันจาก source ก็มีไอคอน)
    assets = ROOT / "qcsuite" / "desktop" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    big.resize((512, 512), Image.LANCZOS).save(assets / "app_icon.png")
    big.save(assets / "app_icon.ico", sizes=ICO_SIZES)
    # หน้าเว็บ: favicon + โลโก้ในหน้า login / header
    img = ROOT / "qcsuite" / "web" / "static" / "img"
    img.mkdir(parents=True, exist_ok=True)
    big.resize((256, 256), Image.LANCZOS).save(img / "app-icon.png")
    big.resize((180, 180), Image.LANCZOS).save(img / "apple-touch-icon.png")
    big.resize((64, 64), Image.LANCZOS).save(img / "favicon.png")
    big.save(img / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print(f"icons -> {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "icons")
