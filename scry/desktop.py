"""Desktop integration for Linux: Start/Stop menu entries for the dashboard.

Installs two XDG ``.desktop`` launchers (``scry`` to start, ``Stop scry`` to
stop) plus an icon, so the control panel can be started and stopped from the
application menu instead of a terminal. Starting it runs the dashboard in the
background, opens it in the browser, and copies the link to the clipboard;
stopping it shuts the background dashboard down. Everything stays loopback-only.

This is best-effort and Linux-only. It shells out to ordinary desktop tools when
they exist (``xdg-open`` via :mod:`webbrowser`, ``wl-copy``/``xclip``/``xsel``
for the clipboard, ``notify-send`` for a toast) and quietly skips what is
missing; it is never a runtime dependency of the capture machinery.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

PORT = 8787
URL = f"http://127.0.0.1:{PORT}/"
_START_FILE = "scry.desktop"
_STOP_FILE = "scry-stop.desktop"


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))


def _state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))


def _state_dir() -> Path:
    d = _state_home() / "scry"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _apps_dir() -> Path:
    d = _data_home() / "applications"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _icon_path() -> Path:
    d = _data_home() / "icons" / "hicolor" / "scalable" / "apps"
    d.mkdir(parents=True, exist_ok=True)
    return d / "scry.svg"


def default_workspace() -> Path:
    """A stable workspace so menu launches don't depend on the working dir."""
    return _data_home() / "scry" / "workspace"


def _pid_file() -> Path:
    return _state_dir() / "dashboard.pid"


def _log_file() -> Path:
    return _state_dir() / "dashboard.log"


_ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="14" fill="#161828"/>
  <path d="M8 32C16 18 28 11 32 11C36 11 48 18 56 32C48 46 36 53 32 53C28 53 16 46 8 32Z"
        fill="none" stroke="#8b8ea0" stroke-width="3.5" stroke-linejoin="round"/>
  <circle cx="32" cy="32" r="10" fill="#ef8e44"/>
  <circle cx="32" cy="32" r="4" fill="#161828"/>
  <circle cx="36" cy="28" r="2" fill="#fff" opacity="0.9"/>
</svg>
"""


def _entry(name: str, comment: str, exec_: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={name}\n"
        f"Comment={comment}\n"
        f"Exec={exec_}\n"
        "Icon=scry\n"
        "Terminal=false\n"
        "Categories=Network;Security;System;\n"
        "Keywords=scry;phishing;security;pentest;awareness;\n"
        "StartupNotify=false\n"
    )


def _self_cmd() -> str:
    # Absolute, so the launcher works regardless of the menu's PATH.
    return f"{sys.executable} -m scry"


def _refresh_menu() -> None:
    tool = shutil.which("update-desktop-database")
    if tool:
        try:
            subprocess.run([tool, str(_apps_dir())], timeout=20,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass


def is_installed() -> bool:
    return (_apps_dir() / _START_FILE).exists()


def install() -> list[Path]:
    """Write the Start/Stop launchers and icon. Returns the files written."""
    icon = _icon_path()
    icon.write_text(_ICON, encoding="utf-8")
    cmd = _self_cmd()
    start = _apps_dir() / _START_FILE
    stop = _apps_dir() / _STOP_FILE
    start.write_text(_entry("scry", "Start the scry control panel and open it",
                            f"{cmd} start"), encoding="utf-8")
    stop.write_text(_entry("Stop scry", "Stop the running scry control panel",
                           f"{cmd} stop"), encoding="utf-8")
    _refresh_menu()
    return [start, stop, icon]


def remove() -> list[Path]:
    """Remove the launchers and icon. Returns the files removed."""
    removed = []
    for p in (_apps_dir() / _START_FILE, _apps_dir() / _STOP_FILE, _icon_path()):
        if p.exists():
            p.unlink()
            removed.append(p)
    _refresh_menu()
    return removed


def refresh_if_installed() -> None:
    """Rewrite the launchers if they already exist (e.g. after an upgrade)."""
    if is_installed():
        try:
            install()
        except OSError:
            pass


def _copy_clipboard(text: str) -> bool:
    for tool in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-b", "-i"]):
        if shutil.which(tool[0]):
            try:
                subprocess.run(tool, input=text.encode(), timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except (OSError, subprocess.SubprocessError):
                continue
    return False


def _notify(title: str, body: str) -> None:
    tool = shutil.which("notify-send")
    if tool:
        try:
            subprocess.run([tool, "-a", "scry", title, body], timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _read_pid() -> int | None:
    try:
        return int(_pid_file().read_text().strip())
    except (OSError, ValueError):
        return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def start() -> int:
    """Start the dashboard in the background, open it, copy the link."""
    pid = _read_pid()
    if (pid and _alive(pid)) or _port_open(PORT):
        _finish_up("scry is already running")
        return 0
    if not is_installed():
        try:
            install()
        except OSError:
            pass
    ws = default_workspace()
    ws.mkdir(parents=True, exist_ok=True)
    log = open(_log_file(), "ab")  # noqa: SIM115 (handed to the child)
    proc = subprocess.Popen(
        [sys.executable, "-m", "scry", "--workspace", str(ws),
         "dashboard", "--port", str(PORT)],
        stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        start_new_session=True,
    )
    _pid_file().write_text(str(proc.pid), encoding="utf-8")
    for _ in range(40):                      # wait up to ~8s for the bind
        if _port_open(PORT):
            _finish_up("scry is running")
            return 0
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    _notify("scry failed to start", f"See {_log_file()}")
    print(f"scry did not come up on port {PORT}; see {_log_file()}", file=sys.stderr)
    return 2


def _finish_up(msg: str) -> None:
    import webbrowser
    copied = _copy_clipboard(URL)
    opened = False
    try:
        opened = webbrowser.open(URL)
    except Exception:
        opened = False
    note = URL + ("  (link copied)" if copied else "")
    _notify(msg, note)
    print(f"{msg}: {URL}")
    if copied:
        print("link copied to the clipboard")
    if not opened:
        print("open it in your browser:", URL)


def stop() -> int:
    """Stop the background dashboard."""
    import signal
    pid = _read_pid()
    if pid and _alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(25):
            if not _alive(pid):
                break
            time.sleep(0.2)
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    try:
        _pid_file().unlink()
    except OSError:
        pass
    _notify("scry stopped", "The control panel is no longer running.")
    print("scry stopped.")
    return 0
