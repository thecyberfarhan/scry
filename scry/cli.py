"""Command-line interface for scry.

  dashboard    start the loopback control panel (drive everything from the web UI)
  serve        run a single attack from the CLI and stream captures to the terminal
  clone URL    clone a page you are authorized to test into a template
  clones       list saved clones
  rmclone      remove a saved clone
  templates    list built-in templates and saved clones
  attacks      list attacks in the workspace
  report       (re)build report.{md,json,html} for an attack
  start        start the dashboard in the background, open it, copy the link
  stop         stop the background dashboard
  desktop      add or remove the Start/Stop application-menu entries (Linux)
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

from . import __version__, cloner, report as report_mod
from .attack import AttackConfig, AttackStore, CaptureConfig, LureConfig, MediaConfig
from .capture import CaptureLog
from .console import banner, print_event
from .control import build_control_server
from .manager import AttackManager

_TERMS = """\
scry - terms of use
-----------------------------
This toolkit captures location, device, camera, microphone, and credentials
from a browser, for AUTHORIZED security testing and training only. It binds to
loopback/LAN and does not tunnel. By continuing you confirm you will use it
only against systems and people you are authorized to test.
"""


def _workspace(args: argparse.Namespace) -> Path:
    return Path(args.workspace).expanduser().resolve()


def _ensure_terms(ws: Path) -> bool:
    marker = ws / ".terms-accepted"
    if marker.exists():
        return True
    ws.mkdir(parents=True, exist_ok=True)
    print(_TERMS)
    if sys.stdin.isatty():
        ans = input("Type 'y' to accept and continue: ").strip().lower()
        if ans != "y":
            print("not accepted; exiting.")
            return False
    marker.write_text("accepted\n", encoding="utf-8")
    return True


def _config_from_args(args: argparse.Namespace) -> AttackConfig:
    return AttackConfig(
        landing=args.landing,
        redirect_url=args.redirect or "",
        lure=LureConfig(kind=args.lure, value=args.lure_value or ""),
        capture=CaptureConfig(
            geo=args.geo,
            device=not args.no_device,
            credentials=not args.no_creds,
            request_mode=args.request_mode,
            camera=MediaConfig(enabled=args.camera > 0, count=max(args.camera, 0),
                               interval=args.camera_interval),
            microphone=MediaConfig(enabled=args.audio > 0, count=max(args.audio, 0),
                                   seconds=args.audio_seconds),
            video=MediaConfig(enabled=args.video > 0, count=max(args.video, 0),
                              seconds=args.video_seconds),
        ),
    )


def cmd_dashboard(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    if not _ensure_terms(ws):
        return 1
    mgr = AttackManager(ws)
    try:
        httpd = build_control_server(mgr, "127.0.0.1", args.port)
    except OSError as exc:
        print(f"error: could not bind 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 2
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"scry control panel: {url}")
    print("loopback only. Ctrl-C to stop (this also stops running attacks).")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping attacks and shutting down...")
    finally:
        mgr.stop_all()
        httpd.shutdown()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    if not _ensure_terms(ws):
        return 1
    mgr = AttackManager(ws)
    store = mgr.store
    name = args.attack
    cfg = _config_from_args(args)
    if store.exists(name):
        atk = store.resume(name)
        if args.apply_config:
            atk.config = cfg
            atk.save()
    else:
        atk = store.create(name, cfg)
    if args.authorized_by or args.scope:
        atk.record_authorization(args.authorized_by, args.scope, args.note or "")

    try:
        running = mgr.start(atk, host=args.host, port=args.port)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    running.log.subscribe(print_event)
    print(banner(running))
    stop = threading.Event()
    try:
        stop.wait()
    except KeyboardInterrupt:
        print("\nstopping, writing report...")
    finally:
        mgr.stop(name)
        report_mod.write_all(atk, running.log.all_events())
        print(f"report written to {atk.folder}")
    return 0


def cmd_clone(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    tpl = ws / "templates"
    name = args.name or _default_clone_name(args.url)
    print(f"cloning {args.url} -> template {name!r} ...")
    try:
        result = cloner.clone(args.url, name, tpl)
    except Exception as exc:
        print(f"error: clone failed: {exc}", file=sys.stderr)
        return 2
    print(f"  saved: {result.path}")
    print(f"  final url: {result.final_url}")
    print(f"  asset urls rewritten: {result.rewritten}")
    print(f"  login form: {'yes' if result.has_form else 'NO'} | "
          f"password field: {'yes' if result.has_password_field else 'no'} | "
          f"scripts: {result.script_count}")
    for w in result.warnings:
        print(f"  warning: {w}")
    print(f"\nuse it with:  scry serve -a <name> --landing clone:{name}")
    return 0


def _default_clone_name(url: str) -> str:
    from urllib.parse import urlsplit
    host = urlsplit(url if "//" in url else "https://" + url).netloc
    return host.split(":")[0].replace(".", "-") or "clone"


def cmd_clones(args: argparse.Namespace) -> int:
    names = cloner.list_clones(_workspace(args) / "templates")
    if not names:
        print("no clones yet. make one with: scry clone <url>")
        return 0
    for n in names:
        print(n)
    return 0


def cmd_rmclone(args: argparse.Namespace) -> int:
    if cloner.remove_clone(args.name, _workspace(args) / "templates"):
        print(f"removed clone {args.name!r}")
        return 0
    print(f"no clone named {args.name!r}", file=sys.stderr)
    return 1


def cmd_templates(args: argparse.Namespace) -> int:
    from . import templates
    print("built-in (fictional, impersonate nobody):")
    for t in templates.list_builtin():
        print(f"  {t}")
    clones = cloner.list_clones(_workspace(args) / "templates")
    print("clones (yours):")
    for c in clones:
        print(f"  clone:{c}")
    if not clones:
        print("  (none)")
    print("  lure   (media/recon page from --lure)")
    return 0


def cmd_attacks(args: argparse.Namespace) -> int:
    store = AttackStore(_workspace(args) / "attacks")
    atks = store.list()
    if not atks:
        print("no attacks yet.")
        return 0
    for a in atks:
        log = CaptureLog(a.captures_path, a.media_dir)
        tag = " (temp)" if a.temporary else ""
        print(f"{a.name:<24}{tag} created {a.created_at}  participants={len(log.participants())}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    store = AttackStore(_workspace(args) / "attacks")
    try:
        atk = store.load(args.attack)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    log = CaptureLog(atk.captures_path, atk.media_dir)
    rep = report_mod.write_all(atk, log.all_events())
    print(f"report for {atk.name}: {rep['totals']['participants']} participant(s), "
          f"{rep['totals']['events']} event(s)")
    print(f"written: {atk.folder}/report.{{md,json,html}}")
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    from . import desktop
    return desktop.start()


def cmd_stop(args: argparse.Namespace) -> int:
    from . import desktop
    return desktop.stop()


def cmd_desktop(args: argparse.Namespace) -> int:
    from . import desktop
    if args.action == "remove":
        removed = desktop.remove()
        print("removed:" if removed else "nothing to remove.")
        for p in removed:
            print(f"  {p}")
        return 0
    written = desktop.install()
    print("added application-menu entries (look for 'scry' and 'Stop scry'):")
    for p in written:
        print(f"  {p}")
    print(f"\nStart opens {desktop.URL} and copies the link; Stop shuts it down.")
    return 0


def _add_attack_flags(s: argparse.ArgumentParser) -> None:
    s.add_argument("--host", default="127.0.0.1",
                   help="bind host: 127.0.0.1 (default), 'lan', or a private address")
    s.add_argument("--port", type=int, default=8080)
    s.add_argument("--landing", default="generic-sso",
                   help="template id, clone:<name>, or 'lure' (default generic-sso)")
    s.add_argument("--redirect", default="", help="URL to send a target to after cred submit")
    s.add_argument("--geo", action="store_true", help="request geolocation")
    s.add_argument("--no-device", action="store_true", help="do not collect the device fingerprint")
    s.add_argument("--no-creds", action="store_true", help="do not capture login form submissions")
    s.add_argument("--camera", type=int, default=0, metavar="N", help="capture N camera frames")
    s.add_argument("--camera-interval", type=float, default=3.0, metavar="S")
    s.add_argument("--audio", type=int, default=0, metavar="N", help="capture N audio clips")
    s.add_argument("--audio-seconds", type=float, default=5.0, metavar="S")
    s.add_argument("--video", type=int, default=0, metavar="N", help="capture N video bursts")
    s.add_argument("--video-seconds", type=float, default=5.0, metavar="S")
    s.add_argument("--request-mode", choices=["combined", "individual"], default="combined")
    s.add_argument("--lure", choices=["none", "video_url", "local_video", "local_image", "local_page"],
                   default="none")
    s.add_argument("--lure-value", default="", help="URL or local path for the lure content")
    s.add_argument("--authorized-by", default="", help="optional: who authorized this (report only)")
    s.add_argument("--scope", default="", help="optional: authorized scope (report only)")
    s.add_argument("--note", default="", help="optional: free-text note (report only)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scry", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"scry {__version__}")
    p.add_argument("--workspace", default="./scry-workspace",
                   help="workspace folder for attacks and clones (default ./scry-workspace)")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("dashboard", help="start the loopback control panel")
    d.add_argument("--port", type=int, default=8787)
    d.set_defaults(func=cmd_dashboard)

    s = sub.add_parser("serve", help="run a single attack from the CLI")
    s.add_argument("-a", "--attack", required=True, help="attack name")
    s.add_argument("--apply-config", action="store_true",
                   help="on resume, overwrite stored config with the flags given here")
    _add_attack_flags(s)
    s.set_defaults(func=cmd_serve)

    c = sub.add_parser("clone", help="clone a page you are authorized to test")
    c.add_argument("url")
    c.add_argument("--name", default="", help="template name (default derived from host)")
    c.set_defaults(func=cmd_clone)

    sub.add_parser("clones", help="list saved clones").set_defaults(func=cmd_clones)
    rc = sub.add_parser("rmclone", help="remove a saved clone")
    rc.add_argument("name")
    rc.set_defaults(func=cmd_rmclone)
    sub.add_parser("templates", help="list templates and clones").set_defaults(func=cmd_templates)
    sub.add_parser("attacks", help="list attacks").set_defaults(func=cmd_attacks)

    r = sub.add_parser("report", help="rebuild reports for an attack")
    r.add_argument("-a", "--attack", required=True)
    r.set_defaults(func=cmd_report)

    sub.add_parser("start", help="start the dashboard in the background and open it"
                   ).set_defaults(func=cmd_start)
    sub.add_parser("stop", help="stop the background dashboard").set_defaults(func=cmd_stop)
    dk = sub.add_parser("desktop", help="add/remove application-menu entries")
    dk.add_argument("action", nargs="?", choices=["install", "remove"], default="install")
    dk.set_defaults(func=cmd_desktop)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
