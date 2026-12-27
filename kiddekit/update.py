"""Lightweight self-update check.

Compares the installed version against the version on the project's main branch
and, when newer, lets the dashboard show a harmless "update available" notice.
Applying an update does a fast-forward ``git pull`` when the install is a git
checkout; otherwise it reports the pipx command to run. Nothing is auto-run
without the operator pressing the button, and a failed network check is quiet.
"""

from __future__ import annotations

import re
import subprocess
import urllib.request
from pathlib import Path

from . import __version__

REPO = "thecyberfarhan/kiddekit"
_RAW = f"https://raw.githubusercontent.com/{REPO}/main/kiddekit/__init__.py"
_VER_RE = re.compile(r"""__version__\s*=\s*["']([^"']+)["']""")


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def is_git_checkout() -> bool:
    return (_repo_root() / ".git").exists()


def _parse(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in v.strip().split("."):
        m = re.match(r"\d+", chunk)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def _newer(latest: str, current: str) -> bool:
    try:
        return _parse(latest) > _parse(current)
    except (TypeError, ValueError):
        return False


def check(timeout: float = 6.0) -> dict:
    """Return update status. Never raises; network failures report quietly."""
    current = __version__
    try:
        req = urllib.request.Request(_RAW, headers={"User-Agent": "kiddekit-update"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (own repo)
            text = resp.read().decode("utf-8", errors="replace")
        m = _VER_RE.search(text)
        latest = m.group(1) if m else None
    except Exception:
        return {"current": current, "latest": None, "update_available": False,
                "checked": False}
    if not latest:
        return {"current": current, "latest": None, "update_available": False,
                "checked": True}
    return {
        "current": current,
        "latest": latest,
        "update_available": _newer(latest, current),
        "checked": True,
        "git": is_git_checkout(),
    }


def apply() -> dict:
    """Pull the latest version if this is a git checkout, else give the command."""
    if not is_git_checkout():
        return {"ok": False, "method": "pipx",
                "message": "Installed via pipx. Run:  pipx upgrade kiddekit"}
    try:
        proc = subprocess.run(
            ["git", "-C", str(_repo_root()), "pull", "--ff-only"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "method": "git", "message": f"git pull failed: {exc}"}
    out = (proc.stdout + proc.stderr).strip()
    return {"ok": proc.returncode == 0, "method": "git", "message": out or "done",
            "restart_needed": True}
