"""สร้างไอคอนแอปจากโค้ด (ไม่ต้องมีไฟล์ภาพต้นฉบับ)

  python packaging/make_icons.py <out_dir>

ได้: <out_dir>/icon.png (1024) · icon.icns (macOS, ครบ 16–1024) · icon.ico (Windows, 16–256)
     lumaloud/assets/app_icon.png / .ico           — Dock / แถบงาน ตอนแอปทำงาน
     lumaloud/static/img/                           — favicon + โลโก้ในหน้าจอ
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
S = 1024


def draw(size: int = S) -> Image.Image:
    """Lumaloud: พื้นมืดมุมมน + วงกลมแสง (Luma) + แท่งคลื่นเสียง (Loud) สี Lime -> Cyan"""
    k = size / S
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    m = int(100 * k)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([m, m, size - m, size - m], radius=int(200 * k), fill=255)
    bg = Image.new("RGBA", (size, size), (18, 18, 24, 255))
    img.paste(bg, (0, 0), mask)
    # สีไล่ lime -> cyan ตามแนวนอน ใช้กับรูปทรงทั้งหมด
    grad = Image.new("RGBA", (size, size))
    gd = ImageDraw.Draw(grad)
    c0, c1 = (198, 244, 50), (63, 224, 208)
    for x in range(size):
        t = x / (size - 1)
        gd.line([(x, 0), (x, size)], fill=tuple(int(a + (b - a) * t) for a, b in zip(c0, c1)) + (255,))
    shape = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(shape)
    cy = size // 2
    r = int(118 * k)
    d.ellipse([int(300 * k) - r, cy - r, int(300 * k) + r, cy + r], fill=255)        # Luma
    bw = int(58 * k)
    for i, h in enumerate((190, 330, 240, 400, 170)):                                 # Loud
        x = int((468 + i * 92) * k)
        hh = int(h * k) // 2
        d.rounded_rectangle([x, cy - hh, x + bw, cy + hh], radius=bw // 2, fill=255)
    img.paste(grad, (0, 0), shape)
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
    assets = ROOT / "lumaloud" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    big.resize((512, 512), Image.LANCZOS).save(assets / "app_icon.png")
    big.save(assets / "app_icon.ico", sizes=ICO_SIZES)
    # หน้าจอแอป: favicon + โลโก้ใน sidebar
    img = ROOT / "lumaloud" / "static" / "img"
    img.mkdir(parents=True, exist_ok=True)
    big.resize((256, 256), Image.LANCZOS).save(img / "app-icon.png")
    big.resize((64, 64), Image.LANCZOS).save(img / "favicon.png")
    big.save(img / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print(f"icons -> {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "icons")
