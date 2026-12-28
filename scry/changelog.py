"""Parse CHANGELOG.md so the dashboard can show what changed after an update.

Reads the repo's CHANGELOG.md (Keep a Changelog format) and turns it into a
small JSON structure: one entry per released version, each with its date and
grouped change lists (Added / Changed / Fixed / ...). Prefers the local file
(it is on disk after a git pull / pipx upgrade) and falls back to fetching it
from the project's own GitHub repo. Never raises; returns an empty list on any
problem. No third-party dependencies.
"""

from __future__ import annotations

import re
import urllib.request
from pathlib import Path

REPO = "thecyberfarhan/scry"
_RAW = f"https://raw.githubusercontent.com/{REPO}/main/CHANGELOG.md"

_VER_RE = re.compile(r"^##\s*\[([^\]]+)\]\s*(?:-\s*(.+?))?\s*$")
_SEC_RE = re.compile(r"^###\s+(.+?)\s*$")
_ITEM_RE = re.compile(r"^[-*]\s+(.+?)\s*$")


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _read_local() -> str | None:
    p = _repo_root() / "CHANGELOG.md"
    if p.exists():
        return p.read_text(encoding="utf-8", errors="replace")
    return None


def parse(text: str) -> list[dict]:
    releases: list[dict] = []
    cur: dict | None = None
    sec: str | None = None
    for line in text.splitlines():
        mv = _VER_RE.match(line)
        if mv:
            ver = mv.group(1).strip()
            if ver.lower() == "unreleased":
                cur = None
                sec = None
                continue
            cur = {"version": ver, "date": (mv.group(2) or "").strip(), "changes": {}}
            releases.append(cur)
            sec = None
            continue
        if cur is None:
            continue
        ms = _SEC_RE.match(line)
        if ms:
            sec = ms.group(1).strip()
            cur["changes"].setdefault(sec, [])
            continue
        mi = _ITEM_RE.match(line)
        if mi and sec is not None:
            cur["changes"][sec].append(mi.group(1).strip())
            continue
        stripped = line.strip()           # continuation of a wrapped bullet
        if stripped and sec is not None and cur["changes"].get(sec):
            cur["changes"][sec][-1] += " " + stripped
    return releases


def entries(timeout: float = 6.0) -> list[dict]:
    text = _read_local()
    if text is None:
        try:
            req = urllib.request.Request(_RAW, headers={"User-Agent": "scry-update"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (own repo)
                text = resp.read().decode("utf-8", errors="replace")
        except Exception:
            return []
    return parse(text)
