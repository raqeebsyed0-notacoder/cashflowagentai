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

/* CSV import drawer for the signed-in tenant dashboard.
 *
 * The file is posted as multipart/form-data to /import with the tenant's CSRF
 * token. The server runs the existing importer and returns a preview; this
 * script only renders what the server sent. It never writes a ledger and never
 * approves, sends or changes anything.
 */
(function () {
  "use strict";

  var panel = document.getElementById("import-panel");
  if (!panel) return;

  var openBtn = document.getElementById("import-open");
  var closeBtn = document.getElementById("import-close");
  var form = document.getElementById("import-form");
  var fileInput = document.getElementById("import-file");
  var confirmBox = document.getElementById("import-confirm");
  var submitBtn = document.getElementById("import-submit");
  var result = document.getElementById("import-result");
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  var MAX_BYTES = 262144; // mirrors the server limit

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function showError(text) {
    result.textContent = "";
    result.appendChild(el("p", "import-error", text));
    result.hidden = false;
  }

  function renderResult(data) {
    result.textContent = "";
    if (!data) {
      showError("The server returned no result. Nothing was imported.");
      return;
    }
    if (!data.ok) {
      var first = data.errors && data.errors.length ? data.errors[0].message : "The file was refused.";
      showError(first + " Nothing was imported.");
      if (data.errors && data.errors.length > 1) {
        result.appendChild(el("p", "import-note",
          data.errors.length + " rows or rules need a fix before this file can be imported."));
      }
      return;
    }
    result.appendChild(el("h3", "import-result-title",
      data.row_count + (data.row_count === 1 ? " row checked" : " rows checked")));
    var totals = el("div", "import-totals");
    function addTotal(label, values) {
      var values_ = values || {};
      var keys = Object.keys(values_);
      if (!keys.length) return;
      var box = el("div", "import-total");
      box.appendChild(el("p", "k", label));
      box.appendChild(el("p", "v",
        keys.map(function (currency) { return currency + " " + values_[currency]; }).join("  ·  ")));
      totals.appendChild(box);
    }
    addTotal("In", data.totals_in);
    addTotal("Out", data.totals_out);
    addTotal("VAT in", data.totals_vat_in);
    addTotal("VAT out", data.totals_vat_out);
    result.appendChild(totals);
    if (data.duplicate_rows && data.duplicate_rows.length) {
      result.appendChild(el("p", "import-note",
        data.duplicate_rows.length + " duplicate row(s) skipped: " + data.duplicate_rows.join(", ")));
    }
    if (data.rows_truncated) {
      result.appendChild(el("p", "import-note",
        "Showing the first 200 rows. The totals cover all " + data.row_count + " rows."));
    }
    result.hidden = false;
  }

  function submitImport(event) {
    event.preventDefault();
    result.hidden = true;
    result.textContent = "";
    if (!fileInput || !fileInput.files || !fileInput.files[0]) {
      showError("Choose a CSV file first.");
      return;
    }
    var file = fileInput.files[0];
    if (file.size > MAX_BYTES) {
      showError("The file is too large. Maximum 256 KB.");
      return;
    }
    var label = form.querySelector('input[name="data_label"]:checked');
    var data = new FormData();
    data.append("file", file, file.name || "import.csv");
    data.append("data_label", label ? label.value : "sample");
    if (label && label.value === "real") {
      if (!confirmBox || !confirmBox.checked) {
        showError("Real data needs the confirmation tick.");
        return;
      }
      data.append("real_confirm", "yes");
    }
    if (!csrf) {
      showError("The page token is missing. Reload the page and try again.");
      return;
    }
    data.append("csrf_token", csrf);

    submitBtn.disabled = true;
    var label_text = submitBtn.textContent;
    submitBtn.textContent = "Checking…";
    fetch("/import", { method: "POST", body: data })
      .then(function (response) {
        return response.text().then(function (raw) {
          var data = null;
          try { data = raw ? JSON.parse(raw) : null; } catch (exc) { data = null; }
          if (!response.ok) {
            showError((data && data.reason) || ("Import refused (HTTP " + response.status + "). Nothing was imported."));
            return;
          }
          renderResult(data);
        });
      })
      .catch(function () {
        showError("Could not reach the server. Nothing was imported. Try again.");
      })
      .then(function () {
        submitBtn.disabled = false;
        submitBtn.textContent = label_text;
      });
  }

  if (openBtn) openBtn.addEventListener("click", function (event) {
    event.preventDefault();
    panel.hidden = false;
    requestAnimationFrame(function () { panel.classList.add("open"); });
    openBtn.setAttribute("aria-expanded", "true");
    if (fileInput) fileInput.focus();
  });
  if (closeBtn) closeBtn.addEventListener("click", function (event) {
    event.preventDefault();
    panel.classList.remove("open");
    panel.hidden = true;
    if (openBtn) openBtn.setAttribute("aria-expanded", "false");
  });
  if (form) form.addEventListener("submit", submitImport);
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !panel.hidden) {
      panel.classList.remove("open");
      panel.hidden = true;
      if (openBtn) openBtn.setAttribute("aria-expanded", "false");
    }
  });
  if (window.location.hash === "#import") {
    panel.hidden = false;
    panel.classList.add("open");
    if (openBtn) openBtn.setAttribute("aria-expanded", "true");
  }
})();
