"""把 SystemView九種語言 資料夾的截圖轉成網站用的 WebP（1920×1080）。
檔案順序（依檔名）：設定語言選單、de、en、es、fr、ja、pt、ru、zh-TW、zh-CN。用法：python tools/make_shots.py"""
import glob
from pathlib import Path
from PIL import Image

root = Path(__file__).resolve().parent.parent
src = sorted(glob.glob(str(root.parent / "SystemView九種語言" / "*.png")))
names = ["_unused-settings", "systemview-de", "systemview-en", "systemview-es", "systemview-fr", "systemview-ja",
         "systemview-pt", "systemview-ru", "systemview-zh-tw", "systemview-zh-cn"]
assert len(src) == len(names), len(src)
out = root / "src" / "assets" / "img"
out.mkdir(parents=True, exist_ok=True)
for f, n in zip(src, names):
    im = Image.open(f).convert("RGB").resize((1920, 1080), Image.LANCZOS)
    if n.startswith("_"):
        continue
    im.save(out / (n + ".webp"), "WEBP", quality=90, method=6)
    print(n, (out / (n + ".webp")).stat().st_size // 1024, "KB")
