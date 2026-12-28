"""Lightweight self-update: check the latest version and apply it in place.

Compares the installed version against the version on the project's main branch
and, when newer, lets the dashboard show an "update available" notice. Applying
runs the right command for how scry was installed - ``git pull`` for a checkout,
``pipx upgrade`` for a pipx install, ``pip install --upgrade`` otherwise - and
streams its output back line by line so the dashboard can show a live log.
Nothing runs without the operator pressing the button, and a failed network
check is quiet. There is no tunnelling and no code is fetched from anywhere but
the project's own GitHub repo.
"""

from __future__ import annotations

import re
import subprocess
import sys
import urllib.request
from collections.abc import Iterator
from pathlib import Path

from . import __version__

REPO = "thecyberfarhan/scry"
_RAW = f"https://raw.githubusercontent.com/{REPO}/main/scry/__init__.py"
_GIT_URL = f"git+https://github.com/{REPO}"
_VER_RE = re.compile(r"""__version__\s*=\s*["']([^"']+)["']""")

DONE_OK = "__SCRY_DONE__ ok"
DONE_FAIL = "__SCRY_DONE__ fail"


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def is_git_checkout() -> bool:
    return (_repo_root() / ".git").exists()


def install_method() -> str:
    """How scry is installed: 'git', 'pipx', or 'pip'."""
    if is_git_checkout():
        return "git"
    if "pipx" in str(_repo_root()).lower().split("/"):
        return "pipx"
    return "pip"


def _update_command() -> list[str]:
    method = install_method()
    if method == "git":
        return ["git", "-C", str(_repo_root()), "pull", "--ff-only"]
    if method == "pipx":
        return ["pipx", "upgrade", "scry"]
    return [sys.executable, "-m", "pip", "install", "--upgrade", _GIT_URL]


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
        req = urllib.request.Request(_RAW, headers={"User-Agent": "scry-update"})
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
        "method": install_method(),
    }


def apply_stream() -> Iterator[str]:
    """Run the update, yielding each output line. Ends with a DONE_* sentinel."""
    cmd = _update_command()
    yield "$ " + " ".join(cmd)
    yield ""
    try:
        proc = subprocess.Popen(  # noqa: S603 (fixed command, own repo)
            cmd, cwd=str(_repo_root()),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
    except OSError as exc:
        yield f"could not start the updater: {exc}"
        if install_method() != "git":
            yield ""
            yield "Is the tool on your PATH? You can also run it yourself:"
            yield "  " + " ".join(cmd)
        yield DONE_FAIL
        return

    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            yield line.rstrip("\n")
        code = proc.wait(timeout=300)
    except subprocess.TimeoutExpired:
        proc.kill()
        yield ""
        yield "Update timed out after 5 minutes."
        yield DONE_FAIL
        return
    except OSError as exc:
        yield f"update error: {exc}"
        yield DONE_FAIL
        return

    yield ""
    if code == 0:
        try:                                 # keep menu launchers fresh, if present
            from . import desktop
            desktop.refresh_if_installed()
        except Exception:
            pass
        yield "Update complete. Restart scry to load the new version."
        yield DONE_OK
    else:
        yield f"Update failed (exit code {code})."
        yield DONE_FAIL


def apply() -> dict:
    """Non-streaming apply, kept for simple callers. Collects the full log."""
    lines: list[str] = []
    ok = False
    for line in apply_stream():
        if line == DONE_OK:
            ok = True
        elif line == DONE_FAIL:
            ok = False
        else:
            lines.append(line)
    return {"ok": ok, "method": install_method(),
            "message": "\n".join(lines).strip() or "done", "restart_needed": ok}
