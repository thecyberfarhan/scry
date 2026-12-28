"""Template library: import ready-made login pages from other open tools.

scry does not and cannot faithfully clone JavaScript/token logins (there is no
headless browser in a stdlib-only tool). The honest alternative, and what tools
like Zphisher and GoPhish actually do, is to ship hand-built static login pages.
This module lets the operator browse a curated index of such pages and import
the ones they are authorized to use into their own clones.

How it stays dependency-free and robust: the index below is bundled (no
GitHub API calls, which are rate-limited), and each page is fetched on demand
straight from the source repo's raw CDN URL (not rate-limited) only when the
operator imports or previews it. An imported page becomes an ordinary scry clone
(same folder structure), so it works everywhere a clone does. We never vendor the
upstream pages; we fetch them at the operator's request, so their licenses are
not redistributed by scry.

Every imported page is for AUTHORIZED training only, same as the rest of scry.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import cloner

# Bundled index. Each source repo's static login pages, pointed at by raw URL.
# Adding a source is just more entries here; the gallery groups by `source`.
_ZP = "https://raw.githubusercontent.com/htr-tech/zphisher/master/.sites/"
_SOURCES = {
    "zphisher": {"label": "Zphisher", "repo": "htr-tech/zphisher", "license": "GPL-3.0"},
}
# (source, site-folder, display label)
_ZP_SITES = [
    ("facebook", "Facebook"), ("instagram", "Instagram"), ("google", "Google"),
    ("microsoft", "Microsoft"), ("github", "GitHub"), ("gitlab", "GitLab"),
    ("linkedin", "LinkedIn"), ("twitter", "Twitter / X"), ("netflix", "Netflix"),
    ("paypal", "PayPal"), ("snapchat", "Snapchat"), ("spotify", "Spotify"),
    ("discord", "Discord"), ("tiktok", "TikTok"), ("twitch", "Twitch"),
    ("steam", "Steam"), ("reddit", "Reddit"), ("dropbox", "Dropbox"),
    ("ebay", "eBay"), ("protonmail", "ProtonMail"), ("playstation", "PlayStation"),
    ("adobe", "Adobe"), ("pinterest", "Pinterest"), ("roblox", "Roblox"),
]
_ALIASES = {"fb": "facebook", "fb_advanced": "facebook", "o365": "microsoft",
            "office365": "microsoft", "x": "twitter"}


def _build_index() -> list[dict]:
    items = []
    for site, label in _ZP_SITES:
        items.append({
            "slug": site, "label": label, "site": site,
            "source": "zphisher", "source_label": "Zphisher",
            "license": "GPL-3.0",
            "raw_base": _ZP + site + "/", "html_file": "login.html",
        })
    return items


_TEMPLATES = _build_index()
_BY_SLUG = {t["slug"]: t for t in _TEMPLATES}


def canonical_slug(name: str) -> str:
    n = name.strip().lower()
    return _ALIASES.get(n, n)


def sources() -> list[dict]:
    return [{"id": k, **v} for k, v in _SOURCES.items()]


def catalog(templates_dir: Path) -> list[dict]:
    """The bundled index, each marked with whether it is already imported."""
    imported = set(cloner.list_clones(templates_dir))
    out = []
    for t in _TEMPLATES:
        out.append({
            "slug": t["slug"], "label": t["label"], "site": t["site"],
            "source": t["source"], "source_label": t["source_label"],
            "license": t["license"], "imported": t["slug"] in imported,
        })
    return out


def _fetch_rewritten(entry: dict) -> tuple[str, str, str]:
    """Fetch a template's HTML, rewrite its relative assets to absolute URLs."""
    url = entry["raw_base"] + entry["html_file"]
    final_url, doc = cloner.fetch(url)
    doc, _ = cloner.rewrite_urls(doc, entry["raw_base"])
    return url, final_url, doc


def preview_html(slug: str) -> str | None:
    entry = _BY_SLUG.get(slug)
    if not entry:
        return None
    _, _, doc = _fetch_rewritten(entry)
    return doc


def import_template(slug: str, templates_dir: Path) -> dict:
    """Fetch a template and save it as a scry clone. Returns a result summary."""
    entry = _BY_SLUG.get(slug)
    if not entry:
        raise KeyError(slug)
    url, final_url, doc = _fetch_rewritten(entry)
    out = Path(templates_dir) / slug
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(doc, encoding="utf-8")
    (out / "source.txt").write_text(f"{url}\n{final_url}\n", encoding="utf-8")
    sha = hashlib.sha256(doc.encode("utf-8")).hexdigest()
    (out / "library.json").write_text(json.dumps({
        "source": entry["source"], "source_label": entry["source_label"],
        "slug": slug, "label": entry["label"], "url": url, "sha256": sha,
    }), encoding="utf-8")
    return {
        "slug": slug, "name": slug, "label": entry["label"],
        "has_form": bool(cloner._FORM_RE.search(doc)),
        "has_password_field": bool(cloner._PWD_RE.search(doc)),
    }


def check_updates(templates_dir: Path) -> list[str]:
    """Return the slugs of imported library templates whose upstream changed."""
    changed = []
    for slug, entry in _BY_SLUG.items():
        meta = Path(templates_dir) / slug / "library.json"
        if not meta.exists():
            continue
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
            _, _, doc = _fetch_rewritten(entry)
        except Exception:
            continue
        if hashlib.sha256(doc.encode("utf-8")).hexdigest() != info.get("sha256"):
            changed.append(slug)
    return changed
