"""Attack manager: runs capture servers for attacks and controls their state.

Each started attack gets its own capture server on its own host/port, in its
own thread. Attacks can be paused (server stays up, landing withheld, captures
ignored), resumed, and stopped. The manager is the single owner of running
state for both the CLI and the dashboard.
"""

from __future__ import annotations

import datetime as _dt
import threading
from pathlib import Path

from . import netutil
from .attack import Attack, AttackStore
from .capture import CaptureLog
from .server import build_capture_server

STATE_RUNNING = "running"
STATE_PAUSED = "paused"
STATE_STOPPED = "stopped"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


class RunningAttack:
    def __init__(self, attack: Attack, workspace_templates: Path, host: str, port: int):
        self.attack = attack
        self.workspace_templates = workspace_templates
        self.host = host
        self.port = port
        self.log = CaptureLog(attack.captures_path, attack.media_dir)
        self.state = STATE_RUNNING
        self.paused = False
        self.started_at = _now_iso()
        self._httpd = None
        self._thread: threading.Thread | None = None

    def client_config(self, sid: str) -> dict:
        return {
            "sid": sid,
            "base": "",
            "redirect_url": self.attack.config.redirect_url,
            "capture": self.attack.config.capture.as_dict(),
        }

    def start_server(self) -> None:
        self._httpd = build_capture_server(self)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop_server(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    @property
    def landing_url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def summary(self) -> dict:
        parts = self.log.participants()
        creds = sum(
            1 for evs in parts.values() for e in evs if e.kind == "credentials"
        )
        return {
            "name": self.attack.name,
            "state": self.state,
            "host": self.host,
            "port": self.port,
            "landing_url": self.landing_url,
            "started_at": self.started_at,
            "temporary": self.attack.temporary,
            "landing": self.attack.config.landing,
            "capture": self.attack.config.capture.as_dict(),
            "participants": len(parts),
            "credentials": creds,
            "events": sum(len(v) for v in parts.values()),
        }


class AttackManager:
    def __init__(self, workspace: Path):
        self.workspace = Path(workspace)
        self.store = AttackStore(self.workspace / "attacks")
        self.templates_dir = self.workspace / "templates"
        self._running: dict[str, RunningAttack] = {}
        self._lock = threading.Lock()

    # -- lifecycle -------------------------------------------------------
    def start(self, attack: Attack, host: str = "127.0.0.1", port: int = 0) -> RunningAttack:
        host = netutil.resolve_bind(host)
        if not netutil.is_local_bind(host):
            raise ValueError(f"refusing non-local bind {host!r}; loopback/LAN only")
        with self._lock:
            if attack.name in self._running:
                raise ValueError(f"attack {attack.name!r} is already running")
            running = RunningAttack(attack, self.templates_dir, host, port)
            running.start_server()
            self._running[attack.name] = running
            return running

    def pause(self, name: str) -> RunningAttack:
        r = self._require(name)
        r.paused = True
        r.state = STATE_PAUSED
        return r

    def resume(self, name: str) -> RunningAttack:
        r = self._require(name)
        r.paused = False
        r.state = STATE_RUNNING
        return r

    def stop(self, name: str) -> None:
        with self._lock:
            r = self._running.pop(name, None)
        if r is None:
            raise KeyError(name)
        r.stop_server()
        r.state = STATE_STOPPED

    def reset(self, name: str) -> None:
        """Clear an attack's captures/media, whether it is running or stopped."""
        r = self._running.get(name)
        if r is not None:
            r.log.reset()
            return
        atk = self.store.load(name)  # raises FileNotFoundError if unknown
        CaptureLog(atk.captures_path, atk.media_dir).reset()

    def stop_all(self) -> None:
        for name in list(self._running):
            try:
                self.stop(name)
            except KeyError:
                pass

    # -- queries ---------------------------------------------------------
    def _require(self, name: str) -> RunningAttack:
        r = self._running.get(name)
        if r is None:
            raise KeyError(name)
        return r

    def get_running(self, name: str) -> RunningAttack | None:
        return self._running.get(name)

    def running_summaries(self) -> list[dict]:
        return [r.summary() for r in self._running.values()]

    def all_attacks(self) -> list[dict]:
        """Every attack on disk, annotated with live state if running."""
        out: list[dict] = []
        running_names = set(self._running)
        for atk in self.store.list():
            r = self._running.get(atk.name)
            if r is not None:
                out.append(r.summary())
            else:
                log = CaptureLog(atk.captures_path, atk.media_dir)
                parts = log.participants()
                out.append({
                    "name": atk.name,
                    "state": STATE_STOPPED,
                    "host": "",
                    "port": 0,
                    "landing_url": "",
                    "started_at": "",
                    "temporary": atk.temporary,
                    "landing": atk.config.landing,
                    "capture": atk.config.capture.as_dict(),
                    "participants": len(parts),
                    "credentials": sum(1 for evs in parts.values()
                                       for e in evs if e.kind == "credentials"),
                    "events": sum(len(v) for v in parts.values()),
                })
        # Running but not yet persisted (shouldn't happen: we always save), include it.
        for name in running_names:
            if not any(a["name"] == name for a in out):
                out.append(self._running[name].summary())
        return out
