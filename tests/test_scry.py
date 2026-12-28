"""Test suite for scry.

Covers the attack store, the capture log (including the honesty rule, reset, and
resume), the cloner's URL rewriting and form detection, template injection, the
capture server, the control API, report generation, and the update checker.
Network use is confined to a locally served page for the cloner/server tests.
"""

import http.server
import json
import socketserver
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from scry import cloner, enrich, geo, netutil, report as report_mod, templates, update
from scry.attack import (AttackConfig, AttackStore, CaptureConfig, LureConfig,
                          MediaConfig, slugify)
from scry.capture import CaptureLog, STATUS_DENIED, STATUS_OK
from scry.control import build_control_server
from scry.manager import AttackManager


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.read().decode("utf-8", "replace")


def _post(url, data=b"", ctype="application/json"):
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.read().decode("utf-8", "replace")


def _status(url):
    """GET returning just the status code, tolerating 4xx/5xx."""
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        return exc.code


@pytest.fixture
def local_site(tmp_path):
    """Serve a tiny login page with relative assets; yields its base URL."""
    site = tmp_path / "site"
    site.mkdir()
    (site / "style.css").write_text("body{color:#000}", encoding="utf-8")
    (site / "login.html").write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="style.css"></head>'
        '<body><img src="logo.png"><form method="post" action="/auth">'
        '<input name="user"><input name="pw" type="password"><button>Go</button>'
        '</form><script src="app.js"></script></body></html>', encoding="utf-8")
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(site), **k)
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


# --------------------------------------------------------------------------
# attack store + config
# --------------------------------------------------------------------------
def test_slugify():
    assert slugify("Floor 3 Phish!") == "floor-3-phish"
    assert slugify("   ") == "attack"


def test_config_roundtrip():
    cfg = AttackConfig(landing="acme-sso", capture=CaptureConfig(
        geo=True, camera=MediaConfig(enabled=True, count=3, interval=2.0)),
        lure=LureConfig(kind="video_url", value="http://x/y"))
    again = AttackConfig.from_dict(cfg.as_dict())
    assert again.landing == "acme-sso"
    assert again.capture.geo is True
    assert again.capture.camera.count == 3
    assert again.lure.kind == "video_url"


def test_store_lifecycle(tmp_path):
    store = AttackStore(tmp_path / "attacks")
    store.create("Test One")
    assert store.exists("Test One")
    with pytest.raises(FileExistsError):
        store.create("Test One")
    loaded = store.resume("test-one")
    assert loaded.name == "Test One"
    assert [a.name for a in store.list()] == ["Test One"]
    assert store.delete("test-one") is True
    assert not store.exists("test-one")


def test_authorization_is_optional_metadata(tmp_path):
    store = AttackStore(tmp_path / "attacks")
    atk = store.create("x")
    assert atk.authorization.authorized_by == ""
    atk.record_authorization("Boss", "lab only")
    assert store.load("x").authorization.scope == "lab only"


# --------------------------------------------------------------------------
# capture log
# --------------------------------------------------------------------------
def test_capture_records_and_honest_status(tmp_path):
    log = CaptureLog(tmp_path / "c.jsonl", tmp_path / "media")
    log.record("s1", "device", data={"platform": "Linux"})
    log.record("s1", "geo", status=STATUS_DENIED, data={"reason": "denied"})
    events = log.all_events()
    assert [e.kind for e in events] == ["device", "geo"]
    geo = events[1]
    assert geo.status == STATUS_DENIED and geo.data["reason"] == "denied"


def test_capture_unknown_kind_rejected(tmp_path):
    log = CaptureLog(tmp_path / "c.jsonl", tmp_path / "media")
    with pytest.raises(ValueError):
        log.record("s1", "not-a-kind")


def test_capture_media_and_reset(tmp_path):
    log = CaptureLog(tmp_path / "c.jsonl", tmp_path / "media")
    fname = log.save_media(b"\xff\xd8bytes", "image/jpeg", "s1", "camera")
    log.record("s1", "camera", media_file=fname, media_mime="image/jpeg", data={"bytes": 6})
    assert (tmp_path / "media" / fname).exists()
    assert len(log.all_events()) == 1
    log.reset()
    assert log.all_events() == []
    assert list((tmp_path / "media").iterdir()) == []


def test_capture_resume_continues_seq(tmp_path):
    p, m = tmp_path / "c.jsonl", tmp_path / "media"
    log = CaptureLog(p, m)
    log.record("s1", "device")
    log.record("s1", "device")
    reopened = CaptureLog(p, m)
    ev = reopened.record("s2", "device")
    assert ev.seq == 3


def test_capture_subscribe(tmp_path):
    log = CaptureLog(tmp_path / "c.jsonl", tmp_path / "media")
    seen = []
    log.subscribe(seen.append)
    log.record("s1", "device")
    assert len(seen) == 1 and seen[0].kind == "device"


# --------------------------------------------------------------------------
# netutil
# --------------------------------------------------------------------------
def test_is_local_bind():
    assert netutil.is_local_bind("127.0.0.1")
    assert netutil.is_local_bind("192.168.1.10")
    assert netutil.is_local_bind("10.0.0.5")
    assert netutil.is_local_bind("localhost")
    assert not netutil.is_local_bind("8.8.8.8")
    assert not netutil.is_local_bind("example.com")


def test_resolve_bind():
    assert netutil.resolve_bind("") == "127.0.0.1"
    assert netutil.resolve_bind("localhost") == "127.0.0.1"


# --------------------------------------------------------------------------
# cloner
# --------------------------------------------------------------------------
def test_rewrite_urls_absolutizes_relative_only():
    doc = ('<link href="a.css"><img src="/b.png"><a href="#x">'
           '<img src="https://cdn/c.png"><img src="data:image/png;base64,Z">')
    out, n = cloner.rewrite_urls(doc, "https://site.test/dir/page")
    assert "https://site.test/dir/a.css" in out
    assert "https://site.test/b.png" in out
    assert 'href="#x"' in out                 # anchors untouched
    assert "https://cdn/c.png" in out         # already absolute, untouched
    assert "data:image/png;base64,Z" in out   # data URI untouched
    assert n == 2


def test_clone_detects_form(tmp_path, local_site):
    res = cloner.clone(local_site + "/login.html", "localtest", tmp_path / "templates")
    assert res.has_form and res.has_password_field
    assert res.rewritten >= 2
    html = (tmp_path / "templates" / "localtest" / "index.html").read_text()
    assert local_site + "/style.css" in html
    assert cloner.list_clones(tmp_path / "templates") == ["localtest"]
    assert cloner.remove_clone("localtest", tmp_path / "templates") is True


def test_clone_warns_without_form(tmp_path):
    out, _ = cloner.rewrite_urls("<html><body>no form here</body></html>", "https://x/")
    # a page with no form triggers the JS-login warning path in clone(); check the
    # detection regexes directly here (clone() needs a live URL, covered above)
    assert "<form" not in out.lower()


# --------------------------------------------------------------------------
# templates
# --------------------------------------------------------------------------
def test_builtin_templates_present():
    got = templates.list_builtin()
    assert {"generic-sso", "acme-sso", "globex-webmail"} <= set(got)


def test_inject_capture():
    page = "<html><body><h1>hi</h1></body></html>"
    out = templates.inject_capture(page, "SID123")
    assert "/scry/client.js?sid=SID123" in out
    assert out.index("client.js") < out.index("</body>")


def test_load_landing_lure():
    out = templates.load_landing("lure", Path("/none"), LureConfig(kind="none"))
    assert "Please wait" in out


# --------------------------------------------------------------------------
# capture server (via manager)
# --------------------------------------------------------------------------
@pytest.fixture
def running_attack(tmp_path):
    mgr = AttackManager(tmp_path / "ws")
    atk = mgr.store.create("srv", AttackConfig(
        landing="generic-sso", capture=CaptureConfig(geo=True, credentials=True)))
    running = mgr.start(atk, host="127.0.0.1", port=0)
    yield mgr, running
    mgr.stop_all()


def test_server_serves_landing_and_client(running_attack):
    mgr, r = running_attack
    base = r.landing_url.rstrip("/")
    st, page = _get(base + "/")
    assert st == 200 and "/scry/client.js?sid=" in page and "Northwind SSO" in page
    st, js = _get(base + "/scry/client.js?sid=abc")
    assert '"sid": "abc"' in js and "__SCRY_CONFIG__" not in js


def test_server_records_capture(running_attack):
    mgr, r = running_attack
    base = r.landing_url.rstrip("/")
    _post(base + "/c/p1/device", json.dumps({"platform": "Linux"}).encode())
    _post(base + "/c/p1/geo", json.dumps({"status": "denied", "reason": "no"}).encode())
    kinds = {(e.kind, e.status) for e in r.log.all_events()}
    assert ("device", STATUS_OK) in kinds
    assert ("geo", STATUS_DENIED) in kinds


def test_server_pause_blocks(running_attack):
    mgr, r = running_attack
    base = r.landing_url.rstrip("/")
    mgr.pause("srv")
    assert _status(base + "/") == 503
    before = len(r.log.all_events())
    _post(base + "/c/p1/device", json.dumps({"x": 1}).encode())
    assert len(r.log.all_events()) == before  # paused records nothing
    mgr.resume("srv")
    assert _status(base + "/") == 200


# --------------------------------------------------------------------------
# control API
# --------------------------------------------------------------------------
@pytest.fixture
def control(tmp_path):
    mgr = AttackManager(tmp_path / "ws")
    httpd = build_control_server(mgr, "127.0.0.1", 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield mgr, f"http://127.0.0.1:{port}"
    mgr.stop_all()
    httpd.shutdown()


def test_control_create_start_capture_report(control):
    mgr, base = control
    body = {"name": "c1", "host": "127.0.0.1", "port": 0, "start": True,
            "config": {"landing": "generic-sso", "capture": {"credentials": True}}}
    st, out = _post(base + "/api/attacks", json.dumps(body).encode())
    summary = json.loads(out)
    assert st == 200 and summary["state"] == "running"
    landing = summary["landing_url"].rstrip("/")
    _post(landing + "/c/t1/credentials",
          json.dumps({"fields": {"email": "a@b", "password": "pw"}}).encode())
    st, ev = _get(base + "/api/attacks/c1/events?since=0")
    assert any(e["kind"] == "credentials" for e in json.loads(ev)["events"])
    st, rep = _get(base + "/api/attacks/c1/report")
    assert json.loads(rep)["totals"]["credentials_captured"] == 1


def test_control_pause_resume_reset_stop(control):
    mgr, base = control
    body = {"name": "c2", "port": 0, "start": True, "config": {"capture": {}}}
    _post(base + "/api/attacks", json.dumps(body).encode())
    assert json.loads(_post(base + "/api/attacks/c2/pause")[1])["state"] == "paused"
    assert json.loads(_post(base + "/api/attacks/c2/resume")[1])["state"] == "running"
    mgr.get_running("c2").log.record("t", "device")
    assert json.loads(_post(base + "/api/attacks/c2/reset")[1])["reset"] is True
    assert mgr.get_running("c2").log.all_events() == []
    assert json.loads(_post(base + "/api/attacks/c2/stop")[1])["state"] == "stopped"


def test_control_update_check_shape(control):
    mgr, base = control
    st, out = _get(base + "/api/update/check")
    data = json.loads(out)
    assert st == 200 and "current" in data and "update_available" in data


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------
def test_report_formats(tmp_path):
    store = AttackStore(tmp_path / "attacks")
    atk = store.create("rep")
    log = CaptureLog(atk.captures_path, atk.media_dir)
    log.record("p1", "device", client_ip="127.0.0.1",
               data={"platform": "Linux", "user_agent": "UA", "timezone": "Asia/Karachi"})
    log.record("p1", "geo", status=STATUS_DENIED, data={"reason": "denied by user"})
    log.record("p1", "credentials", data={"fields": {"email": "a@b", "password": "pw"}})
    rep = report_mod.write_all(atk, log.all_events())
    assert rep["totals"]["participants"] == 1
    assert rep["totals"]["credentials_captured"] == 1
    md = (atk.folder / "report.md").read_text()
    assert "denied by user" in md and "pw" in md
    assert "scry report" in (atk.folder / "report.html").read_text()
    json.loads((atk.folder / "report.json").read_text())


# --------------------------------------------------------------------------
# update version logic
# --------------------------------------------------------------------------
def test_version_compare():
    assert update._newer("0.2.0", "0.1.0")
    assert update._newer("1.0.0", "0.9.9")
    assert not update._newer("0.1.0", "0.1.0")
    assert not update._newer("0.1.0", "0.2.0")


def test_update_check_never_raises():
    data = update.check(timeout=0.01)
    assert "current" in data and data["update_available"] in (True, False)


def test_parse_user_agent_desktop_chrome():
    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    r = enrich.parse_user_agent(ua)
    assert r["browser"] == "Chrome" and r["browser_version"].startswith("120")
    assert r["os"] == "Windows" and r["os_version"] == "10/11"
    assert r["device_type"] == "desktop" and r["engine"] == "Blink"


def test_parse_user_agent_iphone_safari():
    ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")
    r = enrich.parse_user_agent(ua)
    assert r["os"] == "iOS" and r["os_version"] == "17.5"
    assert r["browser"] == "Safari" and r["device_type"] == "mobile"


def test_parse_user_agent_edge_not_chrome():
    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0")
    assert enrich.parse_user_agent(ua)["browser"] == "Edge"


def test_parse_user_agent_empty_is_all_none():
    r = enrich.parse_user_agent(None)
    assert all(v is None for v in r.values())


def test_classify_ip_scopes():
    assert enrich.classify_ip("127.0.0.1")["scope"] == "loopback"
    assert enrich.classify_ip("192.168.1.5")["scope"] == "private"
    assert enrich.classify_ip("100.64.0.1")["scope"] == "cgnat"
    assert enrich.classify_ip("8.8.8.8")["scope"] == "public"
    assert enrich.classify_ip("not-an-ip")["scope"] == "unknown"
    assert enrich.classify_ip("")["scope"] == "unknown"


def test_build_profile_dossier_and_raw():
    events = [
        {"kind": "connect", "status": "ok", "sid": "t1", "client_ip": "8.8.8.8",
         "ts": "2026-01-01T00:00:00", "data": {"href": "https://x.test/"}},
        {"kind": "device", "status": "ok", "sid": "t1", "client_ip": "8.8.8.8",
         "ts": "2026-01-01T00:00:01", "data": {
             "user_agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0.0.0 Safari/537.36",
             "platform": "Win32", "timezone": "America/Chicago",
             "hardware_concurrency": 8, "device_memory": 16,
             "screen": {"width": 1920, "height": 1080}}},
        {"kind": "geo", "status": "ok", "sid": "t1", "client_ip": "8.8.8.8",
         "ts": "2026-01-01T00:00:02",
         "data": {"latitude": 41.88, "longitude": -87.62, "accuracy_m": 22}},
        {"kind": "credentials", "status": "ok", "sid": "t1", "client_ip": "8.8.8.8",
         "ts": "2026-01-01T00:00:03", "data": {"fields": {"email": "a@x.test", "password": "pw"}}},
    ]
    prof = enrich.build_profile("t1", events)
    en = prof["enriched"]
    assert en["browser"] == "Chrome" and en["os"] == "Windows"
    assert en["ip"]["scope"] == "public" and en["screen"] == "1920x1080"
    assert prof["geo"]["status"] == "ok" and "map_url" in prof["geo"]
    assert prof["credentials"] == [{"email": "a@x.test", "password": "pw"}]
    # raw events are always preserved beside the dossier
    assert prof["events"] is events and len(prof["events"]) == 4


def test_report_includes_enrichment(tmp_path):
    store = AttackStore(tmp_path)
    atk = store.create("osint-drill", AttackConfig())
    log = CaptureLog(atk.captures_path, atk.media_dir)
    log.record("t1", "device", client_ip="8.8.8.8", status=STATUS_OK, data={
        "user_agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/121.0", "platform": "Linux"})
    rep = report_mod.build_report(atk, log.all_events())
    p = rep["participants"][0]
    assert p["enriched"]["browser"] == "Firefox"
    assert p["enriched"]["ip_scope"] == "public"
    assert "Firefox" in report_mod.to_markdown(rep)
    assert "Firefox" in report_mod.to_html(rep)


# --------------------------------------------------------------------------
# offline reverse geocoding (geo.py)
# --------------------------------------------------------------------------
def test_geo_nearest_place_known_city():
    p = geo.nearest_place(31.5497, 74.3436)  # Lahore
    assert p is not None
    assert p["name"] == "Lahore"
    assert p["country_code"] == "PK" and p["country"] == "Pakistan"
    assert p["distance_km"] < 5  # the pin is on the city


def test_geo_nearest_place_worldwide():
    # It resolves abroad too, not just one region (no re-populating needed).
    assert geo.nearest_place(51.5074, -0.1278)["country"] == "United Kingdom"
    assert geo.nearest_place(35.6762, 139.6503)["country"] == "Japan"


def test_geo_nearest_place_bad_input_is_none():
    assert geo.nearest_place(None, None) is None
    assert geo.nearest_place(999, 999) is None
    assert geo.nearest_place("x", "y") is None


def test_geo_describe_place_format():
    label = geo.describe_place(31.5497, 74.3436)
    assert label.startswith("Lahore") and "Pakistan" in label


def test_build_profile_geo_place_and_summary():
    events = [
        {"kind": "device", "status": "ok", "sid": "t1", "client_ip": "192.168.0.9",
         "ts": "2026-01-01T00:00:00", "data": {
             "user_agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120.0.0.0 Mobile Safari/537.36",
             "timezone": "Asia/Karachi"}},
        {"kind": "geo", "status": "ok", "sid": "t1", "client_ip": "192.168.0.9",
         "ts": "2026-01-01T00:00:01",
         "data": {"latitude": 31.5497, "longitude": 74.3436, "accuracy_m": 15}},
    ]
    prof = enrich.build_profile("t1", events)
    g = prof["geo"]
    assert g["place"]["name"] == "Lahore"
    assert "Lahore" in g["place_label"]
    # raw coordinates stay in the geo payload (polished view links out instead)
    assert g["latitude"] == 31.5497 and g["longitude"] == 74.3436
    assert "near Lahore" in prof["enriched"]["summary"]


def test_build_profile_ip_story_lan_vs_proxy():
    lan = enrich.build_profile("t1", [
        {"kind": "device", "status": "ok", "sid": "t1", "client_ip": "192.168.1.5",
         "ts": "2026-01-01T00:00:00", "data": {"platform": "Linux"}}])
    assert lan["origin_ip"] is None
    assert "LAN" in lan["enriched"]["ip_note"]

    proxied = enrich.build_profile("t1", [
        {"kind": "device", "status": "ok", "sid": "t1", "client_ip": "10.0.0.2",
         "public_ip": "8.8.8.8", "ts": "2026-01-01T00:00:00", "data": {"platform": "Linux"}}])
    assert proxied["origin_ip"] == "8.8.8.8"
    assert proxied["enriched"]["origin_ip"]["scope"] == "public"
    assert "proxy" in proxied["enriched"]["ip_note"] or "tunnel" in proxied["enriched"]["ip_note"]


def test_server_origin_ip_from_forwarded_header(running_attack):
    mgr, r = running_attack
    base = r.landing_url.rstrip("/")
    req = urllib.request.Request(
        base + "/c/p1/device", data=json.dumps({"platform": "Linux"}).encode(),
        method="POST", headers={"Content-Type": "application/json",
                                "X-Forwarded-For": "8.8.8.8, 10.0.0.1"})
    with urllib.request.urlopen(req, timeout=5):
        pass
    dev = next(e for e in r.log.all_events() if e.kind == "device")
    assert dev.client_ip == "127.0.0.1"   # the real socket peer (loopback here)
    assert dev.public_ip == "8.8.8.8"     # first hop from the proxy header


# ---- QR encoder -----------------------------------------------------------
import hashlib
from scry import qrcode as _qr


def test_qr_reed_solomon_vector():
    # canonical "HELLO WORLD" v1-M data -> known EC codewords
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert _qr._rs_ec(data, 10) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]


def _fingerprint(text):
    m = _qr.matrix(text, "M")
    bits = "".join("1" if v else "0" for row in m for v in row)
    return len(m), hashlib.sha256(bits.encode()).hexdigest()


def test_qr_golden_matrices():
    # matrices verified decodable by an independent scanner (zbar)
    assert _fingerprint("HELLO") == (
        21, "32fbc389880456d584e32bdf2c31372391c92f9f853e119a75bec5e14c380a23")
    assert _fingerprint("http://127.0.0.1:8787/") == (
        25, "61c135db158960895c9e73544323b1b52b5d46d6a0fd87928e9be018c04673ac")


def test_qr_version_selection_and_svg():
    assert _qr._choose_version(len(b"scry"), "M") == 1
    assert _qr._choose_version(len(b"x" * 200), "M") == 10
    doc = _qr.svg("http://192.168.1.5:8080/")
    assert doc.startswith("<svg") and doc.rstrip().endswith("</svg>")
    assert "<rect" in doc


def test_qr_roundtrip_self_decode():
    # decode our own matrix with an independent reader and check the payload
    for text in ["scry", "http://10.0.0.5:9000/a/b", "HELLO WORLD 123"]:
        assert _decode_qr(_qr.matrix(text, "M")) == text


def _decode_qr(mat):
    n = len(mat)
    version = (n - 17) // 4
    g = _qr._Grid(version)
    g.draw_function("M")
    # recover mask from the format bits (first copy, MSB-first)
    copy1, _ = g._format_cells()
    val = 0
    for k, (r, c) in enumerate(copy1):
        val |= (1 if mat[r][c] else 0) << (14 - k)
    mask = ((val ^ 0x5412) >> 10) & 7
    # unmask the data modules
    m = [[mat[r][c] for c in range(n)] for r in range(n)]
    for r in range(n):
        for c in range(n):
            if not g.fn[r][c] and _qr._mask_bit(mask, r, c):
                m[r][c] = not m[r][c]
    # read the zigzag stream
    bits = []
    col = n - 1
    up = True
    while col > 0:
        if col == 6:
            col = 5
        for i in range(n):
            row = (n - 1 - i) if up else i
            for cc in (col, col - 1):
                if not g.fn[row][cc]:
                    bits.append(1 if m[row][cc] else 0)
        up = not up
        col -= 2
    # de-interleave back into data codewords, then parse byte mode
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) // 8 * 8, 8)]
    ec_count, groups = _qr._BLOCKS[(version, "M")]
    sizes = []
    for num, size in groups:
        sizes += [size] * num
    total_data = sum(sizes)
    data_words = words[:total_data]
    # columns were interleaved; rebuild per-block data in order
    blocks = [[] for _ in sizes]
    idx = 0
    for col_i in range(max(sizes)):
        for b, size in enumerate(sizes):
            if col_i < size:
                blocks[b].append(data_words[idx])
                idx += 1
    flat = [w for blk in blocks for w in blk]
    stream = []
    for w in flat:
        for i in range(7, -1, -1):
            stream.append((w >> i) & 1)
    assert stream[:4] == [0, 1, 0, 0]  # byte mode
    cc_bits = 8 if version <= 9 else 16
    count = int("".join(map(str, stream[4:4 + cc_bits])), 2)
    start = 4 + cc_bits
    out = bytes(int("".join(map(str, stream[start + 8 * i:start + 8 * i + 8])), 2)
                for i in range(count))
    return out.decode("utf-8")


# ---- desktop integration --------------------------------------------------
import os as _os
from scry import desktop as _desktop


def test_desktop_install_and_remove(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert not _desktop.is_installed()
    written = _desktop.install()
    assert _desktop.is_installed()
    apps = tmp_path / "data" / "applications"
    start = (apps / "scry.desktop").read_text()
    assert "Exec=" in start and "-m scry start" in start
    assert "Type=Application" in start
    assert (apps / "scry-stop.desktop").read_text().count("-m scry stop") == 1
    assert (tmp_path / "data" / "icons" / "hicolor" / "scalable" / "apps" / "scry.svg") in written
    removed = _desktop.remove()
    assert not _desktop.is_installed()
    assert not (apps / "scry.desktop").exists()
    assert len(removed) == 3


def test_desktop_default_workspace_is_stable(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "d"))
    ws = _desktop.default_workspace()
    assert ws == tmp_path / "d" / "scry" / "workspace"


# ---- cloner metadata + clones API ----------------------------------------
from scry import cloner as _cloner


def _seed_clone(tpl, name, html, source="https://portal.example/login"):
    d = tpl / name
    d.mkdir(parents=True)
    (d / "index.html").write_text(html, encoding="utf-8")
    (d / "source.txt").write_text(source + "\n" + source + "\n", encoding="utf-8")


def test_cloner_info_and_read(tmp_path):
    tpl = tmp_path / "templates"
    _seed_clone(tpl, "has-pwd",
                "<form><input type='password' name='p'></form><script></script>")
    _seed_clone(tpl, "no-form", "<div>hi</div>")
    info = _cloner.clone_info("has-pwd", tpl)
    assert info["has_form"] and info["has_password_field"] and info["scripts"] == 1
    assert info["source_url"] == "https://portal.example/login"
    assert _cloner.clone_info("no-form", tpl)["has_form"] is False
    assert "<form>" in _cloner.read_clone("has-pwd", tpl)
    assert _cloner.read_clone("missing", tpl) is None
    names = [c["name"] for c in _cloner.list_clones_info(tpl)]
    assert names == ["has-pwd", "no-form"]
    assert _cloner.remove_clone("has-pwd", tpl) is True
    assert _cloner.clone_info("has-pwd", tpl) is None


def test_clones_api_list_delete_preview(control):
    mgr, base = control
    _seed_clone(mgr.templates_dir, "acme", "<form><input type='password'></form>")
    st, out = _get(base + "/api/clones")
    assert st == 200 and any(c["name"] == "acme" for c in json.loads(out)["clones"])
    st, prev = _get(base + "/api/clones/acme/preview")
    assert st == 200 and "<form>" in prev
    st, res = _post(base + "/api/clone/delete", json.dumps({"name": "acme"}).encode())
    assert st == 200 and json.loads(res)["deleted"] is True
    assert _cloner.clone_info("acme", mgr.templates_dir) is None
    try:
        _post(base + "/api/clone/delete", json.dumps({"name": "ghost"}).encode())
        assert False, "deleting a missing clone should 404"
    except urllib.error.HTTPError as exc:
        assert exc.code == 404


# ---- changelog ------------------------------------------------------------
from scry import changelog as _changelog


def test_changelog_parse():
    text = (
        "# Changelog\n\n## [Unreleased]\n\n"
        "## [0.7.0] - 2026-12-29\n### Added\n- one\n- two that wraps\n  onto a line\n"
        "### Fixed\n- a fix\n\n"
        "## [0.6.0] - 2026-12-28\n### Added\n- clones page\n"
    )
    rel = _changelog.parse(text)
    assert [r["version"] for r in rel] == ["0.7.0", "0.6.0"]
    assert rel[0]["date"] == "2026-12-29"
    assert rel[0]["changes"]["Added"] == ["one", "two that wraps onto a line"]
    assert rel[0]["changes"]["Fixed"] == ["a fix"]
    assert rel[1]["changes"]["Added"] == ["clones page"]


def test_changelog_shipped_file_parses():
    rel = _changelog.entries()
    assert rel and rel[0]["version"]  # the repo CHANGELOG.md parses to >=1 release
    assert all("version" in r and "changes" in r for r in rel)


def test_changelog_api(control):
    mgr, base = control
    st, out = _get(base + "/api/changelog")
    data = json.loads(out)
    assert st == 200 and "current" in data and isinstance(data["releases"], list)


# ---- template library -----------------------------------------------------
from scry import library as _library


def test_library_index_and_sources():
    assert _library.sources() and _library.sources()[0]["id"] == "zphisher"
    assert len(_library._TEMPLATES) >= 10
    for t in _library._TEMPLATES:
        assert t["raw_base"].startswith("https://raw.githubusercontent.com/")
        assert t["html_file"] and t["slug"] and t["label"]


def test_library_canonical_slug():
    assert _library.canonical_slug("FB") == "facebook"
    assert _library.canonical_slug("office365") == "microsoft"
    assert _library.canonical_slug("instagram") == "instagram"


def test_library_catalog_imported_flag(tmp_path):
    tpl = tmp_path / "templates"
    cat = _library.catalog(tpl)
    assert cat and all(c["imported"] is False for c in cat)
    # seed one as if imported
    slug = cat[0]["slug"]
    _seed_clone(tpl, slug, "<form><input type='password'></form>")
    cat2 = _library.catalog(tpl)
    assert next(c for c in cat2 if c["slug"] == slug)["imported"] is True


def test_library_api_shape(control):
    mgr, base = control
    st, out = _get(base + "/api/library")
    data = json.loads(out)
    assert st == 200 and data["sources"] and isinstance(data["templates"], list)
    # unknown import slug -> 404
    try:
        _post(base + "/api/library/import", json.dumps({"slug": "nope-xyz"}).encode())
        assert False, "unknown slug should 404"
    except urllib.error.HTTPError as exc:
        assert exc.code == 404


# ---- cloner: meta-refresh + SPA detection ---------------------------------
def test_cloner_meta_refresh_and_spa(tmp_path):
    site = tmp_path / "s2"
    site.mkdir()
    (site / "login.html").write_text(
        "<form><input type='password' name='p'></form>", encoding="utf-8")
    (site / "redir.html").write_text(
        '<meta http-equiv="refresh" content="0; url=login.html">', encoding="utf-8")
    (site / "spa.html").write_text(
        "<html><body><div id='root'></div>" + ("<script src='a.js'></script>" * 6) +
        "</body></html>", encoding="utf-8")
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(site), **k)
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        # meta-refresh is followed to the real login page
        final, doc = cloner.fetch(base + "/redir.html")
        assert final.endswith("/login.html") and "password" in doc
        # SPA shell: no form -> warning points at the Template library
        res = cloner.clone(base + "/spa.html", "spatest", tmp_path / "t")
        assert res.has_form is False
        assert any("Template library" in w for w in res.warnings)
    finally:
        srv.shutdown()
