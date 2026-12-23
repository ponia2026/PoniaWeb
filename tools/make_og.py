"""產生分享預覽圖 og-default.png (1200x630) 與 logo-512.png。用法：python tools/make_og.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
root = Path(__file__).resolve().parent.parent
mark = Image.open(root.parent / "ponia_mark_p12.png").convert("RGBA")
W, H = 1200, 630
bg = Image.new("RGB", (W, H), "#fbf7f2")
px = bg.load()
for y in range(H):
    for x in range(W):          # gradient from off-white (top left) to light pink (bottom right)
        t = (x / W * 0.6 + y / H * 0.4)
        px[x, y] = (int(251 + (255 - 251) * t), int(247 - (247 - 214) * t), int(242 - (242 - 222) * t))
d = ImageDraw.Draw(bg)
logo = mark.resize((340, 340), Image.LANCZOS)
bg.paste(logo, (110, 145), logo)
f = lambda n, s: ImageFont.truetype("C:/Windows/Fonts/" + n, s)
d.text((510, 170), "Ponia", font=f("segoeuib.ttf", 150), fill="#1f2329")
d.text((516, 345), "Retro game frontend & tools", font=f("segoeui.ttf", 46), fill="#5d6470")
d.rounded_rectangle((516, 430, 516 + 560, 430 + 60), radius=30, fill="#ff3355")
d.text((546, 438), "PoniaEmu  ·  PoniaMDM", font=f("segoeuib.ttf", 36), fill="#ffffff")
d.text((516, 530), "ponia.org", font=f("segoeui.ttf", 34), fill="#8a8f98")
out = root / "src" / "assets"
bg.save(out / "og-default.png", optimize=True)
mark.resize((512, 512), Image.LANCZOS).save(out / "logo-512.png", optimize=True)
print("ok")
