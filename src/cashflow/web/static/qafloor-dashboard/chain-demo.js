/* The chain screen, drawn from the run the server produced.
 * Every event is rendered from /demo/chain/run/<id>. Nothing here animates on a
 * timer: the poll only copies events that already happened. All text goes into
 * the DOM with textContent, never innerHTML, so a run cannot inject markup. */
(function () {
  "use strict";

  var data = null;
  var raw = document.getElementById("run-data");
  if (raw) {
    try { data = JSON.parse(raw.textContent); } catch (e) { data = null; }
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = String(text);
    return node;
  }

  var ORDER = ["lead", "cash", "invoices", "forecast", "controller", "lead-return"];

  function statusClass(ev) {
    if (ev.status === "failed") return "failed";
    if (ev.status === "sent_back") return "sent_back";
    return "done";
  }

  function statusText(ev) {
    if (ev.status === "failed") return "failed";
    if (ev.status === "sent_back") return "sent back";
    if (ev.status === "blocked") return "blocked";
    return "done";
  }

  function renderChain(run) {
    if (!run) return;
    var byAgent = {};
    (run.events || []).forEach(function (ev) {
      if (!byAgent[ev.agent]) byAgent[ev.agent] = [];
      byAgent[ev.agent].push(ev);
    });
    ORDER.forEach(function (agent) {
      var ul = document.querySelector('ul[data-events="' + agent + '"]');
      var st = document.getElementById("st-" + agent);
      if (!ul) return;
      while (ul.firstChild) ul.removeChild(ul.firstChild);
      var list = byAgent[agent] || [];
      if (agent === "lead-return") {
        list = (run.events || []).filter(function (ev) {
          return ev.phase === "lead" && ev.agent === "lead";
        });
      }
      list.forEach(function (ev) {
        var li = document.createElement("li");
        li.className = statusClass(ev);
        li.appendChild(document.createTextNode(ev.title));
        if (ev.tool) {
          li.appendChild(document.createTextNode(" ["));
          li.appendChild(el("span", "tool", ev.tool));
          li.appendChild(document.createTextNode("]"));
        }
        if (ev.figure) {
          li.appendChild(document.createTextNode(" "));
          li.appendChild(el("span", "fig", ev.figure));
        }
        li.appendChild(document.createTextNode(" \u00b7 " + ev.detail));
        ul.appendChild(li);
      });
      if (st) {
        var last = list.length ? list[list.length - 1] : null;
        st.textContent = last ? statusText(last) : "waiting";
        st.className = "status" + (last ? " " + statusClass(last) : "");
      }
    });
    var timeline = document.getElementById("timeline");
    if (timeline) {
      while (timeline.firstChild) timeline.removeChild(timeline.firstChild);
      (run.events || []).forEach(function (ev) {
        var li = document.createElement("li");
        li.appendChild(el("span", "phase", ev.phase));
        li.appendChild(document.createTextNode(ev.title));
        if (ev.figure) li.appendChild(document.createTextNode(" \u00b7 " + ev.figure));
        timeline.appendChild(li);
      });
    }
  }

  function renderAnswer(run) {
    var box = document.getElementById("answer-body");
    var empty = document.getElementById("answer-empty");
    if (!run || (run.status !== "delivered" && run.status !== "ready")) {
      if (empty) empty.hidden = false;
      if (box) box.hidden = true;
      return;
    }
    if (empty) empty.hidden = true;
    if (box) box.hidden = false;
    var text = document.getElementById("answer-text");
    if (text) text.textContent = run.answer || "";

    var choices = document.getElementById("choices");
    if (choices) {
      while (choices.firstChild) choices.removeChild(choices.firstChild);
      ["Offer the 2 percent early payment",
       "Wait for the invoice on its due date",
       "Hold the early payment only if the customer accepts"].forEach(function (c) {
        var li = document.createElement("li");
        li.appendChild(el("b", null, c));
        choices.appendChild(li);
      });
    }

    var advice = document.getElementById("advice");
    if (advice) {
      advice.textContent = "One advice: offer the 2 percent early payment, because lateness is the only case that goes negative.";
    }

    var sources = document.getElementById("sources");
    if (sources) {
      while (sources.firstChild) sources.removeChild(sources.firstChild);
      (run.events || []).forEach(function (ev) {
        if (!ev.figure) return;
        var row = document.createElement("div");
        row.appendChild(el("span", null, ev.agent + " \u00b7 " + ev.title));
        row.appendChild(el("span", "v", ev.figure));
        sources.appendChild(row);
      });
    }

    var btn = document.getElementById("approve-btn");
    if (btn) {
      if (run.approval && run.approval.state === "done") {
        btn.disabled = true;
        btn.textContent = "Approved, work done once";
      } else if (run.status === "ready" || run.status === "delivered") {
        btn.disabled = false;
        btn.textContent = "Approve this run";
      } else {
        btn.disabled = true;
        btn.textContent = "Waiting for the Controller";
      }
    }
    var note = document.getElementById("approve-note");
    if (note && run.approval && run.approval.state === "done") {
      note.textContent = "The Director approved this run with the session's CSRF token. The simulated work was done once. Nobody can approve through chat, voice, Telegram or a file.";
    }
  }

  function renderAll(run) {
    renderChain(run);
    renderAnswer(run);
  }

  if (data) {
    renderAll(data);
    var timer = setInterval(function () {
      if (!data || !data.run_id) return;
      fetch("/demo/chain/run/" + encodeURIComponent(data.run_id), { headers: { "Accept": "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (run) { if (run) { data = run; renderAll(run); } })
        .catch(function () { /* a failed poll must not stop the page */ });
    }, 1500);
    window.addEventListener("beforeunload", function () { clearInterval(timer); });
  }

  var fileInput = document.getElementById("file");
  var uploadState = document.getElementById("upload-state");
  if (fileInput && uploadState) {
    fileInput.addEventListener("change", function () {
      var f = fileInput.files && fileInput.files[0];
      uploadState.textContent = f ? f.name + " (" + Math.ceil(f.size / 1024) + " KB)" : "No file attached";
    });
  }
})();