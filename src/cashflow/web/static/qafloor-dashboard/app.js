/* Ask Qafloor panel for the signed-in tenant dashboard.
 *
 * Every figure on the page is rendered by the server from the forecast code.
 * This file only opens the panel and posts a question to /chat as JSON
 * {message, csrf_token}. It never approves, rejects or sends anything.
 */
(function () {
  "use strict";

  var panel = document.getElementById("qa-panel");
  if (!panel) return;

  var ask = document.getElementById("ask");
  var closeBtn = panel.querySelector(".qa-close");
  var toggle = document.getElementById("qa-toggle");
  var working = document.getElementById("qa-working");
  var thread = document.getElementById("qa-thread");
  var empty = document.getElementById("qa-empty");
  var nums = document.getElementById("qa-nums");
  var chips = document.getElementById("qa-chips");
  var tools = document.getElementById("qa-tools");
  var errorBox = document.getElementById("qa-error");
  var form = document.getElementById("qa-form");
  var input = document.getElementById("qa-input");
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

  function openPanel() {
    panel.hidden = false;
    requestAnimationFrame(function () { panel.classList.add("open"); });
    if (ask) ask.setAttribute("aria-expanded", "true");
  }

  function closePanel() {
    panel.classList.remove("open");
    panel.hidden = true;
    if (ask) ask.setAttribute("aria-expanded", "false");
  }

  function showError(text) {
    errorBox.textContent = text;
    errorBox.hidden = false;
  }

  function clearError() {
    errorBox.textContent = "";
    errorBox.hidden = true;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function renderFigures(figures) {
    chips.textContent = "";
    var keys = Object.keys(figures || {});
    if (!keys.length) {
      nums.hidden = true;
      return;
    }
    keys.forEach(function (key) {
      chips.appendChild(el("span", "qa-chip", figures[key]));
    });
    nums.hidden = false;
  }

  function renderTools(toolList) {
    tools.textContent = "";
    var list = toolList || [];
    if (!list.length) {
      tools.hidden = true;
      return;
    }
    list.forEach(function (tool) {
      tools.appendChild(el("span", "qa-tool", String(tool)));
    });
    tools.hidden = false;
  }

  function renderWorking(reply) {
    var bits = [];
    if (reply && reply.tools && reply.tools.length) {
      bits.push("tools: " + reply.tools.join(", "));
    }
    if (reply && reply.figures && Object.keys(reply.figures).length) {
      bits.push("figures: " + Object.keys(reply.figures)
        .map(function (key) { return key + "=" + reply.figures[key]; })
        .join(" · "));
    }
    if (reply && reply.checks && reply.checks.checks) {
      var checks = reply.checks.checks;
      var stopped = checks.filter(function (item) { return item.status !== "ok"; });
      bits.push("checks: " + checks.length + " lanes"
        + (stopped.length ? ", stopped: " + stopped.map(function (item) {
          return item.area;
        }).join(", ") : ", all ok"));
    }
    working.textContent = bits.join(" · ") || "No working trace returned.";
    working.hidden = false;
  }

  function appendMessage(role, text) {
    var node = el("div", "qa-msg " + (role === "user" ? "user" : "qa"), text);
    thread.appendChild(node);
    thread.scrollTop = thread.scrollHeight;
  }

  // /chat answers with the reply text under "reply" and the rest of the
  // fields beside it; accept that shape and a bare reply object alike.
  // Never invent a figure or a sentence the server did not send.
  function unwrap(data) {
    if (!data || typeof data !== "object") return null;
    if (data.reply && typeof data.reply === "object") return data.reply;
    return {
      text: typeof data.reply === "string" ? data.reply : "",
      tools: data.tools,
      figures: data.figures,
      refused: data.refused,
      checks: data.checks,
    };
  }

  function renderReply(reply) {
    clearError();
    if (empty) empty.hidden = true;
    appendMessage("qa", reply && reply.text ? reply.text : "Qa returned no answer.");

    if (reply && reply.refused) {
      appendMessage("qa", "Qa cannot approve, reject or send. Nothing was approved, rejected or sent.");
    }

    renderFigures(reply && reply.figures);
    renderTools(reply && reply.tools);
    renderWorking(reply);

    if (reply && reply.checks && reply.checks.checks) {
      var stopped = reply.checks.checks.filter(function (item) {
        return item.status !== "ok";
      });
      if (stopped.length) {
        showError("Qa stopped " + stopped.map(function (item) {
          return item.area;
        }).join(", ") + ". No figure from those lanes is shown.");
      }
    }
  }

  function submit(message) {
    var text = String(message || "").trim();
    if (!text) {
      if (input) input.focus();
      return;
    }
    clearError();
    if (!csrf) {
      showError("The chat token is missing. Reload the page and try again.");
      return;
    }
    appendMessage("user", text);
    if (input) input.value = "";

    fetch("/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json"
      },
      body: JSON.stringify({ message: text, csrf_token: csrf })
    }).then(function (response) {
      return response.text().then(function (raw) {
        var data = null;
        try { data = raw ? JSON.parse(raw) : null; } catch (exc) { data = null; }
        if (!response.ok) {
          var reason = data && (data.reason || data.error);
          if (response.status === 403) {
            showError("The chat token is stale or missing. Reload the page and try again.");
          } else if (response.status === 401) {
            showError("You are not signed in. Sign in to chat with Qa.");
          } else if (response.status === 429) {
            showError("Too many questions. Wait a minute and try again.");
          } else {
            showError(reason || ("Qa could not answer (HTTP " + response.status + "). Nothing was approved, rejected or sent."));
          }
          return;
        }
        if (!data || data.ok !== true) {
          showError((data && (data.reason || data.error))
            || "Qa could not answer. Nothing was approved, rejected or sent.");
          return;
        }
        renderReply(unwrap(data));
      });
    }).catch(function () {
      showError("Qa could not be reached. Nothing was approved, rejected or sent. Try again.");
    });
  }

  if (ask) {
    ask.addEventListener("click", function (event) {
      event.preventDefault();
      if (panel.hidden) openPanel(); else closePanel();
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", function (event) {
    event.preventDefault();
    closePanel();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !panel.hidden) closePanel();
  });
  if (toggle) {
    toggle.addEventListener("click", function () {
      var show = working.hidden;
      working.hidden = !show;
      toggle.setAttribute("aria-expanded", show ? "true" : "false");
    });
  }
  if (input) {
    // Enter must send what is typed. Without this the first suggestion
    // button would act as the form's default submit button and Enter would
    // send "Base-case low" instead of the question in the box.
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        submit(input.value);
      }
    });
  }
  if (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var submitter = event.submitter;
      var message = "";
      if (submitter && submitter.name === "suggestion") {
        message = submitter.value;
      } else if (input) {
        message = input.value;
      }
      submit(message);
    });
  }
  if (window.location.hash === "#ask") openPanel();
})();
