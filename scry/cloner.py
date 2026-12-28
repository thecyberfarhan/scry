"""Site cloner.

Fetches a page the operator is authorized to test and saves a local copy that
renders faithfully and routes a submitted login form into the capture pipeline.

How it stays faithful: the page's own relative asset URLs (CSS, images, fonts,
scripts) are rewritten to absolute URLs on the original origin, so the clone
looks identical. The login form is captured by the injected participant script
at serve time (it intercepts the submit); the form's own action is left intact.

Honest limits, reported back to the operator:

* Pages that log in through JavaScript and tokens rather than a real form
  submit cannot be reproduced faithfully. The cloner flags that case rather
  than hand you a page that looks right but captures nothing.
* Assets are loaded live from the origin, so a demo of a cloned page needs
  network access to that origin. Re-clone if the original changes.
"""

from __future__ import annotations

import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Attributes whose value is a single URL.
_ATTR_RE = re.compile(r"""(?P<attr>\b(?:src|href|poster|data-src)\s*=\s*)(?P<q>["'])(?P<url>[^"']*)(?P=q)""",
                      re.IGNORECASE)
_SRCSET_RE = re.compile(r"""(\bsrcset\s*=\s*)(["'])(.*?)(\2)""", re.IGNORECASE | re.DOTALL)
_CSSURL_RE = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", re.IGNORECASE)
_FORM_RE = re.compile(r"<form\b", re.IGNORECASE)
_PWD_RE = re.compile(r"""<input\b[^>]*\btype\s*=\s*["']?password""", re.IGNORECASE)
_SCRIPT_RE = re.compile(r"<script\b", re.IGNORECASE)
_META_REFRESH_RE = re.compile(
    r"""<meta[^>]*http-equiv\s*=\s*["']?refresh["']?[^>]*content\s*=\s*["'][^"']*url=([^"'>\s]+)""",
    re.IGNORECASE)
_SPA_ROOT_RE = re.compile(r"""<(?:div|main)\b[^>]*\bid\s*=\s*["']?(?:root|app|__next|___gatsby)""",
                          re.IGNORECASE)


@dataclass
class CloneResult:
    name: str
    source_url: str
    final_url: str
    path: Path
    rewritten: int = 0
    has_form: bool = False
    has_password_field: bool = False
    script_count: int = 0
    warnings: list[str] = field(default_factory=list)


def _skippable(u: str) -> bool:
    u = u.strip()
    if not u:
        return True
    low = u.lower()
    return (low.startswith(("data:", "javascript:", "mailto:", "tel:", "#", "blob:"))
            or low.startswith(("http://", "https://", "//")))


def _abs(base: str, u: str) -> str:
    return urljoin(base, u.strip())


def rewrite_urls(doc: str, base_url: str) -> tuple[str, int]:
    """Rewrite the page's relative asset URLs to absolute origin URLs."""
    count = 0

    def attr_sub(m: re.Match) -> str:
        nonlocal count
        u = m.group("url")
        if _skippable(u):
            return m.group(0)
        count += 1
        return f'{m.group("attr")}{m.group("q")}{_abs(base_url, u)}{m.group("q")}'

    def srcset_sub(m: re.Match) -> str:
        nonlocal count
        parts = []
        for item in m.group(3).split(","):
            item = item.strip()
            if not item:
                continue
            bits = item.split(None, 1)
            if bits and not _skippable(bits[0]):
                count += 1
                bits[0] = _abs(base_url, bits[0])
            parts.append(" ".join(bits))
        return f'{m.group(1)}{m.group(2)}{", ".join(parts)}{m.group(4)}'

    def css_sub(m: re.Match) -> str:
        nonlocal count
        u = m.group(2)
        if _skippable(u):
            return m.group(0)
        count += 1
        return f'url("{_abs(base_url, u)}")'

    doc = _ATTR_RE.sub(attr_sub, doc)
    doc = _SRCSET_RE.sub(srcset_sub, doc)
    doc = _CSSURL_RE.sub(css_sub, doc)
    return doc, count


def fetch(url: str, timeout: float = 20.0, _hops: int = 2) -> tuple[str, str]:
    """Return (final_url, html), following meta-refresh hops. Raises on failure."""
    if not urlsplit(url).scheme:
        url = "https://" + url
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (operator-supplied target)
        final_url = resp.geturl()
        ctype = resp.headers.get("Content-Type", "")
        charset = "utf-8"
        if "charset=" in ctype:
            charset = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
        raw = resp.read()
    try:
        doc = raw.decode(charset, errors="replace")
    except (LookupError, UnicodeDecodeError):
        doc = raw.decode("utf-8", errors="replace")
    # follow a single <meta http-equiv="refresh"> hop to the real page
    if _hops > 0:
        m = _META_REFRESH_RE.search(doc[:4096])
        if m:
            target = _abs(final_url, m.group(1).strip())
            if target and target != final_url:
                try:
                    return fetch(target, timeout=timeout, _hops=_hops - 1)
                except (OSError, ValueError):
                    pass
    return final_url, doc


def clone(url: str, name: str, workspace_templates: Path, *,
          timeout: float = 20.0) -> CloneResult:
    """Clone *url* into ``<workspace_templates>/<name>/index.html``."""
    final_url, doc = fetch(url, timeout=timeout)
    doc, rewritten = rewrite_urls(doc, final_url)

    has_form = bool(_FORM_RE.search(doc))
    has_pwd = bool(_PWD_RE.search(doc))
    script_count = len(_SCRIPT_RE.findall(doc))

    warnings: list[str] = []
    if not has_form:
        if _SPA_ROOT_RE.search(doc) or script_count >= 5:
            warnings.append("this looks like a JavaScript app: the login form is built at "
                            "runtime, so a static clone can't capture it. Use the Template "
                            "library for a ready-made static replica of this site instead.")
        else:
            warnings.append("no <form> found: this page may log in via JavaScript/tokens, "
                            "which cannot be cloned faithfully for capture. The Template "
                            "library has static replicas of common sites.")
    elif not has_pwd:
        warnings.append("a form was found but no password field: confirm this is the login page.")
    if has_form and script_count >= 8:
        warnings.append("script-heavy page: if the real login is JS-driven, the cloned form "
                        "may not submit the way the original does. Test before relying on it.")

    out_dir = Path(workspace_templates) / name
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(doc, encoding="utf-8")
    (out_dir / "source.txt").write_text(f"{url}\n{final_url}\n", encoding="utf-8")

    return CloneResult(
        name=name, source_url=url, final_url=final_url,
        path=out_dir / "index.html", rewritten=rewritten,
        has_form=has_form, has_password_field=has_pwd,
        script_count=script_count, warnings=warnings,
    )


def list_clones(workspace_templates: Path) -> list[str]:
    root = Path(workspace_templates)
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "index.html").exists())


def clone_info(name: str, workspace_templates: Path) -> dict | None:
    """Metadata for one saved clone, or None if it does not exist."""
    d = Path(workspace_templates) / name
    idx = d / "index.html"
    if not idx.exists():
        return None
    doc = idx.read_text(encoding="utf-8", errors="replace")
    source_url = final_url = ""
    sf = d / "source.txt"
    if sf.exists():
        lines = sf.read_text(encoding="utf-8", errors="replace").splitlines()
        source_url = lines[0].strip() if lines else ""
        final_url = lines[1].strip() if len(lines) > 1 else ""
    return {
        "name": name,
        "source_url": source_url,
        "final_url": final_url,
        "has_form": bool(_FORM_RE.search(doc)),
        "has_password_field": bool(_PWD_RE.search(doc)),
        "scripts": len(_SCRIPT_RE.findall(doc)),
        "bytes": len(doc.encode("utf-8")),
    }


def list_clones_info(workspace_templates: Path) -> list[dict]:
    return [info for n in list_clones(workspace_templates)
            if (info := clone_info(n, workspace_templates)) is not None]


def read_clone(name: str, workspace_templates: Path) -> str | None:
    """The saved HTML of a clone, for previewing. None if it does not exist."""
    idx = Path(workspace_templates) / name / "index.html"
    if not idx.exists():
        return None
    return idx.read_text(encoding="utf-8", errors="replace")


def remove_clone(name: str, workspace_templates: Path) -> bool:
    """Delete a saved clone so it can be re-cloned cleanly. Returns True if removed."""
    d = Path(workspace_templates) / name
    if not (d / "index.html").exists():
        return False
    for child in sorted(d.rglob("*"), reverse=True):
        if child.is_file():
            child.unlink()
        elif child.is_dir():
            child.rmdir()
    d.rmdir()
    return True
