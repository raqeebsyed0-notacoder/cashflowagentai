(function () {
  var root = document.documentElement;
  var slot = document.querySelector("[data-theme-slot]");
  if (!slot) return;

  function current() {
    return root.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function build() {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "theme-switch";
    button.setAttribute("role", "switch");

    var track = document.createElement("span");
    track.className = "theme-switch__track";
    track.setAttribute("aria-hidden", "true");

    var thumb = document.createElement("span");
    thumb.className = "theme-switch__thumb";

    var label = document.createElement("span");
    label.className = "theme-switch__label";

    track.appendChild(thumb);
    button.appendChild(track);
    button.appendChild(label);

    button.addEventListener("click", function () {
      var next = current() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try {
        window.localStorage.setItem("cf-theme", next);
      } catch (error) {
        /* The page still works for this visit; persistence is best-effort. */
      }
      render();
    });

    slot.appendChild(button);
    return button;
  }

  var button = build();
  var label = button.querySelector(".theme-switch__label");

  function render() {
    var theme = current();
    var dark = theme === "dark";
    button.setAttribute("aria-checked", dark ? "true" : "false");
    button.setAttribute(
      "aria-label",
      dark
        ? "Theme: Dark. Activate to switch to light."
        : "Theme: Light. Activate to switch to dark."
    );
    button.setAttribute("title", dark ? "Switch to light theme" : "Switch to dark theme");
    label.textContent = dark ? "Dark" : "Light";
  }

  render();

  window.addEventListener("storage", function (event) {
    if (event.key !== "cf-theme" || (event.newValue !== "light" && event.newValue !== "dark")) {
      return;
    }
    root.setAttribute("data-theme", event.newValue);
    render();
  });
})();