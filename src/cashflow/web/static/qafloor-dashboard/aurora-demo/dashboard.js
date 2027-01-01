/* Qafloor demo dashboard client behaviour.
 *
 * Four views, period and type filters, table/rows switch, scenario switch,
 * chart scrubbing, drill-down drawer and keyboard handling. No framework, no
 * network writes. Every action is read-only: nothing is approved, rejected or
 * sent, and no request leaves the page.
 */
(function () {
  "use strict";

  var VIEWS = ["overview", "ledger", "forecast", "approvals"];
  var PERIODS = [7, 30, 90];
  var START = new Date("2026-12-23T00:00:00Z");
  var OPENING = 14500000; // AED 145,000.00 in fils

  var body = document.body;
  var dataNode = document.getElementById("dash-data");
  var DATA = { events: [], series: {} };
  try {
    DATA = JSON.parse(dataNode.textContent) || DATA;
  } catch (err) {
    DATA = { events: [], series: {} };
  }

  var state = {
    view: body.getAttribute("data-view") || "overview",
    period: parseInt(body.getAttribute("data-period") || "7", 10),
    ledgerMode: "table",
    type: "all",
    scenario: "base",
    drawerTrigger: null
  };

  function $(sel, root) {
    return (root || document).querySelector(sel);
  }
  function $$(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }
  function money(fils) {
    var value = Math.round(Number(fils) || 0);
    var sign = value < 0 ? "-" : "";
    var text = (Math.abs(value) / 100).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return "AED " + sign + text;
  }
  function monthNames() {
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  }
  function fmtDate(iso) {
    var d = new Date(iso + "T00:00:00Z");
    return d.getUTCDate() + " " + monthNames()[d.getUTCMonth()] + " " + d.getUTCFullYear();
  }
  function isoDayOffset(iso) {
    var d = new Date(iso + "T00:00:00Z");
    return Math.round((d - START) / 86400000);
  }

  function toast(message) {
    var node = $("#toast");
    if (!node) return;
    node.textContent = message;
    node.hidden = false;
    window.clearTimeout(toast._timer);
    toast._timer = window.setTimeout(function () {
      node.hidden = true;
    }, 2600);
  }

  function windowRange(period) {
    var start = new Date(START.getTime());
    var end = new Date(START.getTime() + (period - 1) * 86400000);
    return { start: isoDate(start), end: isoDate(end) };
  }
  function isoDate(d) {
    return d.getUTCFullYear() + "-" + String(d.getUTCMonth() + 1).padStart(2, "0") + "-" +
      String(d.getUTCDate()).padStart(2, "0");
  }
  function inRange(iso, range) {
    return iso >= range.start && iso <= range.end;
  }
  function matchesType(row, type) {
    return type === "all" || row.type === type;
  }
  function filteredRows(period, type) {
    var range = windowRange(period);
    return DATA.events.filter(function (row) {
      return inRange(row.date, range) && matchesType(row, type);
    });
  }

  function runningBalances(rows) {
    var balance = OPENING;
    return rows.slice().sort(function (a, b) {
      return a.date < b.date ? -1 : a.date > b.date ? 1 : 0;
    }).map(function (row) {
      balance += Number(row.amount_fils);
      return Object.assign({}, row, { running_fils: balance });
    });
  }

  function rowHtml(row) {
    var amount = Number(row.amount_fils);
    var direction = amount > 0 ? "In" : "Out";
    return '<div class="row-card">' +
      '<div class="rc-top"><span class="rc-label">' + esc(row.label) + '</span>' +
      '<span class="rc-amount ' + (amount > 0 ? "positive" : "negative") + '">' + money(amount) + "</span></div>" +
      '<div class="rc-meta">' +
      "<span>" + fmtDate(row.date) + "</span>" +
      "<span>" + esc(row.source_id) + "</span>" +
      "<span>" + direction + "</span>" +
      "<span>Running " + money(row.running_fils) + "</span>" +
      "</div></div>";
  }

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function updateLedgerCount(period, type, rows) {
    var node = $("#ledger-count");
    if (!node) return;
    var range = windowRange(period);
    if (rows.length === 0) {
      node.textContent = "No dated events in this period · period " + period + " days · " +
        fmtDate(range.start) + " to " + fmtDate(range.end);
      return;
    }
    node.textContent = rows.length + (rows.length === 1 ? " dated event" : " dated events") +
      " in this period · period " + period + " days · " + fmtDate(range.start) + " to " + fmtDate(range.end) +
      (type === "all" ? "" : " · " + type);
  }

  function renderGaps(period, type) {
    var list = $("#gap-list");
    if (!list) return;
    var range = windowRange(period);
    var covered = {};
    DATA.events.forEach(function (row) {
      if (inRange(row.date, range) && matchesType(row, type)) covered[row.date] = true;
    });
    var gaps = [];
    var day = new Date(range.start + "T00:00:00Z");
    var end = new Date(range.end + "T00:00:00Z");
    while (day <= end) {
      var iso = isoDate(day);
      if (!covered[iso]) gaps.push(iso);
      day = new Date(day.getTime() + 86400000);
    }
    if (gaps.length === 0) {
      list.innerHTML = '<div class="gap-item">No gap days in this period.</div>';
      return;
    }
    list.innerHTML = gaps.slice(0, 31).map(function (iso) {
      return '<div class="gap-item"><strong>' + fmtDate(iso) + '</strong> — no ledger entry. This is a gap, not a zero.</div>';
    }).join("") + (gaps.length > 31
      ? '<div class="gap-item">+' + (gaps.length - 31) + ' more gap days.</div>'
      : "");
  }

  function renderRows(period, type) {
    var box = $("#ledger-rows");
    if (!box) return;
    var rows = runningBalances(filteredRows(period, type));
    if (rows.length === 0) {
      box.innerHTML = '<div class="state-note">No rows match this filter.</div>';
      return;
    }
    box.innerHTML = rows.map(rowHtml).join("");
  }

  function applyLedgerFilters(period, type, mode, scroll) {
    state.period = period;
    state.type = type;
    state.ledgerMode = mode || state.ledgerMode;
    var range = windowRange(period);
    var rows = filteredRows(period, type);
    $$("[data-period]").forEach(function (btn) {
      if (btn.closest("#view-ledger")) {
        btn.setAttribute("aria-pressed", String(Number(btn.getAttribute("data-period")) === period));
      }
    });
    $$("[data-type]").forEach(function (btn) {
      if (btn.closest("#view-ledger")) {
        btn.setAttribute("aria-pressed", String(btn.getAttribute("data-type") === type));
      }
    });
    var tableWrap = $(".ledger-table-wrap");
    var rowsBox = $("#ledger-rows");
    if (tableWrap) tableWrap.hidden = state.ledgerMode !== "table";
    if (rowsBox) rowsBox.hidden = state.ledgerMode !== "rows";
    $$(".ledger tbody tr").forEach(function (tr) {
      tr.hidden = !matchesType(
        { date: tr.getAttribute("data-date"), type: tr.getAttribute("data-type") },
        type
      ) && inRange(tr.getAttribute("data-date"), range);
    });
    updateLedgerCount(period, type, rows);
    renderGaps(period, type);
    if (state.ledgerMode === "rows") renderRows(period, type);
    if (scroll !== false) {
      var view = $("#view-ledger");
      if (view) view.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  }

  function scenarioDetail(scenario) {
    if (scenario === "late_30") {
      return "<strong>Late 30 days.</strong> First negative 15 Feb 2027; lowest AED -82,000.00 on 5 Mar 2027. " +
        "The AED 96,000.00 invoice arrives 30 days after its 6 Feb due date.";
    }
    if (scenario === "early_2") {
      return "<strong>Early 2%.</strong> Cost AED 1,920.00, receipt AED 94,080.00 on 15 Jan 2027. " +
        "Lowest AED 12,080.00 on 5 Mar 2027; no negative day.";
    }
    return "<strong>Base case.</strong> Closing AED 34,000.00 at day 90; lowest AED 14,000.00 on 5 Mar 2027. " +
      "Never negative.";
  }

  function applyScenario(scenario) {
    state.scenario = scenario;
    $$("[data-scenario]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.getAttribute("data-scenario") === scenario));
    });
    var wrap = $("#chart-wrap");
    if (wrap) {
      wrap.classList.remove("is-base", "is-late", "is-early_2");
      wrap.classList.add(scenario === "late_30" ? "is-late" : scenario === "early_2" ? "is-early_2" : "is-base");
    }
    var detail = $("#scenario-detail");
    if (detail) detail.innerHTML = scenarioDetail(scenario);
    var body = $("#series-body");
    if (body) renderSeries(scenario);
  }

  function renderSeries(scenario) {
    var body = $("#series-body");
    if (!body) return;
    var series = (DATA.series || {})[scenario] || [];
    if (series.length === 0) {
      body.innerHTML = '<tr><td colspan="3">No series for this scenario.</td></tr>';
      return;
    }
    var rows = series.map(function (point) {
      var day = Number(point[0]);
      var closing = Number(point[1]);
      var iso = isoDate(new Date(START.getTime() + day * 86400000));
      var cls = closing < 0 ? ' class="is-negative"' : "";
      return "<tr" + cls + "><td class=\"mono\">" + fmtDate(iso) + "</td>" +
        '<td class="num">' + money(closing) + "</td>" +
        '<td class="num">' + (day === 0 ? "Opening" : "") + "</td></tr>";
    });
    body.innerHTML = rows.join("");
  }

  function toggleSeries(force) {
    var wrap = $("#series-table-wrap");
    var btn = $("#series-toggle");
    if (!wrap || !btn) return;
    var open = force === undefined ? wrap.hidden : force;
    wrap.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) renderSeries(state.scenario);
  }

  function drawerContentForCash(period) {
    var range = windowRange(period);
    var rows = runningBalances(filteredRows(period, "all"));
    var head = "<p class=\"effect\">Cash today is the opening position of " + money(OPENING) +
      " on 23 Dec 2026. This is the ledger for the " + period + "-day window, " +
      fmtDate(range.start) + " to " + fmtDate(range.end) + ". A day with no entry is a gap, not a zero.</p>";
    if (rows.length === 0) {
      return head + '<div class="state-note">Nothing recorded in this period.</div>';
    }
    var list = rows.map(function (row) {
      var amount = Number(row.amount_fils);
      return '<div class="row-card"><div class="rc-top"><span class="rc-label">' + esc(row.label) + "</span>" +
        '<span class="rc-amount ' + (amount > 0 ? "positive" : "negative") + '">' + money(amount) + "</span></div>" +
        '<div class="rc-meta"><span>' + fmtDate(row.date) + "</span><span>" + esc(row.source_id) +
        "</span><span>Running " + money(row.running_fils) + "</span></div></div>";
    }).join("");
    return head + list;
  }

  function drawerContentForPack(actionId) {
    var packDetail = $(".pack-detail");
    if (packDetail && packDetail.innerHTML.trim() !== "") {
      return '<p class="effect">The prepared pack for this action. The content hash binds every figure; ' +
        "any edit voids it. Nothing is sent.</p>" + packDetail.innerHTML;
    }
    return '<p class="effect">No pack is prepared for this action yet. Qa prepares the pack when the owner asks. ' +
      "The two pending actions above are ready to be packed.</p>";
  }

  function drawerContentForSource(sourceId) {
    var row = DATA.events.find(function (item) { return item.source_id === sourceId; });
    if (!row) return '<p class="effect">Source not found in the sample ledger.</p>';
    var amount = Number(row.amount_fils);
    return '<p class="effect">Source <strong>' + esc(row.source_id) + "</strong> for the ledger row " +
      esc(row.label) + ". This is the reference the owner can copy; there is no edit or delete on ledger rows this round.</p>" +
      '<dl class="figures">' +
      "<div><dt>Date</dt><dd>" + fmtDate(row.date) + "</dd></div>" +
      "<div><dt>Description</dt><dd>" + esc(row.label) + "</dd></div>" +
      "<div><dt>Amount</dt><dd>" + money(amount) + "</dd></div>" +
      "<div><dt>Direction</dt><dd>" + (amount > 0 ? "In" : "Out") + "</dd></div>" +
      "<div><dt>Source id</dt><dd>" + esc(row.source_id) + "</dd></div>" +
      "</div>" +
      '<button type="button" class="btn ghost" data-copy-reference="' + esc(row.source_id) + '">Copy reference</button>';
  }

  function drawerContentForChart(day, scenario) {
    var series = (DATA.series || {})[scenario] || [];
    var point = series[day];
    var closing = point ? Number(point[1]) : null;
    var iso = isoDate(new Date(START.getTime() + day * 86400000));
    var rows = DATA.events.filter(function (row) { return row.date === iso; });
    var moved = rows.map(function (row) {
      return '<div class="row-card"><div class="rc-top"><span class="rc-label">' + esc(row.label) + "</span>" +
        '<span class="rc-amount ' + (Number(row.amount_fils) > 0 ? "positive" : "negative") + '">' +
        money(Number(row.amount_fils)) + "</span></div>" +
        '<div class="rc-meta"><span>' + esc(row.source_id) + "</span></div></div>";
    }).join("");
    var detail = rows.length === 0
      ? "No ledger entry on this day. The balance is the running total; this is a gap, not a zero."
      : rows.length + " ledger row" + (rows.length === 1 ? "" : "s") + " moved it on this day:";
    return '<p class="effect">' + fmtDate(iso) + " closing cash in the " + scenario + " scenario: " +
      (closing === null ? "not available" : money(closing)) + ". " + detail + (moved ||
      '<div class="state-note">No ledger entry on this day. Gap, not zero.</div>');
  }

  function openDrawer(kicker, title, html, trigger) {
    state.drawerTrigger = trigger || document.activeElement;
    $("#drawer-kicker").textContent = kicker;
    $("#drawer-title").textContent = title;
    $("#drawer-body").innerHTML = html;
    $("#drawer").hidden = false;
    document.body.style.overflow = "hidden";
    var close = $(".drawer-close", $("#drawer"));
    if (close) close.focus();
  }

  function closeDrawer() {
    if ($("#drawer").hidden) return;
    $("#drawer").hidden = true;
    document.body.style.overflow = "";
    var trigger = state.drawerTrigger;
    state.drawerTrigger = null;
    if (trigger && typeof trigger.focus === "function") trigger.focus();
  }

  function showView(name, options) {
    options = options || {};
    if (VIEWS.indexOf(name) === -1) name = "overview";
    state.view = name;
    VIEWS.forEach(function (view) {
      var el = document.getElementById("view-" + view);
      if (el) el.hidden = view !== name;
    });
    $$("[data-nav]").forEach(function (link) {
      if (link.getAttribute("data-nav") === name) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
    try {
      history.replaceState(null, "", "#" + name);
    } catch (err) {
      /* history can be unavailable in embedded previews; the view still works */
    }
    if (options.focus !== false) {
      var heading = document.getElementById(name + "-title");
      if (heading) {
        heading.setAttribute("tabindex", "-1");
        heading.focus({ preventScroll: true });
      }
      var top = document.getElementById("view-" + name);
      if (top) top.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  }

  function bind() {
    // View links and in-page anchors.
    $$("[data-nav]").forEach(function (link) {
      link.addEventListener("click", function (event) {
        event.preventDefault();
        showView(link.getAttribute("data-nav"));
      });
    });
    // Any anchor to a view id behaves the same way.
    $$('a[href^="#view-"]').forEach(function (link) {
      link.addEventListener("click", function (event) {
        var name = link.getAttribute("href").replace("#view-", "");
        if (VIEWS.indexOf(name) !== -1) {
          event.preventDefault();
          showView(name);
        }
      });
    });

    // Period switch: ledger and forecast share the control, but only the
    // ledger re-filters rows; the forecast keeps its full chart.
    document.addEventListener("click", function (event) {
      var periodBtn = event.target.closest("[data-period]");
      if (!periodBtn) return;
      var period = Number(periodBtn.getAttribute("data-period"));
      if (PERIODS.indexOf(period) === -1) return;
      var ledger = $("#view-ledger");
      if (ledger && !ledger.hidden) {
        applyLedgerFilters(period, state.type, state.ledgerMode);
      }
      var forecast = $("#view-forecast");
      if (forecast && !forecast.hidden) {
        $$("[data-period]").forEach(function (btn) {
          if (btn.closest("#view-forecast")) {
            btn.setAttribute("aria-pressed", String(Number(btn.getAttribute("data-period")) === period));
          }
        });
        var note = $("#forecast-period-note");
        if (note) note.textContent = period + "-day window · " + fmtDate(START.date ? START.toISOString().slice(0, 10) : "2026-12-23");
      }
      try {
        var url = new URL(window.location.href);
        url.searchParams.set("period", String(period));
        history.replaceState(null, "", url.pathname + url.search + "#" + state.view);
      } catch (err) { /* ignore */ }
    });

    // Type filter.
    document.addEventListener("click", function (event) {
      var typeBtn = event.target.closest("[data-type]");
      if (!typeBtn) return;
      applyLedgerFilters(state.period, typeBtn.getAttribute("data-type"), state.ledgerMode);
    });

    // Table / rows switch.
    document.addEventListener("click", function (event) {
      var modeBtn = event.target.closest("[data-ledger-mode]");
      if (!modeBtn) return;
      applyLedgerFilters(state.period, state.type, modeBtn.getAttribute("data-ledger-mode"));
    });

    // Scenario switch.
    document.addEventListener("click", function (event) {
      var scenarioBtn = event.target.closest("[data-scenario]");
      if (!scenarioBtn) return;
      applyScenario(scenarioBtn.getAttribute("data-scenario"));
    });

    // Daily series toggle.
    document.addEventListener("click", function (event) {
      if (event.target.closest("#series-toggle")) toggleSeries();
    });

    // Gap days.
    document.addEventListener("click", function (event) {
      if (!event.target.closest("#gap-open")) return;
      var list = $("#gap-list");
      if (!list) return;
      if (list.hidden) {
        renderGaps(state.period, state.type);
        list.hidden = false;
      } else {
        list.hidden = true;
      }
    });

    // Drill-downs.
    document.addEventListener("click", function (event) {
      var cash = event.target.closest('[data-drill="cash"]');
      if (cash) {
        openDrawer("Ledger for this period", "Cash today and the rows that moved it",
          drawerContentForCash(state.period), cash);
        return;
      }
      var pack = event.target.closest("[data-open-pack]");
      if (pack) {
        openDrawer("Approval pack", "Pack for " + pack.getAttribute("data-open-pack"),
          drawerContentForPack(pack.getAttribute("data-open-pack")), pack);
        return;
      }
      var source = event.target.closest("[data-source]");
      if (source) {
        openDrawer("Source row", "Source " + source.getAttribute("data-source"),
          drawerContentForSource(source.getAttribute("data-source")), source);
        return;
      }
      var copy = event.target.closest("[data-copy-reference]");
      if (copy) {
        var reference = copy.getAttribute("data-copy-reference");
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(reference).then(function () {
            toast("Reference copied: " + reference);
          }).catch(function () {
            toast("Copy blocked. The reference is " + reference);
          });
        } else {
          toast("The reference is " + reference);
        }
        return;
      }
      var chart = event.target.closest("#chart-wrap");
      if (chart) {
        var rect = chart.getBoundingClientRect();
        var svg = chart.querySelector("svg");
        if (!svg) return;
        var vb = svg.viewBox.baseVal;
        var x = ((event.clientX - rect.left) / rect.width) * vb.width;
        var day = Math.round((x - 64) / (884 - 64) * 90);
        day = Math.max(0, Math.min(90, day));
        openDrawer("Point on the curve", fmtDate(isoDate(new Date(START.getTime() + day * 86400000))) +
          " · " + state.scenario,
          drawerContentForChart(day, state.scenario), chart);
      }
    });

    // Drawer close buttons and backdrop.
    document.addEventListener("click", function (event) {
      if (event.target.closest("[data-drawer-close]")) closeDrawer();
    });

    // Keyboard: Escape closes the drawer and returns focus to its trigger.
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !$("#drawer").hidden) {
        event.preventDefault();
        closeDrawer();
      }
    });

    // Demo state switch: presentation only. Every block shows the state that
    // was clicked; no data is read, written or sent.
    document.addEventListener("click", function (event) {
      var stateBtn = event.target.closest("[data-state]");
      if (!stateBtn) return;
      var ds = stateBtn.getAttribute("data-state");
      if (["ready", "loading", "empty", "error", "stale"].indexOf(ds) === -1) return;
      $$("[data-block]").forEach(function (block) {
        block.setAttribute("data-ds", ds);
      });
      document.body.setAttribute("data-state", ds);
      $$(".statebar button[data-state]").forEach(function (btn) {
        btn.setAttribute("aria-pressed", String(btn === stateBtn));
      });
      try {
        var url = new URL(window.location.href);
        if (ds === "ready") url.searchParams.delete("state");
        else url.searchParams.set("state", ds);
        history.replaceState(null, "", url.pathname + url.search + window.location.hash);
      } catch (err) { /* ignore */ }
      toast("Demo state: " + ds + ". Every block shows it. No data changed.");
    });

    // Initial view from the hash, then period/state from the server attributes.
    var hash = (window.location.hash || "").replace("#", "");
    var initial = VIEWS.indexOf(hash) !== -1 ? hash : state.view;
    showView(initial, { focus: false });
    var forced = body.getAttribute("data-state") || "ready";
    var initialStateBtn = document.querySelector('.statebar button[data-state="' + forced + '"]');
    if (initialStateBtn) initialStateBtn.setAttribute("aria-pressed", "true");
    if ($("#view-ledger")) {
      // Keep the ledger buttons and row visibility in step with the server
      // period, including the default 7-day opening week.
      applyLedgerFilters(state.period, "all", state.ledgerMode, false);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();