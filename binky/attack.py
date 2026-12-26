"""Attack configuration, on-disk layout, and the attack store.

An *attack* is one run of the toolkit against targets you are authorized to
test. It owns a folder on disk holding its config, every capture event
(append-only), and any media files. Attacks are listed, loaded, resumed, and
paused; nothing is ever overwritten silently.

Folder layout (under the workspace, default ``./pslip-workspace/attacks``):

    <name>/
        attack.json          config + optional authorization note
        captures.jsonl       one JSON object per captured event (append-only)
        media/               camera frames, audio clips, video bursts
        report.{md,json,html}  generated on demand
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_NAME_RE = re.compile(r"[^a-z0-9._-]+")


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def slugify(name: str) -> str:
    s = _NAME_RE.sub("-", name.strip().lower()).strip("-._")
    return s or "attack"


@dataclass
class MediaConfig:
    """Settings for one media capture type (camera / microphone / video)."""

    enabled: bool = False
    count: int = 1          # how many captures to take
    interval: float = 3.0   # seconds between camera frames
    seconds: float = 5.0    # duration of each audio clip / video burst

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "MediaConfig":
        d = d or {}
        return cls(
            enabled=bool(d.get("enabled", False)),
            count=int(d.get("count", 1)),
            interval=float(d.get("interval", 3.0)),
            seconds=float(d.get("seconds", 5.0)),
        )


@dataclass
class CaptureConfig:
    """What the landing page is allowed to ask for."""

    geo: bool = False
    device: bool = True
    credentials: bool = False
    request_mode: str = "combined"  # "combined" (one prompt) | "individual"
    camera: MediaConfig = field(default_factory=MediaConfig)
    microphone: MediaConfig = field(default_factory=MediaConfig)
    video: MediaConfig = field(default_factory=MediaConfig)

    def as_dict(self) -> dict[str, Any]:
        return {
            "geo": self.geo,
            "device": self.device,
            "credentials": self.credentials,
            "request_mode": self.request_mode,
            "camera": self.camera.as_dict(),
            "microphone": self.microphone.as_dict(),
            "video": self.video.as_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "CaptureConfig":
        d = d or {}
        mode = d.get("request_mode", "combined")
        if mode not in ("combined", "individual"):
            mode = "combined"
        return cls(
            geo=bool(d.get("geo", False)),
            device=bool(d.get("device", True)),
            credentials=bool(d.get("credentials", False)),
            request_mode=mode,
            camera=MediaConfig.from_dict(d.get("camera")),
            microphone=MediaConfig.from_dict(d.get("microphone")),
            video=MediaConfig.from_dict(d.get("video")),
        )

    def needs_user_media(self) -> bool:
        return self.camera.enabled or self.microphone.enabled or self.video.enabled


@dataclass
class LureConfig:
    """Content shown to keep a target on the page while media captures run."""

    kind: str = "none"  # none | video_url | local_video | local_image | local_page
    value: str = ""

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "LureConfig":
        d = d or {}
        kind = d.get("kind", "none")
        if kind not in ("none", "video_url", "local_video", "local_image", "local_page"):
            kind = "none"
        return cls(kind=kind, value=str(d.get("value", "")))


@dataclass
class Authorization:
    """Optional record of who authorized the test and its scope.

    This is report metadata, not a gate. A real pentest report records the
    authorizing party and scope, so the field exists for that. It is never
    required to run and is not shown in the toolkit UI chrome.
    """

    authorized_by: str = ""
    scope: str = ""
    note: str = ""
    recorded_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "Authorization":
        d = d or {}
        return cls(
            authorized_by=str(d.get("authorized_by", "")),
            scope=str(d.get("scope", "")),
            note=str(d.get("note", "")),
            recorded_at=str(d.get("recorded_at", "")),
        )


@dataclass
class AttackConfig:
    landing: str = "generic-sso"  # template id, "clone:<name>", or "lure"
    redirect_url: str = ""        # where to send a target after cred submit
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    lure: LureConfig = field(default_factory=LureConfig)

    def as_dict(self) -> dict[str, Any]:
        return {
            "landing": self.landing,
            "redirect_url": self.redirect_url,
            "capture": self.capture.as_dict(),
            "lure": self.lure.as_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "AttackConfig":
        d = d or {}
        return cls(
            landing=str(d.get("landing", "generic-sso")),
            redirect_url=str(d.get("redirect_url", "")),
            capture=CaptureConfig.from_dict(d.get("capture")),
            lure=LureConfig.from_dict(d.get("lure")),
        )


class Attack:
    """One attack, backed by a folder on disk."""

    def __init__(self, folder: Path, name: str, config: AttackConfig,
                 authorization: Authorization, created_at: str, temporary: bool = False):
        self.folder = folder
        self.name = name
        self.config = config
        self.authorization = authorization
        self.created_at = created_at
        self.temporary = temporary

    @property
    def manifest_path(self) -> Path:
        return self.folder / "attack.json"

    @property
    def captures_path(self) -> Path:
        return self.folder / "captures.jsonl"

    @property
    def media_dir(self) -> Path:
        return self.folder / "media"

    def manifest(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "created_at": self.created_at,
            "temporary": self.temporary,
            "version": 1,
            "authorization": self.authorization.as_dict(),
            "config": self.config.as_dict(),
        }

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.manifest(), indent=2), encoding="utf-8")
        tmp.replace(self.manifest_path)

    def record_authorization(self, authorized_by: str, scope: str, note: str = "") -> None:
        self.authorization = Authorization(
            authorized_by=authorized_by, scope=scope, note=note, recorded_at=_now_iso()
        )
        self.save()

    @classmethod
    def load(cls, folder: Path) -> "Attack":
        data = json.loads((folder / "attack.json").read_text(encoding="utf-8"))
        return cls(
            folder=folder,
            name=str(data.get("name", folder.name)),
            config=AttackConfig.from_dict(data.get("config")),
            authorization=Authorization.from_dict(data.get("authorization")),
            created_at=str(data.get("created_at", "")),
            temporary=bool(data.get("temporary", False)),
        )


class AttackStore:
    """Creates, lists, loads, and resumes attacks under a workspace root."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _folder_for(self, name: str) -> Path:
        return self.root / slugify(name)

    def exists(self, name: str) -> bool:
        return (self._folder_for(name) / "attack.json").exists()

    def create(self, name: str, config: AttackConfig | None = None,
               temporary: bool = False) -> Attack:
        folder = self._folder_for(name)
        if (folder / "attack.json").exists():
            raise FileExistsError(f"attack {slugify(name)!r} already exists; use resume")
        atk = Attack(folder=folder, name=name, config=config or AttackConfig(),
                     authorization=Authorization(), created_at=_now_iso(),
                     temporary=temporary)
        atk.save()
        return atk

    def load(self, name: str) -> Attack:
        folder = self._folder_for(name)
        if not (folder / "attack.json").exists():
            raise FileNotFoundError(f"no attack named {slugify(name)!r}")
        return Attack.load(folder)

    def resume(self, name: str) -> Attack:
        return self.load(name)

    def delete(self, name: str) -> bool:
        folder = self._folder_for(name)
        if not (folder / "attack.json").exists():
            return False
        for child in sorted(folder.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        folder.rmdir()
        return True

    def list(self) -> list[Attack]:
        if not self.root.exists():
            return []
        out: list[Attack] = []
        for child in sorted(self.root.iterdir()):
            if (child / "attack.json").exists():
                try:
                    out.append(Attack.load(child))
                except (OSError, ValueError, json.JSONDecodeError):
                    continue
        return out
