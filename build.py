#!/usr/bin/env python3
"""Builds the Brainnova Studio site into dist/ from games.json and the games' builds.

    python3 build.py                  build dist/ (uses .bundles/ if present)
    python3 build.py --fetch          first download every game's latest build into .bundles/
    python3 build.py --serve          build, then preview on http://localhost:8800/BrainnovaStudio/games/

Everything is served under theramlakhan.com/BrainnovaStudio/:

    games/                    every game, same buttons in the same order
    games/<slug>/             the game's page (+ help/, privacy/, <slug>.apk)
    test/<slug>/              "Play early": join closed testing in three steps
    play/<slug>/              play in the browser
    engine/<godot>/           the shared Godot web engine (one download for every game)
    games.json                where every game stands

A game's "status" in games.json decides every button:

    development     Coming soon. A game with web_release can ship on the web and as an APK before Google Play.
    closed-testing  Play early (testing page) + Play in browser.
    published       Get it on Google Play + Play in browser.

Each game's CI pushes its latest build (APK, web pack, help and privacy pages) to
this repo's branch build/<slug> with tools/ship.sh; the Pages workflow fetches
those branches (--fetch) and builds the site from them.
"""

import datetime
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
DIST = ROOT / "dist"
BUNDLES = ROOT / ".bundles"
CACHE = ROOT / ".cache"
REPO = "ramlakhanmadheshiya/BrainnovaStudio"

STATUSES = ("development", "closed-testing", "published")
ORDER = {"published": 0, "closed-testing": 1, "development": 2}

e = html.escape


def load():
    data = json.loads((ROOT / "games.json").read_text())
    seen = set()
    for g in data["games"]:
        assert g["status"] in STATUSES, f"{g['slug']}: unknown status {g['status']!r}"
        assert g["slug"] not in seen, f"duplicate slug {g['slug']}"
        seen.add(g["slug"])
        assert (ROOT / "media" / g["slug"] / "icon.svg").exists(), f"{g['slug']}: media/{g['slug']}/icon.svg missing"
        d = g["dates"]
        # The date a card shows: the latest milestone it has reached.
        g["_date"] = d.get("published") or d.get("testing") or d["started"]
    data["games"].sort(key=lambda g: (ORDER[g["status"]], -datetime.date.fromisoformat(g["_date"]).toordinal()))
    for a in data.setdefault("apps", []):
        assert a["status"] in STATUSES, f"{a['slug']}: unknown status {a['status']!r}"
        assert (ROOT / "media" / a["slug"] / a.get("icon", "icon.svg")).is_file(), f"{a['slug']}: missing app icon"
        d = a["dates"]
        a["_date"] = d.get("published") or d.get("testing") or d["started"]
    data["apps"].sort(key=lambda a: (ORDER[a["status"]], -datetime.date.fromisoformat(a["_date"]).toordinal()))
    return data


def nice_date(s):
    if not s:
        return ""
    d = datetime.date.fromisoformat(s)
    return f"{d.day} {d.strftime('%b %Y')}"


def short_hash(path):
    return hashlib.sha1(path.read_bytes()).hexdigest()[:10]


def A(name):
    """URL of a site asset, versioned by its content. Cloudflare tells browsers to
    keep these for hours, so a changed file must get a new URL to be seen."""
    return f"/BrainnovaStudio/assets/{name}?v={short_hash(SRC / 'assets' / name)}"


def SW():
    """The service worker sits at the site root (to cover every page); versioned like
    the assets, because Cloudflare's edge keeps .js files for hours too."""
    return f"/BrainnovaStudio/sw.js?v={short_hash(SRC / 'assets' / 'sw.js')}"


def links(studio, g):
    """Every URL a game can point to, in one place."""
    base = studio["base"]
    pkg = g["package"]
    return {
        "store": f"https://play.google.com/store/apps/details?id={pkg}",
        "optin": f"https://play.google.com/apps/testing/{pkg}",
        "group": f"https://groups.google.com/g/{studio['testers_group']}",
        "page": f"{base}/games/{g['slug']}/",
        "help": f"{base}/games/{g['slug']}/help/",
        "privacy": f"{base}/games/{g['slug']}/privacy/",
        "test": f"{base}/test/{g['slug']}/",
        "play": f"{base}/play/{g['slug']}/",
        "icon": f"{base}/media/{g['slug']}/icon.svg?v={short_hash(ROOT / 'media' / g['slug'] / 'icon.svg')}",
    }


def app_links(studio, a):
    base = studio["base"]
    pkg = a["package"]
    icon = a.get("icon", "icon.svg")
    return {
        "store": f"https://play.google.com/store/apps/details?id={pkg}",
        "page": f"{base}/Apps/{a['slug']}/",
        "help": f"{base}/Apps/{a['slug']}/help/",
        "privacy": f"{base}/Apps/{a['slug']}/privacy/",
        "apk": a.get("apk_url") or "",
        "icon": f"{base}/media/{a['slug']}/{icon}?v={short_hash(ROOT / 'media' / a['slug'] / icon)}",
    }

ICONS = {
    "gplay": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.6 2.3 13.4 12l-9.8 9.7a1.6 1.6 0 0 1-.6-1.3V3.6c0-.5.2-1 .6-1.3Z" fill="#00d3ff"/><path d="m16.8 8.6-3.4 3.4-9.8-9.7c.4-.3 1-.4 1.6-.1l11.6 6.4Z" fill="#00f076"/><path d="m16.8 15.4-11.6 6.4c-.6.3-1.2.2-1.6-.1l9.8-9.7 3.4 3.4Z" fill="#ff3a44"/><path d="M20.5 10.6c1 .6 1 2.2 0 2.8l-3.7 2-3.4-3.4 3.4-3.4 3.7 2Z" fill="#ffd500"/></svg>',
    "flask": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3h6M10 3v6.2L4.6 18.4A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.4-2.6L14 9.2V3"/><path d="M7.5 15h9"/></svg>',
    "browser": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 9h18"/><path d="m10.5 12.5 4 2.5-4 2.5z" fill="currentColor"/></svg>',
    "hammer": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m15 12-8.4 8.4a2 2 0 0 1-2.8-2.8L12.2 9"/><path d="m17.6 14.6 4-4-6.2-6.2a4 4 0 0 0-5.6 0l-.8.8 7.8 7.8 2.4-2.4"/></svg>',
    "info": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
    "arrow": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    "back": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>',
    "check": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
    "share": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15V3M7.5 7.5 12 3l4.5 4.5"/><path d="M5 12v6.5A2.5 2.5 0 0 0 7.5 21h9a2.5 2.5 0 0 0 2.5-2.5V12"/></svg>',
    "download": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12M7.5 10.5 12 15l4.5-4.5"/><path d="M5 19h14"/></svg>',
    "sun": '<svg class="sun" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/></svg>',
    "moon": '<svg class="moon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linejoin="round"><path d="M21 13.2A9 9 0 0 1 10.8 3 9.1 9.1 0 1 0 21 13.2Z"/></svg>',
    "menu": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 6h18M3 12h18M3 18h18"/></svg>',
    "external": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 19 19 5M6 5h13v13"/></svg>',
    "play": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="M6 4.5a1.5 1.5 0 0 1 2.25-1.3l13 7.5a1.5 1.5 0 0 1 0 2.6l-13 7.5A1.5 1.5 0 0 1 6 19.5z"/></svg>',
    "search": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="7.3"/><path d="m16 16 5 5"/></svg>',
    "dice": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><g transform="rotate(15 12 12)"><rect x="3.5" y="3.5" width="17" height="17" rx="4"/><path d="M8 8h.1m7.9 0h.1M12 12h.1M8 16h.1m7.9 0h.1" stroke-width="2.6"/></g></svg>',
}

LOGO = f'<img class="logo" src="{A("logo.svg")}" width="34" height="34" alt="">'

# Runs before first paint, so nothing flashes:
# - the theme the visitor picked (light by default);
# - which device this is:
#   android = can install from Google Play (phones, tablets, TV, Chromebooks);
#   apple   = iPhone, iPad, Mac: full game in the browser, every ad type;
#   other   = Windows, Linux, ...: the first levels in the browser.
#   ?as=android|apple|other previews another device (kept for this tab).
PLATFORM_JS = """<script>
(function(){var h=document.documentElement,q=new URLSearchParams(location.search).get('as'),s,t;
try{t=localStorage.getItem('bn-theme');if(q)sessionStorage.setItem('bn-as',q);s=sessionStorage.getItem('bn-as')}catch(_){s=q}
h.dataset.theme=t==='dark'?'dark':'light';
var u=navigator.userAgent,p='other',d=navigator.userAgentData;
if(/Android|CrOS/i.test(u)||(d&&/Android|Chrome OS/i.test(d.platform||''))||(/Linux/i.test(u)&&navigator.maxTouchPoints>1))p='android';
else if(/iPhone|iPad|iPod|Macintosh/i.test(u))p='apple';
if(s==='android'||s==='apple'||s==='other')p=s;
h.dataset.platform=p;h.classList.add('js');window.BN_PLATFORM=p})();
</script>"""


def head(studio, title, desc, path, extra="", robots=""):
    base = studio["base"]
    url = studio["origin"] + path
    robots_tag = f'\n<meta name="robots" content="{robots}">' if robots else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">{robots_tag}
<meta name="theme-color" content="#ffffff">
<link rel="preload" href="{base}/assets/dm-sans.woff2" as="font" type="font/woff2" crossorigin>
<link rel="canonical" href="{e(url)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{e(studio['name'])}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(url)}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{A('logo.svg')}" type="image/svg+xml">
<link rel="stylesheet" href="{A('studio.css')}">
{PLATFORM_JS}
{extra}
</head>"""


def nav(studio, active, is_library):
    base = studio["base"]

    def item(key, label, href):
        cur = ' aria-current="page"' if key == active else ""
        return f'<a href="{href}"{cur}>{label}</a>'

    search = (f'<button class="nav-button" type="button" data-search aria-label="Find a game" '
              f'aria-haspopup="dialog">{ICONS["search"]}</button>') if is_library else ""
    return f"""<a class="skip" href="#content">Skip to content</a>
<header class="nav" data-nav>
  <div class="wrap nav-inner">
    <a class="brand" href="{base}/games/">{LOGO}<span>Brainnova <span>Studio</span></span></a>
    <nav class="nav-links" id="site-links" aria-label="Site">
      {item('games', 'Games', f'{base}/games/')}
      {item('apps', 'Apps', f'{base}/Apps/')}
      {item('test', 'Play early', f'{base}/test/')}
      <a href="/">Ramlakhan {ICONS['external']}</a>
    </nav>
    <div class="nav-controls">
      {search}
      <button class="nav-button theme" type="button" data-theme-toggle aria-label="Switch theme">{ICONS['sun']}{ICONS['moon']}</button>
      <button class="nav-button menu" type="button" data-menu aria-label="Menu" aria-expanded="false" aria-controls="site-links">{ICONS['menu']}</button>
    </div>
  </div>
</header>"""


def footer(studio):
    base = studio["base"]
    year = datetime.date.today().year
    return f"""<footer class="foot">
  <div class="wrap foot-inner">
    <div class="foot-brand">{LOGO}<div><strong>{e(studio['name'])}</strong><span>Apps and games for Android and the web, made by {e(studio['owner'])}.</span></div></div>
    <nav class="foot-links" aria-label="Footer">
      <a href="{base}/games/">Games</a>
      <a href="{base}/Apps/">Apps</a>
      <a href="{base}/test/">Play early</a>
      <a href="mailto:{e(studio['support'])}">{e(studio['support'])}</a>
    </nav>
    <p class="foot-copy">© {year} {e(studio['owner'])}. Games made with Godot. Google Play is a trademark of Google LLC.</p>
  </div>
</footer>"""


# Engine files the service worker downloads in the background on studio pages
# (filled in by build() once it knows which engines the games use).
WARM = []


def page(studio, title, desc, path, active, body, scripts="", extra_head="", robots=""):
    is_library = path == f"{studio['base']}/games/"
    gallery = f"""<dialog class="viewer" aria-label="Screenshots" data-viewer>
  <button class="nav-button" type="button" aria-label="Close screenshot" data-dismiss>×</button>
  <img alt="">
  <div>
    <button class="nav-button" type="button" aria-label="Previous screenshot" data-prev>{ICONS['back']}</button>
    <span aria-live="polite"></span>
    <button class="nav-button" type="button" aria-label="Next screenshot" data-next>{ICONS['arrow']}</button>
  </div>
</dialog>""" if is_library or 'data-gallery' in body else ""
    warm = f'<script>window.BN_WARM={json.dumps(WARM)};window.BN_SW="{SW()}";</script>' if WARM and active == "games" else ""
    return f"""{head(studio, title, desc, path, extra_head, robots)}
<body class="{'library' if is_library else 'studio'}">
{nav(studio, active, is_library)}
<main id="content">
{body}
</main>
{footer(studio)}
{gallery}
{warm}
<script src="{A('studio.js')}" defer></script>
{scripts}
</body>
</html>
"""


# --------------------------------------------------------------------------- the buttons

STATUS_LABEL = {"published": "On Google Play", "closed-testing": "Closed testing", "development": "In development",
                "web-release": "Available on web"}


def catalog_status(g):
    if g["status"] == "development" and g.get("web_release"):
        return "web-release"
    return g["status"]


def slot_store(g, L):
    s = g["status"]
    if s == "published":
        return f'<a class="btn btn-primary" href="{L["store"]}" rel="noopener">{ICONS["gplay"]}<span>Google Play</span></a>'
    if s == "closed-testing":
        return f'<a class="btn btn-primary" href="{L["test"]}">{ICONS["flask"]}<span>Play early</span></a>'
    return f'<span class="btn btn-primary is-off" aria-disabled="true">{ICONS["hammer"]}<span>Coming soon</span></span>'


def slot_web(g, L, free, *, compact=False):
    if g["status"] == "development" and not g.get("web_release"):
        return f'<span class="btn btn-glass is-off web-only" aria-disabled="true">{ICONS["browser"]}<span>Play in browser<small>Soon</small></span></span>'
    android_preview = g["status"] == "development" and g.get("android_browser")
    mobile_class = " web-mobile" if android_preview else ""
    play_url = L["play"] + ("?play" if android_preview else "")
    if compact:
        limit = "" if g.get("web_full") else f'<small class="only-other">First {free} levels</small>'
        return (f'<a class="btn web-only{mobile_class}" href="{play_url}">{ICONS["play"]}'
                f'<span>Play in browser{limit}</span></a>')
    scope = ('<small>Full game</small>' if g.get("web_full") else
             f'<small class="only-apple">Full game</small><small class="only-other">First {free} levels</small>')
    return f'<a class="btn btn-glass web-only{mobile_class}" href="{play_url}">{ICONS["browser"]}<span>Play in browser{scope}</span></a>'


def actions(studio, g, free):
    L = links(studio, g)
    status = catalog_status(g)
    store = slot_store(g, L)
    if status == "web-release":
        label = "Get APK" if g.get("android_browser") else "Android preview"
        store = (f'<a class="btn btn-primary android-only" href="{L["page"]}#android">'
                 f'{ICONS["download"]}{label}</a>')
    web = slot_web(g, L, free, compact=True) if status != "development" else ""
    more = (f'<button class="btn details" type="button" data-details="{e(g["slug"])}" '
            f'aria-label="Details about {e(g["name"])}">Details {ICONS["arrow"]}</button>')
    return f'<div class="play-options">{web}{store}{more}</div>'


def date_line(g):
    d = g["dates"]
    if g["status"] == "published" and d.get("published"):
        return f'Released <time datetime="{d["published"]}">{nice_date(d["published"])}</time>'
    if g["status"] == "closed-testing" and d.get("testing"):
        return f'Testing since <time datetime="{d["testing"]}">{nice_date(d["testing"])}</time>'
    return f'Started <time datetime="{d["started"]}">{nice_date(d["started"])}</time>'


def style_vars(g, i=None):
    c = g["colors"]
    extra = f";--i:{i}" if i is not None else ""
    return f"--g-bg:{c['bg']};--g-accent:{c['accent']};--g-glow:{c['glow']}{extra}"


def screen_stack(name, sources, icon, index=0):
    shots = []
    for i, src in enumerate(sources):
        loading = "eager" if index == 0 and i < 3 else "lazy"
        hidden = " hidden" if i >= 3 else ""
        shots.append(f'<a class="screen" href="{e(src)}"{hidden}>'
                     f'<img src="{e(src)}" alt="{name} screenshot {i + 1}" width="562" height="1000" loading="{loading}"></a>')
    if not shots:
        shots.append(f'<img class="fallback-icon" src="{icon}" alt="">')
    return f'<div class="screens" data-gallery>{"".join(shots)}</div>'


def showcase(studio, g, free, index):
    L = links(studio, g)
    slug, name = e(g["slug"]), e(g["name"])
    title = name if catalog_status(g) == "development" else f'<a href="{L["page"]}">{name}</a>'
    facts = "".join(f'<li>{e(fact)}</li>' for fact in g["facts"][:2])
    return f"""<section class="showcase game" id="show-{slug}" data-slug="{slug}" aria-labelledby="title-{slug}"
    style="{style_vars(g)}">
  <div class="wrap feature-inner">
    <div class="intro">
      <img class="app-icon" src="{L['icon']}" alt="" width="80" height="80">
      <h2 id="title-{slug}">{title}</h2>
      <p>{e(g.get("summary") or g["tagline"])}</p>
      <ul class="game-facts">{facts}</ul>
      {actions(studio, g, free)}
    </div>
    {screen_stack(name, g["_shots"], L["icon"], index)}
  </div>
</section>"""


def game_finder(studio, games):
    filters = [("all", "All"), ("web-release", "Web releases"), ("closed-testing", "Play early"),
               ("published", "Google Play"), ("development", "In the works")]
    statuses = {catalog_status(g) for g in games}
    buttons = "".join(
        f'<button type="button" data-filter="{key}" aria-pressed="{str(key == "all").lower()}">{label}</button>'
        for key, label in filters if key == "all" or key in statuses)
    results = "".join(
        f'<a href="#show-{e(g["slug"])}" data-status="{catalog_status(g)}">'
        f'<img src="{links(studio, g)["icon"]}" alt="" width="40" height="40">'
        f'<strong>{e(g["name"])}</strong><span>{STATUS_LABEL[catalog_status(g)]}</span>{ICONS["arrow"]}</a>'
        for g in games)
    return f"""<dialog class="finder" data-finder aria-label="Find a game">
  <div class="query">{ICONS["search"]}<input type="search" aria-label="Search games" placeholder="Search games" autofocus>
    <button class="nav-button" aria-label="Close search" type="button" data-close-search>×</button>
  </div>
  <div class="filters" role="group" aria-label="Filter games">{buttons}</div>
  <div class="results">{results}</div>
  <p hidden role="status">No games found. Try a different name or filter.</p>
  <button class="btn" type="button" data-surprise>{ICONS["dice"]}Surprise me</button>
</dialog>"""


def games_page(data):
    studio = data["studio"]
    games = data["games"]
    free = data["web"]["free_levels"]
    catalog = [g for g in games if "catalog_position" not in g]
    positioned = sorted((g for g in games if "catalog_position" in g), key=lambda g: g["catalog_position"])
    for g in positioned:
        catalog.insert(g["catalog_position"] - 1, g)
    features = [showcase(studio, g, free, i) for i, g in enumerate(catalog)]
    tabs = "".join(
        f'<a href="#show-{e(g["slug"])}"><img src="{links(studio, g)["icon"]}" width="44" height="44" alt="">'
        f'<span>{e(g["name"])}</span></a>' for g in catalog)
    early = ""
    if any(g["status"] == "closed-testing" for g in games):
        early = f"""<aside class="early wrap">
  <div><h2>Play early</h2><p>Test new Android games before they launch on Google Play.</p></div>
  <a class="btn" href="{studio['base']}/test/">Become a tester {ICONS['arrow']}</a>
</aside>"""

    body = f"""<h1 class="sr-only">Games by Brainnova Studio</h1>
{features[0]}
<nav class="game-index" id="games" aria-label="Jump to a game"><div class="wrap">{tabs}</div></nav>
{"".join(features[1:])}
{early}
{game_finder(studio, catalog)}
<dialog class="sheet" data-sheet aria-labelledby="sheet-title"><div class="sheet-body" data-sheet-body></div></dialog>"""
    public = [{k: g[k] for k in ("slug", "name", "tagline", "blurb", "hint", "status", "dates", "facts")}
              | {"links": links(studio, g), "shots": g["_shots"], "web_release": g.get("web_release", False)} for g in games]
    scripts = f'<script>window.BN_GAMES={json.dumps(public, separators=(",", ":"))};</script>'
    preview = next((g["_shots"][0] for g in catalog if g["_shots"]), A("logo.svg"))
    extra = f"""<meta property="og:image" content="{studio['origin']}{preview}">
<link rel="stylesheet" href="{A('library.css')}">"""
    return page(studio, "Games · Brainnova Studio", "Play Brainnova Studio’s puzzle and arcade games in your browser or on Android.",
                f"{studio['base']}/games/", "games", body, scripts, extra)


def journey(g):
    step = {"development": 0, "closed-testing": 1, "published": 2}[g["status"]]
    d = g["dates"]
    stages = [("Started", d["started"], ""), ("Closed testing", d.get("testing"), "Now" if step >= 1 else "Next"),
              ("Google Play", d.get("published"), "Soon")]
    items = []
    for i, (title, date, idle) in enumerate(stages):
        cls = "done" if i < step else ("now done" if i == step else "")
        items.append(f'<li class="{cls}"><b>{title}</b><span>{e(nice_date(date)) if date else idle}</span></li>')
    return f'<ol class="journey" style="--p:{step / 2}">{"".join(items)}</ol>'


def game_page(data, g, bundle):
    studio = data["studio"]
    L = links(studio, g)
    free = data["web"]["free_levels"]
    s = g["status"]
    shots = "".join(
        f'<a href="{e(src)}"><img src="{e(src)}" alt="{e(g["name"])} screenshot {i}" loading="lazy" decoding="async"></a>'
        for i, src in enumerate(g["_shots"], 1))
    facts = "".join(f"<li>{e(f)}</li>" for f in g.get("facts", []))
    status = catalog_status(g)
    store = "" if status == "web-release" else slot_store(g, L)
    apk = ""
    if bundle.get("apk") and s != "published":
        apk_label = "Android preview APK" if catalog_status(g) == "web-release" else "Android APK"
        apk = (f'<a class="gp-apk" id="android" href="{e(bundle["apk"]["url"])}" download>{ICONS["download"]}'
               f'{apk_label} · v{e(bundle.get("version", ""))} · {bundle["apk"]["mb"]} MB</a>')
    docs = []
    if bundle.get("help"):
        docs.append(f'<a class="btn btn-ghost" href="{L["help"]}">How to play</a>')
    if bundle.get("privacy"):
        docs.append(f'<a class="btn btn-ghost" href="{L["privacy"]}">Privacy</a>')
    docs.append(f'<a class="btn btn-ghost" href="mailto:{e(studio["support"])}?subject={e(g["name"])}">Support</a>')
    if s == "closed-testing":
        docs.insert(0, f'<a class="btn btn-ghost" href="{L["test"]}">Become a tester</a>')
    body = f"""<section class="gp-hero game-detail">
  <div class="wrap">
    <img class="gp-icon" src="{L['icon']}" alt="" width="168" height="168">
    <div>
      <span class="badge badge-{status}"><i></i>{STATUS_LABEL[status]}</span>
      <h1>{e(g['name'])}</h1>
      <p class="lede">{e(g['tagline'])}</p>
      <p class="game-date">{date_line(g)}</p>
      <div class="actions">{store}{slot_web(g, L, free)}</div>
      {apk}
    </div>
  </div>
</section>
<section class="gp-main">
  <div class="wrap">
    <div class="gp-about reveal">
      <div><h2>About</h2><p>{e(g['blurb'])}</p><ul class="facts">{facts}</ul></div>
      <div class="gp-card">
        <div><h3>How to play</h3><p>{e(g.get('hint') or g['tagline'])}</p></div>
        <div><h3>Journey</h3>{journey(g)}</div>
      </div>
    </div>
    {f'<div class="reveal"><h2>Look inside</h2><div class="gp-shots" data-gallery>{shots}</div></div>' if shots else ''}
    <div class="gp-links reveal">{''.join(docs)}</div>
  </div>
</section>"""
    robots = "noindex" if s == "development" and not g.get("web_release") else ""
    extra = f'<meta property="og:image" content="{studio["origin"]}{g["_shots"][0] if g["_shots"] else L["icon"]}">'
    return page(studio, f"{g['name']} · Brainnova Studio", f"{g['name']}: {g['tagline']} {g['blurb']}",
                L["page"], "games", body, extra_head=extra, robots=robots)


def doc_page(data, g, kind, raw):
    """A game's help or privacy page, in the studio's design. The text comes from
    the game repo's web/<kind>/index.html (its <main>)."""
    studio = data["studio"]
    L = links(studio, g)
    m = re.search(r"<main[^>]*>(.*)</main>", raw, re.S)
    inner = m.group(1) if m else raw
    inner = (inner.replace('href="/games/"', f'href="{studio["base"]}/games/"')
             .replace('href="../play/"', f'href="{L["play"]}"')
             .replace('src="../icon.svg"', f'src="{L["icon"]}"')
             .replace('href="../help/"', f'href="{L["help"]}"')
             .replace('href="../privacy/"', f'href="{L["privacy"]}"'))
    other = "privacy" if kind == "help" else "help"
    nav_links = (f'<a class="btn btn-ghost" href="{L["page"]}">{ICONS["back"]}<span>{e(g["name"])}</span></a>'
                 f'<a class="btn btn-ghost" href="{L[other]}">{"Privacy" if other == "privacy" else "How to play"}</a>')
    body = f'<div class="doc-wrap"><article class="doc"><nav class="doc-nav" aria-label="{e(g["name"])}">{nav_links}</nav>{inner}</article></div>'
    title = "Privacy" if kind == "privacy" else "How to play"
    return page(studio, f"{title} · {g['name']} · Brainnova Studio", f"{g['name']}: {title.lower()}.", L[kind], "games", body)


def feature_head(studio, preview):
    return f"""<meta property="og:image" content="{e(studio['origin'] + preview)}">
<link rel="stylesheet" href="{A('library.css')}">
<link rel="stylesheet" href="{A('features.css')}">"""


def handoff(url, heading, hint):
    return f"""<div class="handoff" data-qr="{e(url)}" hidden>
  <div class="qr" data-qr-box role="img" aria-label="QR code for {e(url)}"></div>
  <div><h3>{e(heading)}</h3><p>{e(hint)}</p></div>
</div>"""


def test_steps(studio, g):
    L = links(studio, g)
    name = e(g["name"])
    url = studio["origin"] + L["test"]
    steps = [
        ("group", "Join the testers group", "Open Google Groups and choose <strong>Join group</strong>. If the button is missing on your phone, try the desktop site.",
         "Google Groups", ICONS["external"]),
        ("optin", f"Opt in to {name}", "Select <strong>Become a tester</strong>. It can take a few minutes for Google to recognize your group membership.",
         "Open invitation", ICONS["external"]),
        ("install", "Install and play", "After opting in, open Google Play with the same account and install the game. Keep it installed for two weeks and play a few times.",
         "Google Play", ICONS["gplay"]),
    ]
    rows = []
    for i, (key, title, copy, label, icon) in enumerate(steps, 1):
        target = L["store" if key == "install" else key]
        rows.append(f"""<li class="step">
      <span class="step-n" aria-hidden="true">{i}</span>
      <div><h3>{title}</h3><p>{copy}</p>
        <div class="step-controls">
          <a class="btn" href="{target}" target="_blank" rel="noopener">{label} {icon}</a>
          <label><input type="checkbox" data-step="{key}" aria-label="Mark step {i} as done">Done</label>
        </div>
      </div>
    </li>""")
    return f"""<section class="wrap enrollment" id="join" aria-labelledby="join-title" data-steps="{e(g['slug'])}">
  <div class="join-intro">
    <h2 id="join-title">Join the test</h2>
    <p>Use the same Google account for all three steps. Check them off as you go.</p>
    <div class="progress" aria-live="polite"><div class="bar"><i data-progress></i></div><p data-progress-text>0 of 3 done</p></div>
    {handoff(url + "#join", "Open on Android", "Scan with your phone to follow these steps there.")}
  </div>
  <ol class="steps">{"".join(rows)}</ol>
</section>
<section class="wrap questions" aria-labelledby="faq-title">
  <div class="faq">
    <h2 id="faq-title">Common questions</h2>
    <details><summary>Does testing cost anything?</summary><p>Testing is free. Google Play delivers updates while you’re enrolled.</p></details>
    <details><summary>Can I play on iPhone or iPad?</summary><p>The Google Play test is for Android. On iPhone, iPad and Mac, you can <a href="{L['play']}">play {name} in your browser</a>.</p></details>
    <details><summary>Why can’t I find the game on Google Play?</summary><p>Sign in with the Google account you used to join the testers group. Check that you accepted <a href="{L['optin']}" target="_blank" rel="noopener">the invitation</a> before opening the store link. If the page is still unavailable after a few minutes, <a href="mailto:{e(studio['support'])}">contact the studio</a>.</p></details>
    <details><summary>How do I send feedback?</summary><p>Email <a href="mailto:{e(studio['support'])}">{e(studio['support'])}</a> or leave private feedback on the game’s Google Play page.</p></details>
    <details><summary>Can I leave the test?</summary><p>Yes. Open <a href="{L['optin']}" target="_blank" rel="noopener">the invitation</a> and choose to leave the test.</p></details>
  </div>
  <div class="invite">
    <h2>Invite a friend</h2>
    <p>Share the Android test for {name}.</p>
    <div class="invite-row">
      <input readonly value="{e(url)}" aria-label="Invite link" data-invite>
      <button class="btn solid" type="button" data-share data-title="Play {name} early" data-text="{e(g['tagline'])} Try it on Android.">{ICONS['share']} Share</button>
    </div>
  </div>
</section>"""


def test_feature(studio, g, *, inline, index=0):
    L = links(studio, g)
    name = e(g["name"])
    shots = list(g["_shots"])
    # Put the second scene in front so the tester page shows another level.
    if len(shots) > 1:
        shots[0], shots[1] = shots[1], shots[0]
    title = "<h1>Play early</h1>" if inline else f'<h2>{name}</h2>'
    label = name if inline else "Closed testing"
    target = "#join" if inline else L["test"]
    return f"""<section class="showcase trial in-view" style="{style_vars(g)}">
  <div class="wrap feature-inner">
    <div class="intro">
      <a class="identity" href="{L['page']}"><img class="app-icon" src="{L['icon']}" alt="" width="72" height="72">{label}</a>
      {title}
      <p>{e(g.get("summary") or g["tagline"])} Help test {name} before it launches on Google Play.</p>
      <ul class="game-facts"><li>Android</li><li>Free to join</li><li>14 days</li></ul>
      <div class="play-options">
        <a class="btn solid" href="{target}">Start testing {ICONS['arrow']}</a>
        <a class="btn outline" href="{L['page']}">Game details</a>
      </div>
    </div>
    {screen_stack(name, shots, L["icon"], index)}
  </div>
</section>"""


def test_game_page(data, g):
    studio = data["studio"]
    L = links(studio, g)
    if catalog_status(g) == "web-release":
        return redirect(L["page"])
    if g["status"] == "closed-testing":
        body = test_feature(studio, g, inline=True) + test_steps(studio, g)
        if sum(game["status"] == "closed-testing" for game in data["games"]) > 1:
            body += f'<nav class="wrap more-tests"><a class="btn" href="{studio["base"]}/test/">All tests</a></nav>'
    else:
        if g["status"] == "published":
            title = f"{e(g['name'])} is out"
            copy = "Testing is complete. Thank you for playing!"
            action = slot_store(g, L)
        else:
            title = f"{e(g['name'])} is in development"
            copy = "Testing will open here when the game is ready."
            action = f'<a class="btn solid" href="{studio["base"]}/games/">See all games {ICONS["arrow"]}</a>'
        body = f"""<section class="test-hero"><div class="wrap narrow">
  <img class="app-icon" src="{L['icon']}" width="80" height="80" alt="">
  <h1>{title}</h1><p class="lede">{copy}</p>{action}
  <a href="{studio['base']}/test/">All tests</a>
</div></section>"""
    return page(studio, f"{g['name']} · Play early · Brainnova Studio", f"Play {g['name']} early on Android. {g['tagline']}",
                L["test"], "test", body, extra_head=feature_head(studio, L["icon"]))


def test_index_page(data):
    studio = data["studio"]
    testing = [g for g in data["games"] if g["status"] == "closed-testing"]
    if len(testing) == 1:
        body = test_feature(studio, testing[0], inline=True) + test_steps(studio, testing[0])
    elif testing:
        body = '<h1 class="wrap test-title">Play early</h1>' + "".join(
            test_feature(studio, g, inline=False, index=i) for i, g in enumerate(testing))
    else:
        body = f"""<section class="test-hero"><div class="wrap narrow">
  <h1>Play early</h1>
  <p class="lede">There are no open Android tests right now.</p>
  <a class="btn solid" href="{studio['base']}/games/">Explore games {ICONS['arrow']}</a>
</div></section>"""
    preview = testing[0]["_shots"][0] if testing and testing[0]["_shots"] else A("logo.svg")
    return page(studio, "Play early · Brainnova Studio", "Test Brainnova Studio games on Android before they launch.",
                f"{studio['base']}/test/", "test", body, extra_head=feature_head(studio, preview))


def play_page(data, g, bundle, engines):
    """Play in the browser. The engine is shared by every game (engine/<godot>/),
    the game's own pack and streamed assets come from its build (play/<slug>/data/).
    See src/assets/play.js for the device rules."""
    studio = data["studio"]
    L = links(studio, g)
    base = studio["base"]
    play = bundle.get("play")
    engine = None
    if play:
        engine = play.get("engine") or engines.get(bundle.get("godot", ""))
    cfg = {
        "studio": studio, "web": data["web"],
        "game": {k: g[k] for k in ("slug", "name", "tagline", "hint", "status", "package")} | {"links": L, "web_release": g.get("web_release", False), "web_full": g.get("web_full", False)},
        "games": [{"slug": o["slug"], "name": o["name"], "status": o["status"], "links": links(studio, o)} for o in data["games"]],
        "build": ({"engine": engine, "pack": play["pack"], "assets": play["assets"], "godot": play["godot"],
                   "config": play.get("config"), "version": bundle.get("version", "")} if play and engine else None),
        # play.js re-reads this (uncached), so a new build counts at once even if the
        # page itself is still cached somewhere.
        "buildUrl": f"{base}/play/{g['slug']}/build.json",
        "sw": SW(),
    }
    preload = f'<link rel="preload" href="{engine["js"]}" as="script">' if cfg["build"] else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<title>{e(g['name'])} · Play in browser</title>
<meta name="description" content="Play {e(g['name'])} in your browser. {e(g['tagline'])}">
<meta name="theme-color" content="{g['colors']['bg']}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="{e(g['name'])}">
<link rel="icon" href="{L['icon']}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{L['icon']}">
{preload}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{A('play.css')}">
{PLATFORM_JS}
<script>window.BN_CONFIG={json.dumps(cfg, separators=(",", ":"))};</script>
</head>
<body style="{style_vars(g)}">
<canvas id="canvas" tabindex="0">Your browser can't show this game.</canvas>
<noscript>This game needs JavaScript.</noscript>
<div id="bn-loader" class="loader" role="status" aria-live="polite">
  <div class="loader-aura" aria-hidden="true"></div>
  <div class="loader-ring">
    <svg viewBox="0 0 120 120" aria-hidden="true"><circle class="track" cx="60" cy="60" r="54"/><circle class="value" cx="60" cy="60" r="54" pathLength="100" data-ring/></svg>
    <img src="{L['icon']}" alt="" width="84" height="84">
  </div>
  <h1>{e(g['name'])}</h1>
  <p class="loader-tag">{e(g['tagline'])}</p>
  <p class="loader-status" data-status>Getting ready…</p>
  <p class="loader-hint" data-hint>{e(g['hint'])}</p>
  <div class="loader-card" data-card hidden></div>
</div>
<div id="bn-banner" class="banner" hidden></div>
<div id="bn-modal" class="modal" hidden></div>
<script src="{A('qr.js')}" defer></script>
<script src="{A('play.js')}"></script>
</body>
</html>
"""


def build_info(bundle, engines):
    play = bundle.get("play")
    engine = (play.get("engine") or engines.get(bundle.get("godot", ""))) if play else None
    if not (play and engine):
        return None
    return {"engine": engine, "pack": play["pack"], "assets": play["assets"], "godot": play["godot"],
            "config": play.get("config"), "version": bundle.get("version", "")}


def warm_list(engines):
    """The shared engine files, warmed in the background by sw.js on studio pages."""
    out = []
    for eng in engines.values():
        if eng:
            base = eng["exe"]
            out += [base + ".js", base + ".wasm", base + ".audio.worklet.js", base + ".audio.position.worklet.js"]
    return out


def redirect(to):
    return f"""<!doctype html><meta charset="utf-8"><title>Brainnova Studio</title>
<meta http-equiv="refresh" content="0; url={to}"><link rel="canonical" href="{to}">
<script>location.replace("{to}"+location.search+location.hash)</script>
<a href="{to}">Brainnova Studio games</a>
"""


def not_found(data):
    """404 for anything under /BrainnovaStudio/. route.js first tries to read the
    address loosely (any case, with or without dashes) and redirects if it can."""
    studio = data["studio"]
    body = f"""<section class="test-hero" data-route-miss hidden><div class="wrap narrow">
<p class="eyebrow">404</p><h1>This page wandered off.</h1>
<p class="lede">It may have moved, or never existed.</p>
<p><a class="btn btn-primary btn-lg" href="{studio['base']}/games/">{ICONS['arrow']}<span>All games</span></a></p>
</div></section>"""
    route = f'<script src="{A("route.js")}"></script>'
    return page(studio, "Not found · Brainnova Studio", "Page not found.", f"{studio['base']}/404.html", "", body,
                extra_head=route, robots="noindex")


# --------------------------------------------------------------------------- game builds

def fetch_bundles():
    """Every game's latest build lives on this repo's branch build/<slug>."""
    if BUNDLES.exists():
        shutil.rmtree(BUNDLES)
    BUNDLES.mkdir()
    # No game has sent a build yet on a brand-new repo: fine, nothing to fetch.
    subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", "+refs/heads/build/*:refs/remotes/origin/build/*"], cwd=ROOT, check=False)
    refs = subprocess.run(["git", "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin/build/"],
                          cwd=ROOT, check=True, capture_output=True, text=True).stdout.split()
    for ref in refs:
        slug = ref.split("/", 2)[2]
        out = BUNDLES / slug
        out.mkdir()
        tar = subprocess.run(["git", "archive", ref], cwd=ROOT, check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", str(out)], input=tar, check=True)
        print(f"fetched build/{slug}")


def engine_for(godot):
    """The shared slim engine for a Godot version: dist/engine/<godot>/godot.*"""
    zpath = CACHE / f"engine-{godot}.zip"
    if not zpath.exists():
        CACHE.mkdir(exist_ok=True)
        url = f"https://github.com/{REPO}/releases/download/engine-{godot}/web_nothreads_release.zip"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "brainnova-build"})
            with urllib.request.urlopen(req) as r:
                zpath.write_bytes(r.read())
        except Exception as err:
            print(f"warning: no slim engine for {godot} ({err})")
            return None
    # The folder name carries a content hash: a rebuilt engine gets a new address,
    # so nobody keeps an old copy (sw.js caches these forever).
    tag = f"{godot}-{short_hash(zpath)}"
    out = DIST / "engine" / tag
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        for name in ("godot.js", "godot.wasm", "godot.audio.worklet.js", "godot.audio.position.worklet.js"):
            (out / name).write_bytes(z.read(name))
    base = f"/BrainnovaStudio/engine/{tag}/"
    return {"js": base + "godot.js", "exe": base + "godot", "wasm": base + "godot.wasm", "wasmSize": (out / "godot.wasm").stat().st_size}


def place_bundle(data, g, engines):
    """Copies a game's build into dist/ and returns what the pages need to know."""
    studio = data["studio"]
    slug = g["slug"]
    src = BUNDLES / slug
    info = {}
    if not src.exists():
        return info
    meta = json.loads((src / "meta.json").read_text()) if (src / "meta.json").exists() else {}
    info["version"] = meta.get("version", "")
    info["godot"] = meta.get("godot", "")
    page_dir = DIST / "games" / slug
    page_dir.mkdir(parents=True, exist_ok=True)
    apk = src / f"{slug}.apk"
    if apk.exists():
        shutil.copy(apk, page_dir / apk.name)
        info["apk"] = {"url": f"{studio['base']}/games/{slug}/{apk.name}", "mb": round(apk.stat().st_size / 1048576)}
    web = src / "web"
    if (web / "images").exists():
        shutil.copytree(web / "images", page_dir / "images", dirs_exist_ok=True)
    for kind in ("help", "privacy"):
        f = web / kind / "index.html"
        if f.exists():
            info[kind] = f.read_text()
    play = src / "play"
    if (play / "index.pck").exists() and (play / "config.json").exists():
        h = short_hash(play / "index.pck")
        data_dir = DIST / "play" / slug / "data" / h
        data_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(play / "index.pck", data_dir / "index.pck")
        url = f"{studio['base']}/play/{slug}/data/{h}/"
        p = {"pack": {"url": url + "index.pck", "size": (play / "index.pck").stat().st_size},
             "assets": {}, "godot": info["godot"], "config": json.loads((play / "config.json").read_text())}
        # Streamed assets (music...): content-hashed names, so they cache forever.
        if (play / "assets").exists():
            for f in sorted((play / "assets").rglob("*")):
                if f.is_file():
                    rel = f.relative_to(play / "assets").as_posix()
                    name = f"{short_hash(f)}-{f.name}"
                    dest = DIST / "play" / slug / "data" / "a" / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(f, dest)
                    p["assets"][rel] = f"{studio['base']}/play/{slug}/data/a/{name}"
        # A build exported without the slim engine brings its own.
        if (play / "engine" / "index.wasm").exists():
            for f in (play / "engine").iterdir():
                shutil.copy(f, data_dir / f.name)
            p["engine"] = {"js": url + "index.js", "exe": url + "index", "wasm": url + "index.wasm",
                           "wasmSize": (play / "engine" / "index.wasm").stat().st_size}
        elif info["godot"] and info["godot"] not in engines:
            engines[info["godot"]] = engine_for(info["godot"])
        info["play"] = p
    return info


# --------------------------------------------------------------------------- build

def memory_sample(icon):
    return f"""<div class="sample">
  <noscript><img class="app-icon" src="{icon}" alt=""></noscript>
  <div data-memory hidden role="group" aria-label="Memory Match demo">
    <div class="demo-title">
      <h3>Memory Match <span>Demo</span></h3>
      <button class="nav-button" type="button" data-shuffle aria-label="Restart Memory Match" title="Restart">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 4v6h6M3.4 10a9 9 0 1 1 1 7"/>
        </svg>
      </button>
    </div>
    <div class="tiles"></div>
    <p role="status" aria-live="polite"></p>
  </div>
</div>"""


def app_download(a, L):
    if a["status"] == "published":
        return f'<a class="btn solid" href="{L["store"]}">{ICONS["gplay"]} Google Play</a>'
    if not L["apk"]:
        return '<span class="btn is-off" aria-disabled="true">Coming soon</span>'
    release = f' data-release="{e(a["release_info"])}"' if a.get("release_info") else ""
    version = f'<small>Android · v{e(a["version"])}</small>' if a.get("version") else ""
    return f'<a class="btn solid" href="{e(L["apk"])}"{release} download>{ICONS["download"]}<span>Download APK{version}</span></a>'


def app_feature(studio, a, index=0, *, detail=False):
    L = app_links(studio, a)
    name, slug = e(a["name"]), e(a["slug"])
    facts = "".join(f'<li>{e(f)}</li>' for f in a.get("facts", []))
    title = f'<h1>{name}</h1>' if detail else f'<h2><a href="{L["page"]}">{name}</a></h2>'
    more = (f'<a class="btn details" href="{L["privacy"]}">Privacy {ICONS["arrow"]}</a>' if detail else
            f'<a class="btn details" href="{L["page"]}">Details {ICONS["arrow"]}</a>')
    copy = a["blurb"] if detail else (a.get("summary") or a["tagline"])
    if detail and a.get("guide"):
        visual = app_guide(studio, a, compact=True)
    elif a.get("demo") == "memory":
        visual = memory_sample(L["icon"])
    else:
        shots = [f"{studio['base']}/media/{slug}/{shot}" for shot in a.get("shots", [])]
        visual = screen_stack(name, shots, L["icon"], index)
    return f"""<section class="showcase utility in-view" id="{slug}" style="{style_vars(a)}">
  <div class="wrap feature-inner">
    <div class="intro">
      <div class="identity"><img class="app-icon" src="{L['icon']}" alt="" width="76" height="76">
        <span class="badge badge-{a['status']}"><i></i>{STATUS_LABEL[a['status']]}</span>
      </div>
      {title}
      <p>{e(copy)}</p>
      <ul class="game-facts">{facts}</ul>
      <div class="play-options">
        {app_download(a, L)}
        <a class="btn outline" href="{L['help']}">How to use</a>
        {more}
      </div>
    </div>
    {visual}
  </div>
</section>"""


def app_guide(studio, a, *, compact=False):
    if not a.get("guide"):
        return ""
    layout = "guide compact" if compact else "wrap guide"
    privacy = "" if compact else f'<a href="{app_links(studio, a)["privacy"]}">Privacy policy {ICONS["arrow"]}</a>'
    steps = "".join(f'<li><h3>{e(title)}</h3><p>{e(copy)}</p></li>' for title, copy in a["guide"])
    return f"""<section class="{layout}">
  <div class="guide-heading"><h2>How it works</h2>{privacy}</div>
  <ol>{steps}</ol>
</section>"""


def apps_page(data):
    studio = data["studio"]
    apps = data["apps"]
    body = '<h1 class="sr-only">Apps by Brainnova Studio</h1>'
    body += "".join(app_feature(studio, a, i) for i, a in enumerate(apps))
    if len(apps) == 1:
        body += app_guide(studio, apps[0])
    elif not apps:
        body = '<section class="test-hero"><h1>Apps</h1><p>No apps are available right now.</p></section>'
    preview = app_links(studio, apps[0])["icon"] if apps else A("logo.svg")
    return page(studio, "Apps · Brainnova Studio", "Android utility and focus apps from Brainnova Studio.",
                f"{studio['base']}/Apps/", "apps", body, extra_head=feature_head(studio, preview),
                scripts=f'<script src="{A("apps.js")}" defer></script>')


def app_detail_page(data, a):
    studio = data["studio"]
    L = app_links(studio, a)
    body = app_feature(studio, a, detail=True)
    body += f"""<section class="wrap app-info">
  <div>
    <h2>App details</h2>
    <p>Started {nice_date(a["dates"]["started"])}{" · " + date_line(a) if a["status"] != "development" else ""}</p>
    <p class="package">Android package · {e(a["package"])}</p>
    <nav aria-label="App links">
      <a href="{studio['base']}/Apps/">{ICONS['back']} All apps</a>
      <a href="{L['help']}">Setup guide</a>
      <a href="mailto:{e(studio['support'])}?subject={e(a['name'])}">Support {ICONS['external']}</a>
    </nav>
  </div>
  {handoff(studio['origin'] + L["page"], "Open on Android", "Scan with your phone to open this app page and download it there.")}
</section>"""
    return page(studio, f"{a['name']} · Apps · Brainnova Studio", f"{a['name']} · {a['tagline']} {a['blurb']}",
                L["page"], "apps", body, extra_head=feature_head(studio, L["icon"]),
                scripts=f'<script src="{A("apps.js")}" defer></script>')


def app_doc_page(data, a, kind, raw):
    studio = data["studio"]
    L = app_links(studio, a)
    other = "privacy" if kind == "help" else "help"
    nav_links = (f'<a class="btn btn-ghost" href="{L["page"]}">{ICONS["back"]}<span>{e(a["name"])}</span></a>'
                 f'<a class="btn btn-ghost" href="{L[other]}">{"Privacy Policy" if other == "privacy" else "How to use"}</a>')
    body = f'<div class="doc-wrap"><article class="doc"><nav class="doc-nav" aria-label="{e(a["name"])}">{nav_links}</nav>{raw}</article></div>'
    title = "Privacy Policy" if kind == "privacy" else "How to use"
    return page(studio, f"{title} · {a['name']} · Brainnova Studio", f"{a['name']}: {title.lower()}.", L[kind], "apps", body)


def build():
    data = load()
    studio = data["studio"]
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    shutil.copytree(SRC / "assets", DIST / "assets")
    shutil.copytree(ROOT / "media", DIST / "media")
    # The service worker must sit at the site root to cover every page under it.
    shutil.move(str(DIST / "assets" / "sw.js"), DIST / "sw.js")

    def write(rel, text):
        p = DIST / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    engines = {}
    bundles = {g["slug"]: place_bundle(data, g, engines) for g in data["games"]}
    WARM[:] = warm_list(engines)
    for g in data["games"]:
        # Keep the selected marketing shots first, then include the rest of the build gallery.
        selected = g.get("shots", [])
        shots = [f"{studio['base']}/media/{g['slug']}/{name}" for name in selected]
        for image in sorted((DIST / "games" / g["slug"] / "images").glob("*.jpg")):
            if image.name not in selected and image.name not in g.get("exclude_shots", []):
                shots.append(f"{studio['base']}/games/{g['slug']}/images/{image.name}")
        g["_shots"] = shots

    write("index.html", redirect(f"{studio['base']}/games/"))
    write("games/index.html", games_page(data))
    write("Apps/index.html", apps_page(data))
    # On case-insensitive filesystems the alias is the canonical directory.
    if not (DIST / "apps").exists():
        write("apps/index.html", redirect(f"{studio['base']}/Apps/"))
    write("test/index.html", test_index_page(data))
    write("404.html", not_found(data))
    for a in data.get("apps", []):
        write(f"Apps/{a['slug']}/index.html", app_detail_page(data, a))
        for kind in ("help", "privacy"):
            doc_file = SRC / "apps" / a["slug"] / f"{kind}.html"
            if doc_file.exists():
                write(f"Apps/{a['slug']}/{kind}/index.html", app_doc_page(data, a, kind, doc_file.read_text()))
    for g in data["games"]:
        b = bundles[g["slug"]]
        write(f"games/{g['slug']}/index.html", game_page(data, g, b))
        for kind in ("help", "privacy"):
            if b.get(kind):
                write(f"games/{g['slug']}/{kind}/index.html", doc_page(data, g, kind, b[kind]))
        write(f"test/{g['slug']}/index.html", test_game_page(data, g))
        write(f"play/{g['slug']}/index.html", play_page(data, g, b, engines))
        write(f"play/{g['slug']}/build.json", json.dumps(build_info(b, engines)))
    # Read by the play page, the 404 router and anything else that wants to know where a game stands.
    public = {"studio": studio, "web": data["web"],
              "games": [{k: v for k, v in g.items() if not k.startswith("_")} | {"links": links(studio, g)} for g in data["games"]]}
    write("games.json", json.dumps(public, indent=2))
    (DIST / ".nojekyll").touch()
    print("Built: " + ", ".join(f"{g['slug']} ({g['status']}{', build ' + bundles[g['slug']]['version'] if bundles[g['slug']].get('version') else ''})" for g in data["games"]))


def serve():
    import http.server
    data = load()
    base = data["studio"]["base"]

    class H(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm", ".js": "text/javascript"}

        def translate_path(self, path):
            path = path.split("?", 1)[0].split("#", 1)[0]
            if path.startswith(base + "/"):
                p = DIST / path[len(base) + 1:]
                return str(p / "index.html" if p.is_dir() else p)
            return str(DIST / "__none__")

        def send_error(self, code, message=None, explain=None):
            if code == 404:
                body = (DIST / "404.html").read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().send_error(code, message, explain)

    port = 8800
    print(f"Serving on http://localhost:{port}{base}/games/")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    if "--fetch" in sys.argv:
        fetch_bundles()
    build()
    if "--serve" in sys.argv:
        serve()
