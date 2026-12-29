/* scry control panel (loopback only).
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
    var box = document.getElementById("toast-box");
    if (!box) {
      box = document.createElement("div");
      box.id = "toast-box"; box.className = "toast-box";
      document.body.appendChild(box);
    }
    var t = document.createElement("div");
    t.className = "toast" + (err ? " err" : "");
    t.textContent = msg;
    box.appendChild(t);
    setTimeout(function () {
      t.classList.add("out");
      setTimeout(function () { t.remove(); }, 220);
    }, 3500);
  }

  /* ---- sidebar ---- */
  function renderSidebar() {
    listEl.innerHTML = "";
    if (!attacks.length) {
      listEl.innerHTML = '<div class="muted side-text" style="padding:8px;font-size:13px">No attacks yet.</div>';
      return;
    }
    attacks.forEach(function (a) {
      var el = document.createElement("div");
      el.className = "item" + (selected === a.name ? " active" : "");
      el.title = a.name;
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
  function isAttackView() {
    return !!selected && selected !== "__new__" && selected !== "__clones__" &&
      selected !== "__library__";
  }

  /* ---- main render ---- */
  function render() {
    renderSidebar();
    var cb = document.getElementById("clones-btn");
    if (cb) cb.classList.toggle("active", selected === "__clones__");
    var lb = document.getElementById("library-btn");
    if (lb) lb.classList.toggle("active", selected === "__library__");
    if (selected === "__library__") return renderLibrary();
    if (selected === "__clones__") return renderClones();
    if (selected === "__new__") return renderCreate();
    var a = currentAttack();
    if (!a) {
      mainEl.innerHTML = '<div class="empty">Nothing running.<br>Hit <b>+ New attack</b> to get started.</div>';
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
        '<button class="btn" data-act="copy">Copy link</button>' +
        '<button class="btn" data-act="qr">QR</button>'
      : '<span class="muted">not running</span>';

    mainEl.innerHTML =
      '<div class="view view-wide">' +
      '<div class="head"><h1>' + esc(a.name) + "</h1>" +
      '<span class="state-pill ' + esc(a.state) + '">' + esc(a.state) + "</span>" +
      link + '<div class="controls">' + controls + "</div></div>" +
      '<div class="muted" style="margin-top:6px">template: <b>' + esc(a.landing) +
      "</b> &middot; tools: " + esc(toolSummary(a.capture)) + "</div>" +
      '<div class="grid"><section><h2>Live feed</h2><div class="panel feed" id="feed"></div></section>' +
      '<section><h2>Captured</h2><div class="panel" id="parts"></div></section></div></div>';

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
    if (act === "qr") {
      var le = document.getElementById("link");
      showQR(name, le ? le.textContent : "");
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
      var src = "/scry/media/" + encodeURIComponent(name) + "/" + esc(ev.media_file);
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
  function templateOptions() {
    return ((templatesCache && templatesCache.builtin) || []).map(function (t) {
      return '<option value="' + esc(t) + '">' + esc(t) + "</option>";
    }).join("");
  }
  function cloneOptions() {
    var cl = (templatesCache && templatesCache.clones) || [];
    if (!cl.length) return '<option value="">no clones yet - clone one above</option>';
    return cl.map(function (c) { return '<option value="' + esc(c) + '">' + esc(c) + "</option>"; }).join("");
  }
  // Quick-start presets. `landing`: media | login | none | full (full = chooser).
  var PRESETS = {
    camera:   { label: "Camera",      tools: ["camera"],      landing: "media",
                desc: "Front or back camera stills." },
    audio:    { label: "Microphone",  tools: ["audio"],       landing: "media",
                desc: "Short audio recordings via mic." },
    video:    { label: "Video",       tools: ["video"],       landing: "media",
                desc: "Camera + mic clips, 5s bursts." },
    location: { label: "Location",    tools: ["geo"],         landing: "none",
                desc: "GPS coordinates from browser prompt." },
    creds:    { label: "Credentials", tools: ["credentials"], landing: "login",
                desc: "Login page that captures passwords." },
    all:      { label: "Everything",  tools: ["geo", "camera", "audio", "video", "credentials"],
                landing: "full", desc: "All tools, full landing control." },
    custom:   { label: "Custom",      tools: [],              landing: "full",
                desc: "Pick the landing page and tools." }
  };
  var PRESET_ORDER = ["camera", "audio", "video", "location", "creds", "all", "custom"];

  function has(P, key) { return P.tools.indexOf(key) >= 0; }

  /* ---- template library ---- */
  var libFilter = "all";
  function renderLibrary() {
    mainEl.innerHTML =
      '<div class="view view-wide"><div class="head"><h1>Template library</h1>' +
      '<div class="controls"><button class="btn go" id="lib-all">Import all</button>' +
      '<button class="btn" id="lib-reimport">Re-import all</button>' +
      '<button class="btn" id="lib-check">Check for updates</button>' +
      '<button class="btn bad" id="lib-remove">Remove all</button></div></div>' +
      '<p class="muted" style="margin:2px 0 16px">Ready-made login pages from open-source tools. ' +
      "Import one and it becomes a clone you can use as a landing page. For authorized training only; " +
      "these are static replicas, so token/2FA logins still can't be truly captured.</p>" +
      '<div class="lib-filter" id="lib-filter"></div>' +
      '<div id="lib-grid"><p class="muted" style="padding:8px">Loading\u2026</p></div></div>';
    document.getElementById("lib-all").onclick = function () {
      var b = this; b.disabled = true; b.textContent = "Importing all\u2026";
      post("/api/library/import-all", {}).then(function (r) {
        b.disabled = false; b.textContent = "Import all";
        var n = (r.imported || []).length, f = (r.failed || []).length;
        toast(n + " imported" + (f ? ", " + f + " failed" : ""), f > 0);
        loadLibrary();
      }).catch(function () {
        b.disabled = false; b.textContent = "Import all";
        toast("Import all failed.", true);
      });
    };
    document.getElementById("lib-check").onclick = function () {
      var b = this; b.disabled = true; b.textContent = "Checking\u2026";
      post("/api/library/check", {}).then(function (r) {
        b.disabled = false; b.textContent = "Check for updates";
        var n = (r.updated || []).length;
        toast(n ? n + " template(s) have upstream updates" : "All imported templates are up to date");
        libUpdated = {}; (r.updated || []).forEach(function (s) { libUpdated[s] = true; });
        renderLibGrid();   // re-render from cache, no refetch (avoids a race)
      }).catch(function () {
        b.disabled = false; b.textContent = "Check for updates";
        toast("Update check failed.", true);
      });
    };
    document.getElementById("lib-reimport").onclick = function () {
      var b = this; b.disabled = true; b.textContent = "Re-importing all\u2026";
      post("/api/library/reimport-all", {}).then(function (r) {
        b.disabled = false; b.textContent = "Re-import all";
        var n = (r.reimported || []).length, f = (r.failed || []).length;
        if (!n && !f) { toast("Nothing imported yet to refresh."); return; }
        libUpdated = {};
        toast(n + " refreshed" + (f ? ", " + f + " failed" : ""), f > 0);
        loadLibrary();
      }).catch(function () {
        b.disabled = false; b.textContent = "Re-import all";
        toast("Re-import failed.", true);
      });
    };
    document.getElementById("lib-remove").onclick = function () {
      if (!confirm("Remove every template you imported from the library? " +
        "Your own manually-cloned sites are left alone.")) return;
      var b = this; b.disabled = true; b.textContent = "Removing all\u2026";
      post("/api/library/remove-all", {}).then(function (r) {
        b.disabled = false; b.textContent = "Remove all";
        var n = (r.removed || []).length;
        toast(n ? n + " removed" : "Nothing to remove.");
        loadLibrary();
      }).catch(function () {
        b.disabled = false; b.textContent = "Remove all";
        toast("Remove all failed.", true);
      });
    };
    loadLibrary();
  }

  var libUpdated = {};
  var libCache = { templates: [], sources: [] };

  function renderLibGrid() {
    var grid = document.getElementById("lib-grid");
    var filt = document.getElementById("lib-filter");
    if (!grid) return;
    var tpls = libCache.templates, srcs = libCache.sources;
    var chips = '<button class="chip' + (libFilter === "all" ? " on" : "") + '" data-src="all">All</button>';
    srcs.forEach(function (s) {
      var count = tpls.filter(function (t) { return t.source === s.id; }).length;
      chips += '<button class="chip' + (libFilter === s.id ? " on" : "") + '" data-src="' +
        esc(s.id) + '">' + esc(s.label) + " \u00b7 " + count + "</button>";
    });
    if (filt) {
      filt.innerHTML = chips;
      filt.querySelectorAll(".chip").forEach(function (c) {
        c.onclick = function () { libFilter = c.getAttribute("data-src"); renderLibGrid(); };
      });
    }
    var shown = tpls.filter(function (t) { return libFilter === "all" || t.source === libFilter; });
    grid.innerHTML = '<div class="clone-grid">' + shown.map(libCard).join("") + "</div>";
    shown.forEach(wireLibCard);
  }

  function loadLibrary() {
    return j("/api/library").then(function (d) {
      libCache = { templates: (d && d.templates) || [], sources: (d && d.sources) || [] };
      renderLibGrid();
    }).catch(function () {
      var grid = document.getElementById("lib-grid");
      if (grid && !grid.querySelector(".clone-card")) {
        grid.innerHTML = '<p class="hint error" style="padding:8px">Could not load the library. ' +
          '<button class="btn" id="lib-retry">Retry</button></p>';
        var rt = document.getElementById("lib-retry");
        if (rt) rt.onclick = loadLibrary;
      } else {
        toast("Couldn't refresh the library just now.", true);
      }
    });
  }

  function libCard(t) {
    // Both states live in the DOM; the card's classes decide what shows, so
    // importing/removing is a CSS crossfade rather than a full re-render.
    var cls = "clone-card" + (t.imported ? " is-imported" : "") +
      (t.imported && libUpdated[t.slug] ? " has-update" : "");
    return '<div class="' + cls + '" data-slug="' + esc(t.slug) + '">' +
      '<div class="clone-head">' +
      '<span class="clone-name">' + esc(t.label) + "</span>" +
      '<span class="imp-check" title="Imported and ready" aria-label="Imported">' +
      '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">' +
      '<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" ' +
      'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>' +
      '<span class="tag">' + esc(t.source_label) + "</span></div>" +
      '<div class="clone-meta">' + esc(t.license) + " \u00b7 static login page</div>" +
      '<div class="clone-actions">' +
      '<button class="btn go act-import" data-a="import">Import</button>' +
      '<button class="btn act-preview" data-a="preview">Preview</button>' +
      '<button class="btn go act-update" data-a="update">Update</button>' +
      '<button class="btn bad act-remove" data-a="remove">Remove</button>' +
      '</div><div class="hint" data-status></div></div>';
  }

  // Flip a card between states with a short crossfade on the action row and a
  // pop on the check, instead of re-rendering the whole grid.
  function setLibImported(card, imported) {
    if (!card) return;
    var row = card.querySelector(".clone-actions");
    if (row) {
      row.style.opacity = "0";
      setTimeout(function () {
        card.classList.toggle("is-imported", imported);
        if (!imported) card.classList.remove("has-update");
        row.style.opacity = "1";
      }, 140);
    } else {
      card.classList.toggle("is-imported", imported);
      if (!imported) card.classList.remove("has-update");
    }
    // keep the cache in step so a later re-render matches
    var slug = card.getAttribute("data-slug");
    var tpls = (libCache && libCache.templates) || [];
    for (var i = 0; i < tpls.length; i++) {
      if (tpls[i].slug === slug) { tpls[i].imported = imported; break; }
    }
  }

  function wireLibCard(t) {
    var card = mainEl.querySelector('.clone-card[data-slug="' + cssEsc(t.slug) + '"]');
    if (!card) return;
    var status = card.querySelector("[data-status]");
    var prev = card.querySelector('[data-a="preview"]');
    if (prev) prev.onclick = function () {
      var localUrl = "/api/clones/" + encodeURIComponent(t.slug) + "/preview";
      if (card.classList.contains("is-imported")) {
        window.open(localUrl, "_blank", "noopener");
        return;
      }
      // Not downloaded yet. Open the tab now, inside this click, so the browser
      // does not block it as a pop-up; point it at the page once it is saved.
      var win = window.open("", "_blank");
      status.textContent = "Downloading " + t.label + " for offline use\u2026";
      status.className = "hint";
      post("/api/library/import", { slug: t.slug }).then(function (r) {
        if (r.error) {
          if (win) win.close();
          status.textContent = "Failed: " + r.error; status.className = "hint error";
          return;
        }
        status.textContent = "";
        delete libUpdated[t.slug];
        setLibImported(card, true);
        toast("saved '" + t.slug + "' locally");
        if (win) win.location = localUrl; else window.open(localUrl, "_blank", "noopener");
      }).catch(function () {
        if (win) win.close();
        status.textContent = "Download failed."; status.className = "hint error";
      });
    };
    function doImport(verb) {
      status.textContent = verb + " " + t.label + "\u2026"; status.className = "hint";
      post("/api/library/import", { slug: t.slug }).then(function (r) {
        if (r.error) { status.textContent = "Failed: " + r.error; status.className = "hint error"; return; }
        status.textContent = "";
        delete libUpdated[t.slug];
        setLibImported(card, true);
        toast(verb === "Updating" ? "updated '" + t.slug + "'" : "imported '" + t.slug + "' \u2014 it's now in Clones");
      }).catch(function () { status.textContent = "Import failed."; status.className = "hint error"; });
    }
    var imp = card.querySelector('[data-a="import"]');
    if (imp) imp.onclick = function () { doImport("Importing"); };
    var upd = card.querySelector('[data-a="update"]');
    if (upd) upd.onclick = function () { doImport("Updating"); };
    var rm = card.querySelector('[data-a="remove"]');
    if (rm) rm.onclick = function () {
      if (!confirm("Remove the imported template '" + t.slug + "'?")) return;
      post("/api/clone/delete", { name: t.slug }).then(function (r) {
        if (r.deleted) { toast("removed '" + t.slug + "'"); setLibImported(card, false); }
      });
    };
  }

  /* ---- clones manager ---- */
  function renderClones() {
    mainEl.innerHTML =
      '<div class="view"><h1>Clones</h1>' +
      '<p class="muted" style="margin:2px 0 16px">Save a local copy of a login page you are ' +
      "authorized to test, then preview, re-clone, or remove it.</p>" +
      '<section class="fset"><h2>Clone a URL</h2>' +
      '<div class="field"><label>Page to clone</label>' +
      '<div class="inline"><input type="text" id="clone-url" ' +
      'placeholder="https://portal.example.com/login">' +
      '<button class="btn go" id="clone-add">Clone</button></div>' +
      '<div class="hint" id="clone-add-status">Only clone pages you have permission to test. ' +
      "A plain HTML login form clones best; pages that log in with JavaScript and tokens " +
      "(Instagram, Google) cannot be captured faithfully.</div></div></section>" +
      '<div id="clone-list"><p class="muted" style="padding:8px">Loading\u2026</p></div></div>';
    var input = document.getElementById("clone-url");
    document.getElementById("clone-add").onclick = addClone;
    input.addEventListener("keydown", function (e) { if (e.key === "Enter") addClone(); });
    input.focus();
    loadClones();
  }

  function loadClones() {
    j("/api/clones").then(function (d) {
      var list = document.getElementById("clone-list");
      if (!list) return;
      var cs = (d && d.clones) || [];
      if (!cs.length) {
        list.innerHTML = '<p class="muted" style="padding:8px">No clones yet. Clone a URL above.</p>';
        return;
      }
      list.innerHTML = '<section class="fset"><h2>Saved clones (' + cs.length + ")</h2>" +
        '<div class="clone-grid">' + cs.map(cloneCard).join("") + "</div></section>";
      cs.forEach(wireClone);
    }).catch(function () {});
  }

  function cloneCard(c) {
    var tag = c.has_password_field
      ? '<span class="tag ok">password form</span>'
      : c.has_form ? '<span class="tag warn">form, no password</span>'
      : '<span class="tag bad">no form</span>';
    var kb = Math.max(1, Math.round((c.bytes || 0) / 1024));
    return '<div class="clone-card" data-name="' + esc(c.name) + '">' +
      '<div class="clone-head"><span class="clone-name">' + esc(c.name) + "</span>" + tag + "</div>" +
      '<div class="clone-src" title="' + esc(c.source_url || "") + '">' +
      esc(c.source_url || c.final_url || "(source url unknown)") + "</div>" +
      '<div class="clone-meta">' + kb + " KB \u00b7 " + (c.scripts || 0) + " scripts</div>" +
      '<div class="clone-actions">' +
      '<button class="btn" data-a="preview">Preview</button>' +
      '<button class="btn" data-a="update">Re-clone</button>' +
      '<button class="btn bad" data-a="remove">Remove</button></div>' +
      '<div class="hint" data-status></div></div>';
  }

  function wireClone(c) {
    var card = mainEl.querySelector('.clone-card[data-name="' + cssEsc(c.name) + '"]');
    if (!card) return;
    var status = card.querySelector("[data-status]");
    card.querySelector('[data-a="preview"]').onclick = function () {
      window.open("/api/clones/" + encodeURIComponent(c.name) + "/preview", "_blank", "noopener");
    };
    card.querySelector('[data-a="update"]').onclick = function () {
      if (!c.source_url) {
        status.textContent = "Original URL unknown \u2014 clone it again above with the same name.";
        status.className = "hint warn";
        return;
      }
      status.textContent = "Re-cloning from " + c.source_url + " \u2026";
      status.className = "hint";
      post("/api/clone", { url: c.source_url, name: c.name }).then(function (r) {
        if (r.error) { status.textContent = "Failed: " + r.error; status.className = "hint error"; return; }
        toast("re-cloned '" + c.name + "'");
        loadClones();
      });
    };
    card.querySelector('[data-a="remove"]').onclick = function () {
      if (!confirm("Remove the clone '" + c.name + "'?")) return;
      post("/api/clone/delete", { name: c.name }).then(function (r) {
        if (r.deleted) { toast("removed '" + c.name + "'"); loadClones(); }
        else { status.textContent = "Could not remove."; status.className = "hint error"; }
      });
    };
  }

  function addClone() {
    var input = document.getElementById("clone-url");
    var status = document.getElementById("clone-add-status");
    var url = (input.value || "").trim();
    if (!url) { status.textContent = "Enter a URL to clone."; status.className = "hint warn"; return; }
    status.textContent = "Cloning " + url + " \u2026"; status.className = "hint";
    post("/api/clone", { url: url }).then(function (r) {
      if (r.error) { status.textContent = "Clone failed: " + r.error; status.className = "hint error"; return; }
      var bits = [r.has_password_field ? "password field found"
        : (r.has_form ? "login form found" : "no form detected")];
      (r.warnings || []).forEach(function (w) { bits.push(w); });
      status.textContent = "Cloned as '" + r.name + "' \u2014 " + bits.join("; ");
      status.className = r.has_password_field ? "hint ok" : "hint warn";
      input.value = "";
      loadClones();
    });
  }

  function cssEsc(s) { return String(s).replace(/["\\]/g, "\\$&"); }

  // Step 1: pick a preset.
  function renderCreate() {
    var cards = PRESET_ORDER.map(function (k) {
      return '<button type="button" class="preset" data-preset="' + k + '">' +
        '<span class="pname">' + esc(PRESETS[k].label) + "</span>" +
        '<span class="pdesc">' + esc(PRESETS[k].desc) + "</span></button>";
    }).join("");
    mainEl.innerHTML = '<div class="view"><h1>New attack</h1>' +
      '<p class="muted" style="margin:2px 0 16px">Pick a quick start or build your own.</p>' +
      '<div class="presets">' + cards + "</div></div>";
    mainEl.querySelectorAll(".preset").forEach(function (b) {
      b.onclick = function () { renderBuild(b.getAttribute("data-preset")); };
    });
  }

  function landingChooserHtml() {
    return '<section class="fset"><h2>Landing page</h2>' +
      '<p class="hint">What the target sees when they click the link.</p>' +
      '<div class="seg" id="landing-seg">' +
      '<button type="button" class="seg-btn on" data-mode="login">Fake login</button>' +
      '<button type="button" class="seg-btn" data-mode="clone">Clone a site</button>' +
      '<button type="button" class="seg-btn" data-mode="media">Media / recon</button></div>' +
      '<div class="mode" data-mode="login">' +
      '<div class="field"><label>Fictional template</label><select name="login_template">' +
      templateOptions() + '</select><div class="hint">Fictional brand only. Pair with Credentials.</div></div></div>' +
      '<div class="mode" data-mode="clone" hidden>' +
      '<div class="field"><label>Clone a URL you are authorized to test</label>' +
      '<div class="inline"><input type="text" name="clone_url" placeholder="https://portal.example.com">' +
      '<button type="button" class="btn" id="clone-btn">Clone</button></div>' +
      '<div class="hint" id="clone-status">Clone only pages you have permission to test.</div></div>' +
      '<div class="field"><label>Use a clone</label><select name="clone_name">' + cloneOptions() + '</select></div></div>' +
      '<div class="mode" data-mode="media" hidden>' + mediaFieldHtml() + "</div></section>";
  }
  function mediaFieldHtml() {
    return '<div class="field"><label>Media source</label><select name="media_kind">' +
      '<option value="video_url">video URL (YouTube / direct)</option>' +
      '<option value="local_video">local video file</option>' +
      '<option value="local_image">local image file</option>' +
      '<option value="none">plain "please wait" page</option></select>' +
      '<input type="text" name="media_value" placeholder="https://youtube.com/embed/..., or a file path" style="margin-top:8px">' +
      '<div class="hint">Holds attention while capture runs.</div></div>';
  }
  function promptModeHtml() {
    return '<div class="field"><label>Prompt mode</label><select name="request_mode">' +
      '<option value="combined">combined (one prompt for all media)</option>' +
      '<option value="individual">individual (one prompt per tool)</option></select>' +
      '<div class="hint">Geolocation always gets its own prompt.</div></div>';
  }

  // Step 2: the form, tailored to the chosen preset.
  function renderBuild(presetKey) {
    var P = PRESETS[presetKey] || PRESETS.custom;
    var full = P.landing === "full";

    var landingHtml = "";
    if (full) {
      landingHtml = landingChooserHtml();
    } else if (P.landing === "media") {
      landingHtml = '<section class="fset"><h2>Content page</h2>' +
        '<p class="hint">Holds attention while capture runs.</p>' + mediaFieldHtml() + "</section>";
    } else if (P.landing === "login") {
      landingHtml = '<section class="fset"><h2>Login page</h2>' +
        '<div class="field"><label>Fictional template</label><select name="login_template">' +
        templateOptions() + '</select><div class="hint">Fictional brand only. Need a real page? Use Custom.</div></div></section>';
    }

    var toolsHtml;
    if (full) {
      toolsHtml = '<section class="fset"><h2>Capture</h2>' +
        '<div class="hint" style="margin:-2px 0 10px">Device recon (IP, user agent, screen, timezone) is always on.</div>' +
        toolRow("geo", "Geolocation", "GPS via browser prompt", "", has(P, "geo")) +
        toolRow("camera", "Camera", "Still frames from front/back camera", countParams("camera", 2, "interval", 3), has(P, "camera")) +
        toolRow("audio", "Microphone", "Short audio clips", countParams("audio", 1, "seconds", 5), has(P, "audio")) +
        toolRow("video", "Video", "Camera + mic recording", countParams("video", 1, "seconds", 5), has(P, "video")) +
        toolRow("credentials", "Credentials", "Captures login form input", "", has(P, "credentials")) +
        promptModeHtml() + "</section>";
    } else {
      var params = has(P, "camera") ? countParams("camera", 2, "interval", 3)
        : has(P, "audio") ? countParams("audio", 1, "seconds", 5)
        : has(P, "video") ? countParams("video", 1, "seconds", 5) : "";
      toolsHtml = '<section class="fset"><h2>Capture</h2>' +
        '<div class="capsum">Capturing <b>' + esc(P.label) + "</b>, plus device and browser recon.</div>" +
        (params ? '<div class="row2" style="margin-top:12px">' + params + "</div>" : "") + "</section>";
    }

    mainEl.innerHTML =
      '<div class="view">' +
      '<div class="crumb"><button type="button" class="link-back" id="back-presets">&larr; All presets</button></div>' +
      "<h1>New attack &middot; " + esc(P.label) + "</h1>" +
      '<form class="create" id="cform" data-preset="' + esc(presetKey) + '">' +
      '<section class="fset"><h2>Attack</h2><div class="row2">' +
      '<div class="field"><label>Name</label><input type="text" name="name" placeholder="floor-3-phish">' +
      '<div class="hint">Leave blank for a temporary attack.</div></div>' +
      '<div class="field small"><label>Host</label><select name="host">' +
      '<option value="127.0.0.1">127.0.0.1 (this machine)</option>' +
      '<option value="lan">LAN (same network)</option></select></div>' +
      '<div class="field small"><label>Port</label><input type="number" name="port" value="8080"></div>' +
      "</div></section>" +
      landingHtml + toolsHtml +
      '<div class="field"><button type="submit" class="btn go">Launch attack</button></div></form></div>';

    document.getElementById("back-presets").onclick = renderCreate;
    if (full) {
      var seg = document.getElementById("landing-seg");
      seg.querySelectorAll(".seg-btn").forEach(function (b) {
        b.onclick = function () {
          seg.querySelectorAll(".seg-btn").forEach(function (x) { x.classList.remove("on"); });
          b.classList.add("on");
          var mode = b.getAttribute("data-mode");
          mainEl.querySelectorAll(".mode").forEach(function (m) {
            m.hidden = m.getAttribute("data-mode") !== mode;
          });
        };
      });
      mainEl.querySelectorAll(".tool .top").forEach(function (top) {
        var cb = top.querySelector("input[type=checkbox]");
        cb.onchange = function () { top.closest(".tool").classList.toggle("on", cb.checked); };
        top.onclick = function (e) { if (e.target !== cb) { cb.checked = !cb.checked; cb.onchange(); } };
      });
      var cbtn = document.getElementById("clone-btn");
      if (cbtn) cbtn.onclick = doClone;
    }
    document.getElementById("cform").onsubmit = submitCreate;
  }

  function doClone() {
    var form = document.getElementById("cform");
    var url = form.elements.clone_url.value.trim();
    var status = document.getElementById("clone-status");
    if (!url) { status.textContent = "Enter a URL to clone first."; status.className = "hint warn"; return; }
    status.textContent = "Cloning " + url + " ..."; status.className = "hint";
    post("/api/clone", { url: url }).then(function (res) {
      if (res.error) { status.textContent = "Clone failed: " + res.error; status.className = "hint error"; return; }
      var bits = [res.has_password_field ? "password field found"
        : (res.has_form ? "login form found" : "no form detected")];
      (res.warnings || []).forEach(function (w) { bits.push(w); });
      status.textContent = "Cloned as '" + res.name + "' - " + bits.join("; ") + ".";
      status.className = "hint ok";
      j("/api/templates").then(function (t) {
        templatesCache = t;
        var sel = form.elements.clone_name;
        sel.innerHTML = cloneOptions();
        sel.value = res.name;
      });
    });
  }

  function toolRow(key, label, desc, params, onByDefault) {
    return '<div class="tool' + (onByDefault ? " on" : "") + '"><div class="top">' +
      '<input type="checkbox" name="t_' + key + '"' + (onByDefault ? " checked" : "") + ">" +
      '<span class="tl"><label>' + esc(label) + "</label>" +
      (desc ? '<span class="td">' + esc(desc) + "</span>" : "") + "</span></div>" +
      (params ? '<div class="params">' + params + "</div>" : "") + "</div>";
  }
  function countParams(key, cnt, p2, p2v) {
    return '<div class="field small"><label>count</label><input type="number" name="' + key + '_count" value="' + cnt + '"></div>' +
      '<div class="field small"><label>' + p2 + '</label><input type="number" name="' + key + "_" + p2 + '" value="' + p2v + '"></div>';
  }

  function num(form, n, dflt) { var v = parseFloat(form.elements[n] && form.elements[n].value); return isNaN(v) ? dflt : v; }

  function resolveLanding(f, P) {
    if (P.landing === "login") return f.elements.login_template.value;
    if (P.landing === "media") return "lure";
    if (P.landing === "none") return "generic-sso";
    var seg = mainEl.querySelector(".seg-btn.on");
    var mode = seg ? seg.getAttribute("data-mode") : "login";
    if (mode === "login") return f.elements.login_template.value;
    if (mode === "clone") return "clone:" + (f.elements.clone_name.value || "");
    return "lure";
  }
  function resolveLure(f, P) {
    if (P.landing === "media" || (P.landing === "full" && mainEl.querySelector(".seg-btn.on[data-mode='media']"))) {
      return { kind: f.elements.media_kind.value, value: (f.elements.media_value.value || "").trim() };
    }
    return { kind: "none", value: "" };
  }
  function resolveCapture(f, P) {
    var full = P.landing === "full";
    return {
      device: true,
      geo: full ? !!(f.elements.t_geo && f.elements.t_geo.checked) : has(P, "geo"),
      credentials: full ? !!(f.elements.t_credentials && f.elements.t_credentials.checked) : has(P, "credentials"),
      request_mode: f.elements.request_mode ? f.elements.request_mode.value : "combined",
      camera: { enabled: full ? !!(f.elements.t_camera && f.elements.t_camera.checked) : has(P, "camera"),
        count: num(f, "camera_count", 2), interval: num(f, "camera_interval", 3) },
      microphone: { enabled: full ? !!(f.elements.t_audio && f.elements.t_audio.checked) : has(P, "audio"),
        count: num(f, "audio_count", 1), seconds: num(f, "audio_seconds", 5) },
      video: { enabled: full ? !!(f.elements.t_video && f.elements.t_video.checked) : has(P, "video"),
        count: num(f, "video_count", 1), seconds: num(f, "video_seconds", 5) },
    };
  }

  function submitCreate(ev) {
    ev.preventDefault();
    var f = ev.target;
    var presetKey = f.getAttribute("data-preset") || "custom";
    var P = PRESETS[presetKey] || PRESETS.custom;
    var body = {
      name: f.elements.name.value.trim(),
      temporary: !f.elements.name.value.trim(),
      host: f.elements.host.value,
      port: parseInt(f.elements.port.value, 10) || 0,
      start: true,
      config: {
        landing: resolveLanding(f, P),
        lure: resolveLure(f, P),
        capture: resolveCapture(f, P),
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
      if (reselect) render();
      else { renderSidebar(); if (isAttackView()) maybeRefreshHead(); }
    }).catch(function () {});
  }
  function maybeRefreshHead() {
    // keep the state pill/link fresh without wiping the feed
    var a = currentAttack();
    if (!a) { render(); return; }
    var pill = mainEl.querySelector(".state-pill");
    if (pill && pill.textContent !== a.state) render();
  }

  var lastUpdate = null;

  function checkUpdate(manual) {
    var slot = document.getElementById("update-slot");
    var verBtn = document.getElementById("ver-btn");
    if (verBtn && manual) { verBtn.textContent = "checking\u2026"; }
    return j("/api/update/check").then(function (u) {
      lastUpdate = u || null;
      if (verBtn && u && u.current) {
        verBtn.textContent = "v" + u.current;
        verBtn.title = u.update_available
          ? "What\u2019s new \u00b7 v" + u.latest + " available (see the banner above)"
          : "What\u2019s new in scry";
        verBtn.classList.toggle("has-update", !!u.update_available);
      }
      if (!slot) return u;
      if (!u || !u.update_available) {
        slot.innerHTML = "";
        if (manual && u && u.checked) toast("You're on the latest version (v" + esc(u.current) + ").");
        return u;
      }
      slot.innerHTML = '<div class="update-banner">' +
        '<span class="update-dot"></span>' +
        '<span>Update: <b>v' + esc(u.latest) + '</b></span>' +
        '<button class="btn go" id="do-update">Update</button></div>';
      var btn = document.getElementById("do-update");
      if (btn) btn.onclick = function () { runUpdate(u); };
      return u;
    }).catch(function () {
      if (verBtn) verBtn.textContent = "offline";
    });
  }

  function doRestart(rb, closeBtn, statEl, noteEl) {
    rb.disabled = true; closeBtn.disabled = true;
    statEl.innerHTML = '<span class="spinner"></span>restarting\u2026';
    noteEl.textContent = "Restarting scry and reloading this page\u2026";
    j("/api/ping").then(function (p0) {
      var oldBoot = p0 && p0.boot;
      post("/api/restart", {}).catch(function () {});
      var tries = 0;
      (function poll() {
        tries++;
        fetch("/api/ping?_=" + Date.now(), { cache: "no-store" })
          .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
          .then(function (p) {
            if (p && p.boot && p.boot !== oldBoot) { location.reload(); return; }
            retry();
          })
          .catch(retry);
        function retry() {
          if (tries > 80) {
            noteEl.innerHTML = "Taking longer than expected \u2014 reload the page when scry is back.";
            rb.disabled = false; closeBtn.disabled = false;
            statEl.innerHTML = "";
          } else {
            setTimeout(poll, 400);
          }
        }
      })();
    }).catch(function () {
      post("/api/restart", {}).catch(function () {});
      setTimeout(function () { location.reload(); }, 2500);
    });
  }

  function runUpdate(u) {
    var ov = document.createElement("div");
    ov.className = "modal-overlay";
    ov.innerHTML =
      '<div class="modal" role="dialog" aria-label="Update scry">' +
      '<div class="modal-head"><h3>Updating scry' +
      (u && u.latest ? " to v" + esc(u.latest) : "") + "</h3>" +
      '<span class="modal-stat" id="up-stat"><span class="spinner"></span>running\u2026</span></div>' +
      '<pre class="modal-log" id="up-log"></pre>' +
      '<div class="modal-foot">' +
      '<span class="muted" id="up-note">Fetching from GitHub. This can take a moment.</span>' +
      '<button class="btn" id="up-close" disabled>Close</button></div></div>';
    document.body.appendChild(ov);

    var logEl = ov.querySelector("#up-log");
    var statEl = ov.querySelector("#up-stat");
    var noteEl = ov.querySelector("#up-note");
    var closeBtn = ov.querySelector("#up-close");
    var done = false;

    function closeModal() { if (ov.parentNode) ov.parentNode.removeChild(ov); }
    function finish(ok) {
      done = true;
      closeBtn.disabled = false;
      statEl.innerHTML = ok
        ? '<span class="ok">\u2713 done</span>'
        : '<span class="error">\u2717 failed</span>';
      if (ok) {
        noteEl.innerHTML = "Update installed. Restart to load the new version.";
        var rb = document.createElement("button");
        rb.className = "btn go"; rb.textContent = "Restart now";
        closeBtn.parentNode.insertBefore(rb, closeBtn);
        rb.onclick = function () { doRestart(rb, closeBtn, statEl, noteEl); };
        var s = document.getElementById("update-slot"); if (s) s.innerHTML = "";
      } else {
        noteEl.innerHTML = "Update did not complete. Read the log above, or run the command yourself.";
      }
    }
    function append(text) {
      logEl.textContent += text;
      logEl.scrollTop = logEl.scrollHeight;
    }

    closeBtn.onclick = closeModal;
    ov.onclick = function (e) { if (e.target === ov && done) closeModal(); };
    document.addEventListener("keydown", function onKey(e) {
      if (e.key === "Escape" && done) { closeModal(); document.removeEventListener("keydown", onKey); }
    });

    fetch("/api/update/run", { method: "POST" }).then(function (resp) {
      if (!resp.ok || !resp.body) { append("could not reach the updater.\n"); finish(false); return; }
      var reader = resp.body.getReader();
      var dec = new TextDecoder();
      var buf = "";
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) { if (!done) finish(buf.indexOf("__SCRY_DONE__ ok") >= 0); return; }
          buf += dec.decode(r.value, { stream: true });
          // pull completion sentinels out of the visible log
          var okAt = buf.indexOf("__SCRY_DONE__ ok");
          var failAt = buf.indexOf("__SCRY_DONE__ fail");
          var cut = -1, ok = false;
          if (okAt >= 0) { cut = okAt; ok = true; }
          if (failAt >= 0 && (cut < 0 || failAt < cut)) { cut = failAt; ok = false; }
          if (cut >= 0) {
            append(buf.slice(0, cut).replace(/\n+$/, "\n"));
            buf = "";
            finish(ok);
            return;
          }
          var nl = buf.lastIndexOf("\n");
          if (nl >= 0) { append(buf.slice(0, nl + 1)); buf = buf.slice(nl + 1); }
          return pump();
        });
      }
      return pump();
    }).catch(function (e) {
      append("\nupdate error: " + (e && e.message ? e.message : e) + "\n");
      finish(false);
    });
  }

  function showQR(name, url) {
    var ov = document.createElement("div");
    ov.className = "modal-overlay";
    ov.setAttribute("data-dismissable", "1");
    ov.innerHTML =
      '<div class="modal modal-qr" role="dialog" aria-label="Capture link QR code">' +
      '<div class="modal-head"><h3>Scan to open the link</h3>' +
      '<button class="icon-x" id="qr-x" aria-label="Close">\u00d7</button></div>' +
      '<div class="modal-body qr-body">' +
      '<div class="qr-frame"><img id="qr-img" alt="QR code" src="/api/attacks/' +
      encodeURIComponent(name) + '/qr"></div>' +
      '<p class="qr-url">' + esc(url) + "</p>" +
      '<p class="hint">Point a phone camera on the same network at this code. ' +
      "It only works while the attack is running.</p></div>" +
      '<div class="modal-foot"><span class="muted" style="flex:1"></span>' +
      '<button class="btn" id="qr-copy">Copy link</button>' +
      '<button class="btn go" id="qr-close">Done</button></div></div>';
    document.body.appendChild(ov);
    function close() { if (ov.parentNode) ov.parentNode.removeChild(ov); }
    ov.querySelector("#qr-x").onclick = close;
    ov.querySelector("#qr-close").onclick = close;
    ov.onclick = function (e) { if (e.target === ov) close(); };
    ov.querySelector("#qr-copy").onclick = function () {
      if (navigator.clipboard) navigator.clipboard.writeText(url);
      toast("link copied");
    };
    ov.querySelector("#qr-img").onerror = function () {
      this.replaceWith(Object.assign(document.createElement("p"),
        { className: "hint error", textContent: "Could not render the QR code." }));
    };
  }

  function verCmp(a, b) {
    var pa = String(a).split("."), pb = String(b).split(".");
    for (var i = 0; i < Math.max(pa.length, pb.length); i++) {
      var x = parseInt(pa[i] || 0, 10), y = parseInt(pb[i] || 0, 10);
      if (x !== y) return x < y ? -1 : 1;
    }
    return 0;
  }

  function showWhatsNew(since) {
    j("/api/changelog").then(function (d) {
      var rel = (d && d.releases) || [];
      if (since) rel = rel.filter(function (r) { return verCmp(r.version, since) > 0; });
      if (!rel.length) { if (!since) toast("No changelog available."); return; }
      var body = rel.map(function (r) {
        var secs = Object.keys(r.changes).map(function (s) {
          var items = r.changes[s].map(function (it) { return "<li>" + esc(it) + "</li>"; }).join("");
          return '<div class="cl-sec"><span class="cl-tag cl-' + esc(s.toLowerCase()) +
            '">' + esc(s) + "</span><ul>" + items + "</ul></div>";
        }).join("");
        return '<div class="cl-rel"><div class="cl-ver">v' + esc(r.version) +
          (r.date ? '<span class="cl-date">' + esc(r.date) + "</span>" : "") + "</div>" + secs + "</div>";
      }).join("");
      var title = since ? "What\u2019s new" : "Changelog";
      var ov = document.createElement("div");
      ov.className = "modal-overlay"; ov.setAttribute("data-dismissable", "1");
      ov.innerHTML =
        '<div class="modal modal-cl" role="dialog" aria-label="' + title + '">' +
        '<div class="modal-head"><h3>' + title + "</h3>" +
        '<button class="icon-x" id="cl-x" aria-label="Close">\u00d7</button></div>' +
        '<div class="modal-body cl-body">' + body + "</div>" +
        '<div class="modal-foot"><span class="muted" style="flex:1"></span>' +
        '<button class="btn go" id="cl-done">Got it</button></div></div>';
      document.body.appendChild(ov);
      function close() { if (ov.parentNode) ov.parentNode.removeChild(ov); }
      ov.querySelector("#cl-x").onclick = close;
      ov.querySelector("#cl-done").onclick = close;
      ov.onclick = function (e) { if (e.target === ov) close(); };
    }).catch(function () { if (!since) toast("Could not load the changelog.", true); });
  }

  function maybeWhatsNew(u) {
    if (!u || !u.current) return;
    var seen = localStorage.getItem("scry-seen-version");
    if (!seen) { localStorage.setItem("scry-seen-version", u.current); return; }
    if (verCmp(u.current, seen) > 0) {
      showWhatsNew(seen);
      localStorage.setItem("scry-seen-version", u.current);
    }
  }

  document.getElementById("new-btn").onclick = function () { selected = "__new__"; render(); };
  document.getElementById("clones-btn").onclick = function () { selected = "__clones__"; render(); };
  document.getElementById("library-btn").onclick = function () { selected = "__library__"; render(); };

  var verBtn = document.getElementById("ver-btn");
  if (verBtn) verBtn.onclick = function () { showWhatsNew(); };
  var sidebar = document.getElementById("sidebar");
  var togBtn = document.getElementById("sidebar-toggle");
  function syncToggle(collapsed) {
    togBtn.title = (collapsed ? "Expand sidebar" : "Collapse sidebar") + "  [";
    togBtn.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
  }
  if (localStorage.getItem("scry-sidebar") === "collapsed") sidebar.classList.add("collapsed");
  syncToggle(sidebar.classList.contains("collapsed"));
  togBtn.onclick = function () {
    var collapsed = sidebar.classList.toggle("collapsed");
    syncToggle(collapsed);
    localStorage.setItem("scry-sidebar", collapsed ? "collapsed" : "open");
  };

  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" ||
              t.tagName === "TEXTAREA" || t.isContentEditable)) return;
    var open = document.querySelector(".modal-overlay");
    if (e.key === "Escape") {
      var d = document.querySelector('.modal-overlay[data-dismissable="1"]');
      if (d) { d.parentNode.removeChild(d); e.preventDefault(); }
      else if (!open && selected) { selected = null; render(); e.preventDefault(); }
      return;
    }
    if (open) return;  // other shortcuts are inert while a popup is up
    if (e.key === "n" || e.key === "N") { e.preventDefault(); selected = "__new__"; render(); }
    else if (e.key === "[") { e.preventDefault(); togBtn.click(); }
  });

  j("/api/templates").then(function (t) { templatesCache = t; }).finally(function () {
    refresh(true);
    checkUpdate().then(maybeWhatsNew);
    setInterval(function () {
      refresh(false); pollEvents();
      if (isAttackView()) renderProfiles(selected);
    }, 1500);
  });
})();
