#!/usr/bin/env python3
"""Generate PWA app icons for the Emby Live portal."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "public" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

SIZE = 512
img = Image.new("RGB", (SIZE, SIZE), "#080b12")
px = img.load()
for y in range(SIZE):
    for x in range(SIZE):
        t = (x + y) / (SIZE * 2)
        r = int(7 + 15 * t)
        g = int(11 + 10 * t)
        b = int(22 + 28 * t)
        # soft cyan/violet corner glow
        dx = (x - SIZE * 0.72) / SIZE
        dy = (y - SIZE * 0.25) / SIZE
        glow = max(0.0, 1.0 - (dx * dx + dy * dy) * 5.5)
        r = min(255, int(r + glow * 35))
        g = min(255, int(g + glow * 22))
        b = min(255, int(b + glow * 70))
        px[x, y] = (r, g, b)

# subtle rounded panel outline
draw = ImageDraw.Draw(img, "RGBA")
draw.rounded_rectangle((54, 54, 458, 458), radius=104, outline=(103, 230, 236, 90), width=4)
draw.rounded_rectangle((72, 72, 440, 440), radius=88, outline=(183, 138, 255, 55), width=2)

# "E" with cyan→violet gradient
font = ImageFont.truetype("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", 280)
mask = Image.new("L", (SIZE, SIZE), 0)
md = ImageDraw.Draw(mask)
box = md.textbbox((0, 0), "E", font=font)
tw, th = box[2] - box[0], box[3] - box[1]
md.text(((SIZE - tw) / 2 - box[0], (SIZE - th) / 2 - box[1] - 8), "E", font=font, fill=255)
grad = Image.new("RGB", (SIZE, SIZE))
gp = grad.load()
for y in range(SIZE):
    for x in range(SIZE):
        t = min(1.0, max(0.0, (x * 0.55 + y * 0.45) / SIZE))
        # #67e6ec → #b78aff
        gp[x, y] = (int(103 + (183 - 103) * t), int(230 + (138 - 230) * t), int(236 + (255 - 236) * t))
img.paste(grad, (0, 0), mask)

# live indicator dot and underline
draw.ellipse((356, 130, 402, 176), fill=(255, 180, 84, 255))
draw.rounded_rectangle((170, 390, 342, 402), radius=6, fill=(103, 230, 236, 190))

img.save(OUT / "icon-512.png", optimize=True)
img.resize((192, 192), Image.Resampling.LANCZOS).save(OUT / "icon-192.png", optimize=True)
img.resize((180, 180), Image.Resampling.LANCZOS).save(OUT / "apple-touch-icon.png", optimize=True)
# Maskable variant: full-bleed dark square with same artwork inside safe zone
maskable = Image.new("RGB", (SIZE, SIZE), "#080b12")
art = img.resize((400, 400), Image.Resampling.LANCZOS)
maskable.paste(art, (56, 64))
maskable.save(OUT / "icon-maskable-512.png", optimize=True)
print("generated @", OUT)
