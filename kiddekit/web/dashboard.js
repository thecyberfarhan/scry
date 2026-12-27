/* kiddekit control panel (loopback only).
 * Create/start/pause/resume/stop attacks and watch captures live.
 * It only ever shows what a capture server actually recorded. */
(function () {
  "use strict";

  var listEl = document.getElementById("attack-list");
  var mainEl = document.getElementById("main");
  var selected = null;       // attack name, or "__new__", or null
  var cursors = {};          // name -> last event seq
  var feedState = {};        // name -> { participants:{}, order:[] }
  var attacks = [];
  var templatesCache = null;

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function j(url) { return fetch(url).then(function (r) { return r.json(); }); }
  function post(url, body) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}) }).then(function (r) { return r.json(); });
  }
  function toast(msg, err) {
    var t = document.createElement("div");
    t.className = "toast" + (err ? " err" : "");
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 3500);
  }

  /* ---- sidebar ---- */
  function renderSidebar() {
    listEl.innerHTML = "";
    if (!attacks.length) {
      listEl.innerHTML = '<div class="muted" style="padding:8px;font-size:13px">No attacks yet.</div>';
      return;
    }
    attacks.forEach(function (a) {
      var el = document.createElement("div");
      el.className = "item" + (selected === a.name ? " active" : "");
      el.innerHTML = '<span class="dot ' + esc(a.state) + '"></span>' +
        '<span class="nm">' + esc(a.name) + (a.temporary ? " ·tmp" : "") + "</span>" +
        '<span class="ct">' + a.participants + "p / " + a.credentials + "c</span>";
      el.onclick = function () { selected = a.name; render(); };
      listEl.appendChild(el);
    });
  }

  function currentAttack() {
    return attacks.filter(function (a) { return a.name === selected; })[0];
  }

  /* ---- main render ---- */
  function render() {
    renderSidebar();
    if (selected === "__new__") return renderCreate();
    var a = currentAttack();
    if (!a) {
      mainEl.innerHTML = '<div class="empty">No attack open. Pick one from the list, or start a new attack.</div>';
      return;
    }
    renderDetail(a);
  }

  function renderDetail(a) {
    var running = a.state === "running", paused = a.state === "paused";
    var controls = "";
    if (a.state === "stopped") controls += '<button class="btn go" data-act="start">Start</button>';
    if (running) controls += '<button class="btn warn" data-act="pause">Pause</button>';
    if (paused) controls += '<button class="btn go" data-act="resume">Resume</button>';
    if (running || paused) controls += '<button class="btn" data-act="stop">Stop</button>';
    controls += '<button class="btn reset" data-act="reset">Reset</button>';
    controls += '<button class="btn" data-act="report">Report</button>';
    controls += '<button class="btn bad" data-act="delete">Delete</button>';

    var link = a.landing_url
      ? '<span class="link-chip" id="link">' + esc(a.landing_url) + "</span>" +
        '<button class="btn" data-act="copy">Copy link</button>'
      : '<span class="muted">not running</span>';

    mainEl.innerHTML =
      '<div class="head"><h1>' + esc(a.name) + "</h1>" +
      '<span class="state-pill ' + esc(a.state) + '">' + esc(a.state) + "</span>" +
      link + '<div class="controls">' + controls + "</div></div>" +
      '<div class="muted" style="margin-top:6px">template: <b>' + esc(a.landing) +
      "</b> &middot; tools: " + esc(toolSummary(a.capture)) + "</div>" +
      '<div class="grid"><section><h2>Live feed</h2><div class="panel feed" id="feed"></div></section>' +
      '<section><h2>Captured</h2><div class="panel" id="parts"></div></section></div>';

    mainEl.querySelectorAll("[data-act]").forEach(function (b) {
      b.onclick = function () { doAction(a.name, b.getAttribute("data-act")); };
    });
    // reset view state and reload events for this attack
    cursors[a.name] = 0;
    feedState[a.name] = { participants: {}, order: [] };
    document.getElementById("feed").innerHTML = "";
    delete lastProfiles[a.name];
    pollEvents(true);
    renderProfiles(a.name);
  }

  function toolSummary(c) {
    if (!c) return "";
    var b = [];
    if (c.device) b.push("device");
    if (c.geo) b.push("geo");
    if (c.camera && c.camera.enabled) b.push("camera x" + c.camera.count);
    if (c.microphone && c.microphone.enabled) b.push("audio x" + c.microphone.count);
    if (c.video && c.video.enabled) b.push("video x" + c.video.count);
    if (c.credentials) b.push("creds");
    return b.join(", ");
  }

  function doAction(name, act) {
    if (act === "copy") {
      var el = document.getElementById("link");
      if (el) navigator.clipboard && navigator.clipboard.writeText(el.textContent);
      toast("link copied");
      return;
    }
    if (act === "report") {
      j("/api/attacks/" + encodeURIComponent(name) + "/report").then(function () {
        toast("report written to the attack folder (md / json / html)");
      });
      return;
    }
    if (act === "reset") {
      if (!confirm("Clear all captures for '" + name + "'? The attack and its config stay.")) return;
      post("/api/attacks/" + encodeURIComponent(name) + "/reset", {}).then(function (res) {
        if (res.error) return toast(res.error, true);
        cursors[name] = 0;
        feedState[name] = { participants: {}, order: [] };
        var f = document.getElementById("feed"); if (f) f.innerHTML = "";
        var p = document.getElementById("parts"); if (p) p.innerHTML = '<span class="muted">No captures yet.</span>';
        delete lastProfiles[name];
        refresh(true);
        toast("captures cleared");
      });
      return;
    }
    if (act === "delete" && !confirm("Delete attack '" + name + "' and its captures?")) return;
    post("/api/attacks/" + encodeURIComponent(name) + "/" + act, {}).then(function (res) {
      if (res.error) return toast(res.error, true);
      if (act === "delete") { selected = null; }
      refresh(true);
    });
  }

  /* ---- live events ---- */
  function pollEvents(force) {
    var a = currentAttack();
    if (!a || selected === "__new__") return;
    var name = a.name;
    j("/api/attacks/" + encodeURIComponent(name) + "/events?since=" + (cursors[name] || 0))
      .then(function (data) {
        (data.events || []).forEach(function (ev) { ingest(name, ev); });
        if (data.last) cursors[name] = data.last;
      }).catch(function () {});
  }

  function ingest(name, ev) {
    var feed = document.getElementById("feed");
    if (feed) {
      feed.insertAdjacentHTML("beforeend", feedLine(ev));
      feed.scrollTop = feed.scrollHeight;
    }
  }

  function feedLine(ev) {
    var cls = { ok: "ok", denied: "warn", unavailable: "unavailable", error: "error" }[ev.status] || "";
    var ts = esc((ev.ts.split("T")[1] || "").slice(0, 8));
    var rowCls = "row" + (ev.kind === "credentials" ? " cred" : "");
    return '<div class="' + rowCls + '"><span class="ts">' + ts + "</span>" +
      '<span class="chip chip-' + esc(ev.kind) + '">' + esc(ev.kind) + "</span>" +
      '<span class="sid">' + esc(ev.sid.slice(0, 8)) + "</span>" +
      '<span class="txt ' + cls + '">' + describe(ev) + "</span></div>";
  }

  function describe(ev) {
    var d = ev.data || {};
    switch (ev.kind) {
      case "connect": return "connected " + esc(d.href || "");
      case "device": return "device " + esc(d.platform || "?") + " | tz=" + esc(d.timezone || "?");
      case "geo": return ev.status === "ok"
        ? "geo captured" + (d.accuracy_m != null ? " (\u00b1" + esc(d.accuracy_m) + "m)" : "")
        : "geo " + esc(ev.status) + " " + esc(d.reason || "");
      case "permission": return "prompt " + esc(d.feature) + " -> " + esc(d.status);
      case "camera": case "audio": case "video":
        return ev.status === "ok" ? ev.kind + " saved " + esc(ev.media_file)
          : ev.kind + " " + esc(ev.status) + " " + esc(d.reason || "");
      case "credentials":
        var f = d.fields || {};
        return "creds " + esc(Object.keys(f).map(function (k) { return k + "=" + f[k]; }).join(" "));
      default: return esc(ev.kind) + " " + esc(ev.status);
    }
  }

  var lastProfiles = {};   // name -> JSON string, to avoid re-render flicker
  function renderProfiles(name) {
    if (!name) return;
    j("/api/attacks/" + encodeURIComponent(name) + "/profiles").then(function (data) {
      if (selected !== name) return;
      var box = document.getElementById("parts");
      if (!box) return;
      var profs = (data && data.profiles) || [];
      var sig = JSON.stringify(profs);
      if (lastProfiles[name] === sig) return;   // nothing changed, keep toggle state
      lastProfiles[name] = sig;
      if (!profs.length) { box.innerHTML = '<span class="muted">No captures yet.</span>'; return; }
      box.innerHTML = profs.map(function (p) { return profileCard(name, p); }).join("");
      box.querySelectorAll(".rawtog").forEach(function (b) {
        b.onclick = function () {
          var pre = b.nextElementSibling;
          var open = pre.style.display !== "none";
          pre.style.display = open ? "none" : "block";
          b.textContent = open ? "show raw" : "hide raw";
        };
      });
    }).catch(function () {});
  }

  function nv(name, ver) { return name ? esc(name) + (ver ? " " + esc(ver) : "") : ""; }
  function ipScope(o) {
    return o && o.scope && o.scope !== "unknown" ? ' <span class="muted">(' + esc(o.scope) + ")</span>" : "";
  }
  function geoText(g) {
    if (!g) return "";
    if (g.status !== "ok")
      return '<span class="muted">' + esc(g.status) + (g.reason ? " (" + esc(g.reason) + ")" : "") + "</span>";
    var label = g.place_label ? esc(g.place_label) : "view location";
    var t = g.map_url
      ? '<a href="' + esc(g.map_url) + '" target="_blank" rel="noopener">' + label + "</a>"
      : label;
    if (g.accuracy_m != null) t += ' <span class="muted">(\u00b1' + esc(g.accuracy_m) + "m fix)</span>";
    return t;
  }
  function credsText(list) {
    if (!list || !list.length) return "";
    return '<span class="creds-inline">' + list.map(function (f) {
      return esc(Object.keys(f).map(function (k) { return k + "=" + f[k]; }).join("  "));
    }).join("<br>") + "</span>";
  }
  function mediaBlock(name, events) {
    var html = "";
    (events || []).forEach(function (ev) {
      if (!ev.media_file) return;
      var src = "/pslip/media/" + encodeURIComponent(name) + "/" + esc(ev.media_file);
      var label = esc(ev.kind);
      var inner;
      if (ev.kind === "camera") inner = '<img src="' + src + '" alt="' + label + ' capture">';
      else if (ev.kind === "audio") inner = '<audio controls src="' + src + '"></audio>';
      else if (ev.kind === "video") inner = '<video controls src="' + src + '"></video>';
      else return;
      html += '<figure class="shot">' + inner + "<figcaption>" + label + "</figcaption></figure>";
    });
    return html ? '<div class="shots">' + html + "</div>" : "";
  }
  function profileCard(name, p) {
    var e = p.enriched || {};
    var cpuram = (e.cpu_cores != null ? e.cpu_cores + " cores" : "") +
      (e.memory_gb != null ? (e.cpu_cores != null ? " / " : "") + e.memory_gb + " GB" : "");
    var publicVal = p.origin_ip
      ? esc(p.origin_ip) + ipScope(e.origin_ip) + ' <span class="muted">(via proxy)</span>'
      : (e.ip_note ? '<span class="muted">' + esc(e.ip_note) + "</span>" : "");
    var rows = [
      ["Connection IP", esc(p.ip || "unavailable") + ipScope(e.ip)],
      ["Public IP", publicVal],
      ["Browser", nv(e.browser, e.browser_version)],
      ["OS", nv(e.os, e.os_version)],
      ["Device", esc(e.device_type || "")],
      ["Platform", esc(e.platform || "")],
      ["Timezone", esc(e.timezone || "")],
      ["Languages", esc((e.languages || []).join(", "))],
      ["CPU / RAM", esc(cpuram)],
      ["Screen", esc(e.screen || "")],
      ["Network", esc(e.connection || "")],
      ["Geo", geoText(p.geo)],
      ["Creds", credsText(p.credentials)],
    ];
    var kv = rows.filter(function (r) { return r[1]; }).map(function (r) {
      return '<span class="k">' + r[0] + "</span><span>" + r[1] + "</span>";
    }).join("");
    var raw = esc(JSON.stringify(p.events, null, 2));
    return '<div class="part"><h3>target <code>' + esc(p.sid.slice(0, 8)) + "</code>" +
      (e.summary ? '<span class="dossum">' + esc(e.summary) + "</span>" : "") + "</h3>" +
      '<div class="kv">' + kv + "</div>" +
      mediaBlock(name, p.events) +
      '<button class="rawtog">show raw</button><pre class="raw" style="display:none">' + raw + "</pre></div>";
  }

  /* ---- create form ---- */
  function renderCreate() {
    var opts = "";
    if (templatesCache) {
      templatesCache.builtin.forEach(function (t) { opts += '<option value="' + esc(t) + '">' + esc(t) + "</option>"; });
      templatesCache.clones.forEach(function (c) { opts += '<option value="clone:' + esc(c) + '">clone: ' + esc(c) + "</option>"; });
    }
    opts += '<option value="lure">lure (media/recon page)</option>';
    mainEl.innerHTML =
      '<h1>New attack</h1><form class="create" id="cform">' +
      '<div class="row2"><div class="field"><label>Name (blank = temporary)</label>' +
      '<input type="text" name="name" placeholder="e.g. floor-3-phish"></div>' +
      '<div class="field small"><label>Host</label><select name="host">' +
      '<option value="127.0.0.1">127.0.0.1 (this machine)</option><option value="lan">LAN</option></select></div>' +
      '<div class="field small"><label>Port</label><input type="number" name="port" value="8080"></div></div>' +
      '<div class="field"><label>Landing page</label><select name="landing">' + opts + "</select></div>" +
      '<div class="field"><label>Lure (optional, for media capture)</label>' +
      '<select name="lure_kind"><option value="none">none</option><option value="video_url">video URL (YouTube/direct)</option>' +
      '<option value="local_video">local video</option><option value="local_image">local image</option>' +
      '<option value="local_page">local page</option></select>' +
      '<input type="text" name="lure_value" placeholder="URL or path" style="margin-top:8px"></div>' +
      '<h2>Tools</h2>' +
      toolBlock("geo", "Geolocation", "") +
      toolBlock("camera", "Camera frames", countParams("camera", 2, "interval", 3)) +
      toolBlock("audio", "Microphone clips", countParams("audio", 1, "seconds", 5)) +
      toolBlock("video", "Video bursts", countParams("video", 1, "seconds", 5)) +
      toolBlock("credentials", "Credentials (login form)", "", true) +
      '<div class="field"><label>Prompt mode</label><select name="request_mode">' +
      '<option value="combined">combined (one prompt for all media)</option>' +
      '<option value="individual">individual (one prompt per tool)</option></select>' +
      '<div class="hint">Geolocation is always its own browser prompt; it cannot be merged with camera/mic.</div></div>' +
      '<div class="field"><button type="submit" class="btn go">Launch attack</button></div></form>';

    mainEl.querySelectorAll(".tool .top input[type=checkbox]").forEach(function (cb) {
      cb.onchange = function () { cb.closest(".tool").classList.toggle("on", cb.checked); };
    });
    document.getElementById("cform").onsubmit = submitCreate;
  }

  function toolBlock(key, label, params, onByDefault) {
    return '<div class="tool' + (onByDefault ? " on" : "") + '"><div class="top">' +
      '<input type="checkbox" name="t_' + key + '"' + (onByDefault ? " checked" : "") + ">" +
      "<label>" + esc(label) + "</label></div>" +
      (params ? '<div class="params">' + params + "</div>" : "") + "</div>";
  }
  function countParams(key, cnt, p2, p2v) {
    return '<div class="field small"><label>count</label><input type="number" name="' + key + '_count" value="' + cnt + '"></div>' +
      '<div class="field small"><label>' + p2 + '</label><input type="number" name="' + key + "_" + p2 + '" value="' + p2v + '"></div>';
  }

  function num(form, n, dflt) { var v = parseFloat(form.elements[n] && form.elements[n].value); return isNaN(v) ? dflt : v; }

  function submitCreate(ev) {
    ev.preventDefault();
    var f = ev.target;
    var body = {
      name: f.elements.name.value.trim(),
      temporary: !f.elements.name.value.trim(),
      host: f.elements.host.value,
      port: parseInt(f.elements.port.value, 10) || 0,
      start: true,
      config: {
        landing: f.elements.landing.value,
        lure: { kind: f.elements.lure_kind.value, value: f.elements.lure_value.value.trim() },
        capture: {
          device: true,
          geo: f.elements.t_geo.checked,
          credentials: f.elements.t_credentials.checked,
          request_mode: f.elements.request_mode.value,
          camera: { enabled: f.elements.t_camera.checked, count: num(f, "camera_count", 1), interval: num(f, "camera_interval", 3) },
          microphone: { enabled: f.elements.t_audio.checked, count: num(f, "audio_count", 1), seconds: num(f, "audio_seconds", 5) },
          video: { enabled: f.elements.t_video.checked, count: num(f, "video_count", 1), seconds: num(f, "video_seconds", 5) },
        },
      },
    };
    post("/api/attacks", body).then(function (res) {
      if (res.error) return toast(res.error, true);
      selected = res.name;
      refresh(true);
      toast("attack launched at " + (res.landing_url || ""));
    });
  }

  /* ---- loop ---- */
  function refresh(reselect) {
    return j("/api/attacks").then(function (data) {
      attacks = data.attacks || [];
      if (reselect) render(); else { renderSidebar(); if (selected && selected !== "__new__") maybeRefreshHead(); }
    }).catch(function () {});
  }
  function maybeRefreshHead() {
    // keep the state pill/link fresh without wiping the feed
    var a = currentAttack();
    if (!a) { render(); return; }
    var pill = mainEl.querySelector(".state-pill");
    if (pill && pill.textContent !== a.state) render();
  }

  function checkUpdate() {
    j("/api/update/check").then(function (u) {
      if (!u || !u.update_available) return;
      var pop = document.createElement("div");
      pop.className = "update-pop";
      pop.innerHTML = "<span>Update available: <b>v" + esc(u.latest) +
        "</b> &middot; you have v" + esc(u.current) + "</span>" +
        '<button class="btn go" id="do-update">Update now</button>' +
        '<span class="x" id="close-update" title="dismiss">&times;</span>';
      document.body.appendChild(pop);
      document.getElementById("close-update").onclick = function () { pop.remove(); };
      document.getElementById("do-update").onclick = function () {
        post("/api/update/apply", {}).then(function (r) {
          toast(r.message || (r.ok ? "updated" : "update failed"), !r.ok);
          if (r.ok) { pop.remove(); if (r.restart_needed) toast("restart kiddekit to load the update"); }
        });
      };
    }).catch(function () {});
  }

  document.getElementById("new-btn").onclick = function () { selected = "__new__"; render(); };

  j("/api/templates").then(function (t) { templatesCache = t; }).finally(function () {
    refresh(true);
    checkUpdate();
    setInterval(function () {
      refresh(false); pollEvents();
      if (selected && selected !== "__new__") renderProfiles(selected);
    }, 1500);
  });
})();
