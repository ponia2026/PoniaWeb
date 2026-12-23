# PoniaWeb

Source for [ponia.org](https://ponia.org): a zero-dependency static site generator (`build.py`, standard library
only) covering PoniaEmu, PoniaMDM and the rest of the Ponia family, in nine languages.

## Layout

- `site.json` — site structure, languages, theme accent colors, external links.
- `i18n/zh-TW.json` — interface strings for the source language (Traditional Chinese).
- `src/` — Traditional Chinese pages (the source content); other languages are not separate page files.
- `translate/segments.json` — every translatable sentence, numbered; `translate/<code>.json` holds that
  language's translation for each number. A sentence that has no translation yet falls back to the
  Traditional Chinese original rather than breaking the build.
- `tools/` — helper scripts (regenerating `zh-CN.json` from Traditional Chinese via OpenCC, turning
  screenshots into the WebP images used on the site).

## Building

```sh
python build.py            # dev build: shows a placeholder where an ad slot would be
python build.py --prod     # production build: ad slots are empty until AdSense is configured
python build.py --fetch    # also ask GitHub for PoniaEmu's latest release tag to show as the version
python build.py --dump     # after editing src/ or i18n/, regenerate translate/segments.json
```

`build.py` only uses the standard library. `tools/make_zhcn.py` needs `opencc-python-reimplemented`;
`tools/make_shots.py` needs `Pillow`. Output goes to `dist/`.

## Adding a new sentence

1. Edit `src/*.html` or `i18n/zh-TW.json`.
2. Run `python build.py --dump` — this assigns new sentences a number in `translate/segments.json`.
3. Add that number's translation to each `translate/<code>.json` (the build still works, and shows the
   Traditional Chinese original, for any number you haven't translated yet).

## Deployment

`.github/workflows/deploy.yml` builds the site and publishes it to the Cloudflare Pages project `ponia`
with Wrangler. It only runs when triggered manually (the "Run workflow" button on the Actions tab) or on
a push to `main` — there is no schedule. It needs one repository secret, `CLOUDFLARE_API_TOKEN` (a token
scoped to "Cloudflare Pages: Edit").
