"""Capture events: the record of what a participant's browser handed over.

Every event is appended to ``captures.jsonl`` as a single JSON line and, for
media, the bytes are written under ``media/``. The log is append-only and
thread-safe, and it notifies live subscribers (the dashboard feed and the
terminal console) as events arrive.

Honesty rule: a capture is only ever recorded with what the browser actually
returned. A denied permission, a timeout, or a missing field is stored with an
explicit ``status`` ("denied" / "unavailable" / "error"), never guessed and
never back-filled. kiddekit reports absence as absence.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# Capture kinds. "permission" records a prompt outcome; the data kinds record
# what came back (or an explicit non-result).
KIND_CONNECT = "connect"
KIND_DEVICE = "device"
KIND_GEO = "geo"
KIND_CAMERA = "camera"
KIND_AUDIO = "audio"
KIND_VIDEO = "video"
KIND_CREDENTIALS = "credentials"
KIND_PERMISSION = "permission"

KINDS = {
    KIND_CONNECT, KIND_DEVICE, KIND_GEO, KIND_CAMERA, KIND_AUDIO,
    KIND_VIDEO, KIND_CREDENTIALS, KIND_PERMISSION,
}

# Explicit non-result markers (the opposite of fabrication).
STATUS_OK = "ok"
STATUS_DENIED = "denied"
STATUS_UNAVAILABLE = "unavailable"
STATUS_ERROR = "error"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


@dataclass
class CaptureEvent:
    seq: int
    ts: str
    sid: str                      # participant session id
    kind: str
    client_ip: str = ""           # the IP the capture server saw the connection from
    public_ip: str = ""           # the target's public IP, when reached via a proxy/tunnel
    status: str = STATUS_OK
    data: dict[str, Any] = field(default_factory=dict)
    media_file: str = ""          # relative path under media/, if any
    media_mime: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "sid": self.sid,
            "kind": self.kind,
            "client_ip": self.client_ip,
            "public_ip": self.public_ip,
            "status": self.status,
            "data": self.data,
            "media_file": self.media_file,
            "media_mime": self.media_mime,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CaptureEvent":
        return cls(
            seq=int(d.get("seq", 0)),
            ts=str(d.get("ts", "")),
            sid=str(d.get("sid", "")),
            kind=str(d.get("kind", "")),
            client_ip=str(d.get("client_ip", "")),
            public_ip=str(d.get("public_ip", "")),
            status=str(d.get("status", STATUS_OK)),
            data=dict(d.get("data", {})),
            media_file=str(d.get("media_file", "")),
            media_mime=str(d.get("media_mime", "")),
        )


_MEDIA_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "video/webm": ".webm",
    "video/mp4": ".mp4",
}


def media_extension(mime: str) -> str:
    return _MEDIA_EXT.get((mime or "").split(";")[0].strip(), ".bin")


class CaptureLog:
    """Append-only, thread-safe capture log for one engagement."""

    def __init__(self, captures_path: Path, media_dir: Path):
        self.captures_path = Path(captures_path)
        self.media_dir = Path(media_dir)
        self._lock = threading.Lock()
        self._seq = 0
        self._subscribers: list[Callable[[CaptureEvent], None]] = []
        self._load_existing()

    def _load_existing(self) -> None:
        """Pick up the highest seq so a resumed engagement keeps counting."""
        if not self.captures_path.exists():
            return
        try:
            with self.captures_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        seq = int(json.loads(line).get("seq", 0))
                    except (ValueError, json.JSONDecodeError):
                        continue
                    self._seq = max(self._seq, seq)
        except OSError:
            pass

    def subscribe(self, callback: Callable[[CaptureEvent], None]) -> Callable[[], None]:
        with self._lock:
            self._subscribers.append(callback)

        def unsubscribe() -> None:
            with self._lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return unsubscribe

    def _notify(self, event: CaptureEvent) -> None:
        for cb in list(self._subscribers):
            try:
                cb(event)
            except Exception:  # a broken subscriber must never drop a capture
                pass

    def save_media(self, raw: bytes, mime: str, sid: str, kind: str) -> str:
        """Write media bytes under media/ and return the relative filename."""
        self.media_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            n = self._seq + 1
        fname = f"{n:05d}-{sid}-{kind}{media_extension(mime)}"
        (self.media_dir / fname).write_bytes(raw)
        return fname

    def record(self, sid: str, kind: str, *, client_ip: str = "", public_ip: str = "",
               status: str = STATUS_OK, data: dict[str, Any] | None = None,
               media_file: str = "", media_mime: str = "") -> CaptureEvent:
        if kind not in KINDS:
            raise ValueError(f"unknown capture kind: {kind!r}")
        with self._lock:
            self._seq += 1
            event = CaptureEvent(
                seq=self._seq, ts=_now_iso(), sid=sid, kind=kind,
                client_ip=client_ip, public_ip=public_ip, status=status, data=data or {},
                media_file=media_file, media_mime=media_mime,
            )
            self.captures_path.parent.mkdir(parents=True, exist_ok=True)
            with self.captures_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event.as_dict()) + "\n")
        self._notify(event)
        return event

    def reset(self) -> None:
        """Clear this attack's captures and media, keeping subscribers and config.

        The sequence counter restarts at zero so a reused attack begins clean.
        """
        with self._lock:
            if self.media_dir.exists():
                for child in self.media_dir.iterdir():
                    if child.is_file():
                        try:
                            child.unlink()
                        except OSError:
                            pass
            if self.captures_path.exists():
                try:
                    self.captures_path.unlink()
                except OSError:
                    pass
            self._seq = 0

    def all_events(self) -> list[CaptureEvent]:
        if not self.captures_path.exists():
            return []
        out: list[CaptureEvent] = []
        with self.captures_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(CaptureEvent.from_dict(json.loads(line)))
                except (ValueError, json.JSONDecodeError):
                    continue
        return out

    def participants(self) -> dict[str, list[CaptureEvent]]:
        """Group events by participant session id, in arrival order."""
        grouped: dict[str, list[CaptureEvent]] = {}
        for ev in self.all_events():
            grouped.setdefault(ev.sid, []).append(ev)
        return grouped
