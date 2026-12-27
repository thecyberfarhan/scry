"""Turn raw captures into a readable target profile.

Offline and standard-library only: it parses what the capture server already
recorded (user-agent string, client IP, device fields, geolocation) into a
human-readable dossier. It never calls out to a third party and never invents a
value: anything it cannot determine stays ``None``, the same honesty rule the
capture log follows. The raw events are always kept alongside the dossier so the
operator can see exactly what was recorded.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

from . import geo

_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def classify_ip(ip: str | None) -> dict[str, Any]:
    """Classify an IP address offline (no lookup). Scope only, never a geo guess."""
    out: dict[str, Any] = {"ip": ip or None, "version": None, "scope": "unknown"}
    if not ip:
        return out
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return out
    out["version"] = addr.version
    if addr.is_loopback:
        out["scope"] = "loopback"
    elif addr.is_link_local:
        out["scope"] = "link-local"
    elif addr.version == 4 and addr in _CGNAT:
        out["scope"] = "cgnat"
    elif addr.is_private:
        out["scope"] = "private"
    elif addr.is_multicast or addr.is_reserved or addr.is_unspecified:
        out["scope"] = "reserved"
    elif addr.is_global:
        out["scope"] = "public"
    return out


_WIN_NT = {
    "10.0": "10/11", "6.3": "8.1", "6.2": "8", "6.1": "7", "6.0": "Vista", "5.1": "XP",
}


def _os_from_ua(ua: str) -> tuple[str | None, str | None]:
    m = re.search(r"Android (\d+(?:\.\d+)*)", ua)
    if m:
        return "Android", m.group(1)
    m = re.search(r"(?:iPhone|CPU iPhone) OS (\d+(?:_\d+)*)", ua)
    if m:
        return "iOS", m.group(1).replace("_", ".")
    m = re.search(r"iPad; CPU OS (\d+(?:_\d+)*)", ua)
    if m:
        return "iPadOS", m.group(1).replace("_", ".")
    m = re.search(r"Windows NT (\d+\.\d+)", ua)
    if m:
        return "Windows", _WIN_NT.get(m.group(1), m.group(1))
    m = re.search(r"Mac OS X (\d+(?:[._]\d+)*)", ua)
    if m:
        return "macOS", m.group(1).replace("_", ".")
    if "CrOS" in ua:
        return "ChromeOS", None
    if "Linux" in ua:
        return "Linux", None
    return None, None


def _browser_from_ua(ua: str) -> tuple[str | None, str | None, str | None]:
    """Return (browser, version, engine). Order matters: Chrome UAs also say Safari."""
    for name, pat, engine in (
        ("Edge", r"Edg(?:A|iOS)?/(\d+(?:\.\d+)*)", "Blink"),
        ("Opera", r"OPR/(\d+(?:\.\d+)*)", "Blink"),
        ("Samsung Internet", r"SamsungBrowser/(\d+(?:\.\d+)*)", "Blink"),
        ("Firefox", r"(?:Firefox|FxiOS)/(\d+(?:\.\d+)*)", "Gecko"),
        ("Chrome", r"(?:Chrome|CriOS)/(\d+(?:\.\d+)*)", "Blink"),
    ):
        m = re.search(pat, ua)
        if m:
            return name, m.group(1), engine
    m = re.search(r"Version/(\d+(?:\.\d+)*).*Safari", ua)
    if m:
        return "Safari", m.group(1), "WebKit"
    if "Safari" in ua:
        return "Safari", None, "WebKit"
    return None, None, None


def _device_type(ua: str) -> str | None:
    if not ua:
        return None
    if re.search(r"iPad|Tablet|Nexus (?:7|9|10)", ua) or ("Android" in ua and "Mobile" not in ua):
        return "tablet"
    if re.search(r"Mobi|iPhone|iPod|Android.*Mobile|Windows Phone", ua):
        return "mobile"
    return "desktop"


def parse_user_agent(ua: str | None) -> dict[str, Any]:
    """Best-effort offline parse of a user-agent string into name/version fields."""
    out = {
        "browser": None, "browser_version": None, "engine": None,
        "os": None, "os_version": None, "device_type": None,
    }
    if not ua or not isinstance(ua, str):
        return out
    out["os"], out["os_version"] = _os_from_ua(ua)
    out["browser"], out["browser_version"], out["engine"] = _browser_from_ua(ua)
    out["device_type"] = _device_type(ua)
    return out


def _latest(events: list[dict], kind: str) -> dict | None:
    hit = [e for e in events if e.get("kind") == kind]
    return hit[-1] if hit else None


def _geo_profile(ev: dict | None) -> dict[str, Any] | None:
    if ev is None:
        return None
    if ev.get("status") != "ok":
        reason = (ev.get("data") or {}).get("reason")
        return {"status": ev.get("status"), "reason": reason}
    d = ev.get("data") or {}
    lat, lon = d.get("latitude"), d.get("longitude")
    out: dict[str, Any] = {
        "status": "ok", "latitude": lat, "longitude": lon,
        "accuracy_m": d.get("accuracy_m"),
    }
    if lat is not None and lon is not None:
        out["map_url"] = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
        place = geo.nearest_place(lat, lon)
        if place:
            out["place"] = place
            out["place_label"] = geo.describe_place(lat, lon)
    return out


def _screen_str(dev: dict) -> str | None:
    scr = dev.get("screen") or {}
    w, h = scr.get("width"), scr.get("height")
    return f"{w}x{h}" if w and h else None


def build_profile(sid: str, events: list[dict]) -> dict[str, Any]:
    """Assemble one target's dossier from their raw events. Raw events are kept."""
    dev_ev = _latest(events, "device")
    dev = (dev_ev or {}).get("data") or {}
    geo = _geo_profile(_latest(events, "geo"))
    ip = ""
    origin = ""
    for e in events:
        if e.get("client_ip"):
            ip = e["client_ip"]
        if e.get("public_ip"):
            origin = e["public_ip"]
    creds = [(e.get("data") or {}).get("fields") or {}
             for e in events if e.get("kind") == "credentials"]
    media = {k: sum(1 for e in events if e.get("kind") == k and e.get("media_file"))
             for k in ("camera", "audio", "video")}

    ua = parse_user_agent(dev.get("user_agent"))
    conn = dev.get("connection") or {}
    enriched = {
        **ua,
        "platform": dev.get("platform"),
        "ip": classify_ip(ip),
        "origin_ip": classify_ip(origin) if origin else None,
        "ip_note": _ip_story(classify_ip(ip), classify_ip(origin) if origin else None),
        "timezone": dev.get("timezone"),
        "timezone_offset_min": dev.get("timezone_offset_min"),
        "languages": dev.get("languages"),
        "cpu_cores": dev.get("hardware_concurrency"),
        "memory_gb": dev.get("device_memory"),
        "screen": _screen_str(dev),
        "touch_points": dev.get("max_touch_points"),
        "connection": conn.get("effective_type"),
    }
    enriched["summary"] = _summary(enriched, geo)
    return {
        "sid": sid, "ip": ip or None, "origin_ip": origin or None, "enriched": enriched,
        "geo": geo, "credentials": creds, "media": media,
        "events": events,
    }


def _ip_story(conn: dict, origin: dict | None) -> str:
    """One honest line on how the connection IP relates to the real public IP."""
    conn_scope = conn.get("scope")
    if origin:
        return "reached through a proxy or tunnel; origin IP seen via X-Forwarded-For"
    if conn_scope == "public":
        return "direct public connection; connection IP is the target's public IP"
    if conn_scope in ("private", "cgnat", "link-local", "loopback"):
        return "target is on your LAN; their public IP is not observable without a tunnel"
    return "connection IP only"


def _summary(e: dict, geo: dict | None) -> str:
    head = []
    if e.get("browser"):
        head.append(e["browser"] + (" " + e["browser_version"] if e.get("browser_version") else ""))
    if e.get("os"):
        head.append("on " + e["os"] + (" " + e["os_version"] if e.get("os_version") else ""))
    if e.get("device_type"):
        head.append("(" + e["device_type"] + ")")
    parts = [" ".join(head)] if head else []
    if e.get("timezone"):
        parts.append(e["timezone"])
    scope = (e.get("ip") or {}).get("scope")
    if scope and scope != "unknown":
        parts.append(scope + " IP")
    if geo and geo.get("status") == "ok":
        place = geo.get("place") or {}
        if place.get("name"):
            parts.append("near " + place["name"])
        else:
            parts.append("geo pinned")
    return " \u00b7 ".join(parts) if parts else "no device data yet"
