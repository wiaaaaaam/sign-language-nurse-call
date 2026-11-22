/* Nurse Call: polls the page's JSON endpoint and renders the live parts of each screen.
   Markup mirrors the Jinja macros in templates/components.html. */
(function () {
  "use strict";

  var body = document.body;
  var page = body.dataset.page;
  var POLL_MS = parseInt(body.dataset.poll, 10) || 2000;
  var $ = function (id) { return document.getElementById(id); };

  // ------------------------------------------------------------ helpers
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function icon(name, cls) {
    return '<svg class="icon ' + (cls || "") + '" aria-hidden="true" focusable="false"><use href="#i-' + name + '"/></svg>';
  }
  function badge(label, tone, iconName, size) {
    var sm = size === "sm" ? " badge--sm" : "";
    // Done/seen badges: light green with a solid green round tick, like the alert marks.
    if (iconName === "check") {
      return '<span class="badge badge--success' + sm + '"><span class="notice__mark notice__mark--sm notice__mark--ok" aria-hidden="true">' +
        icon("check") + "</span>" + esc(label) + "</span>";
    }
    // Information badges (grey): the same round mark, in grey, with the icon inside.
    if (iconName && tone === "neutral") {
      return '<span class="badge badge--neutral' + sm + '"><span class="notice__mark notice__mark--sm notice__mark--info" aria-hidden="true">' +
        icon(iconName) + "</span>" + esc(label) + "</span>";
    }
    // Alert badges (red/amber) use the round "!" mark instead of a bell.
    if (iconName === "bell-ring" && (tone === "danger" || tone === "warning")) {
      return '<span class="badge badge--' + tone + sm + '"><span class="notice__mark notice__mark--sm" aria-hidden="true">!</span>' + esc(label) + "</span>";
    }
    return '<span class="badge badge--' + tone + sm + '">' + (iconName ? icon(iconName) : "") + esc(label) + "</span>";
  }
  function pad(n) { return String(n).padStart(2, "0"); }
  function waitStr(sec) {
    sec = Math.max(0, Math.floor(sec));
    if (sec >= 3600) return Math.floor(sec / 3600) + "h " + pad(Math.floor(sec % 3600 / 60)) + "m";   // never "1607m"
    return Math.floor(sec / 60) + "m " + pad(sec % 60) + "s";
  }
  // Status marks: a filled circle with a white tick or "!", the same on every nurse screen.
  function mark(kind) {
    if (kind === "ok") return '<span class="mark mark--ok" aria-hidden="true">' + icon("check") + "</span>";
    if (kind === "unknown") return '<span class="mark mark--unknown" aria-hidden="true"></span>';
    return '<span class="mark mark--' + kind + '" aria-hidden="true">!</span>';
  }
  function statusText(kind, label) { return '<span class="status-text">' + mark(kind) + esc(label) + "</span>"; }
  function setNavCount(n) {
    var el = $("navWaiting");
    if (!el) return;
    el.hidden = !n;
    setText(el, n ? String(n) : "");
  }
  function clockStr(sec) { var d = new Date(sec * 1000); return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()) + ":" + pad(d.getUTCSeconds()); }
  function setText(el, text) { if (el && el.textContent !== text) el.textContent = text; }

  // ------------------------------------------------------------ motion
  // Motion explains state changes only. Nothing animates on first paint (body gets .motion-ready after it),
  // and reduced motion keeps fades and colour changes but drops movement.
  var EASE = "cubic-bezier(.16, 1, .3, 1)";
  var reduceQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  function motionOn() { return body.classList.contains("motion-ready") && !!Element.prototype.animate; }
  function still() { return reduceQuery.matches; }

  // Re-renders a list, then animates rows by identity: survivors glide from their old position (FLIP),
  // rows that changed kind crossfade into their new style, and new rows are handed to onEnter.
  function flip(container, mutate, onEnter) {
    var before = {};
    if (motionOn()) {
      Array.prototype.forEach.call(container.querySelectorAll("[data-key]"), function (el) {
        before[el.dataset.key] = { top: el.getBoundingClientRect().top, kind: el.dataset.kind, bg: getComputedStyle(el).backgroundColor };
      });
    }
    mutate();
    if (!motionOn()) return;
    var hadRows = Object.keys(before).length > 0;
    Array.prototype.forEach.call(container.querySelectorAll("[data-key]"), function (el) {
      var prev = before[el.dataset.key];
      if (!prev) { if (hadRows && onEnter) onEnter(el); return; }
      var dy = prev.top - el.getBoundingClientRect().top;
      if (Math.abs(dy) > 1 && !still()) {
        el.animate([{ transform: "translateY(" + dy + "px)" }, { transform: "none" }], { duration: 520, easing: EASE });
      }
      if (prev.kind !== el.dataset.kind) {
        el.animate([{ backgroundColor: prev.bg, opacity: 0.6 }, { backgroundColor: getComputedStyle(el).backgroundColor, opacity: 1 }], { duration: 600, easing: EASE });
      }
    });
  }
  function enterRow(el) {
    el.animate(still()
      ? [{ opacity: 0 }, { opacity: 1 }]
      : [{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { duration: 520, easing: EASE });
  }
  // A number that changed nudges once, so the eye catches the new value.
  function nudge(el) {
    if (!motionOn()) return;
    el.animate(still()
      ? [{ opacity: 0.35 }, { opacity: 1 }]
      : [{ opacity: 0.35, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: EASE });
  }
  function setNumber(el, text) {
    if (el.textContent === text) return;
    var changed = el.textContent !== "" && el.textContent !== "—";
    el.textContent = text;
    if (changed) nudge(el);
  }

  // Server time = this computer's clock + an offset learned from each refresh. The offset is measured
  // against the middle of the request (half the round trip), and small differences are eased in rather
  // than jumped to, so the clock never stutters, repeats or skips a second when new data arrives.
  var serverNow = 0, clockOffset = null, requestStarted = 0;
  function now() { return Date.now() / 1000 + (clockOffset || 0); }
  function syncClock(serverSeconds, sentAt) {
    var arrived = Date.now();
    var mid = sentAt ? (sentAt + arrived) / 2 : arrived;
    var sample = serverSeconds - mid / 1000;
    if (clockOffset === null || Math.abs(sample - clockOffset) > 2) clockOffset = sample;   // first reading, or the clock really changed
    else clockOffset += (sample - clockOffset) * 0.2;                                     // network jitter: ease in
    serverNow = serverSeconds;
  }

  // ------------------------------------------------------------ polling
  var data = null, apiUrl = body.dataset.api, timer = null, inflight = false;
  // Station screens say plainly when the data is missing or out of date, instead of showing a calm but false "no requests"
  var dataNotice = $("dataNotice");
  var renderUnavailable = function () {};
  // After 3 failed refreshes in a row
  var onSystemDown = function () {};
  var failures = 0;
  function setDataState(kind) {
    failures = kind ? failures + 1 : 0;
    if (failures >= 3) onSystemDown();
    body.classList.toggle("is-stale", kind === "lost");
    // No answer from the system (e.g. it was shut down): nothing can be confirmed online any more.
    if (kind && data && data.components) {
      renderHeader({ components: data.components.map(function (c) { return { label: c.label, online: false }; }) });
    }
    if (!dataNotice) return;
    if (!kind) { dataNotice.hidden = true; dataNotice.dataset.kind = ""; return; }
    if (dataNotice.dataset.kind === kind) return;
    dataNotice.dataset.kind = kind;
    var title = kind === "lost" ? "Connection Lost" : "Live Data Unavailable";
    var text = kind === "lost"
      ? "The nurse call system isn't responding (it may have been closed). Last update " + clockStr(serverNow) + ". Retrying every few seconds."
      : "The dashboard can't read the nurse call database right now. Retrying every few seconds.";
    dataNotice.className = "notice notice--warning";
    dataNotice.innerHTML = '<span class="notice__mark" aria-hidden="true">!</span><div><div class="notice__title">' + title + '</div><div class="notice__body">' + text + "</div></div>";
    dataNotice.hidden = false;
    if (kind === "unavailable") renderUnavailable();
  }

  // Wide tables scroll sideways on narrow screens; only then are they keyboard stops.
  function syncScrollStops() {
    Array.prototype.forEach.call(document.querySelectorAll(".table-scroll"), function (el) {
      if (el.scrollWidth > el.clientWidth + 1) { el.tabIndex = 0; el.setAttribute("role", "region"); }
      else { el.removeAttribute("tabindex"); el.removeAttribute("role"); }
    });
  }
  window.addEventListener("resize", syncScrollStops);

  function accept(payload) {
    data = payload;
    syncClock(payload.now_s, requestStarted);
    render();
    tick();
    syncScrollStops();
    if (!body.classList.contains("motion-ready")) {
      requestAnimationFrame(function () { requestAnimationFrame(function () { body.classList.add("motion-ready"); }); });
    }
  }

  function poll() {
    if (!apiUrl || inflight) return;
    inflight = true;
    requestStarted = Date.now();
    fetch(apiUrl, { headers: { Accept: "application/json" }, cache: "no-store" })
      .then(function (r) {
        // Signed out : go to the sign-in page, then come back here.
        if (r.status === 401) {
          window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname + window.location.search);
          throw new Error("Sign-in required");
        }
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok) throw new Error(j.error || "Server error " + r.status);
          return j;
        });
      })
      .then(function (j) { accept(j); setDataState(null); })
      .catch(function (e) {
        setDataState(data ? "lost" : "unavailable");
        if (window.console) console.warn("Nurse Call refresh failed:", e.message);
      })
      .finally(function () { inflight = false; });
  }

  function start() {
    syncClock(Date.now() / 1000 - new Date().getTimezoneOffset() * 60, 0);
    var initial = $("initial");
    if (initial) {
      try { accept(JSON.parse(initial.textContent)); } catch (e) { /* fall through to first poll */ }
    }
    if (!initial) poll();
    timer = setInterval(poll, POLL_MS);
    // Tick just after each new second begins (not on a loose 1 s interval, which drifts and skips seconds).
    (function every() {
      if (!data) tickClock();
      tick();
      setTimeout(every, 1000 - (now() * 1000) % 1000 + 15);
    })();
    tickClock();
    document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  }

  var render = function () {};
  var tick = function () {};

  // ============================================================ station: shared header
  function renderHeader(d) {
    var pills = $("systemPills");
    if (pills && d.components) {
      pills.innerHTML = d.components.map(function (c) {
        var cls = c.online ? "online" : c.unknown ? "unknown" : "offline";
        var note = c.online ? "Online" : c.unknown ? "Not Checked" : "Offline";
        return '<span class="sys-chip sys-chip--' + cls + '">' + mark(c.online ? "ok" : c.unknown ? "unknown" : "danger") +
          esc(c.label) + '<span class="sys-chip__state">· ' + note + "</span></span>";
      }).join("");
    }
    if (d.date_label) setText($("dateLabel"), d.date_label);
  }
  function tickClock() {
    var clock = $("clock");
    if (!clock) return;
    setText(clock, clockStr(now()));
    var date = $("dateLabel");
    if (date && !date.textContent) {
      var d = new Date(now() * 1000);
      date.textContent = d.getUTCDate() + " " + ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getUTCMonth()] + ", " + d.getUTCFullYear();
    }
  }

  // ============================================================ station: live requests
  if (page === "live") {
    var tab = "all";
    var tabs = Array.prototype.slice.call(document.querySelectorAll("[data-tab]"));
    tabs.forEach(function (b) {
      b.addEventListener("click", function () { tab = b.dataset.tab; render(); });
      b.addEventListener("keydown", function (e) {
        var i = tabs.indexOf(b);
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          var next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
          next.focus(); next.click();
        }
      });
    });

    // Summary cards are shortcuts: waiting / acknowledged filter the queue, average response opens the log.
    Array.prototype.forEach.call(document.querySelectorAll("[data-kpi-action]"), function (card) {
      card.addEventListener("click", function () {
        var action = card.dataset.kpiAction;
        if (action === "log") { window.location.href = card.closest("[data-log-url]").dataset.logUrl; return; }
        tab = action;
        render();
        var queue = document.querySelector(".queue");
        if (queue) queue.scrollIntoView({ behavior: still() ? "auto" : "smooth", block: "nearest" });
      });
    });

    var queueCols = "queue__cols";
    var ACK_PREVIEW = 5;
    // The Acknowledged tab shows only the latest acknowledgements; the full history is in the Activity Log.
    var ACK_TAB_LIMIT = 15;
    var logUrlEl = document.querySelector("[data-log-url]");
    var logUrl = logUrlEl ? logUrlEl.dataset.logUrl : "";
    $("queueBody").addEventListener("click", function (e) {
      if (!e.target.closest("[data-show-acked]")) return;
      tab = "acknowledged";
      render();
      tabs[2].focus();
    });


    var ACK_ROW_H = 84, MORE_H = 46;
    function ackFill(waitingCount) {
      var side = document.querySelector(".station-side"), card = document.querySelector(".queue");
      if (!side || !card || getComputedStyle(side).position !== "sticky") return ACK_PREVIEW;
      var toolbar = card.querySelector(".queue__toolbar");
      var ackRow = $("queueBody").querySelector(".req-row--ack");
      var rowH = ackRow ? ackRow.offsetHeight : ACK_ROW_H;
      var shown = $("queueBody").querySelectorAll('.req-row[data-kind="waiting"]');
      var waitingH = 0;
      for (var i = 0; i < shown.length; i++) waitingH += shown[i].offsetHeight;
      waitingH = shown.length ? waitingH / shown.length * waitingCount : waitingCount * rowH;
      var free = side.offsetHeight - (toolbar ? toolbar.offsetHeight : 0) - waitingH - MORE_H - 2;
      return Math.max(ACK_PREVIEW, Math.floor(free / rowH));
    }
    var refitTimer = null;
    window.addEventListener("resize", function () {
      clearTimeout(refitTimer);
      refitTimer = setTimeout(function () { if (data) render(); }, 200);
    });

    var lastLive = "";
    render = function () {
      var d = data;
      var preview = tab === "all" ? ackFill(d.waiting.length) : ACK_PREVIEW;
      // Polls arrive every 2s; when nothing changed, leave the page alone (counters tick separately).
      var key = JSON.stringify([d.components, d.offline, d.waiting, d.acknowledged, d.recent_acks, d.new_seconds, tab, preview]);
      if (key === lastLive) return;
      var tabChanged = lastLive && JSON.parse(lastLive)[6] !== tab;
      lastLive = key;
      renderHeader(d);

      var offlineHtml = d.offline.map(function (n) {
        return '<div class="notice" role="alert"><span class="notice__mark" aria-hidden="true">!</span><div><div class="notice__title">' + esc(n.title) +
          '</div><div class="notice__body">' + esc(n.body) + "</div></div></div>";
      }).join("");
      if ($("offline").dataset.html !== offlineHtml) { $("offline").dataset.html = offlineHtml; $("offline").innerHTML = offlineHtml; }
      $("offline").style.display = d.offline.length ? "" : "none";

      var counts = { all: d.waiting.length + d.acknowledged.length, waiting: d.waiting.length, acknowledged: d.acknowledged.length };
      tabs.forEach(function (b) {
        var k = b.dataset.tab;
        b.textContent = { all: "All ", waiting: "Waiting ", acknowledged: "Acknowledged " }[k] + counts[k];
        b.setAttribute("aria-selected", k === tab ? "true" : "false");
        b.tabIndex = k === tab ? 0 : -1;
      });

      var waiting = tab === "acknowledged" ? [] : d.waiting;
      var acked = tab === "waiting" ? [] : d.acknowledged;
      // "All" keeps the waiting queue in view: only the latest acknowledgements follow it.
      var moreAcked = tab === "all" && acked.length > preview ? acked.length : 0;
      if (moreAcked) acked = acked.slice(0, preview);
      var olderAcked = tab === "acknowledged" && acked.length > ACK_TAB_LIMIT ? acked.length : 0;
      if (olderAcked) acked = acked.slice(0, ACK_TAB_LIMIT);
      var t = now();
      var html = waiting.map(function (r) {
        var age = t - r.created_s;
        var isNew = r.force_new || age < d.new_seconds;
        return '<div class="req-row' + (isNew ? " is-new" : "") + '" role="row" data-key="' + r.id + '" data-kind="waiting" data-created="' + r.created_s + '" data-force-new="' + (r.force_new ? 1 : 0) + '">' +
          '<div class="req-row__room" role="cell">' + esc(r.room) + "</div>" +
          '<div class="req-row__main" role="cell"><div class="req-row__msgline"><span class="req-row__message">' + esc(r.message) + "</span>" +
          '<span class="queue-row__new">' + badge("NEW", "accent", null, "sm") + "</span></div>" +
          '<div class="req-row__sub figure"><span>Received ' + esc(r.received) + '</span><span class="req-row__wait" data-wait>Waiting ' + waitStr(age) + "</span></div></div>" +
          '<div class="req-row__status" role="cell">' +
          // One status per row. A message the nurse station never received is not on the LCD and the
          // station button can't acknowledge it, so the nurse is told to go to the patient.
          (r.not_received
            ? statusText("danger", "Not Received At Station") + '<div class="req-row__hint">Check on the patient directly.</div>'
            : statusText("warning", "Needs Acknowledgement")) + "</div></div>";
      }).join("") + acked.map(function (r) {
        return '<div class="req-row req-row--ack" role="row" data-key="' + r.id + '" data-kind="ack">' +
          '<div class="req-row__room" role="cell">' + esc(r.room) + "</div>" +
          '<div class="req-row__main" role="cell"><div class="req-row__message">' + esc(r.message) + "</div>" +
          '<div class="req-row__sub figure"><span>Received ' + esc(r.received) + "</span></div></div>" +
          '<div class="req-row__status" role="cell">' + statusText("ok", "Acknowledged") +
          '<div class="req-row__hint figure">' + esc(r.ack_at) + "</div></div></div>";
      }).join("") + (moreAcked
        ? '<div class="queue__more"><button type="button" class="link-btn" data-show-acked>View all ' + moreAcked + " acknowledged today</button></div>"
        : "") + (olderAcked
        ? '<div class="queue__more"><a class="link-btn" href="' + esc(logUrl) + '">Showing the latest ' + ACK_TAB_LIMIT +
          " of " + olderAcked + ". See all in the Activity Log</a></div>"
        : "");
      // A new message settles in under a fading teal wash; an acknowledged one travels to its new group.
      var mutate = function () { $("queueBody").innerHTML = html; };
      if (tabChanged) mutate();
      else flip($("queueBody"), mutate, function (el) {
        enterRow(el);
        if (el.dataset.kind === "waiting") {
          el.animate([{ backgroundColor: "rgba(230, 244, 241, 1)" }, { backgroundColor: "rgba(230, 244, 241, 0)" }], { duration: 2400, easing: "ease-out" });
        }
      });

      var empty = !waiting.length && !acked.length;
      $("queueEmpty").hidden = !empty;
      if (empty) $("queueEmptyIcon").innerHTML = icon("check", "queue__empty-icon");
      if (empty && tab === "acknowledged") {
        setText($("queueEmptyTitle"), "No Acknowledgements Yet");
        setText($("queueEmptyBody"), "Messages move here when the station button is pressed.");
      } else if (empty) {
        setText($("queueEmptyTitle"), "No Messages Waiting");
        setText($("queueEmptyBody"), "New messages appear here the moment a patient signs at the bedside.");
      }

      setNumber($("sumWaiting"), String(d.waiting.length));
      setNumber($("sumAcked"), String(d.acknowledged.length));
      setText($("sumAvg"), d.avg_response || "—");
      setNavCount(d.waiting.length);

      // Like the real buzzer: it only beeps for messages the nurse station actually received.
      var buzzerOn = d.waiting.some(function (r) { return !r.not_received; });
      $("buzzer").classList.toggle("is-on", buzzerOn);
      setText($("buzzerLabel"), buzzerOn ? "Buzzer On" : "Buzzer Off");

      var acksHtml = d.recent_acks.length ? d.recent_acks.map(function (a) {
        return '<div class="ack-row" data-key="' + a.id + '" data-kind="ack">' + mark("ok") +
          '<span class="ack-row__text"><span class="ack-row__room">' + esc(a.room || a.title) + '</span><span class="ack-row__message">' + esc(a.message || "") + "</span></span>" +
          '<span class="ack-row__time figure">' + esc(a.time) + "</span></div>";
      }).join("") : '<div class="recent-acks__empty">0 acknowledgements today</div>';
      flip($("recentAcks"), function () { $("recentAcks").innerHTML = acksHtml; }, enterRow);

      // The station panel may have grown (new acknowledgements): fit the queue to it again.
      if (tab === "all" && ackFill(d.waiting.length) !== preview) setTimeout(render, 0);
    };

    renderUnavailable = function () {
      setText($("lcd1"), "NO DATA");
      setText($("lcd2"), "");
      $("buzzer").classList.remove("is-on");
      setText($("buzzerLabel"), "Buzzer status unknown");
      $("queueBody").innerHTML = "";
      $("queueEmpty").hidden = false;
      $("queueEmptyIcon").innerHTML = icon("refresh-cw", "queue__empty-icon");
      setText($("queueEmptyTitle"), "Requests Can't Be Shown");
      setText($("queueEmptyBody"), "They will appear here as soon as the database can be read.");
      $("recentAcks").innerHTML = '<div class="recent-acks__empty">Not available right now</div>';
    };

    // Mirrors nurse_station2.ino exactly: line 1 "ROOM <n>: <MESSAGE>", line 2 "mm:ss ago  +n",
    // cut to 16 characters. The board only queues messages it actually received.
    var lcdPad = function (s) { return (s + "                ").slice(0, 16); };
    var lcdRoom = function (label) { return "ROOM " + label.replace(/^room\s+/i, ""); };

    tick = function () {
      if (!data) return;
      tickClock();
      var t = now();
      Array.prototype.forEach.call(document.querySelectorAll("#queueBody [data-created]"), function (row) {
        var age = t - Number(row.dataset.created);
        row.classList.toggle("is-new", row.dataset.forceNew === "1" || age < data.new_seconds);
      });
      // Each waiting row counts up; 5 minutes turns it amber, 10 minutes turns it red (same rules as before).
      Array.prototype.forEach.call(document.querySelectorAll("#queueBody [data-wait]"), function (el) {
        var row = el.closest("[data-created]");
        var age = t - Number(row.dataset.created);
        setText(el, "Waiting " + waitStr(age));
        el.classList.toggle("is-warn", age >= 300 && age < 600);
        el.classList.toggle("is-long", age >= 600);
      });
      var onLcd = data.waiting.filter(function (r) { return !r.not_received; });
      var lcd = onLcd[0];
      if (lcd) {
        var secs = Math.min(5999, Math.max(0, Math.floor(t - lcd.created_s)));
        setText($("lcd1"), lcdPad(lcdRoom(lcd.room) + ": " + lcd.message.slice(0, 31).toUpperCase()));
        setText($("lcd2"), lcdPad(pad(Math.floor(secs / 60)) + ":" + pad(secs % 60) + " ago" + (onLcd.length > 1 ? "  +" + (onLcd.length - 1) : "")));
      } else {
        setText($("lcd1"), lcdPad("Nurse Station"));
        setText($("lcd2"), lcdPad("No requests"));
      }
    };
  }

  // ============================================================ station: activity log
  if (page === "log") {
    var filters = { range: "today", room: "", status: "", search: "" };
    var baseApi = apiUrl;
    var STATUS = {
      waiting: { mark: "warning", label: "Needs Acknowledgement" },
      notreceived: { mark: "danger", label: "Not Received At Station" },
      acknowledged: { mark: "ok", label: "Acknowledged" }
    };

    setupSelect("fDate", function (v) {
      filters.range = v;
      apiUrl = baseApi + "?range=" + encodeURIComponent(v);
      poll();
    });
    setupSelect("fRoom", function (v) { filters.room = v; applyFilters(); });
    setupSelect("fStatus", function (v) { filters.status = v; filters.highlight = null; applyFilters(); });
    // Pick an option in a select chip from code, so its label updates exactly as if a nurse had clicked it.
    function chooseOption(id, value) {
      var opt = document.querySelector("#" + id + '-menu .select-chip__option[data-value="' + value + '"]');
      if (opt) opt.click();
    }
    Array.prototype.forEach.call(document.querySelectorAll("[data-kpi-action]"), function (card) {
      card.addEventListener("click", function () {
        var action = card.dataset.kpiAction;
        if (action === "all") { chooseOption("fStatus", ""); }
        else if (action === "acknowledged") { chooseOption("fStatus", "acknowledged"); }
        else if (action === "longest" && data) {
          // Find the slowest acknowledgement and show it highlighted in the table.
          var best = null;
          data.days.forEach(function (day) { day.rows.forEach(function (r) { if (r.response_s != null && matches(r, true, true) && (!best || r.response_s > best.response_s)) best = r; }); });
          if (!best) return;
          chooseOption("fStatus", "");
          filters.highlight = best.received + "|" + best.room;
          renderDays();
        }
        var target = document.querySelector(".is-highlight") || $("logDays");
        target.scrollIntoView({ behavior: still() ? "auto" : "smooth", block: "center" });
      });
    });
    var chartsAnimated = false;
    function markFrequent() {
      Array.prototype.forEach.call(document.querySelectorAll("#frequent [data-word]"), function (b) {
        b.setAttribute("aria-pressed", b.dataset.word.toLowerCase() === filters.search ? "true" : "false");
      });
    }
    $("fSearch").addEventListener("input", function (e) { filters.search = e.target.value.trim().toLowerCase(); filters.highlight = null; applyFilters(); });
    $("frequent").addEventListener("click", function (e) {
      var item = e.target.closest("[data-word]");
      if (!item) return;
      var input = $("fSearch");
      var word = item.dataset.word;
      var same = input.value.toLowerCase() === word.toLowerCase();
      input.value = same ? "" : word;           // a second click clears the search again
      filters.search = input.value.toLowerCase();
      filters.highlight = null;
      applyFilters();
      if (!same) $("logDays").scrollIntoView({ behavior: still() ? "auto" : "smooth", block: "start" });
    });

    renderUnavailable = function () {
      var none = '<div class="log__none">Not available right now</div>';
      $("byHour").innerHTML = none;
      $("byHour").dataset.key = "";
      $("frequent").innerHTML = none;
      $("logDays").innerHTML = '<section class="card"><div class="log__none"><strong>Activity Can\'t Be Shown</strong>It will appear here as soon as the database can be read.</div></section>';
      lastDaysHtml = null;   // the table must be drawn again when the data comes back
    };

    // Most Frequent Messages ignores the search
    function matches(r, useSearch, ignoreStatus) {
      var q = filters.search;
      return (!filters.room || r.room === filters.room) &&
             (ignoreStatus || !filters.status || r.status === filters.status) &&
             (!useSearch || !q || r.message.toLowerCase().indexOf(q) !== -1 || r.room.toLowerCase().indexOf(q) !== -1);
    }
    function filtersOn() { return !!(filters.room || filters.status || filters.search); }
    function fmtDuration(s) {
      s = Math.max(0, Math.round(s));
      if (s >= 3600) return Math.floor(s / 3600) + "h " + pad(Math.floor(s % 3600 / 60)) + "m";
      return Math.floor(s / 60) + "m " + pad(s % 60) + "s";
    }

    function renderSummary() {
      var d = data;
      var rows = [];
      d.days.forEach(function (day) { rows = rows.concat(day.rows); });
      rows.reverse();
      var shown = rows.filter(function (r) { return matches(r, true); });
      var acked = shown.filter(function (r) { return r.status === "acknowledged"; });
      var longest = acked.reduce(function (m, r) { return r.response_s != null && r.response_s > m ? r.response_s : m; }, -1);
      setNumber($("statReceived"), String(shown.length));
      setNumber($("statAcked"), String(acked.length));
      setNumber($("statLongest"), longest < 0 ? "—" : fmtDuration(longest));
      setText($("chartSubtitle"), d.range_label + " · " + shown.length + " received");

      var hours = {};
      shown.forEach(function (r) {
        var h = parseInt(r.received.slice(0, 2), 10);
        var b = hours[h] || (hours[h] = { ack: 0, waiting: 0 });
        b[r.status === "acknowledged" ? "ack" : "waiting"]++;
      });
      var keys = Object.keys(hours).map(Number), byHour = [];
      if (keys.length) {
        for (var h = Math.min.apply(null, keys); h <= Math.max.apply(null, keys); h++) {
          var b = hours[h] || { ack: 0, waiting: 0 };
          byHour.push({ label: pad(h), ack: b.ack, waiting: b.waiting });
        }
      }
      renderChart(byHour);

      var counts = {}, spelling = {}, order = [];
      rows.filter(function (r) { return matches(r, false); }).forEach(function (r) {
        var k = r.message.trim().toLowerCase();
        if (!(k in counts)) { counts[k] = 0; spelling[k] = r.message.trim(); order.push(k); }
        counts[k]++;
      });
      order.sort(function (a, b) { return counts[b] - counts[a]; });
      var top = order.slice(0, 5), most = top.length ? counts[top[0]] : 0;
      // Each bar is a button: it searches the table for that message.
      $("frequent").innerHTML = top.length ? top.map(function (k) {
        var word = spelling[k], c = counts[k];
        return '<button type="button" class="frequent__item" data-word="' + esc(word) + '" aria-label="Show messages: ' + esc(word) + '">' +
          '<span class="frequent__line"><span>' + esc(word) + '</span><span class="frequent__count figure">' + c + "</span></span>" +
          '<span class="progress" role="presentation"><span class="progress__fill" style="width:' + Math.round(c / most * 100) + '%"></span></span></button>';
      }).join("") : '<div class="recent-acks__empty">' + (filtersOn() ? "No messages match these filters." : "No messages " + esc(d.range_label.toLowerCase()) + ".") + "</div>";
      markFrequent();
    }

    function applyFilters() {
      if (!data) return;
      renderSummary();
      renderDays();
    }

    function renderChart(rows) {
      var el = $("byHour");
      // The page refreshes every few seconds. Redraw only when the numbers changed, so a tooltip
      // being hovered isn't rebuilt (which made it flash).
      var key = JSON.stringify(rows);
      if (el.dataset.key === key) return;
      el.dataset.key = key;
      if (!rows.length) {
        el.innerHTML = filtersOn()
          ? '<div class="log__none"><strong>Nothing Matches These Filters</strong>Try another room, status or search.</div>'
          : '<div class="log__none"><strong>No Messages Yet</strong>The chart fills in as messages arrive.</div>';
        el.dataset.key = "";
        return;
      }
      var height = 170, gridLines = 4, plot = height - 22;
      // One stacked bar per hour (acknowledged below, still waiting on top), so the scale follows the hour's total.
      // Round the scale up so every gridline lands on a whole, evenly stepped count.
      var peak = Math.max(1, Math.max.apply(null, rows.map(function (r) { return r.ack + r.waiting; })));
      var top = Math.ceil(peak / gridLines) * gridLines;
      var ticks = [];
      for (var i = 0; i <= gridLines; i++) ticks.push(top / gridLines * i);
      var series = [{ key: "ack", color: "#89B3D8", label: "Acknowledged" }, { key: "waiting", color: "#DEAC4C", label: "Still waiting" }];
      el.innerHTML =
        '<div class="bar-chart" role="img" aria-label="' + esc(rows.map(function (r) { return r.label + ":00, " + r.ack + " acknowledged, " + r.waiting + " waiting"; }).join("; ")) + '">' +
          // Each scale number is centred on its own gridline.
          '<div class="bar-chart__axis" style="height:' + plot + 'px">' + ticks.map(function (t, i) { return '<span style="top:' + (100 - i / gridLines * 100) + '%">' + t + "</span>"; }).join("") + "</div>" +
          '<div class="bar-chart__plot">' +
            '<div class="bar-chart__grid" style="height:' + plot + 'px">' + ticks.map(function (_, i) { return '<span style="top:' + (100 - i / gridLines * 100) + '%"></span>'; }).join("") + "</div>" +
            '<div class="bar-chart__bars" style="height:' + plot + 'px">' + rows.map(function (r) {
              var total = r.ack + r.waiting;
              return '<div class="bar-chart__group">' +
                '<span class="bar-tip" aria-hidden="true"><strong>' + esc(r.label) + ":00</strong>" + total + (total === 1 ? " message" : " messages") +
                  "<span><i style=\"background:#89B3D8\"></i>" + r.ack + " acknowledged</span><span><i style=\"background:#DEAC4C\"></i>" + r.waiting + " still waiting</span></span>" +
                (total ? '<span class="bar-chart__stack" style="height:' + (total / top * 100) + '%">' +
                  series.map(function (s) { return r[s.key] ? '<span class="bar-chart__seg" style="flex:' + r[s.key] + ";background:" + s.color + '"></span>' : ""; }).join("") +
                "</span>" : "") + "</div>";
            }).join("") + "</div>" +
            '<div class="bar-chart__labels">' + rows.map(function (r) { return "<span>" + esc(r.label) + "</span>"; }).join("") + "</div>" +
          "</div>" +
        "</div>" +
        '<div class="bar-chart__legend" aria-hidden="true">' + series.map(function (s) { return '<span><i style="background:' + s.color + '"></i>' + s.label + "</span>"; }).join("") + "</div>";
    }

    // The table is redrawn on every poll (every 2 s). Redrawing it would put each day's scrolling list
    // back at the top, so a nurse could never scroll down: skip the redraw when nothing changed,
    // and keep each list's scroll position when something did.
    var lastDaysHtml = null;

    function renderDays() {
      if (!data) return;
      var q = filters.search;
      var visible = 0, total = 0;
      var cards = data.days.map(function (day) {
        var rows = day.rows.filter(function (r) {
          return (!filters.room || r.room === filters.room) &&
                 (!filters.status || r.status === filters.status) &&
                 (!q || r.message.toLowerCase().indexOf(q) !== -1 || r.room.toLowerCase().indexOf(q) !== -1);
        });
        total += day.rows.length;
        visible += rows.length;
        if (!rows.length) return "";
        var acked = rows.filter(function (r) { return r.status === "acknowledged"; }).length;
        var waiting = rows.length - acked;
        var filtered = rows.length !== day.rows.length;
        // One row per message. The table scrolls inside its card and the column headings stay pinned.
        return '<section class="card card--flush log-card" aria-label="' + esc(day.title) + '">' +
          '<div class="log-day__head"><h2 class="log-day__title">' + esc(day.title) + "</h2>" +
          '<span class="log-day__summary">' + (filtered ? rows.length + " of " + day.rows.length + " messages" : rows.length + (rows.length === 1 ? " message" : " messages")) +
            " · " + acked + " acknowledged · " + waiting + " waiting</span>" +
          '<span class="log-day__order">Newest First</span></div>' +
          '<div class="log-scroll" tabindex="0" aria-label="Messages on ' + esc(day.title) + ', scrolls"><table class="log-table">' +
            '<colgroup><col style="width:112px"><col style="width:96px"><col><col style="width:128px"><col style="width:100px"><col style="width:236px"></colgroup>' +
            "<thead><tr>" +
              '<th scope="col" class="log-table__received">Received</th><th scope="col" class="log-table__room">Room</th><th scope="col">Patient\'s Message</th>' +
              '<th scope="col" class="log-table__ack">Acknowledged</th><th scope="col" class="log-table__response">Response</th><th scope="col" class="log-table__status">Status</th>' +
            "</tr></thead><tbody>" +
            rows.map(function (r) {
              var st = STATUS[r.status];
              var hl = filters.highlight === r.received + "|" + r.room;
              return "<tr" + (hl ? ' class="is-highlight"' : "") + ">" +
                '<td class="figure log-table__strong">' + esc(r.received) + "</td>" +
                '<td class="log-table__strong">' + esc(r.room) + "</td>" +
                '<td class="log-table__message">' + esc(r.message) + "</td>" +
                '<td class="figure log-table__strong">' + esc(r.ack_at) + "</td>" +
                '<td class="figure log-table__strong log-table__response">' + esc(r.response) + "</td>" +
                '<td class="log-table__status">' + statusText(st.mark, st.label) + "</td>" +
              "</tr>";
            }).join("") +
          "</tbody></table></div>" +
        "</section>";
      }).join("");

      if (!visible) {
        cards = '<section class="card"><div class="log__none">' + (total
          ? "<strong>Nothing Matches These Filters</strong>Try another room, status or search."
          : "<strong>No Activity " + esc(data.range_label) + "</strong>Messages appear here as patients sign at the bedside.") + "</div></section>";
      }
      var box = $("logDays");
      if (cards !== lastDaysHtml) {
        var kept = {};
        Array.prototype.forEach.call(box.querySelectorAll(".log-scroll"), function (s) {
          kept[s.getAttribute("aria-label")] = s.scrollTop;
        });
        box.innerHTML = cards;
        lastDaysHtml = cards;
        Array.prototype.forEach.call(box.querySelectorAll(".log-scroll"), function (s) {
          var top = kept[s.getAttribute("aria-label")];
          if (top) s.scrollTop = top;
        });
      }
      tick();
    }

    render = function () {
      var d = data;
      renderHeader(d);
      setNavCount(d.waiting_now);
      setText($("statReceivedNote"), d.range_label);
      setText($("statAckedNote"), d.range_label);
      renderSummary();
      // Bars grow in once, on the first load; later polls just update them in place.
      if (!chartsAnimated && d.by_hour.length) {
        chartsAnimated = true;
        $("byHour").classList.add("is-entering");
        $("frequent").classList.add("is-entering");
        setTimeout(function () { $("byHour").classList.remove("is-entering"); $("frequent").classList.remove("is-entering"); }, 1200);
      }

      var roomMenu = $("fRoom-menu");
      var roomOptions = [""].concat(d.rooms);
      if (roomMenu.dataset.rooms !== roomOptions.join("|")) {
        roomMenu.dataset.rooms = roomOptions.join("|");
        roomMenu.innerHTML = roomOptions.map(function (r) {
          return '<li><button type="button" class="select-chip__option" role="option" data-value="' + esc(r) + '" aria-selected="' + (r === filters.room) + '">' + esc(r || "All Rooms") + "</button></li>";
        }).join("");
      }
      renderDays();
    };

    tick = function () {
      if (!data) return;
      tickClock();
    };
  }

  // ============================================================ SelectChip
  function setupSelect(id, onSelect) {
    var root = document.querySelector('[data-select="' + id + '"]');
    var button = root.querySelector(".select-chip__button");
    var menu = root.querySelector(".select-chip__menu");
    var value = root.querySelector(".select-chip__value");
    function open(state) {
      menu.hidden = !state;
      button.setAttribute("aria-expanded", state ? "true" : "false");
      if (state) {
        var sel = menu.querySelector('[aria-selected="true"]') || menu.querySelector(".select-chip__option");
        if (sel) sel.focus();
      }
    }
    button.addEventListener("click", function () { open(menu.hidden); });
    menu.addEventListener("click", function (e) {
      var opt = e.target.closest(".select-chip__option");
      if (!opt) return;
      Array.prototype.forEach.call(menu.querySelectorAll(".select-chip__option"), function (o) { o.setAttribute("aria-selected", o === opt ? "true" : "false"); });
      value.textContent = opt.textContent;
      open(false);
      button.focus();
      onSelect(opt.dataset.value);
    });
    menu.addEventListener("keydown", function (e) {
      var opts = Array.prototype.slice.call(menu.querySelectorAll(".select-chip__option"));
      var i = opts.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); opts[Math.min(opts.length - 1, i + 1)].focus(); }
      if (e.key === "ArrowUp") { e.preventDefault(); opts[Math.max(0, i - 1)].focus(); }
    });
    root.addEventListener("keydown", function (e) { if (e.key === "Escape" && !menu.hidden) { open(false); button.focus(); } });
    document.addEventListener("click", function (e) { if (!root.contains(e.target)) open(false); });
  }

  // ============================================================ bedside: setup
  if (page === "setup") {
    var input = $("room");
    input.addEventListener("input", function () {
      var clean = input.value.replace(/[^a-zA-Z0-9]/g, "").slice(0, 7);
      if (clean !== input.value) input.value = clean;
    });
    // Start in the first empty box: the room number, or the staff ID when the room is already filled in.
    if (!input.value || input.getAttribute("aria-invalid")) input.focus();
    else if ($("staffId")) ($("staffId").value ? $("password") : $("staffId")).focus();
  }
  if (page === "login") {
    ($("staffId").value ? $("password") : $("staffId")).focus();
  }

  // ============================================================ window heartbeat
  // Every window (patient screen, its setup page, and the nurse dashboard) tells its own app it is still
  // open, every 2 seconds, from a background worker (it keeps its timing even when the window is behind
  // another one). start.py uses this: closing the patient window turns the camera off 
  // Moving between pages or refreshing only pauses it for a moment.
  if (["patient", "setup", "live", "log", "login"].indexOf(page) !== -1) {
    try {
      var beat = "fetch('" + location.origin + "/api/alive', { method: 'POST' }).catch(function () {});" +
        "setInterval(function () { fetch('" + location.origin + "/api/alive', { method: 'POST' }).catch(function () {}); }, 2000);";
      new Worker(URL.createObjectURL(new Blob([beat], { type: "text/javascript" })));
    } catch (e) { /* on the patient screen the 2-second data refresh still counts as a heartbeat */ }
    window.addEventListener("pagehide", function () {
      if (navigator.sendBeacon) navigator.sendBeacon("/api/closing");
    });
  }

  // Patient screen marks and pills: green = done/seen, yellow = waiting, red = error (red "!" icon).
  function pmark(tone, name) {
    var inner = tone === "danger" ? "" : (name === "!" ? "!" : icon(name || "check", name === "loader" ? "is-spinning" : ""));
    return '<span class="pmark pmark--' + tone + '" aria-hidden="true">' + inner + "</span>";
  }
  function ppill(label, tone, name) { return '<span class="ppill ppill--' + tone + '">' + pmark(tone, name) + esc(label) + "</span>"; }

  if (page === "patient") {
    var dialog = $("staffDialog");
    $("staffOpen").addEventListener("click", function () { dialog.showModal(); });
    $("staffCancel").addEventListener("click", function () { dialog.close(); });
    dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });

    // Live camera from detect.py, drawn over the placeholder. If detect.py isn't running yet,
    // hide the broken image, say so, and try again every 5 seconds.
    var feed = $("camFeed"), camPlaceholder = $("camPlaceholder");
    if (feed) {
      var feedSrc = feed.getAttribute("src");
      // Invisible (not hidden, so the browser keeps loading it) until real frames arrive:
      // no broken-image icon while the camera is starting or not running.
      // If the stream failed (detect.py not running yet), say so and try again every 5 seconds.
      // Checked on a timer, because a failure can happen before this script even runs.
      var lastTry = Date.now();
      setInterval(function () {
        var showing = feed.naturalWidth > 0;
        feed.style.opacity = showing ? "1" : "0";
        camPlaceholder.hidden = showing;
        if (!showing && feed.complete) {
          setText(camPlaceholder, data && data.starting ? "Camera starting…" : "Camera not running");
          if (Date.now() - lastTry >= 5000) {
            lastTry = Date.now();
            feed.src = feedSrc + (feedSrc.indexOf("?") < 0 ? "?" : "&") + "t=" + lastTry;
          }
        }
      }, 500);
    } else {
      setText(camPlaceholder, "Live camera feed");
    }

    // System stopped: tell the patient to use the call button
    onSystemDown = function () {
      if (!data || data.systemDown) return;
      var down = JSON.parse(JSON.stringify(data));
      down.systemDown = true;
      down.starting = false;
      down.state = "cameraoff";
      down.camera = { label: "Camera not running", icon: "video", tone: "danger" };
      down.steps = down.steps.map(function (s) { return { n: s.n, label: s.n === 2 ? "Sent to nurse" : s.label, state: "idle" }; });
      down.latest = { pill: "System not running", tone: "danger", icon: "!", title: "Signs can\u2019t be read right now", id: null,
                      body: "Please use your bedside call button if you need a nurse." };
      data = down;
      render();
    };

    var lastKey = "";
    render = function () {
      var d = data;
      if (d.room && d.room !== $("roomLabel").dataset.room) { window.location.reload(); return; }
      var key = JSON.stringify([d.state, d.camera, d.latest, d.steps, d.messages]);
      if (key === lastKey) return;
      lastKey = key;

      var stepsEl = $("steps");
      if (stepsEl.children.length !== d.steps.length) {
        stepsEl.innerHTML = d.steps.map(function (s, i) {
          return '<li class="step"><span class="step__mark"></span><span class="step__label">' + esc(s.label) + '<span class="sr-only"></span></span>' +
            (i < d.steps.length - 1 ? '<span class="step__rule" aria-hidden="true"></span>' : "") + "</li>";
        }).join("");
      }
      d.steps.forEach(function (s, i) {
        var li = stepsEl.children[i];
        if (li.dataset.state === s.state) return;
        li.dataset.state = s.state;
        li.className = "step step--" + s.state;
        if (s.state === "current") li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
        li.querySelector(".step__mark").innerHTML = s.state === "done" ? icon("check") : s.state === "failed" ? "" : s.n;
        li.querySelector(".step__label").firstChild.textContent = s.label;
        li.querySelector(".sr-only").textContent = ": " + { done: "done", current: "in progress", failed: "failed", idle: "not yet" }[s.state];
      });

      var cam = d.camera;
      var camEl = $("camStatus");
      if (camEl.dataset.label !== cam.label) {
        camEl.dataset.label = cam.label;
        camEl.className = "camera__status" + (cam.tone && cam.tone !== "ok" ? " is-" + cam.tone : "");
        camEl.innerHTML = pmark(cam.tone || "ok", cam.icon) + "<span>" + esc(cam.label) + "</span>";
        if (motionOn()) camEl.animate(still() ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 0, transform: "translateY(-4px)" }, { opacity: 1, transform: "none" }], { duration: 240, easing: EASE });
      }

      var l = d.latest;
      var latest = $("latest");
      latest.className = "message-card__latest" + (l.surface ? " is-" + l.surface : "");
      latest.innerHTML = ppill(l.pill, l.tone, l.icon) +
        (l.message ? '<div class="latest__message' + (l.message.length > 28 ? " is-long" : "") + '">' + esc(l.message) + "</div>"
                   : '<div class="latest__empty">' + esc(l.title || "No message yet") + "</div>") +
        '<div class="latest__body">' + esc(l.body) + "</div>";

      // The latest message already leads the card; the list below holds the earlier ones.
      // Left out by id, so a message is never shown twice and an older one with the same words stays listed.
      var earlier = l.id != null ? d.messages.filter(function (m) { return m.id !== l.id; })
        : (d.messages.length && l.message && d.messages[0].text === l.message ? d.messages.slice(1) : d.messages);
      $("history").hidden = !earlier.length;
      latest.parentElement.classList.toggle("has-history", earlier.length > 0);
      var historyHtml = earlier.map(function (m) {
        return '<li class="my-message" data-key="' + esc(m.text + "|" + m.time) + '" data-kind="' + esc(m.status) + '"><div><div class="my-message__text">' + esc(m.text) + '</div><div class="my-message__time figure">' + esc(m.time) +
          "</div></div>" + '<span class="my-status">' + pmark(m.tone, m.icon) + esc(m.status) + "</span></li>";
      }).join("");
      flip($("myMessages"), function () { $("myMessages").innerHTML = historyHtml; }, enterRow);
      markClipped();
      // Rows may still be sliding into place; measure again once they've settled (animations last 520 ms).
      clearTimeout(clipTimer);
      clipTimer = setTimeout(markClipped, 650);
    };
    // Earlier messages show only whole rows: the patient can't scroll, and a half-cut row reads as broken.
    var clipTimer = null;
    var markClipped = function () {
      var history = $("history"), list = $("myMessages"), card = history.parentElement;
      var rows = Array.prototype.slice.call(list.children);
      rows.forEach(function (li) { li.hidden = false; });
      if (!rows.length) return;
      history.hidden = false;
      card.classList.add("has-history");
      var limit = list.getBoundingClientRect().bottom + 0.5, cut = false, shown = 0;
      rows.forEach(function (li) {
        cut = cut || li.getBoundingClientRect().bottom > limit;
        li.hidden = cut;
        if (!cut) shown++;
      });
      if (!shown) { history.hidden = true; card.classList.remove("has-history"); }
    };
    window.addEventListener("resize", markClipped);
  }

  if (page !== "setup" && page !== "login") start();
})();
