"""產生「現在 vs 改版」對比預覽頁（只供預覽，不影響正式網站與 dist）。
用法：先 python build.py --prod，再 python tools/make_preview.py；開 preview/index.html（要用本機伺服器開，例如 python -m http.server）。
改版內容：對比度修正、OKLCH 主題色、磨砂玻璃卡片＋低多邊形底圖、圓角/陰影變數、hover 光暈、深色層次。"""
import math
import re
import shutil
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
OUT = ROOT / "preview"
BG = ROOT.parent / "ponia_bg_light.png"
LANG_DIRS = {"en", "zh-cn", "es", "pt", "ru", "ja", "fr", "de"}


def oklch(L, C, h):
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_, m_, s_ = L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b, L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
           -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    f = lambda x: 12.92 * x if x <= 0.0031308 else 1.055 * (max(x, 0) ** (1 / 2.4)) - 0.055
    return "#%02x%02x%02x" % tuple(round(min(1, max(0, f(v))) * 255) for v in rgb)


# Each accent color gives only hue and lightness/chroma: one shared lightness makes all seven look equally heavy
ACC = {  # id: (L, C, hue, dark-mode L, C)
    "blue": (0.55, 0.19, 262, 0.74, 0.15), "violet": (0.54, 0.20, 293, 0.74, 0.15),
    "gold": (0.82, 0.165, 88, 0.86, 0.16), "amber": (0.54, 0.14, 55, 0.78, 0.14),
    "rose": (0.53, 0.20, 358, 0.76, 0.15), "teal": (0.55, 0.10, 212, 0.78, 0.11),
    "slate": (0.40, 0.035, 255, 0.80, 0.03),
}
BRAND = (0.585, 0.215, 18, 0.76, 0.15)


def accent_style():
    out = []
    for i, (L, C, h, dl, dc) in ACC.items():
        on = ";--on-accent:#2b1d00" if i == "gold" else ""
        out.append(':root[data-accent="%s"]{--ac:%s;--accent-strong:%s%s}' % (i, oklch(L, C, h), oklch(max(L - 0.08, 0.2), C, h), on))
        d = oklch(dl, dc, h)
        out.append(':root[data-theme="dark"][data-accent="%s"]{--accent:%s;--accent-strong:%s}' % (i, d, d))
    return "<style>%s</style>" % "".join(out)


OVERRIDE = """
/* ================= 改版預覽：覆蓋層 ================= */
:root {
  --ac: %(brand)s; --ac-dk: %(brand_dk)s;
  --faint: #68707b;
  --r-sm: 10px; --r: 16px; --r-lg: 28px;
  --shadow-sm: 0 1px 2px rgb(60 50 40 / .06), 0 2px 6px rgb(60 50 40 / .05);
  --shadow: 0 2px 4px rgb(60 50 40 / .05), 0 10px 28px -6px rgb(60 50 40 / .12);
  --shadow-lg: 0 4px 8px rgb(60 50 40 / .05), 0 24px 56px -12px rgb(60 50 40 / .2);
  --glass: rgb(255 255 255 / .62); --glass-line: rgb(255 255 255 / .8);
}
:root[data-theme="dark"] {
  --faint: #8d95a3;
  --base-bg: #0e1015; --surface: #171a21; --base-surface-2: #20242c; --line-strong: #3a414d;
  --shadow-sm: 0 1px 2px rgb(0 0 0 / .4); --shadow: 0 2px 4px rgb(0 0 0 / .3), 0 12px 30px -8px rgb(0 0 0 / .5);
  --shadow-lg: 0 4px 8px rgb(0 0 0 / .3), 0 28px 60px -14px rgb(0 0 0 / .65);
  --glass: rgb(30 34 42 / .62); --glass-line: rgb(255 255 255 / .09);
}
/* 底圖：與 PoniaEmu 畫面同一張低多邊形底圖（深色模式不用） */
body::before { content: ""; position: fixed; inset: 0; z-index: -1; pointer-events: none;
  background: url(../img/bg-poly.webp) center top / cover no-repeat; opacity: .5; }
:root[data-theme="dark"] body::before { opacity: 0; }
body { background: var(--bg); }

/* 磨砂玻璃卡片 */
.card, .dl-card, .docs-side, .faq details {
  background: var(--glass); border: 1px solid var(--glass-line); border-radius: var(--r-lg);
  box-shadow: var(--shadow); -webkit-backdrop-filter: blur(16px) saturate(1.25); backdrop-filter: blur(16px) saturate(1.25);
}
.docs-side, .faq details { border-radius: var(--r); }
a.card, .dl-card { transition: transform .2s, box-shadow .2s, border-color .2s; }
a.card:hover, .dl-card:hover {
  transform: translateY(-4px); border-color: color-mix(in srgb, var(--accent) 45%%, var(--glass-line));
  box-shadow: var(--shadow-lg), 0 14px 34px -14px color-mix(in srgb, var(--accent) 55%%, transparent);
}
.card__num { border-radius: 14px; background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 26%%, transparent), color-mix(in srgb, var(--accent) 8%%, transparent)); }

/* 頂欄、下拉選單 */
.site-header { background: color-mix(in srgb, var(--surface) 68%%, transparent); -webkit-backdrop-filter: blur(18px) saturate(1.5); backdrop-filter: blur(18px) saturate(1.5); }
.menu { background: color-mix(in srgb, var(--surface) 90%%, transparent); -webkit-backdrop-filter: blur(18px); backdrop-filter: blur(18px); border-radius: var(--r); box-shadow: var(--shadow-lg); }
.site-footer { background: color-mix(in srgb, var(--surface) 80%%, transparent); }

/* 主視覺 */
.hero { border-radius: 32px; border: 1px solid var(--glass-line); box-shadow: var(--shadow-lg);
  background: radial-gradient(900px 420px at 88%% -10%%, color-mix(in srgb, var(--accent) 28%%, transparent), transparent 70%%),
              radial-gradient(560px 280px at 0%% 115%%, color-mix(in srgb, var(--accent) 12%%, transparent), transparent 70%%), var(--glass);
  -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px); }
.hero h1 { font-weight: 800; letter-spacing: -.02em; }
.hero__eyebrow { background: color-mix(in srgb, var(--accent) 14%%, transparent); border: 1px solid color-mix(in srgb, var(--accent) 30%%, transparent); }

/* 按鈕、標題 */
.btn { box-shadow: var(--shadow-sm); }
.btn--primary { box-shadow: 0 10px 22px -10px color-mix(in srgb, var(--accent) 75%%, transparent); }
.btn--primary:hover { transform: translateY(-1px); }
h1, h2, h3 { letter-spacing: -.012em; }
.section > h2 { font-weight: 800; }

/* 截圖 */
.shot img { border-radius: 24px; box-shadow: var(--shadow-lg); }
.dl-card.is-rec { border-color: var(--accent); box-shadow: var(--shadow), 0 0 0 3px color-mix(in srgb, var(--accent) 18%%, transparent); }
"""


def copy_variant(name):
    dst = OUT / name
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(DIST, dst, ignore=shutil.ignore_patterns(*LANG_DIRS, "sitemap.xml", "robots.txt", "_headers", "404.html"))
    for f in dst.rglob("*.html"):
        t = f.read_text("utf-8")
        t = re.sub(r'''(href|src)="/(?!/)''', lambda m: '%s="/preview/%s/' % (m.group(1), name), t)
        t = re.sub(r"<script>\(function\(\)\{try\{\nvar ua=.*?\}catch\(e\)\{\}\}\)\(\)</script>\n", "", t, flags=re.S)  # language auto-redirect
        if name == "new":
            t = re.sub(r"<style>:root\[data-accent=.*?</style>", lambda m: accent_style(), t, flags=re.S)
        f.write_text(t, "utf-8")
    return dst


def main():
    OUT.mkdir(exist_ok=True)
    copy_variant("old")
    new = copy_variant("new")
    css = new / "assets" / "css" / "site.css"
    t = css.read_text("utf-8")
    t = t.replace("--ac: #ff3355; --ac-dk: #ff6b85;", "--ac: %s; --ac-dk: %s;" % (oklch(*BRAND[:3]), oklch(BRAND[3], BRAND[4], BRAND[2])))
    brand, brand_dk = oklch(*BRAND[:3]), oklch(BRAND[3], BRAND[4], BRAND[2])
    css.write_text(t + OVERRIDE % dict(brand=brand, brand_dk=brand_dk), "utf-8")
    (new / "assets" / "img").mkdir(exist_ok=True)
    Image.open(BG).convert("RGB").resize((1920, 1080), Image.LANCZOS).save(new / "assets" / "img" / "bg-poly.webp", "WEBP", quality=78)
    print("ok", brand, brand_dk)


if __name__ == "__main__":
    main()
