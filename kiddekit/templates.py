"""Landing pages: built-in fictional templates, operator clones, and lures.

Three kinds of landing:

* a built-in fictional template (``generic-sso``, ``acme-sso`` ...). These
  impersonate nobody. They are polished and responsive (phone and desktop) so
  they are instantly usable for a demo without cloning anything.
* a clone the operator made of a page they are authorized to test, stored in
  the workspace ``templates/`` folder and referenced as ``clone:<name>``.
* a ``lure`` page generated from the lure config, used when the point is the
  media/recon capture rather than a login form.

The capture script and per-participant config are injected by the server at
serve time; templates themselves contain no secrets and no participant id.
"""

from __future__ import annotations

import html
from pathlib import Path

from .attack import LureConfig

BUILTIN_DIR = Path(__file__).parent / "builtin_templates"

_INJECT_MARKER = "</body>"
_NOTE_HTML = (
    '<div id="pslip-note" style="display:none;position:fixed;left:0;right:0;'
    'bottom:0;padding:10px;text-align:center;font:14px sans-serif;'
    'background:#fde68a;color:#78350f">Incorrect details, please try again.</div>'
)


def list_builtin() -> list[str]:
    if not BUILTIN_DIR.exists():
        return []
    return sorted(p.name for p in BUILTIN_DIR.iterdir() if (p / "index.html").exists())


def _builtin_path(landing_id: str) -> Path:
    return BUILTIN_DIR / landing_id / "index.html"


def clone_dir(workspace_templates: Path, name: str) -> Path:
    return Path(workspace_templates) / name


def _lure_body(lure: LureConfig) -> str:
    """Build a minimal, content-first page that keeps a participant watching."""
    if lure.kind == "video_url":
        src = html.escape(lure.value, quote=True)
        # A plain responsive embed; works for a direct file URL or an <iframe> host.
        if any(h in lure.value for h in ("youtube.com", "youtu.be", "vimeo.com")):
            inner = (f'<iframe src="{src}" allow="autoplay; encrypted-media" '
                     'allowfullscreen style="width:100%;aspect-ratio:16/9;border:0"></iframe>')
        else:
            inner = f'<video src="{src}" controls autoplay playsinline style="width:100%"></video>'
    elif lure.kind == "local_video":
        inner = ('<video src="/pslip/lure-asset" controls autoplay playsinline '
                 'style="width:100%"></video>')
    elif lure.kind == "local_image":
        inner = '<img src="/pslip/lure-asset" alt="" style="max-width:100%;height:auto">'
    else:
        inner = ('<h1>Please wait</h1><p>Loading your content, this will only take '
                 'a moment.</p>')
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Loading</title></head>'
        '<body style="margin:0;font-family:system-ui,sans-serif;background:#0b1020;'
        'color:#e5e7eb"><main style="max-width:900px;margin:0 auto;padding:24px">'
        f'{inner}</main></body></html>'
    )


def load_landing(landing: str, workspace_templates: Path, lure: LureConfig) -> str:
    """Return the raw landing HTML for a landing id (before script injection)."""
    if landing == "lure":
        return _lure_body(lure)
    if landing.startswith("clone:"):
        name = landing.split(":", 1)[1]
        path = clone_dir(workspace_templates, name) / "index.html"
        if not path.exists():
            raise FileNotFoundError(f"no clone named {name!r}; run `kiddekit clone` first")
        return path.read_text(encoding="utf-8", errors="replace")
    path = _builtin_path(landing)
    if not path.exists():
        raise FileNotFoundError(f"unknown template {landing!r}")
    return path.read_text(encoding="utf-8")


def inject_capture(landing_html: str, sid: str) -> str:
    """Insert the capture script tag and retry note just before </body>."""
    tag = (f'{_NOTE_HTML}'
           f'<script src="/pslip/client.js?sid={html.escape(sid, quote=True)}"></script>')
    lowered = landing_html.lower()
    idx = lowered.rfind(_INJECT_MARKER)
    if idx == -1:
        return landing_html + tag
    return landing_html[:idx] + tag + landing_html[idx:]
