"""Generate the PWA icons into static/pwa/ (run: python scripts/make_pwa_icons.py)."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "static" / "pwa"
GREEN = (15, 118, 82, 255)
DARK = (11, 90, 62, 255)
WHITE = (255, 255, 255, 255)
GOLD = (250, 204, 21, 255)


def draw_icon(size, maskable=False):
    scale = 4  # supersample for smooth edges
    s = size * scale
    img = Image.new("RGBA", (s, s), GREEN)
    d = ImageDraw.Draw(img)
    # Maskable icons keep important content inside the central 80% safe zone.
    inner = 0.56 if maskable else 0.68
    w = s * inner
    h = w * 0.62
    x0, y0 = (s - w) / 2, (s - h) / 2
    x1, y1 = x0 + w, y0 + h
    d.rounded_rectangle((x0, y0, x1, y1), radius=h * 0.14, fill=WHITE)
    # ticket notches
    r = h * 0.13
    cy = (y0 + y1) / 2
    for cx in (x0, x1):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=GREEN)
    # perforation
    px = x0 + w * 0.72
    step = h / 9
    y = y0 + step * 0.8
    while y < y1 - step:
        d.ellipse((px - step * 0.18, y, px + step * 0.18, y + step * 0.36), fill=GREEN)
        y += step
    # stub lines + star-ish gold dot
    lx0, lx1 = x0 + w * 0.1, x0 + w * 0.6
    for i, frac in enumerate((0.3, 0.5, 0.7)):
        ly = y0 + h * frac
        d.rounded_rectangle((lx0, ly - h * 0.035, lx1 - (w * 0.15 if i == 2 else 0), ly + h * 0.035), radius=h * 0.035, fill=DARK)
    gx, gy, gr = x0 + w * 0.86, cy, h * 0.12
    d.ellipse((gx - gr, gy - gr, gx + gr, gy + gr), fill=GOLD)
    return img.resize((size, size), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    draw_icon(192).save(OUT / "icon-192.png")
    draw_icon(512).save(OUT / "icon-512.png")
    draw_icon(192, maskable=True).save(OUT / "icon-maskable-192.png")
    draw_icon(512, maskable=True).save(OUT / "icon-maskable-512.png")
    draw_icon(180).convert("RGB").save(OUT / "apple-touch-icon.png")
    draw_icon(64).save(OUT / "favicon.png")
    print("Icons written to", OUT)


if __name__ == "__main__":
    main()
