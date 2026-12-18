from pathlib import Path
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).parent
SRC = ROOT / "skins" / "source"
OUT = ROOT / "skins"


def hue_shift(image, degrees):
    hsv = image.convert("HSV")
    h, s, v = hsv.split()
    offset = round(degrees * 255 / 360)
    h = h.point(lambda x: (x + offset) % 256)
    return Image.merge("HSV", (h, s, v)).convert("RGB")


def grade(image, shift=0, warmth=None, tint=.105):
    image = hue_shift(image, shift) if shift else image.copy()
    image = ImageEnhance.Color(image).enhance(1.12)
    image = ImageEnhance.Contrast(image).enhance(1.08)
    if warmth:
        overlay = Image.new("RGB", image.size, warmth)
        image = Image.blend(image, overlay, tint)
    if image.height > 24:
        image = image.crop((0, 14, image.width, image.height))
    return image.resize((816, 624), Image.Resampling.LANCZOS).filter(ImageFilter.UnsharpMask(1.2, 105, 3))


sources = {
    "eva": Image.open(SRC / "eva-reference.png").convert("RGB"),
    "gundam": Image.open(SRC / "gundam-reference.png").convert("RGB"),
}
variants = {
    "mecha": grade(sources["eva"]),
    "frost": grade(sources["gundam"], 0, (130, 204, 255), .045),
    "solar": grade(sources["gundam"], 0, (255, 150, 38), .21),
    "neon": grade(sources["eva"], 7, (231, 65, 226), .12),
}
for name, image in variants.items():
    image.save(OUT / f"{name}.webp", "WEBP", quality=91, method=6)
    print(name, image.size, (OUT / f"{name}.webp").stat().st_size)
print("generated four color-graded hero illustrations")
