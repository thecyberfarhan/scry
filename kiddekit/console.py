"""Terminal operator console: a live capture feed for CLI-only runs.

Subscribes to an attack's capture log and prints each capture as it lands:
who connected, what the prompt returned, what was handed over. Denials and
failures print as such.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from . import capture as cap
from .capture import CaptureEvent

if TYPE_CHECKING:
    from .manager import RunningAttack

_COLORS = {
    cap.STATUS_OK: "\033[32m",
    cap.STATUS_DENIED: "\033[33m",
    cap.STATUS_UNAVAILABLE: "\033[90m",
    cap.STATUS_ERROR: "\033[31m",
}
_RESET = "\033[0m"
_DIM = "\033[90m"
_BOLD = "\033[1m"
_ACCENT = "\033[38;5;39m"


def _use_color() -> bool:
    return sys.stdout.isatty()


def _c(text: str, code: str) -> str:
    return f"{code}{text}{_RESET}" if _use_color() else text


def describe(ev: CaptureEvent) -> str:
    if ev.kind == cap.KIND_CONNECT:
        return f"connected  {ev.data.get('href', '')}"
    if ev.kind == cap.KIND_DEVICE:
        d = ev.data
        return (f"device     {d.get('platform') or '?'} | "
                f"{(d.get('user_agent') or '')[:56]} | tz={d.get('timezone') or '?'}")
    if ev.kind == cap.KIND_GEO:
        if ev.status == cap.STATUS_OK:
            return (f"geo        {ev.data.get('latitude')}, {ev.data.get('longitude')} "
                    f"(±{ev.data.get('accuracy_m')} m)")
        return f"geo        {ev.status}: {ev.data.get('reason', '')}"
    if ev.kind == cap.KIND_PERMISSION:
        return f"prompt     {ev.data.get('feature')} -> {ev.data.get('status')}"
    if ev.kind in (cap.KIND_CAMERA, cap.KIND_AUDIO, cap.KIND_VIDEO):
        if ev.status == cap.STATUS_OK:
            return f"{ev.kind:<10} media/{ev.media_file} ({ev.data.get('bytes', 0)} bytes)"
        return f"{ev.kind:<10} {ev.status}: {ev.data.get('reason', '')}"
    if ev.kind == cap.KIND_CREDENTIALS:
        fields = ev.data.get("fields", {})
        return "creds      " + " ".join(f"{k}={v}" for k, v in fields.items())
    return f"{ev.kind} {ev.status}"


def format_event(ev: CaptureEvent) -> str:
    sid = _c(ev.sid[:8], _DIM)
    ts = _c(ev.ts.split("T")[-1][:8], _DIM)
    return f"{ts} [{sid}] {_c(describe(ev), _COLORS.get(ev.status, ''))}"


def print_event(ev: CaptureEvent) -> None:
    print(format_event(ev), flush=True)


def banner(running: "RunningAttack") -> str:
    c = running.attack.config.capture
    bits = []
    if c.device:
        bits.append("device")
    if c.geo:
        bits.append("geo")
    if c.camera.enabled:
        bits.append(f"camera x{c.camera.count}")
    if c.microphone.enabled:
        bits.append(f"audio x{c.microphone.count}")
    if c.video.enabled:
        bits.append(f"video x{c.video.count}")
    if c.credentials:
        bits.append("creds")
    rule = "-" * 60
    lines = [
        _c("kidde", _BOLD) + _c("kit", _ACCENT),
        _c(rule, _DIM),
        f"attack   : {running.attack.name}",
        f"link     : {_c(running.landing_url, _BOLD)}",
        f"template : {running.attack.config.landing}",
        f"tools    : {', '.join(bits)}  ({c.request_mode} prompts)",
        _c(f"bound {running.host}:{running.port} - no tunnel - Ctrl-C to stop", _DIM),
        "",
    ]
    return "\n".join(lines)
