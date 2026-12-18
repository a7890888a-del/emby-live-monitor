from pathlib import Path
from PIL import Image

ROOT = Path(__file__).parent
SKIN = ROOT / "skins" / "pikachu"
source = Image.open(SKIN / "discharge.webp").convert("RGBA")
cols = rows = 4
frame_w, frame_h = source.width // cols, source.height // rows
frames = []
for index in range(cols * rows):
    x, y = (index % cols) * frame_w, (index // cols) * frame_h
    frame = source.crop((x, y, x + frame_w, y + frame_h))
    frames.append(frame.resize((640, 289), Image.Resampling.BILINEAR))
frames[0].save(
    SKIN / "zap.webp", "WEBP", save_all=True, append_images=frames[1:],
    duration=42, loop=0, quality=62, method=0,
    background=(0, 0, 0, 0), disposal=2
)
check = Image.open(SKIN / "zap.webp")
assert getattr(check, "n_frames", 1) == 16
print(f"wrote {SKIN / 'zap.webp'}: {check.size}, {check.n_frames} frames")
