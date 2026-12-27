"""Engagement reports in Markdown, JSON, and HTML.

A report is built straight from the capture log, so it says exactly what was
and was not captured. A denied or unavailable permission appears as denied or
unavailable; nothing is inferred. The HTML form is the polished hand-in; JSON
is for tooling; Markdown is for pasting into notes.
"""

from __future__ import annotations

import html
import json
from typing import Any

from . import capture as cap
from . import enrich
from .capture import CaptureEvent
from .attack import Attack


def _first_device(events: list[CaptureEvent]) -> dict[str, Any]:
    for ev in events:
        if ev.kind == cap.KIND_DEVICE:
            return ev.data
    return {}


def _geo(events: list[CaptureEvent]) -> CaptureEvent | None:
    for ev in events:
        if ev.kind == cap.KIND_GEO:
            return ev
    return None


def _device_read(en: dict[str, Any]) -> str:
    """One-line human read of the parsed user-agent, blank if nothing parsed."""
    bits = []
    if en.get("browser"):
        bits.append(en["browser"] + (" " + en["browser_version"] if en.get("browser_version") else ""))
    if en.get("os"):
        bits.append("on " + en["os"] + (" " + en["os_version"] if en.get("os_version") else ""))
    if en.get("device_type"):
        bits.append("(" + en["device_type"] + ")")
    return " ".join(bits)


def _participant_summary(sid: str, events: list[CaptureEvent]) -> dict[str, Any]:
    device = _first_device(events)
    geo = _geo(events)
    media = {cap.KIND_CAMERA: [], cap.KIND_AUDIO: [], cap.KIND_VIDEO: []}
    creds: list[dict[str, Any]] = []
    permissions: list[dict[str, Any]] = []
    for ev in events:
        if ev.kind in media and ev.media_file:
            media[ev.kind].append(ev.media_file)
        elif ev.kind == cap.KIND_CREDENTIALS:
            creds.append(ev.data.get("fields", ev.data))
        elif ev.kind == cap.KIND_PERMISSION:
            permissions.append({"feature": ev.data.get("feature"),
                                "status": ev.data.get("status"),
                                "detail": ev.data.get("detail", "")})
    client_ip = next((e.client_ip for e in events if e.client_ip), "")
    origin_ip = next((e.public_ip for e in events if e.public_ip), "")
    geo_out: dict[str, Any]
    if geo is None:
        geo_out = {"status": "not requested"}
    elif geo.status == cap.STATUS_OK:
        lat, lon = geo.data.get("latitude"), geo.data.get("longitude")
        geo_out = {"status": "ok", "latitude": lat, "longitude": lon,
                   "accuracy_m": geo.data.get("accuracy_m"),
                   "place": enrich.geo.describe_place(lat, lon),
                   "map_url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}"
                              f"#map=16/{lat}/{lon}" if lat is not None and lon is not None else None}
    else:
        geo_out = {"status": geo.status, "reason": geo.data.get("reason", "")}
    ua = enrich.parse_user_agent(device.get("user_agent"))
    conn_cls = enrich.classify_ip(client_ip)
    origin_cls = enrich.classify_ip(origin_ip) if origin_ip else None
    enriched = {**ua, "ip_scope": conn_cls.get("scope"),
                "origin_scope": origin_cls.get("scope") if origin_cls else None,
                "ip_note": enrich._ip_story(conn_cls, origin_cls)}
    return {
        "sid": sid,
        "first_seen": events[0].ts if events else "",
        "client_ip": client_ip,
        "origin_ip": origin_ip,
        "device": device,
        "enriched": enriched,
        "geo": geo_out,
        "permissions": permissions,
        "media": {k: v for k, v in media.items()},
        "credentials": creds,
    }


def build_report(attack: Attack, events: list[CaptureEvent]) -> dict[str, Any]:
    grouped: dict[str, list[CaptureEvent]] = {}
    for ev in events:
        grouped.setdefault(ev.sid, []).append(ev)
    participants = [_participant_summary(sid, evs) for sid, evs in grouped.items()]
    return {
        "attack": attack.name,
        "created_at": attack.created_at,
        "authorization": attack.authorization.as_dict(),
        "config": attack.config.as_dict(),
        "totals": {
            "participants": len(participants),
            "events": len(events),
            "credentials_captured": sum(len(p["credentials"]) for p in participants),
        },
        "participants": participants,
    }


def to_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2)


def to_markdown(report: dict[str, Any]) -> str:
    L: list[str] = []
    L.append(f"# kiddekit report: {report['attack']}")
    L.append("")
    auth = report["authorization"]
    L.append(f"- Created: {report['created_at']}")
    L.append(f"- Authorized by: {auth.get('authorized_by') or '(not recorded)'}")
    L.append(f"- Scope: {auth.get('scope') or '(not recorded)'}")
    t = report["totals"]
    L.append(f"- Participants: {t['participants']} | Events: {t['events']} | "
             f"Credentials captured: {t['credentials_captured']}")
    L.append("")
    for p in report["participants"]:
        L.append(f"## Participant `{p['sid']}`")
        L.append("")
        L.append(f"- First seen: {p['first_seen']}")
        en = p.get("enriched") or {}
        conn_scope = en.get("ip_scope")
        conn_suffix = f" ({conn_scope})" if conn_scope and conn_scope != "unknown" else ""
        L.append(f"- Connection IP: {p['client_ip'] or 'unavailable'}{conn_suffix}")
        if p.get("origin_ip"):
            o_scope = en.get("origin_scope")
            o_suffix = f" ({o_scope})" if o_scope and o_scope != "unknown" else ""
            L.append(f"- Public IP: {p['origin_ip']}{o_suffix} (via proxy/tunnel)")
        if en.get("ip_note"):
            L.append(f"- IP note: {en['ip_note']}")
        read = _device_read(en)
        if read:
            L.append(f"- Device read: {read}")
        dev = p["device"]
        if dev:
            L.append(f"- User agent: {dev.get('user_agent') or 'unavailable'}")
            L.append(f"- Platform: {dev.get('platform') or 'unavailable'}")
            L.append(f"- Timezone: {dev.get('timezone') or 'unavailable'}")
        g = p["geo"]
        if g["status"] == "ok":
            if g.get("place"):
                L.append(f"- Location: {g['place']}")
            L.append(f"- Coordinates: {g['latitude']}, {g['longitude']} "
                     f"(±{g.get('accuracy_m')} m)"
                     + (f" | {g['map_url']}" if g.get("map_url") else ""))
        else:
            L.append(f"- Geolocation: {g['status']}"
                     + (f" ({g.get('reason')})" if g.get("reason") else ""))
        for kind in (cap.KIND_CAMERA, cap.KIND_AUDIO, cap.KIND_VIDEO):
            files = p["media"].get(kind, [])
            if files:
                L.append(f"- {kind.capitalize()}: {len(files)} file(s): "
                         + ", ".join(f"`media/{f}`" for f in files))
        if p["credentials"]:
            L.append("- Credentials submitted:")
            for c in p["credentials"]:
                pairs = ", ".join(f"{k}={v}" for k, v in c.items())
                L.append(f"  - {pairs}")
        L.append("")
    return "\n".join(L)


def to_html(report: dict[str, Any]) -> str:
    def esc(x: Any) -> str:
        return html.escape(str(x), quote=True)

    rows: list[str] = []
    for p in report["participants"]:
        dev = p["device"]
        g = p["geo"]
        if g["status"] == "ok":
            coords = f"{g['latitude']}, {g['longitude']} (±{g.get('accuracy_m')} m)"
            place = esc(g["place"]) if g.get("place") else ""
            if g.get("map_url"):
                link = f'<a href="{esc(g["map_url"])}" target="_blank" rel="noopener">{place or coords}</a>'
                geo_html = link + (f' <span class="dim">{esc(coords)}</span>' if place else "")
            else:
                geo_html = esc(place or coords)
        else:
            geo_html = esc(f"{g['status']}" + (f" ({g.get('reason')})" if g.get("reason") else ""))
        conn_scope = (p.get("enriched") or {}).get("ip_scope")
        conn_suffix = f" ({conn_scope})" if conn_scope and conn_scope != "unknown" else ""
        ip_html = esc((p["client_ip"] or "unavailable") + conn_suffix)
        if p.get("origin_ip"):
            o_scope = (p.get("enriched") or {}).get("origin_scope")
            o_suffix = f" ({o_scope})" if o_scope and o_scope != "unknown" else ""
            ip_html += f'<br><span class="dim">public: {esc(p["origin_ip"] + o_suffix)} (via proxy/tunnel)</span>'
        note = (p.get("enriched") or {}).get("ip_note")
        if note:
            ip_html += f'<br><span class="dim">{esc(note)}</span>'
        media_bits = []
        for kind in (cap.KIND_CAMERA, cap.KIND_AUDIO, cap.KIND_VIDEO):
            files = p["media"].get(kind, [])
            if files:
                media_bits.append(f"{kind}: {len(files)}")
        creds_html = ""
        if p["credentials"]:
            items = []
            for c in p["credentials"]:
                items.append("<li>" + esc(", ".join(f"{k}={v}" for k, v in c.items())) + "</li>")
            creds_html = "<ul class='creds'>" + "".join(items) + "</ul>"
        rows.append(f"""
        <section class="card">
          <h2>Participant <code>{esc(p['sid'])}</code></h2>
          <table>
            <tr><th>First seen</th><td>{esc(p['first_seen'])}</td></tr>
            <tr><th>IP</th><td>{ip_html}</td></tr>
            <tr><th>Device read</th><td>{esc(_device_read(p.get('enriched') or {}) or 'unavailable')}</td></tr>
            <tr><th>User agent</th><td>{esc(dev.get('user_agent') or 'unavailable')}</td></tr>
            <tr><th>Platform</th><td>{esc(dev.get('platform') or 'unavailable')}</td></tr>
            <tr><th>Timezone</th><td>{esc(dev.get('timezone') or 'unavailable')}</td></tr>
            <tr><th>Location</th><td>{geo_html}</td></tr>
            <tr><th>Media</th><td>{esc(', '.join(media_bits) or 'none')}</td></tr>
            <tr><th>Credentials</th><td>{creds_html or 'none'}</td></tr>
          </table>
        </section>""")

    auth = report["authorization"]
    t = report["totals"]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>kiddekit report: {esc(report['attack'])}</title>
<style>
 body{{font-family:system-ui,sans-serif;max-width:900px;margin:0 auto;padding:24px;
      background:#0b1020;color:#e5e7eb}}
 h1{{font-size:24px}} h2{{font-size:18px;margin:0 0 10px}}
 .meta{{color:#94a3b8;font-size:14px;margin-bottom:20px}}
 .card{{background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px;margin:14px 0}}
 table{{width:100%;border-collapse:collapse;font-size:14px}}
 th{{text-align:left;width:150px;color:#94a3b8;vertical-align:top;padding:4px 8px}}
 td{{padding:4px 8px}} code{{color:#93c5fd}}
 .creds{{margin:0;padding-left:18px}} .creds li{{color:#fca5a5}}
 .dim{{color:#64748b;font-size:12px}} a{{color:#93c5fd}}
</style></head><body>
<h1>kiddekit report</h1>
<div class="meta">
 Attack: <b>{esc(report['attack'])}</b><br>
 Created: {esc(report['created_at'])}<br>
 Authorized by: {esc(auth.get('authorized_by') or '(not recorded)')} &middot;
 Scope: {esc(auth.get('scope') or '(not recorded)')}<br>
 Participants: {t['participants']} &middot; Events: {t['events']} &middot;
 Credentials captured: {t['credentials_captured']}
</div>
{''.join(rows) or '<p>No captures recorded.</p>'}
</body></html>"""


def write_all(attack: Attack, events: list[CaptureEvent]) -> dict[str, Any]:
    """Write report.{md,json,html} into the attack folder; return the report."""
    report = build_report(attack, events)
    (attack.folder / "report.json").write_text(to_json(report), encoding="utf-8")
    (attack.folder / "report.md").write_text(to_markdown(report), encoding="utf-8")
    (attack.folder / "report.html").write_text(to_html(report), encoding="utf-8")
    return report
