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
        assert (ROOT / "media" / a["slug"] / "icon.svg").exists(), f"{a['slug']}: media/{a['slug']}/icon.svg missing"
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
    return {
        "store": f"https://play.google.com/store/apps/details?id={pkg}",
        "page": f"{base}/Apps/{a['slug']}/",
        "help": f"{base}/Apps/{a['slug']}/help/",
        "privacy": f"{base}/Apps/{a['slug']}/privacy/",
        "apk": a.get("apk_url") or "",
        "icon": f"{base}/media/{a['slug']}/icon.svg?v={short_hash(ROOT / 'media' / a['slug'] / 'icon.svg')}",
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
    "sound": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11.5 4 6 9H2.5v6H6l5.5 5z"/><path class="muted" d="m16 10 5 5m0-5-5 5"/><path class="audible" d="M16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/></svg>',
    "menu": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 6h18M3 12h18M3 18h18"/></svg>',
    "external": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 19 19 5M6 5h13v13"/></svg>',
    "pad": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><path d="M8 5h8c3 0 4.5 2 5 5l1 6a3 3 0 0 1-5 2.6L14.5 16h-5L7 18.6A3 3 0 0 1 2 16l1-6c.5-3 2-5 5-5Z"/><path d="M6 10.5h4M8 8.5v4m7-.5h.1m2.4-3h.1"/></svg>',
    "dice": '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><g transform="rotate(15 12 12)"><rect x="3.5" y="3.5" width="17" height="17" rx="4"/><path d="M8 8h.1m7.9 0h.1M12 12h.1M8 16h.1m7.9 0h.1" stroke-width="2.6"/></g></svg>',
    "heart": '<svg viewBox="0 0 13 12" shape-rendering="crispEdges" aria-hidden="true"><path fill="#521d3e" d="M2 0h3v1h1v1h1V1h1V0h3v1h1v1h1v4h-1v1h-1v1h-1v1H9v1H8v1H7v1H6v-1H5v-1H4V9H3V8H2V7H1V6H0V2h1V1h1z"/><path fill="#ff4054" d="M2 1h3v1h1v1h1V2h1V1h3v1h1v4h-1v1h-1v1H9v1H8v1H7v1H6v-1H5V9H4V8H3V7H2V6H1V2h1z"/><path fill="#fff" d="M2 2h2v1H3v1H2z"/></svg>',
    "controller": '<svg viewBox="0 0 28 21" shape-rendering="crispEdges" aria-hidden="true"><path fill="#182649" d="M5 2h6v1h6V2h6v1h2v2h1v4h1v5h1v5h-2v1h-5v-1h-2v-2h-2v-1h-6v1H9v2H7v1H2v-1H0v-5h1V9h1V5h1V3h2z"/><path fill="#748dff" d="M5 4h5v1h8V4h5v2h1v5h1v4h1v3h-4v-1h-2v-2h-2v-1h-8v1H8v2H6v1H2v-3h1v-4h1V6h1z"/><path fill="#b5ccff" d="M5 4h5v1h8V4h5v2H5z"/><path fill="#172343" d="M7 7h2v2h2v2H9v2H7v-2H5V9h2z"/><path fill="#ffdc45" d="M20 7h3v3h-3z"/><path fill="#ff5c73" d="M17 10h3v3h-3z"/></svg>',
}

LOGO = f'<img class="logo" src="{A("logo.svg")}" width="44" height="41" alt="">'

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
<meta name="theme-color" content="#f8faff">
<link rel="preload" href="{base}/assets/outfit-latin.woff2" as="font" type="font/woff2" crossorigin>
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

    sound = (f'<button class="nav-button sound" type="button" data-sound aria-label="Sound effects" '
             f'aria-pressed="false" title="Turn sound on">{ICONS["sound"]}</button>') if is_library else ""
    return f"""<a class="skip" href="#content">Skip to content</a>
<header class="nav" data-nav>
  <div class="wrap nav-inner">
    <a class="brand" href="{base}/games/">{LOGO}<span>Brainnova Studio</span></a>
    <nav class="nav-links" id="site-links" aria-label="Site">
      {item('games', 'Games', f'{base}/games/')}
      {item('apps', 'Apps', f'{base}/Apps/')}
      {item('test', 'Play early', f'{base}/test/')}
      <a href="/">Ramlakhan {ICONS['external']}</a>
    </nav>
    <div class="nav-controls">
      {sound}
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
    <div class="foot-brand">{LOGO}<div><strong>{e(studio['name'])}</strong><span>Puzzle and arcade games for Android and the web, made by {e(studio['owner'])}.</span></div></div>
    <nav class="foot-links" aria-label="Footer">
      <a href="{base}/games/">Games</a>
      <a href="{base}/Apps/">Apps</a>
      <a href="{base}/test/">Play early</a>
      <a href="mailto:{e(studio['support'])}">{e(studio['support'])}</a>
    </nav>
    <p class="foot-copy">© {year} {e(studio['owner'])}. Made with Godot. Google Play is a trademark of Google LLC.</p>
  </div>
</footer>"""


# Engine files the service worker downloads in the background on studio pages
# (filled in by build() once it knows which engines the games use).
WARM = []


def page(studio, title, desc, path, active, body, scripts="", extra_head="", robots=""):
    is_library = path == f"{studio['base']}/games/"
    gallery = f"""<dialog class="viewer" aria-label="Game screenshots" data-viewer>
  <button class="nav-button" type="button" aria-label="Close screenshot" data-dismiss>×</button>
  <img alt="">
  <div>
    <button class="nav-button" type="button" aria-label="Previous screenshot" data-prev>{ICONS['back']}</button>
    <span aria-live="polite"></span>
    <button class="nav-button" type="button" aria-label="Next screenshot" data-next>{ICONS['arrow']}</button>
  </div>
</dialog>""" if is_library or 'data-gallery' in body else ""
    warm = f'<script>window.BN_WARM={json.dumps(WARM)};window.BN_SW="{SW()}";</script>' if WARM else ""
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


def slot_web(g, L, free):
    if g["status"] == "development" and not g.get("web_release"):
        return f'<span class="btn btn-glass is-off web-only" aria-disabled="true">{ICONS["browser"]}<span>Play in browser<small>Soon</small></span></span>'
    android_preview = g["status"] == "development" and g.get("android_browser")
    mobile_class = " web-mobile" if android_preview else ""
    play_url = L["play"] + ("?play" if android_preview else "")
    scope = ('<small>Full game</small>' if g.get("web_full") else
             f'<small class="only-apple">Full game</small><small class="only-other">First {free} levels</small>')
    return f'<a class="btn btn-glass web-only{mobile_class}" href="{play_url}">{ICONS["browser"]}<span>Play in browser{scope}</span></a>'


def actions(studio, g, free):
    L = links(studio, g)
    status = catalog_status(g)
    store = slot_store(g, L)
    if status == "web-release":
        store = (f'<a class="btn btn-primary android-only" href="{L["page"]}#android">'
                 f'{ICONS["download"]}Android preview</a>')
    web = slot_web(g, L, free) if status != "development" else ""
    more = (f'<button class="btn btn-ghost" type="button" data-details="{e(g["slug"])}" '
            f'aria-label="Details about {e(g["name"])}">{ICONS["info"]}</button>')
    return f'<div class="actions play-options">{store}{web}{more}</div>'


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


def cover_url(studio, g):
    cover = ROOT / "media" / g["slug"] / "cover.webp"
    if cover.exists():
        return f"{studio['base']}/media/{g['slug']}/cover.webp?v={short_hash(cover)}"
    return ""


def card(studio, g, free):
    L = links(studio, g)
    status = catalog_status(g)
    title = e(g["name"])
    if status != "development":
        title = f'<a href="{L["page"]}">{title}</a>'
    cover = cover_url(studio, g)
    image = (f'<img class="cover" src="{cover}" alt="" width="896" height="504" loading="lazy">' if cover else
             f'<img class="game-icon" src="{L["icon"]}" alt="" width="112" height="112" loading="lazy">')
    return f"""<article class="game" data-status="{status}" data-slug="{e(g['slug'])}" style="{style_vars(g)}">
  <button type="button" class="game-media" data-details="{e(g['slug'])}" aria-label="Preview {e(g['name'])}">
    {image}
  </button>
  <div class="game-body">
    <div class="game-head">
      <h3>{title}</h3>
      <span class="badge badge-{status}"><i></i>{STATUS_LABEL[status]}</span>
    </div>
    <p class="game-tagline">{e(g.get('summary') or g['tagline'])}</p>
    {actions(studio, g, free)}
  </div>
</article>"""


# --------------------------------------------------------------------------- pages

def games_page(data):
    studio = data["studio"]
    games = data["games"]
    free = data["web"]["free_levels"]
    count = {s: sum(1 for g in games if catalog_status(g) == s) for s in STATUS_LABEL}
    filters = [("all", "All", len(games)), ("web-release", "Web releases", count["web-release"]),
               ("closed-testing", "Play early", count["closed-testing"]),
               ("published", "Google Play", count["published"]), ("development", "In the works", count["development"])]
    buttons = "".join(
        f'<button type="button" class="chip" data-filter="{key}" aria-pressed="{str(key == "all").lower()}">'
        f'{label} <span>{n}</span></button>' for key, label, n in filters if n)
    catalog = [g for g in games if "catalog_position" not in g]
    positioned = sorted((g for g in games if "catalog_position" in g), key=lambda g: g["catalog_position"])
    for g in positioned:
        catalog.insert(g["catalog_position"] - 1, g)
    cards = "\n".join(card(studio, g, free) for g in catalog)
    early = ""
    if count["closed-testing"]:
        early = f"""<aside class="early" data-early>
  {ICONS['flask']}
  <h3>Play early</h3>
  <p>Help test the next Android release before it lands on Google Play.</p>
  <ol>
    <li>Join the testers group</li>
    <li>Opt in on Google Play</li>
    <li>Install and play</li>
  </ol>
  <a class="btn btn-primary" href="{studio['base']}/test/">Become a tester {ICONS['arrow']}</a>
</aside>"""

    body = f"""<section class="landscape" aria-labelledby="hero-title">
  <div class="valley">
    <div class="breeze" aria-hidden="true"><i></i><i></i><i></i></div>
    <button type="button" class="kitten" data-pet aria-label="Pet the cat">{ICONS['heart']}</button>
  </div>
  <div class="wrap">
    <h1 id="hero-title">Small games.<br><span>Big fun.<i class="sparkles" aria-hidden="true"></i></span></h1>
    <p>Handcrafted puzzle and arcade games for your browser and Android.</p>
    <div class="hero-buttons">
      <a class="btn explore" href="#games">{ICONS['pad']}Explore games</a>
      <button class="btn surprise" type="button" data-surprise hidden>{ICONS['dice']}Surprise me</button>
    </div>
  </div>
</section>
<section class="catalog" id="games" aria-labelledby="games-title">
  <div class="wrap">
    <div class="catalog-head">
      <h2 id="games-title">{ICONS['controller']}Our games</h2>
      <div class="filters" role="group" aria-label="Filter games">{buttons}</div>
    </div>
    <div class="grid" data-grid>
{cards}
{early}
    </div>
  </div>
</section>
<dialog class="sheet" data-sheet aria-labelledby="sheet-title"><div class="sheet-body" data-sheet-body></div></dialog>"""
    public = [{k: g[k] for k in ("slug", "name", "tagline", "blurb", "hint", "status", "dates", "facts")}
              | {"links": links(studio, g), "shots": g["_shots"], "web_release": g.get("web_release", False)} for g in games]
    scripts = f'<script>window.BN_GAMES={json.dumps(public, separators=(",", ":"))};</script>'
    extra = f"""<meta property="og:image" content="{studio['origin']}{A('day.webp')}">
<link rel="stylesheet" href="{A('library.css')}">
<style>.valley {{background-image:url("{A('day.webp')}")}} [data-theme="dark"] .valley {{background-image:url("{A('night.webp')}")}}</style>"""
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
    cover = cover_url(studio, g)
    art = (f'<img class="gp-cover" src="{cover}" alt="" width="896" height="504">' if cover else
           f'<img class="gp-icon" src="{L["icon"]}" alt="" width="168" height="168">')
    body = f"""<section class="gp-hero game-detail">
  <div class="wrap">
    {art}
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
    extra = f'<meta property="og:image" content="{studio["origin"]}{cover or L["icon"]}">'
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


def test_steps(studio, g):
    L = links(studio, g)
    return f"""<ol class="steps" data-steps="{e(g['slug'])}">
  <li class="step" data-step="group">
    <span class="step-n"><b>1</b>{ICONS['check']}</span>
    <div><h3>Join the testers group</h3>
      <p>Use the Google account that's signed in to your Play Store. On a phone, Google may ask you to switch to the desktop site to show the Join button.</p>
      <a class="btn btn-primary" href="{L['group']}" target="_blank" rel="noopener" data-done>Join the group</a></div>
  </li>
  <li class="step" data-step="optin">
    <span class="step-n"><b>2</b>{ICONS['check']}</span>
    <div><h3>Opt in to {e(g['name'])}</h3>
      <p>Tap <em>Become a tester</em> on the page that opens. If it says the test isn't available, give Google a few minutes to see you joined, then try again.</p>
      <a class="btn btn-primary" href="{L['optin']}" target="_blank" rel="noopener" data-done>Opt in</a></div>
  </li>
  <li class="step" data-step="install">
    <span class="step-n"><b>3</b>{ICONS['check']}</span>
    <div><h3>Install from Google Play</h3>
      <p>Keep it installed for two weeks and play now and then. That's what lets {e(g['name'])} launch for everyone.</p>
      <a class="btn btn-primary" href="{L['store']}" target="_blank" rel="noopener" data-done>{ICONS['gplay']}<span>Install</span></a></div>
  </li>
</ol>"""


def test_game_page(data, g):
    studio = data["studio"]
    L = links(studio, g)
    path = L["test"]
    s = g["status"]
    if catalog_status(g) == "web-release":
        return redirect(L["page"])
    if s == "closed-testing":
        main = f"""<div class="handoff only-desktop reveal" data-qr="{e(studio['origin'] + path)}">
  <div class="qr" data-qr-box aria-label="QR code for this page"></div>
  <div><h3>Testing happens on Android</h3><p>Scan this with your Android phone to open this page there, or follow the steps with the same Google account.</p></div>
</div>
{test_steps(studio, g)}
<div class="progress reveal" aria-live="polite"><div class="bar"><i data-progress></i></div><p data-progress-text>0 of 3 done</p></div>
<section class="invite reveal" aria-labelledby="invite-title">
  <h2 id="invite-title">Bring a friend</h2>
  <p>A game needs a dozen testers to launch. Every friend you bring counts.</p>
  <div class="invite-row"><input readonly value="{e(studio['origin'] + path)}" aria-label="Invite link" data-invite>
  <button class="btn btn-primary" type="button" data-share data-title="Play {e(g['name'])} early" data-text="{e(g['tagline'])} Play it early on Android:">{ICONS['share']}<span>Share</span></button></div>
</section>
<section class="faq reveal" aria-labelledby="faq-title">
  <h2 id="faq-title">Good to know</h2>
  <details><summary>Is it free?</summary><p>Yes. Testing is free, and your progress carries over when the game launches. Updates arrive through Google Play like any app.</p></details>
  <details><summary>iPhone or iPad?</summary><p>Testing is on Android only. On iPhone, iPad and Mac you can play the whole game in your browser instead: <a href="{L['play']}">play {e(g['name'])} in the browser</a>.</p></details>
  <details><summary>The opt-in page says the test isn't available</summary><p>Google can take a few minutes to register new group members. Wait a moment and try again with the same account.</p></details>
  <details><summary>How do I send feedback?</summary><p>Write to <a href="mailto:{e(studio['support'])}">{e(studio['support'])}</a>, or leave private feedback on the game's Google Play page.</p></details>
  <details><summary>Can I leave?</summary><p>Any time: open the opt-in link again and leave the test, or just uninstall the game.</p></details>
</section>"""
        lede = f"{e(g['tagline'])} It's in closed testing on Google Play. Three steps and it's on your phone."
        h1 = f"Play {e(g['name'])} early"
    elif s == "published":
        main = f'<p class="center reveal"><a class="btn btn-primary btn-lg" href="{L["store"]}">{ICONS["gplay"]}<span>Get it on Google Play</span></a></p>'
        lede = f"Testing is over: {e(g['name'])} is out for everyone. Thank you, testers."
        h1 = f"{e(g['name'])} is out"
    else:
        main = f'<p class="center reveal"><a class="btn btn-glass btn-lg" href="{studio["base"]}/games/">{ICONS["arrow"]}<span>See all games</span></a></p>'
        lede = f"{e(g['name'])} is still being made. Testing opens here as soon as it's ready."
        h1 = f"{e(g['name'])} is coming"
    body = f"""<section class="test-hero" style="{style_vars(g)}">
  <div class="wrap narrow">
    <a class="back" href="{studio['base']}/test/">{ICONS['arrow']}<span>All tests</span></a>
    <img class="test-icon reveal" src="{L['icon']}" alt="" width="120" height="120">
    <span class="badge badge-{s} reveal"><i></i>{STATUS_LABEL[s]}</span>
    <h1 class="reveal">{h1}</h1>
    <p class="lede reveal">{lede}</p>
  </div>
</section>
<section class="test-main"><div class="wrap narrow">
{main}
</div></section>"""
    extra = f'<meta property="og:image" content="{studio["origin"]}{L["icon"]}">'
    return page(studio, f"{g['name']} · Play early · Brainnova Studio", f"Play {g['name']} early on Android. {g['tagline']}",
                path, "test", body, extra_head=extra)


def test_index_page(data):
    studio = data["studio"]
    testing = [g for g in data["games"] if g["status"] == "closed-testing"]
    if testing:
        rows = "".join(f"""<a class="test-row reveal" href="{links(studio, g)['test']}" style="{style_vars(g)}">
  <img src="{links(studio, g)['icon']}" alt="" width="72" height="72"><div><h3>{e(g['name'])}</h3><p>{e(g['tagline'])}</p></div>{ICONS['arrow']}</a>""" for g in testing)
    else:
        rows = '<p class="center">No game is in testing right now. The next one is on its way.</p>'
    body = f"""<section class="test-hero">
  <div class="wrap narrow">
    <p class="eyebrow reveal">Closed testing</p>
    <h1 class="reveal">Play early</h1>
    <p class="lede reveal">Every Brainnova game spends two weeks with testers before it reaches Google Play. Pick a game, join in three steps, and help it launch. It's free, on Android.</p>
  </div>
</section>
<section class="test-main"><div class="wrap narrow"><div class="test-list">{rows}</div></div></section>"""
    return page(studio, "Play early · Brainnova Studio", "Test Brainnova Studio games on Android before they launch.",
                f"{studio['base']}/test/", "test", body)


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

def apps_page(data):
    studio = data["studio"]
    apps = data.get("apps", [])
    cards = []
    for i, a in enumerate(apps):
        L = app_links(studio, a)
        s = a["status"]
        facts = "".join(f"<li>{e(f)}</li>" for f in a.get("facts", []))
        primary = (
            f'<a class="btn btn-primary" href="{L["store"]}" rel="noopener">{ICONS["gplay"]}<span>Google Play</span></a>'
            if s == "published"
            else (
                f'<a class="btn btn-primary" href="{e(L["apk"])}" download>{ICONS["download"]}<span>Download APK</span></a>'
                if L["apk"]
                else f'<span class="btn btn-primary is-off" aria-disabled="true">{ICONS["hammer"]}<span>Coming soon</span></span>'
            )
        )
        secondary = f'<a class="btn btn-glass" href="{L["help"]}">{ICONS["info"]}<span>How to use</span></a>'
        more = f'<a class="btn btn-ghost" href="{L["page"]}">{ICONS["arrow"]}<span>Details</span></a>'
        cards.append(f"""<article class="game reveal" data-status="{s}" data-slug="{e(a['slug'])}" style="{style_vars(a, i)}">
  <div class="game-media">
    <img class="game-icon" src="{L['icon']}" alt="" width="112" height="112" loading="lazy" decoding="async">
  </div>
  <div class="game-body">
    <div class="game-head">
      <h3><a href="{L['page']}">{e(a['name'])}</a></h3>
      <span class="badge badge-{s}"><i></i>{STATUS_LABEL[s]}</span>
    </div>
    <p class="game-tagline">{e(a['tagline'])}</p>
    <ul class="facts">{facts}</ul>
    <p class="game-date">{date_line(a)}</p>
    <div class="actions">{primary}{secondary}{more}</div>
  </div>
</article>""")
    body = f"""<section class="hero" aria-labelledby="hero-title">
  <div class="wrap hero-inner">
    <p class="eyebrow">Brainnova Studio</p>
    <h1 id="hero-title">Apps</h1>
    <p class="lede">Thoughtful utility and parental focus apps for Android, crafted to stay offline, fast, and respectful of your privacy.</p>
    <ul class="stats"><li><b>{len(apps)}</b> Android {"app" if len(apps) == 1 else "apps"}</li></ul>
  </div>
</section>
<section class="catalog" aria-labelledby="apps-title">
  <div class="wrap">
    <div class="catalog-head"><h2 id="apps-title">All apps</h2></div>
    <div class="grid">{''.join(cards)}</div>
  </div>
</section>"""
    return page(studio, "Apps · Brainnova Studio", "Android utility and focus apps from Brainnova Studio.",
                f"{studio['base']}/Apps/", "apps", body)


def app_detail_page(data, a):
    studio = data["studio"]
    L = app_links(studio, a)
    s = a["status"]
    facts = "".join(f"<li>{e(f)}</li>" for f in a.get("facts", []))
    primary = (
        f'<a class="btn btn-primary" href="{L["store"]}" rel="noopener">{ICONS["gplay"]}<span>Google Play</span></a>'
        if s == "published"
        else (
            f'<a class="btn btn-primary" href="{e(L["apk"])}" download>{ICONS["download"]}<span>Download APK</span></a>'
            if L["apk"]
            else f'<span class="btn btn-primary is-off" aria-disabled="true">{ICONS["hammer"]}<span>Coming soon</span></span>'
        )
    )
    apk = (f'<a class="gp-apk" href="{e(L["apk"])}" download>{ICONS["download"]}Direct Android APK · Package {e(a["package"])}</a>' if L["apk"] else "")
    docs = [
        f'<a class="btn btn-ghost" href="{L["help"]}">How to use &amp; Help</a>',
        f'<a class="btn btn-ghost" href="{L["privacy"]}">Privacy Policy</a>',
        f'<a class="btn btn-ghost" href="mailto:{e(studio["support"])}?subject={e(a["name"])}">Support</a>',
    ]
    body = f"""<section class="gp-hero" style="{style_vars(a)}">
  <div class="aura" aria-hidden="true"></div>
  <div class="wrap">
    <img class="gp-icon" src="{L['icon']}" alt="" width="168" height="168">
    <div>
      <span class="badge badge-{s}"><i></i>{STATUS_LABEL[s]}</span>
      <h1>{e(a['name'])}</h1>
      <p class="lede">{e(a['tagline'])}</p>
      <p class="game-date">{date_line(a)}</p>
      <div class="actions">{primary}<a class="btn btn-glass" href="{L['help']}">{ICONS['info']}<span>How to use</span></a></div>
      {apk}
    </div>
  </div>
</section>
<section class="gp-main">
  <div class="wrap">
    <div class="gp-about reveal">
      <div><h2>About</h2><p>{e(a['blurb'])}</p><ul class="facts">{facts}</ul></div>
      <div class="gp-card">
        <div><h3>Quick start</h3><p>{e(a.get('hint') or a['tagline'])}</p></div>
        <div><h3>Journey</h3>{journey(a)}</div>
      </div>
    </div>
    <div class="gp-links reveal">{''.join(docs)}</div>
  </div>
</section>"""
    extra = f'<meta property="og:image" content="{studio["origin"]}{L["icon"]}">'
    return page(studio, f"{a['name']} · Apps · Brainnova Studio", f"{a['name']}: {a['tagline']} {a['blurb']}",
                L["page"], "apps", body, extra_head=extra)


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
        shots = [f"{studio['base']}/media/{g['slug']}/{s}" for s in g.get("shots", [])]
        if not shots:
            imgs = sorted((DIST / "games" / g["slug"] / "images").glob("*.jpg")) if (DIST / "games" / g["slug"] / "images").exists() else []
            shots = [f"{studio['base']}/games/{g['slug']}/images/{p.name}" for p in imgs]
        g["_shots"] = shots

    write("index.html", redirect(f"{studio['base']}/games/"))
    write("games/index.html", games_page(data))
    write("Apps/index.html", apps_page(data))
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
