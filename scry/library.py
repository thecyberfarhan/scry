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
import re
from pathlib import Path

from . import cloner

# Bundled index. Each source repo's static login pages, pointed at by raw URL.
# Adding a source is just more entries here; the gallery groups by `source`.
_ZP = "https://raw.githubusercontent.com/htr-tech/zphisher/master/.sites/"
_SOURCES = {
    "zphisher": {"label": "Zphisher", "repo": "htr-tech/zphisher", "license": "GPL-3.0"},
}
# (source, site-folder, display label). Import downloads each page's assets
# locally (see import_template) so even pages that reference a third-party CDN
# render from a self-contained offline copy.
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


_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_FORM_RE = re.compile(r"<form\b[^>]*>", re.IGNORECASE)
_TYPE_RE = re.compile(r"""\btype\s*=\s*["']?([a-z]+)""", re.IGNORECASE)
_VALUE_RE = re.compile(r"""\s+value\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_AC_RE = re.compile(r"""\s+autocomplete\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_KEEP_VALUE = {"hidden", "checkbox", "radio", "submit", "button", "image",
               "file", "range", "color"}


def _sanitize_form(doc: str) -> str:
    """Empty the login fields and stop the browser autofilling saved creds.

    Imported login pages otherwise show whatever the operator's browser decides
    to autofill (their own credentials) during a demo. We blank any pre-filled
    value and set autocomplete off so the fields render empty and stay empty.
    """
    def fix_input(m: re.Match) -> str:
        tag = m.group(0)
        t = _TYPE_RE.search(tag)
        typ = (t.group(1).lower() if t else "text")
        if typ in _KEEP_VALUE:
            return tag
        tag = _VALUE_RE.sub("", tag)
        tag = _AC_RE.sub("", tag)
        ac = "new-password" if typ == "password" else "off"
        # Chrome ignores autocomplete="off" on login fields, so also mark the
        # field readonly and clear that on first focus: browsers never autofill a
        # readonly input, and it turns editable the moment the operator clicks it.
        extra = f' autocomplete="{ac}"'
        if "readonly" not in tag.lower():
            extra += ' readonly onfocus="this.removeAttribute(\'readonly\')"'
        return tag[:-1].rstrip() + extra + ">"

    def fix_form(m: re.Match) -> str:
        tag = _AC_RE.sub("", m.group(0))
        return tag[:-1].rstrip() + ' autocomplete="off">'

    doc = _INPUT_RE.sub(fix_input, doc)
    doc = _FORM_RE.sub(fix_form, doc)
    return doc


def _fetch_rewritten(entry: dict) -> tuple[str, str, str]:
    """Fetch a template's HTML, rewrite assets to absolute URLs, empty the fields."""
    url = entry["raw_base"] + entry["html_file"]
    final_url, doc = _fetch_html(url)
    doc, _ = cloner.rewrite_urls(doc, entry["raw_base"])
    doc = _sanitize_form(doc)
    return url, final_url, doc


def preview_html(slug: str) -> str | None:
    entry = _BY_SLUG.get(slug)
    if not entry:
        return None
    _, _, doc = _fetch_rewritten(entry)
    return doc


# ---- offline snapshot (download the page's assets so it renders locally) ----
import urllib.request  # noqa: E402
from urllib.parse import urljoin, urlsplit  # noqa: E402

_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:url\(\s*)?(['"])([^'"]+)\1""", re.IGNORECASE)
_ASSET_BUDGET = 60
_MAX_ASSET = 6 * 1024 * 1024


_RAW_PREFIX = "https://raw.githubusercontent.com/"
# Independent zphisher mirrors: if htr-tech's repo is ever deleted or down, these
# forks still carry the same templates, so fetching silently falls through to them.
_ZP_FORKS = ["hexsecteam/zphisher", "wanzxploit/zphisher", "Exido-Rio/zphisher-"]


def _candidates(url: str) -> list[str]:
    """Fallback URLs for a GitHub raw URL: the original, its jsDelivr CDN mirror,
    then independent fork mirrors (for zphisher). Non-GitHub URLs get no fallback."""
    out = [url]
    if url.startswith(_RAW_PREFIX):
        parts = url[len(_RAW_PREFIX):].split("/", 3)
        if len(parts) == 4:
            owner, repo, branch, path = parts
            out.append(f"https://cdn.jsdelivr.net/gh/{owner}/{repo}@{branch}/{path}")
            if (owner, repo) == ("htr-tech", "zphisher"):
                for fork in _ZP_FORKS:
                    out.append(f"{_RAW_PREFIX}{fork}/{branch}/{path}")
                    out.append(f"https://cdn.jsdelivr.net/gh/{fork}@{branch}/{path}")
    return out


def _get(url: str, timeout: float) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": cloner._UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        return r.read(_MAX_ASSET + 1), r.headers.get("Content-Type", "")


def _download_bytes(url: str, timeout: float = 8.0) -> tuple[bytes, str]:
    last: Exception | None = None
    for u in _candidates(url):
        try:
            return _get(u, timeout)
        except Exception as exc:
            last = exc
    raise last if last else RuntimeError("download failed")


def _fetch_html(url: str) -> tuple[str, str]:
    """Fetch a template's HTML, falling through CDN and fork mirrors if raw fails."""
    last: Exception | None = None
    for u in _candidates(url):
        try:
            return cloner.fetch(u)
        except Exception as exc:
            last = exc
    raise last if last else RuntimeError("fetch failed")


def _absify(ref: str, base: str) -> str | None:
    u = (ref or "").strip()
    if not u or u.startswith(("data:", "javascript:", "mailto:", "tel:", "#", "blob:")):
        return None
    absu = urljoin(base, u)
    return absu if absu.startswith(("http://", "https://")) else None


def _name_for(url: str) -> str:
    base = urlsplit(url).path.rsplit("/", 1)[-1] or "asset"
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)[:48]
    if "." not in base:
        base += ".bin"
    return hashlib.md5(url.encode()).hexdigest()[:8] + "_" + base


def _collect_html_refs(html: str, base: str) -> set[str]:
    urls: set[str] = set()
    for m in cloner._ATTR_RE.finditer(html):
        u = _absify(m.group("url"), base)
        if u:
            urls.add(u)
    for m in cloner._SRCSET_RE.finditer(html):
        for item in m.group(3).split(","):
            bits = item.strip().split(None, 1)
            if bits:
                u = _absify(bits[0], base)
                if u:
                    urls.add(u)
    for m in cloner._CSSURL_RE.finditer(html):
        u = _absify(m.group(2), base)
        if u:
            urls.add(u)
    return urls


def _collect_css_refs(text: str, base: str) -> set[str]:
    urls: set[str] = set()
    for m in _CSS_IMPORT_RE.finditer(text):
        u = _absify(m.group(2), base)
        if u:
            urls.add(u)
    for m in cloner._CSSURL_RE.finditer(text):
        u = _absify(m.group(2), base)
        if u:
            urls.add(u)
    return urls


def _download_all(urls: set[str]) -> dict[str, tuple[bytes, str]]:
    """Download URLs concurrently; drop any that fail or are too big."""
    from concurrent.futures import ThreadPoolExecutor
    out: dict[str, tuple[bytes, str]] = {}
    urls = list(urls)[:_ASSET_BUDGET]
    if not urls:
        return out

    def one(u: str):
        try:
            data, ctype = _download_bytes(u)
            return u, data, ctype
        except Exception:
            return u, None, None

    with ThreadPoolExecutor(max_workers=10) as ex:
        for u, data, ctype in ex.map(one, urls):
            if data is not None and len(data) <= _MAX_ASSET:
                out[u] = (data, ctype or "")
    return out


def _rewrite_refs(doc: str, base: str, name_of: dict[str, str]) -> str:
    def local(ref: str) -> str | None:
        u = _absify(ref, base)
        return name_of.get(u) if u else None

    def attr(m: re.Match) -> str:
        rel = local(m.group("url"))
        return (f'{m.group("attr")}{m.group("q")}{rel}{m.group("q")}') if rel else m.group(0)

    def srcset(m: re.Match) -> str:
        parts = []
        for item in m.group(3).split(","):
            item = item.strip()
            if not item:
                continue
            bits = item.split(None, 1)
            rel = local(bits[0])
            if rel:
                bits[0] = rel
            parts.append(" ".join(bits))
        return f'{m.group(1)}{m.group(2)}{", ".join(parts)}{m.group(4)}'

    def cssurl(m: re.Match) -> str:
        rel = local(m.group(2))
        return f'url("{rel}")' if rel else m.group(0)

    def cssimp(m: re.Match) -> str:
        rel = local(m.group(2))
        return f'@import "{rel}"' if rel else m.group(0)

    doc = cloner._ATTR_RE.sub(attr, doc)
    doc = cloner._SRCSET_RE.sub(srcset, doc)
    doc = _CSS_IMPORT_RE.sub(cssimp, doc)
    doc = cloner._CSSURL_RE.sub(cssurl, doc)
    return doc


def _snapshot(html: str, page_url: str, out_dir: Path) -> str:
    """Download the page's assets (parallel) into out_dir; return rewritten HTML.

    Assets are saved flat with stable hashed names, so a ref resolves the same
    from index.html and from inside a downloaded stylesheet. CSS is followed one
    level deep. Assets that can't be fetched keep their original URL, so the page
    degrades to live loading rather than breaking.
    """
    first = _download_all(_collect_html_refs(html, page_url))
    # follow one level of CSS url()/@import
    nested: set[str] = set()
    for u, (data, ctype) in first.items():
        if "css" in ctype.lower() or u.lower().endswith(".css"):
            nested |= _collect_css_refs(data.decode("utf-8", "replace"), u)
    nested -= set(first)
    downloaded = {**first, **_download_all(nested)}
    name_of = {u: _name_for(u) for u in downloaded}
    for u, (data, ctype) in downloaded.items():
        name = name_of[u]
        if "css" in ctype.lower() or name.endswith(".css"):
            text = _rewrite_refs(data.decode("utf-8", "replace"), u, name_of)
            (out_dir / name).write_text(text, encoding="utf-8")
        else:
            (out_dir / name).write_bytes(data)
    return _rewrite_refs(html, page_url, name_of)


def import_template(slug: str, templates_dir: Path) -> dict:
    """Snapshot a template into a self-contained local clone, atomically.

    The new snapshot is built in a temp folder and only swapped into place once it
    succeeds, so a failed or broken re-import never replaces a working template.
    """
    import shutil
    entry = _BY_SLUG.get(slug)
    if not entry:
        raise KeyError(slug)
    url = entry["raw_base"] + entry["html_file"]
    final_url, html = _fetch_html(url)
    out = Path(templates_dir) / slug
    tmp = Path(templates_dir) / (slug + ".importing")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        doc = _snapshot(html, final_url, tmp)
        doc = _sanitize_form(doc)
        (tmp / "index.html").write_text(doc, encoding="utf-8")
        (tmp / "source.txt").write_text(f"{url}\n{final_url}\n", encoding="utf-8")
        sha = hashlib.sha256(html.encode("utf-8")).hexdigest()
        (tmp / "library.json").write_text(json.dumps({
            "source": entry["source"], "source_label": entry["source_label"],
            "slug": slug, "label": entry["label"], "url": url, "sha256": sha,
        }), encoding="utf-8")
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    # swap new snapshot in for the old one
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return {
        "slug": slug, "name": slug, "label": entry["label"],
        "has_form": bool(cloner._FORM_RE.search(doc)),
        "has_password_field": bool(cloner._PWD_RE.search(doc)),
    }


def import_all(templates_dir: Path) -> dict:
    """Import every template not already imported, concurrently."""
    from concurrent.futures import ThreadPoolExecutor
    imported = set(cloner.list_clones(templates_dir))
    todo = [s for s in _BY_SLUG if s not in imported]
    ok: list[str] = []
    failed: list[str] = []

    def one(s: str):
        try:
            import_template(s, templates_dir)
            return s, True
        except Exception:
            return s, False

    if todo:
        with ThreadPoolExecutor(max_workers=4) as ex:
            for s, good in ex.map(one, todo):
                (ok if good else failed).append(s)
    return {"imported": ok, "failed": failed}


def _imported_slugs(templates_dir: Path) -> list[str]:
    """Slugs of clones that came from this library (have a library.json), in
    catalog order. Leaves the operator's own manually-cloned sites untouched."""
    present = set(cloner.list_clones(templates_dir))
    return [s for s in _BY_SLUG if s in present
            and (Path(templates_dir) / s / "library.json").exists()]


def reimport_all(templates_dir: Path) -> dict:
    """Re-download and re-sanitize every already-imported template, concurrently.

    Each is rebuilt atomically, so a refresh that fails leaves the old copy in
    place. Use it to pull upstream changes and re-apply the current sanitizer."""
    from concurrent.futures import ThreadPoolExecutor
    todo = _imported_slugs(templates_dir)
    ok: list[str] = []
    failed: list[str] = []

    def one(s: str):
        try:
            import_template(s, templates_dir)
            return s, True
        except Exception:
            return s, False

    if todo:
        with ThreadPoolExecutor(max_workers=4) as ex:
            for s, good in ex.map(one, todo):
                (ok if good else failed).append(s)
    return {"reimported": ok, "failed": failed}


def remove_all(templates_dir: Path) -> dict:
    """Remove every template imported from this library (not the operator's own
    manually-cloned sites)."""
    import shutil
    removed: list[str] = []
    for s in _imported_slugs(templates_dir):
        shutil.rmtree(Path(templates_dir) / s, ignore_errors=True)
        removed.append(s)
    return {"removed": removed}


def check_updates(templates_dir: Path) -> list[str]:
    """Return slugs of imported templates whose upstream page changed."""
    changed = []
    for slug, entry in _BY_SLUG.items():
        meta = Path(templates_dir) / slug / "library.json"
        if not meta.exists():
            continue
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
            _, html = _fetch_html(entry["raw_base"] + entry["html_file"])
        except Exception:
            continue
        if hashlib.sha256(html.encode("utf-8")).hexdigest() != info.get("sha256"):
            changed.append(slug)
    return changed
