"""Loopback-only control server: the brain behind the dashboard.

Serves the dashboard app and a small JSON API to create, start, pause, resume,
stop, and inspect attacks, to clone pages, and to read captures and media. It
answers loopback requests only, so nobody on the LAN can reach the controls or
the captures; only the participant-facing capture servers are LAN-reachable.
"""

from __future__ import annotations

import datetime as _dt
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import capture as cap
from . import changelog as changelog_mod
from . import cloner, enrich, library as library_mod, qrcode, report as report_mod, templates, update as update_mod
from . import __version__
from .attack import AttackConfig
from .capture import CaptureLog
from .manager import AttackManager

WEB_DIR = Path(__file__).parent / "web"
_MAX_BODY = 8 * 1024 * 1024

# Fresh token each time the process starts; changes after a restart (re-exec
# re-imports this module), so the dashboard can tell the new process from the old.
import secrets as _secrets  # noqa: E402
_BOOT = _secrets.token_hex(6)

_ASSET_MIME = {
    ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".svg": "image/svg+xml", ".webp": "image/webp",
    ".ico": "image/x-icon", ".woff": "font/woff", ".woff2": "font/woff2",
    ".ttf": "font/ttf", ".otf": "font/otf", ".eot": "application/vnd.ms-fontobject",
    ".json": "application/json", ".html": "text/html; charset=utf-8",
}


def _is_loopback(addr: str) -> bool:
    return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


class _ControlHandler(BaseHTTPRequestHandler):
    server_version = "scry-control"
    protocol_version = "HTTP/1.1"

    @property
    def manager(self) -> AttackManager:
        return self.server.manager  # type: ignore[attr-defined]

    def _send(self, code: int, body: bytes, content_type: str = "text/plain; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def _read_body(self) -> None:
        """Read the whole request body once, so a handler that ignores it still
        drains the socket; leftover bytes would corrupt the next keep-alive
        request (seen as a bogus '{}GET' method)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        # Always drain the full body (loopback only) so the connection stays clean.
        self._raw_body = self.rfile.read(length) if length > 0 else b""

    def _body_json(self) -> dict:
        raw = getattr(self, "_raw_body", b"")
        if not raw or len(raw) > _MAX_BODY:
            return {}
        try:
            return json.loads(raw.decode("utf-8")) or {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def log_message(self, fmt: str, *args) -> None:
        pass

    def _guard(self) -> bool:
        if not _is_loopback(self.client_address[0]):
            self._send(403, b"control plane is loopback only")
            return False
        return True

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if not self._guard():
            return
        parts = urlsplit(self.path)
        path = parts.path
        query = parse_qs(parts.query)
        if path in ("/", "/index.html", "/scry/dashboard"):
            return self._serve_web("dashboard.html", "text/html; charset=utf-8")
        if path == "/scry/dashboard.js":
            return self._serve_web("dashboard.js", "application/javascript; charset=utf-8")
        if path == "/scry/dashboard.css":
            return self._serve_web("dashboard.css", "text/css; charset=utf-8")
        if path == "/api/attacks":
            return self._json(200, {"attacks": self.manager.all_attacks()})
        if path == "/api/templates":
            return self._json(200, {
                "builtin": templates.list_builtin(),
                "clones": cloner.list_clones(self.manager.templates_dir),
            })
        if path == "/api/ping":
            return self._json(200, {"ok": True, "version": __version__, "boot": _BOOT})
        if path == "/api/update/check":
            return self._json(200, update_mod.check())
        if path == "/api/clones":
            return self._json(200, {"clones": cloner.list_clones_info(self.manager.templates_dir)})
        if path == "/api/changelog":
            return self._json(200, {"current": __version__, "releases": changelog_mod.entries()})
        if path == "/api/library":
            return self._json(200, {"sources": library_mod.sources(),
                                    "templates": library_mod.catalog(self.manager.templates_dir)})
        segs = [s for s in path.split("/") if s]
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "attacks" and segs[3] == "events":
            return self._events(unquote(segs[2]), query)
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "attacks" and segs[3] == "report":
            return self._report(unquote(segs[2]))
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "attacks" and segs[3] == "profiles":
            return self._profiles(unquote(segs[2]))
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "attacks" and segs[3] == "qr":
            return self._qr(unquote(segs[2]))
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "clones" and segs[3] == "preview":
            return self._clone_preview(unquote(segs[2]))
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "library" and segs[2] == "preview":
            return self._library_preview(unquote(segs[3]))
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "clones" and segs[3] != "preview":
            return self._clone_asset(unquote(segs[2]), unquote(segs[3]))
        if len(segs) >= 3 and segs[0] == "scry" and segs[1] == "media":
            return self._media(unquote(segs[2]), "/".join(segs[3:]))
        return self._send(404, b"not found")

    def do_POST(self) -> None:
        if not self._guard():
            return
        self._read_body()
        parts = urlsplit(self.path)
        segs = [s for s in parts.path.split("/") if s]
        if segs == ["api", "attacks"]:
            return self._create()
        if segs == ["api", "clone"]:
            return self._clone()
        if segs == ["api", "clone", "delete"]:
            return self._clone_delete()
        if segs == ["api", "library", "import"]:
            return self._library_import()
        if segs == ["api", "library", "import-all"]:
            return self._json(200, library_mod.import_all(self.manager.templates_dir))
        if segs == ["api", "library", "reimport-all"]:
            return self._json(200, library_mod.reimport_all(self.manager.templates_dir))
        if segs == ["api", "library", "remove-all"]:
            return self._json(200, library_mod.remove_all(self.manager.templates_dir))
        if segs == ["api", "library", "check"]:
            return self._json(200, {"updated": library_mod.check_updates(self.manager.templates_dir)})
        if segs == ["api", "update", "apply"]:
            return self._json(200, update_mod.apply())
        if segs == ["api", "update", "run"]:
            return self._update_stream()
        if segs == ["api", "restart"]:
            return self._restart()
        if len(segs) == 4 and segs[0] == "api" and segs[1] == "attacks":
            name, action = unquote(segs[2]), segs[3]
            return self._action(name, action)
        return self._send(404, b"not found")

    def _restart(self) -> None:
        """Re-exec scry in place so a just-installed update takes effect."""
        import os
        import sys
        import threading
        import time
        mgr = self.manager

        def _go() -> None:
            time.sleep(0.4)                 # let the HTTP response flush first
            try:
                mgr.stop_all()
            except Exception:
                pass
            try:
                os.execv(sys.executable, [sys.executable, "-m", "scry", *sys.argv[1:]])
            except Exception:
                os._exit(1)

        threading.Thread(target=_go, daemon=True).start()
        self._json(200, {"ok": True})

    def _update_stream(self) -> None:
        """Run the self-update and stream its log, newline-delimited, until EOF."""
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for line in update_mod.apply_stream():
                self.wfile.write((line + "\n").encode("utf-8"))
                self.wfile.flush()
        except OSError:
            pass

    # -- helpers ---------------------------------------------------------
    def _serve_web(self, name: str, content_type: str) -> None:
        p = WEB_DIR / name
        if not p.is_file():
            return self._send(404, b"not found")
        self._send(200, p.read_bytes(), content_type)

    def _create(self) -> None:
        body = self._body_json()
        config = AttackConfig.from_dict(body.get("config"))
        temporary = bool(body.get("temporary", False))
        name = (body.get("name") or "").strip()
        if not name:
            name = f"temp-{_dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
            temporary = True
        store = self.manager.store
        try:
            if store.exists(name):
                atk = store.load(name)
                atk.config = config
                atk.save()
            else:
                atk = store.create(name, config, temporary=temporary)
        except OSError as exc:
            return self._json(400, {"error": str(exc)})
        if body.get("start", True):
            try:
                r = self.manager.start(atk, host=body.get("host", "127.0.0.1"),
                                       port=int(body.get("port", 0)))
            except (ValueError, OSError) as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, r.summary())
        return self._json(200, {"name": atk.name, "state": "stopped"})

    def _action(self, name: str, action: str) -> None:
        mgr = self.manager
        try:
            if action == "start":
                body = self._body_json()
                atk = mgr.store.load(name)
                r = mgr.start(atk, host=body.get("host", "127.0.0.1"),
                              port=int(body.get("port", 0)))
                return self._json(200, r.summary())
            if action == "pause":
                return self._json(200, mgr.pause(name).summary())
            if action == "resume":
                return self._json(200, mgr.resume(name).summary())
            if action == "reset":
                mgr.reset(name)
                return self._json(200, {"name": name, "reset": True})
            if action == "stop":
                mgr.stop(name)
                return self._json(200, {"name": name, "state": "stopped"})
            if action == "delete":
                if mgr.get_running(name):
                    mgr.stop(name)
                ok = mgr.store.delete(name)
                return self._json(200 if ok else 404, {"deleted": ok})
        except (KeyError, FileNotFoundError):
            return self._json(404, {"error": f"no attack {name!r}"})
        except (ValueError, OSError) as exc:
            return self._json(400, {"error": str(exc)})
        return self._send(400, b"unknown action")

    def _clone(self) -> None:
        body = self._body_json()
        url = (body.get("url") or "").strip()
        if not url:
            return self._json(400, {"error": "missing url"})
        name = (body.get("name") or "").strip()
        if not name:
            from urllib.parse import urlsplit as _us
            host = _us(url if "//" in url else "https://" + url).netloc
            name = host.split(":")[0].replace(".", "-") or "clone"
        try:
            res = cloner.clone(url, name, self.manager.templates_dir)
        except Exception as exc:
            return self._json(400, {"error": str(exc)})
        return self._json(200, {
            "name": res.name, "final_url": res.final_url, "rewritten": res.rewritten,
            "has_form": res.has_form, "has_password_field": res.has_password_field,
            "warnings": res.warnings,
        })

    def _clone_delete(self) -> None:
        body = self._body_json()
        name = (body.get("name") or "").strip()
        if not name:
            return self._json(400, {"error": "missing name"})
        ok = cloner.remove_clone(name, self.manager.templates_dir)
        return self._json(200 if ok else 404, {"deleted": ok})

    def _library_import(self) -> None:
        body = self._body_json()
        slug = (body.get("slug") or "").strip()
        if not slug:
            return self._json(400, {"error": "missing slug"})
        try:
            res = library_mod.import_template(slug, self.manager.templates_dir)
        except KeyError:
            return self._json(404, {"error": f"no template {slug!r}"})
        except Exception as exc:
            return self._json(400, {"error": f"import failed: {exc}"})
        return self._json(200, res)

    def _library_preview(self, slug: str) -> None:
        try:
            doc = library_mod.preview_html(slug)
        except Exception as exc:
            return self._send(502, f"preview failed: {exc}".encode("utf-8"))
        if doc is None:
            return self._send(404, b"no such template")
        self._send(200, doc.encode("utf-8"), "text/html; charset=utf-8")

    def _clone_preview(self, name: str) -> None:
        doc = cloner.read_clone(name, self.manager.templates_dir)
        if doc is None:
            return self._send(404, b"no such clone")
        self._send(200, doc.encode("utf-8"), "text/html; charset=utf-8")

    def _clone_asset(self, name: str, filename: str) -> None:
        base = (self.manager.templates_dir / name).resolve()
        target = (base / filename).resolve()
        if base not in target.parents or not target.is_file():
            return self._send(404, b"not found")
        ext = target.suffix.lower()
        mime = _ASSET_MIME.get(ext, "application/octet-stream")
        self._send(200, target.read_bytes(), mime)

    def _attack_log(self, name: str) -> CaptureLog | None:
        r = self.manager.get_running(name)
        if r is not None:
            return r.log
        if self.manager.store.exists(name):
            atk = self.manager.store.load(name)
            return CaptureLog(atk.captures_path, atk.media_dir)
        return None

    def _events(self, name: str, query: dict) -> None:
        log = self._attack_log(name)
        if log is None:
            return self._json(404, {"error": "no attack"})
        try:
            since = int(query.get("since", ["0"])[0])
        except ValueError:
            since = 0
        events = [e.as_dict() for e in log.all_events() if e.seq > since]
        self._json(200, {"events": events, "last": events[-1]["seq"] if events else since})

    def _report(self, name: str) -> None:
        if not self.manager.store.exists(name):
            return self._json(404, {"error": "no attack"})
        atk = self.manager.store.load(name)
        log = self._attack_log(name)
        rep = report_mod.write_all(atk, log.all_events() if log else [])
        self._json(200, rep)

    def _profiles(self, name: str) -> None:
        log = self._attack_log(name)
        if log is None:
            return self._json(404, {"error": "no attack"})
        by_sid: dict[str, list] = {}
        order: list[str] = []
        for ev in log.all_events():
            d = ev.as_dict()
            sid = d.get("sid") or "?"
            if sid not in by_sid:
                by_sid[sid] = []
                order.append(sid)
            by_sid[sid].append(d)
        profiles = [enrich.build_profile(sid, by_sid[sid]) for sid in order]
        self._json(200, {"profiles": profiles})

    def _qr(self, name: str) -> None:
        running = self.manager.get_running(name)
        url = running.landing_url if running else ""
        if not url:
            return self._send(404, b"attack is not running")
        try:
            doc = qrcode.svg(url)
        except ValueError:
            return self._send(422, b"link too long for a QR code")
        self._send(200, doc.encode("utf-8"), "image/svg+xml; charset=utf-8")

    def _media(self, name: str, rel: str) -> None:
        if not self.manager.store.exists(name):
            return self._send(404, b"not found")
        atk = self.manager.store.load(name)
        base = atk.media_dir.resolve()
        target = (base / rel.strip("/")).resolve()
        if base not in target.parents or not target.is_file():
            return self._send(404, b"not found")
        ext = target.suffix.lower()
        mime = next((m for m, e in cap._MEDIA_EXT.items() if e == ext), "application/octet-stream")
        self._send(200, target.read_bytes(), mime)


def build_control_server(manager: AttackManager, host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), _ControlHandler)
    httpd.manager = manager  # type: ignore[attr-defined]
    return httpd
