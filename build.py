#!/usr/bin/env python3
"""ponia.org 靜態站建置腳本（只用標準函式庫）。

用法：python build.py          開發版（沒填 AdSense 時顯示虛線「廣告位」）
      python build.py --prod   正式版（沒填 AdSense 時完全不顯示廣告位）

src/ 放繁中頁面；其他語言放 src/<dir>/，並需有 i18n/<code>.json 才會被建置。
"""
import html
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent
SRC = ROOT / "src"
DIST = ROOT / "dist"
PROD = "--prod" in sys.argv
site = json.loads((ROOT / "site.json").read_text("utf-8"))
E = html.escape

# Every stable PoniaEmu release ships a whats-new.json holding the "new features" text in nine languages
# (the same file the app uses to show update notes). With --fetch it is downloaded and only the
# "new features" section is kept (not "bug fixes"), so nothing has to be written or translated by hand per release.
# Key mapping: the language codes in whats-new.json differ slightly from the site's (Simplified is "zh", Portuguese is "pt-BR").
WHATSNEW_LANG = {"zh-TW": "zh-TW", "zh-CN": "zh", "en": "en", "es": "es",
                 "pt": "pt-BR", "ru": "ru", "ja": "ja", "fr": "fr", "de": "de"}
ZH_CN_FIX = {"核心": "内核"}  # the Simplified text in whats-new.json is maintained in the PoniaEmu repository; align its wording with the site's Simplified terminology
CHANGELOG = {}  # language code -> [{"version","date","html"}...], newest first; stays empty without --fetch or when the download fails

def is_stable(rel):
    """A stable release is not a draft, not flagged as a pre-release, and its tag has no suffix: v1.1.0-rc1 is never stable."""
    return not rel.get("draft") and not rel.get("prerelease") and "-" not in rel["tag_name"]


def gh_api(path, timeout=20):
    import urllib.request
    req = urllib.request.Request(
        "https://api.github.com/repos/" + path,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "ponia-build"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def gh_releases(repo):
    return gh_api(repo + "/releases?per_page=100")


def latest_stable(repo, releases=None):
    """GitHub's "latest" already leaves out drafts and pre-releases and does not care how many of them pile up;
    is_stable() then double checks it, and only a failed check falls back to scanning the release list."""
    rel = gh_api(repo + "/releases/latest")
    if is_stable(rel):
        return rel
    return next(r for r in (releases if releases is not None else gh_releases(repo)) if is_stable(r))


if "--fetch" in sys.argv:
    # Fetch the latest stable version of each product, replacing the versions kept by hand in site.json (affects this build only; nothing is written back).
    # On failure (offline, rate-limited) fall back quietly to the versions in site.json so the build never fails.
    import urllib.request
    releases = []
    try:
        releases = gh_releases("ponia2026/PoniaEmu")
        site["version"] = latest_stable("ponia2026/PoniaEmu", releases)["tag_name"].lstrip("v")
        print("fetched latest PoniaEmu version: %s" % site["version"])
    except Exception as e:
        print("--fetch failed, using site.json version %s (%s)" % (site["version"], e))

    try:
        site["mdm_version"] = latest_stable("ponia2026/PoniaMDM")["tag_name"].lstrip("v")
        print("fetched latest PoniaMDM version: %s" % site["mdm_version"])
    except Exception as e:
        print("--fetch failed for PoniaMDM, using site.json mdm_version %s (%s)" % (site["mdm_version"], e))

    try:
        for rr in releases:
            if not is_stable(rr):
                continue
            asset = next((a for a in rr.get("assets", []) if a["name"] == "whats-new.json"), None)
            if not asset:
                continue  # this release has no whats-new.json (the feature starts at 1.1.0); skip it
            with urllib.request.urlopen(asset["browser_download_url"], timeout=20) as r2:
                wn = json.load(r2)
            ver, rdate = rr["tag_name"].lstrip("v"), rr["published_at"][:10]
            for site_code, wn_key in WHATSNEW_LANG.items():
                text = wn.get(wn_key)
                if not text:
                    continue
                # The file format is fixed: "#### New features\n- ...\n- ...\n\n#### Bug fixes\n- ..."; take the first section and keep only the bullet items
                bullets = [l[2:].strip() for l in text.split("\n\n", 1)[0].split("\n")[1:] if l.startswith("- ")]
                if not bullets:
                    continue
                if site_code == "zh-CN":
                    for a, b in ZH_CN_FIX.items():
                        bullets = [x.replace(a, b) for x in bullets]
                items = []
                for b in bullets:
                    m = re.match(r"^(.*?[:：])\s*(.*)$", b, re.S)  # "label: description" -> bold the label
                    items.append('<li><strong>%s</strong>%s</li>' % (E(m.group(1)), E(m.group(2))) if m else "<li>%s</li>" % E(b))
                CHANGELOG.setdefault(site_code, []).append({"version": ver, "date": rdate, "html": "".join(items)})
        print("fetched changelog: %d release(s) with notes" % len(next(iter(CHANGELOG.values()), [])))
    except Exception as e:
        print("changelog fetch failed, changelog page will show the fallback text (%s)" % e)


def changelog_html(code, latest_only=False):
    entries = CHANGELOG.get(code)
    if not entries:
        return ""
    if latest_only:
        return "<ul>%s</ul>" % entries[0]["html"]
    return "".join('<h2>v%s <span class="muted">(%s)</span></h2><ul>%s</ul>' % (E(e["version"]), E(e["date"]), e["html"]) for e in entries)


def parse(text):
    text = text.replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    meta, body = {}, text
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = m.group(2)
    return meta, body


def url_of(rel):
    """src 內的相對路徑 → 網址路徑（不含語言前綴）"""
    p = rel.replace("\\", "/")
    if p == "404.html":
        return "404.html"
    p = re.sub(r"index\.html$", "", p)
    p = re.sub(r"\.html$", "/", p)
    return p


def ad(slot, lang_ui):
    cid, sid = site["adsense_client"], site["ad_slots"].get(slot, "")
    if cid and sid:
        return ('<div class="ad-slot"><ins class="adsbygoogle" style="display:block" data-ad-client="%s" '
                'data-ad-slot="%s" data-ad-format="auto" data-full-width-responsive="true"></ins>'
                '<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script></div>') % (cid, sid)
    if PROD:
        return ""
    return '<div class="ad-slot ad-slot--dev" data-slot="%s">%s｜%s</div>' % (slot, E(lang_ui["ad"]), slot)


# ---------- Languages and pages ----------
#  Traditional Chinese (zh-TW) is the source text, kept in src/ and i18n/zh-TW.json.
#  Other languages have no pages of their own: translate/<code>.json stores only "id -> translation", and every text segment of the source is replaced at build time.
#  The ids are generated by python build.py --dump into translate/segments.json (the list of source segments).
SRC_LANG = "zh-TW"
CJK = re.compile(r"[㐀-鿿　-〿＀-￯]")
BLOCK = re.compile(
    r'<(h1|h2|h3|p|li|td|th|summary|pre|figcaption)(\s[^>]*)?>(.*?)</\1>|<div>(.*?)</div>|<a(\s[^>]*class="btn[^"]*"[^>]*)>(.*?)</a>', re.S)


def tx_body(body, fn):
    """把頁面裡含中文的區塊（段落、標題、清單、表格格、按鈕…）逐段交給 fn 轉換"""
    def rep(m):
        if m.group(1):
            head, inner, close, pre = "<%s%s>" % (m.group(1), m.group(2) or ""), m.group(3), "</%s>" % m.group(1), m.group(1) == "pre"
        elif m.group(4) is not None:
            head, inner, close, pre = "<div>", m.group(4), "</div>", False
        else:
            head, inner, close, pre = "<a%s>" % m.group(5), m.group(6), "</a>", False
        if not CJK.search(inner):
            return m.group(0)
        if pre:
            return head + fn(inner) + close
        lead = re.match(r"\s*", inner).group(0)
        trail = re.search(r"\s*$", inner).group(0)
        return head + lead + fn(re.sub(r"\s+", " ", inner.strip())) + trail + close
    return BLOCK.sub(rep, body)


def tx_meta(meta, fn):
    return {k: (fn(v) if k in ("title", "description", "lead") and CJK.search(v) else v) for k, v in meta.items()}


def tx_tree(node, fn):
    if isinstance(node, dict):
        return {k: tx_tree(v, fn) for k, v in node.items()}
    if isinstance(node, str) and CJK.search(node):
        return fn(node)
    return node


langs, pages = [], {}
lang_dirs = {x["dir"] for x in site["languages"] if x["dir"]}
src_i18n = json.loads((ROOT / "i18n" / (SRC_LANG + ".json")).read_text("utf-8"))
for f in sorted(SRC.rglob("*.html")):
    rel = f.relative_to(SRC)
    if rel.parts[0].startswith("_") or rel.parts[0] in ("assets", "static") or rel.parts[0] in lang_dirs:
        continue
    meta, body = parse(f.read_text("utf-8"))
    pages[(SRC_LANG, url_of(str(rel)))] = dict(meta=meta, body=body, lastmod=date.fromtimestamp(f.stat().st_mtime).isoformat())
langs.append(dict(next(x for x in site["languages"] if x["code"] == SRC_LANG), i18n=src_i18n))

# Source segment list: sentence -> id. An id stays fixed once assigned (existing ids are read from translate/segments.json);
# only new sentences get new ids; a reworded sentence gets a new id and needs translating again (untranslated ones show the Traditional Chinese source).
seg_ids, used = {}, set()
_old = ROOT / "translate" / "segments.json"
if _old.exists():
    for _k, _v in json.loads(_old.read_text("utf-8")).items():
        seg_ids[_v] = _k


def reg(s):
    if s not in seg_ids:
        seg_ids[s] = str(max((int(v) for v in seg_ids.values()), default=0) + 1)
    used.add(s)
    return s


tx_tree(src_i18n, reg)
for key in sorted(k for k in pages if k[0] == SRC_LANG):
    pg = pages[key]
    tx_meta(pg["meta"], reg)
    tx_body(pg["body"], reg)

if "--dump" in sys.argv:
    (ROOT / "translate").mkdir(exist_ok=True)
    _out = {v: k for k, v in seg_ids.items()}
    _out = dict(sorted(_out.items(), key=lambda kv: int(kv[0])))
    _old.write_text(json.dumps(_out, ensure_ascii=False, indent=0), "utf-8")
    print("dumped %d segments (%d in use)" % (len(seg_ids), len(used)))
    sys.exit(0)

for L in site["languages"]:
    tf = ROOT / "translate" / (L["code"] + ".json")
    if L["code"] == SRC_LANG or not tf.exists():
        continue
    tr = json.loads(tf.read_text("utf-8"))
    missing = []

    def fn(s, tr=tr, missing=missing):
        t = tr.get(seg_ids[s])
        if not t:
            missing.append(seg_ids[s])
            return s
        return t

    langs.append(dict(L, i18n=tx_tree(src_i18n, fn)))
    for key in sorted(k for k in list(pages) if k[0] == SRC_LANG):
        if key[1] == "404.html":
            continue
        pg = pages[key]
        pages[(L["code"], key[1])] = dict(meta=tx_meta(pg["meta"], fn), body=tx_body(pg["body"], fn), lastmod=pg["lastmod"])
    print("%s: %d/%d segments translated%s" % (L["code"], len(used) - len(set(missing)), len(used),
          "" if not missing else "  MISSING ids: " + ",".join(sorted(set(missing), key=int)[:30])))

# Hash of the file content appended to style and script URLs: any change alters the URL, so browsers never serve a stale cache
import hashlib
_h = hashlib.md5()
for _f in sorted((SRC / "assets" / "css").glob("*")) + sorted((SRC / "assets" / "js").glob("*")):
    _h.update(_f.read_bytes())
site_ver = _h.hexdigest()[:8]


# ---------- Components ----------
def nav_label(L, key):
    return L["i18n"]["nav"][key]


def icon_menu_item(L, c):
    nv = nav_label(L, c["key"])
    inner = '<span class="menu__icon">%s</span><span><strong>%s</strong><small>%s</small></span>' % (
        E(c["icon"]), E(nv["label"]), E(L["i18n"]["ui"]["coming"] if c.get("coming") else nv["desc"]))
    if c.get("coming") or (L["code"], c["path"]) not in pages:
        return '<span class="menu__tool is-disabled">%s</span>' % inner
    return '<a class="menu__tool" href="%s%s">%s</a>' % (L["prefix"], c["path"], inner)


def nav_html(L, cur):
    out = []
    for it in site["nav"]:
        lab = E(nav_label(L, it["key"])["label"])
        is_cur = cur.startswith(it["path"]) and it["path"] != ""
        ac = ' aria-current="page"' if is_cur else ""
        if it.get("children"):
            items = "".join(icon_menu_item(L, c) for c in it["children"])
            out.append(
                '<div class="nav-item" data-menu><button class="nav-link" type="button" aria-expanded="false"%s>%s'
                '<svg class="chev" width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M2.5 4.5 6 8l3.5-3.5"/></svg></button>'
                '<div class="menu menu--tools">%s</div></div>' % (ac, lab, items))
        else:
            out.append('<a class="nav-link" href="%s%s"%s>%s</a>' % (L["prefix"], it["path"], ac, lab))
    return "".join(out)


def lang_menu(L, cur):
    rows = []
    for X in site["languages"]:
        built = any(x["code"] == X["code"] for x in langs)
        if built and X["code"] == L["code"]:
            rows.append('<a class="menu__lang" href="%s%s" lang="%s" hreflang="%s" aria-current="true">%s</a>' % (
                X["prefix"], cur, X["code"], X["hreflang"], E(X["label"])))
        elif built:
            tgt = cur if (X["code"], cur) in pages else ""
            rows.append('<a class="menu__lang" href="%s%s" lang="%s" hreflang="%s">%s</a>' % (
                X["prefix"], tgt, X["code"], X["hreflang"], E(X["label"])))
        else:
            rows.append('<span class="menu__lang is-disabled" lang="%s">%s <small>%s</small></span>' % (
                X["code"], E(X["label"]), E(L["i18n"]["ui"]["coming"])))
    ui = L["i18n"]["ui"]
    return ('<div class="nav-item" data-menu><button class="icon-btn" type="button" aria-expanded="false" aria-label="%s" title="%s">'
            '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9S14.5 18.3 12 21c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z"/></svg></button>'
            '<div class="menu menu--right menu--lang">%s</div></div>') % (E(ui["lang_switch"]), E(ui["lang_switch"]), "".join(rows))


def accent_css():
    """由 site.json 的 accents 產生各主題色的 CSS（淺色/深色各一組）"""
    out = []
    for a in site["accents"]:
        on = ";--on-accent:%s" % a["on"] if a.get("on") else ""
        out.append(':root[data-accent="%(id)s"]{--ac:%(light)s;--accent-strong:%(strong)s%(on)s}'
                   ':root[data-theme="dark"][data-accent="%(id)s"]{--accent:%(dark)s;--accent-strong:%(dark)s}' % dict(a, on=on))
    return "<style>%s</style>\n" % "".join(out)


def accent_menu(L):
    ui = L["i18n"]["ui"]
    cols = [("", "#de2548")] + [(a["id"], a["light"]) for a in site["accents"]]
    sw = "".join('<button class="swatch" type="button" data-accent-set="%s" style="--sw:%s" aria-pressed="false" title="%s" aria-label="%s"></button>' % (
        i, c, E(ui["accent_names"][i]), E(ui["accent_names"][i])) for i, c in cols)
    return ('<div class="nav-item" data-menu><button class="icon-btn" type="button" aria-expanded="false" aria-label="%s" title="%s">'
            '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.8-.8 1.8-1.7 0-.5-.2-.9-.5-1.2-.3-.3-.5-.7-.5-1.2 0-.9.8-1.7 1.7-1.7H17a4 4 0 0 0 4-4C21 6.7 17 3 12 3z"/>'
            '<circle cx="7.5" cy="11" r="1"/><circle cx="10" cy="7.5" r="1"/><circle cx="14.5" cy="7.5" r="1"/></svg></button>'
            '<div class="menu menu--right menu--accent"><div class="menu__h">%s</div><div class="swatches">%s</div>'
            '<button class="menu__row" type="button" data-theme-toggle aria-label="%s">'
            '<svg class="i-sun" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>'
            '<svg class="i-moon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>'
            '<span>%s</span></button></div></div>') % (
        E(ui["accent_pick"]), E(ui["accent_pick"]), E(ui["accent"]), sw, E(ui["theme"]), E(ui["theme"]))


LOGO = ('<svg class="brand__logo" viewBox="0 0 400 400" width="32" height="32" aria-hidden="true"><circle cx="200" cy="200" r="195" fill="#3a3a3a"/>'
        '<g transform="translate(0,12)" fill="#ff3355"><path fill-rule="evenodd" d="M150 96H250C322 96 364 138 364 190C364 242 322 284 250 284H214V330H150ZM214 150V230H246C276 230 298 214 298 190C298 166 276 150 246 150Z"/>'
        '<path d="M226 96 250 38 282 100Z"/><path d="M60 110H150V150H60Z"/><path d="M84 176H150V216H84Z"/><path d="M108 242H150V282H108Z"/></g></svg>')


def header_html(L, cur):
    ui = L["i18n"]["ui"]
    return ('<a class="skip-link" href="#main">%s</a>\n<header class="site-header"><div class="wrap site-header__inner">'
            '<a class="brand" href="%s" aria-label="%s %s">%s<span class="brand__name">%s</span></a>'
            '<nav class="site-nav" id="site-nav" aria-label="%s">%s</nav>'
            '<div class="site-header__actions"><a class="btn btn--primary btn--sm hdr-dl" href="%sdownload/">%s</a>%s%s'
            '<button class="icon-btn nav-toggle" type="button" data-nav-toggle aria-controls="site-nav" aria-expanded="false" aria-label="%s" data-label-open="%s" data-label-close="%s">'
            '<svg class="i-menu" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>'
            '<svg class="i-close" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button>'
            '</div></div></header>') % (
        E(ui["skip"]), L["prefix"], E(site["name"]), E(ui["home_aria"]), LOGO, E(site["name"]),
        E(ui["main_menu"]),
        nav_html(L, cur) + '<a class="nav-link nav-dl" href="%sdownload/"%s>%s</a>' % (
            L["prefix"], ' aria-current="page"' if cur == "download/" else "", E(ui["download"])),
        L["prefix"], E(ui["download"]), lang_menu(L, cur), accent_menu(L),
        E(ui["menu_open"]), E(ui["menu_open"]), E(ui["menu_close"]))


def footer_links(L, key):
    ch = next(i for i in site["nav"] if i["key"] == key)["children"]
    out = []
    for c in ch:
        lab = E(nav_label(L, c["key"])["label"])
        if c.get("coming") or (L["code"], c["path"]) not in pages:
            out.append('<li><span class="muted">%s <small>%s</small></span></li>' % (lab, E(L["i18n"]["ui"]["coming"])))
        else:
            out.append('<li><a href="%s%s">%s</a></li>' % (L["prefix"], c["path"], lab))
    if key == "product":
        out.append('<li><a href="%sdownload/">%s</a></li>' % (L["prefix"], E(L["i18n"]["ui"]["download"])))
    return "".join(out)


def footer_html(L):
    ui, p = L["i18n"]["ui"], L["prefix"]
    return ('<footer class="site-footer"><div class="wrap site-footer__grid">'
            '<div><a class="brand" href="%s">%s<span class="brand__name">%s</span></a><p class="muted">%s</p></div>'
            '<div><h2 class="site-footer__h">%s</h2><ul>%s</ul></div>'
            '<div><h2 class="site-footer__h">%s</h2><ul>%s</ul></div>'
            '<div><h2 class="site-footer__h">%s</h2><ul><li><a href="%sabout/">%s</a></li><li><a href="%sprivacy/">%s</a></li>'
            '<li><a href="%scontact/">%s</a></li><li><a href="%s" rel="noopener">%s</a></li></ul></div></div>'
            '<div class="wrap site-footer__note">%s</div>'
            '<div class="wrap site-footer__copy">© %d %s｜%s</div></footer>') % (
        p, LOGO, E(site["name"]), E(ui["footer_blurb"]),
        E(ui["footer_product"]), footer_links(L, "product"),
        E(ui["footer_docs"]), footer_links(L, "docs"),
        E(ui["footer_about"]), p, E(nav_label(L, "about")["label"]), p, E(ui["privacy"]), p, E(ui["contact"]),
        site["links"]["emu"], E(ui["source"]),
        E(ui["disclaimer"]), date.today().year, E(site["name"]), E(ui.get("studio", "")))


def breadcrumb(L, cur, title):
    ui = L["i18n"]["ui"]
    items = ['<li><a href="%s">%s</a></li>' % (L["prefix"], E(ui["home"]))]
    top = cur.split("/")[0] if cur else ""
    sec = next((i for i in site["nav"] if i["path"].strip("/") == top), None)
    if sec and sec["path"] != cur and (L["code"], sec["path"]) in pages:
        items.append('<li><a href="%s%s">%s</a></li>' % (L["prefix"], sec["path"], E(nav_label(L, sec["key"])["label"])))
    items.append('<li aria-current="page">%s</li>' % E(title))
    return '<nav class="breadcrumb" aria-label="%s"><ol>%s</ol></nav>' % (E(ui["breadcrumb"]), "".join(items))


def docs_sidebar(L, cur):
    ui = L["i18n"]["ui"]
    ch = next(i for i in site["nav"] if i["key"] == "docs")["children"]
    rows = []
    for c in ch:
        if (L["code"], c["path"]) not in pages:
            continue
        a = ' aria-current="page"' if c["path"] == cur else ""
        rows.append('<li><a href="%s%s"%s>%s</a></li>' % (L["prefix"], c["path"], a, E(nav_label(L, c["key"])["label"])))
    return '<aside class="docs-side"><nav aria-label="%s"><h2>%s</h2><ul>%s</ul></nav></aside>' % (
        E(ui["docs_toc"]), E(ui["docs_toc"]), "".join(rows))


BASE = """<!doctype html>
<html lang="%(lang)s">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>%(full_title)s</title>
<meta name="description" content="%(desc)s">
<meta name="robots" content="%(robots)s">
<link rel="canonical" href="%(canonical)s">
%(alternates)s
<meta property="og:type" content="website">
<meta property="og:site_name" content="%(site)s">
<meta property="og:locale" content="%(locale)s">
<meta property="og:url" content="%(canonical)s">
<meta property="og:title" content="%(full_title)s">
<meta property="og:description" content="%(desc)s">
<meta property="og:image" content="%(og_image)s">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Ponia">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="%(og_image)s">
<meta name="theme-color" content="#f8f5f1">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<script>try{var d=document.documentElement,t=localStorage.getItem("theme"),a=localStorage.getItem("accent");if(t==="dark")d.dataset.theme="dark";if(a)d.dataset.accent=a}catch(e){}</script>
%(langjs)s<link rel="stylesheet" href="/assets/css/site.css?v=%(v)s">
%(accent_css)s%(adsense)s%(jsonld)s</head>
<body class="%(cls)s">
%(header)s
<main id="main" class="site-main">
%(content)s
</main>
%(footer)s
<script src="/assets/js/site.js?v=%(v)s" defer></script>
</body>
</html>
"""


LANG_MAP = {"zh-tw": "zh-TW", "zh-hk": "zh-TW", "zh-mo": "zh-TW", "zh-hant": "zh-TW", "zh-cn": "zh-CN", "zh-sg": "zh-CN",
            "zh-hans": "zh-CN", "zh": "zh-CN", "en": "en", "es": "es", "pt": "pt", "ru": "ru", "ja": "ja", "fr": "fr", "de": "de"}

# Redirect by browser language (only on pages in the source language; the user agent carries no language, so read navigator.languages,
# i.e. the Accept-Language the browser sends). Skip crawlers, in-site navigation, and a language the user picked manually in the language menu.
LANG_JS = """<script>(function(){try{
var ua=navigator.userAgent||"";
if(/bot|crawl|spider|slurp|bingpreview|facebookexternalhit|embedly|lighthouse|headless|preview/i.test(ua))return;
var ref=document.referrer;if(ref&&ref.indexOf(location.origin)===0)return;
var P=%s,M=%s,t=null,s=null;
try{s=localStorage.getItem("lang")}catch(e){}
if(s&&P[s])t=s;
if(!t){var l=navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language||""];
for(var i=0;i<l.length&&!t;i++){var k=String(l[i]).toLowerCase();t=M[k]||M[k.split("-")[0]]||null}
if(!t&&l[0])t="en"}
if(t&&t!=="%s"&&P[t])location.replace(P[t]+location.pathname.replace(/^\\//,"")+location.search+location.hash)
}catch(e){}})()</script>
"""


def lang_redirect_js(L, url):
    if L["code"] != SRC_LANG or url == "404.html":
        return ""
    prefixes = {x["code"]: x["prefix"] for x in langs}
    return LANG_JS % (json.dumps(prefixes), json.dumps({k: v for k, v in LANG_MAP.items() if v in prefixes}), SRC_LANG)


APPS = {  # product page -> SoftwareApplication data
    "product/poniaemu/": dict(category="GameApplication", os="Android, Linux", version=site["version"], download="emu_releases"),
    "product/poniamdm/": dict(category="UtilitiesApplication", os="Windows 10, Windows 11", version=site["mdm_version"], download="mdm_releases"),
}


def jsonld(L, url, pg):
    """結構化資料：首頁 Organization + WebSite、產品頁 SoftwareApplication、內頁 BreadcrumbList"""
    if url == "404.html":
        return ""
    base, ui = site["url"], L["i18n"]["ui"]
    here = base + L["prefix"] + url
    desc = pg["meta"].get("description", L["i18n"]["description"])
    org = {"@type": "Organization", "@id": base + "/#org", "name": site["name"], "url": base + "/",
           "logo": base + "/assets/logo-512.png", "sameAs": [site["links"]["emu"], site["links"]["mdm"]]}
    if ui.get("studio"):
        org["alternateName"] = ui["studio"]
    graph = []
    if url == "":
        graph.append(org)
        graph.append({"@type": "WebSite", "@id": base + L["prefix"] + "#site", "url": base + L["prefix"], "name": site["name"],
                      "description": desc, "inLanguage": L["hreflang"], "publisher": {"@id": base + "/#org"}})
    else:
        top = url.split("/")[0]
        sec = next((i for i in site["nav"] if i["path"].strip("/") == top), None)
        items = [(ui["home"], base + L["prefix"])]
        if sec and sec["path"] != url and (L["code"], sec["path"]) in pages:
            items.append((nav_label(L, sec["key"])["label"], base + L["prefix"] + sec["path"]))
        items.append((pg["meta"].get("title", site["name"]), here))
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": n + 1, "name": name, "item": link} for n, (name, link) in enumerate(items)]})
    if url in APPS:
        a = APPS[url]
        graph.append({"@type": "SoftwareApplication", "name": pg["meta"].get("title", ""), "url": here, "description": desc,
                      "applicationCategory": a["category"], "operatingSystem": a["os"], "softwareVersion": a["version"],
                      "downloadUrl": base + L["prefix"] + "download/", "image": base + "/assets/logo-512.png",
                      "inLanguage": L["hreflang"], "publisher": {"@id": base + "/#org"},
                      "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}})
        if url != "" and not any(g.get("@id") == base + "/#org" for g in graph):
            graph.append(org)
    data = {"@context": "https://schema.org", "@graph": graph}
    return '<script type="application/ld+json">%s</script>\n' % json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def render(L, url, pg):
    meta, body = pg["meta"], pg["body"]
    ui = L["i18n"]["ui"]
    layout = meta.get("layout", "page")
    title = meta.get("title", site["name"])
    desc = meta.get("description", L["i18n"]["description"])
    lead = meta.get("lead", "")
    body = body.replace("{{version}}", site["version"]).replace("{{mdm_version}}", site["mdm_version"])
    for k, v in site["links"].items():
        body = body.replace("{{link:%s}}" % k, v)
    body = body.replace("{{p}}", L["prefix"]).replace("{{lang}}", L["code"].lower()).replace("{{assetver}}", site_ver)
    body = body.replace("{{changelog}}", changelog_html(L["code"])).replace("{{changelog_latest}}", changelog_html(L["code"], latest_only=True))
    body = re.sub(r"<!--ad:(\w+)-->", lambda m: ad(m.group(1), ui), body)

    if layout == "home":
        content = '<div class="wrap">%s</div>' % body
        full_title = "%s%s%s" % (site["name"], L["i18n"]["title_sep"], L["i18n"]["tagline"])
    else:
        head = '%s<header class="page-head"><h1>%s</h1>%s</header>' % (
            breadcrumb(L, url, title), E(title), '<p class="lead">%s</p>' % lead if lead else "")
        article = '<article class="prose">%s</article>' % body
        if layout == "docs":
            article = '<div class="docs-grid">%s<div class="docs-main">%s%s</div></div>' % (
                docs_sidebar(L, url), article, ad("article_end", ui))
        elif meta.get("ads", "yes") != "no":
            article += ad("article_end", ui) if layout == "product" else ""
        content = '<div class="wrap">%s%s</div>' % (head, article)
        full_title = "%s%s%s" % (title, L["i18n"]["title_sep"], site["name"])
    if meta.get("ads", "yes") != "no":
        content += '<div class="wrap">%s</div>' % ad("footer_banner", ui)

    alts = []
    for X in langs:
        if (X["code"], url) in pages:
            alts.append('<link rel="alternate" hreflang="%s" href="%s%s%s">' % (X["hreflang"], site["url"], X["prefix"], url))
    if (site["x_default"], url) in pages:
        xd = next(x for x in langs if x["code"] == site["x_default"])
        alts.append('<link rel="alternate" hreflang="x-default" href="%s%s%s">' % (site["url"], xd["prefix"], url))
    adsense = ""
    if site["adsense_client"]:
        adsense = '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=%s" crossorigin="anonymous"></script>\n' % site["adsense_client"]
    return BASE % dict(
        lang=L["hreflang"], full_title=E(full_title), desc=E(desc), robots="noindex" if url == "404.html" else "index,follow",
        canonical=site["url"] + L["prefix"] + url, alternates="\n".join(alts), site=E(site["name"]), locale=L["locale"],
        v=site_ver, adsense=adsense, accent_css=accent_css(), langjs=lang_redirect_js(L, url),
        og_image=site["url"] + "/assets/og-default.png", jsonld=jsonld(L, url, pg), cls="page-" + layout, header=header_html(L, url), footer=footer_html(L), content=content)


# ---------- Output ----------
if DIST.exists():
    shutil.rmtree(DIST)
DIST.mkdir(parents=True)
for sub in ("assets",):
    if (SRC / sub).exists():
        shutil.copytree(SRC / sub, DIST / sub)
for f in (SRC / "static").glob("*") if (SRC / "static").exists() else []:
    shutil.copy(f, DIST / f.name)

urls = []
for (code, url), pg in sorted(pages.items()):
    L = next(x for x in langs if x["code"] == code)
    out = DIST / L["dir"] / (url if url.endswith(".html") else url + "index.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(L, url, pg), "utf-8")
    if url != "404.html":
        urls.append((L["prefix"] + url, code, url))

sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">']
for loc, code, url in urls:
    sm.append("<url><loc>%s%s</loc><lastmod>%s</lastmod>" % (site["url"], loc, pages[(code, url)]["lastmod"]))
    for X in langs:
        if (X["code"], url) in pages:
            sm.append('<xhtml:link rel="alternate" hreflang="%s" href="%s%s%s"/>' % (X["hreflang"], site["url"], X["prefix"], url))
    sm.append("</url>")
sm.append("</urlset>")
(DIST / "sitemap.xml").write_text("\n".join(sm), "utf-8")
(DIST / "robots.txt").write_text("User-agent: *\nAllow: /\nSitemap: %s/sitemap.xml\n" % site["url"], "utf-8")
print("built %d pages, %d language(s) -> %s%s" % (len(pages), len(langs), DIST, " [prod]" if PROD else ""))
