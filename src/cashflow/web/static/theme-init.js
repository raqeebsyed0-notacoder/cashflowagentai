(function () {
  // Qafloor is dark-only: one canvas, one palette. This sets the attribute
  // before first paint so no page ever flashes a light canvas.
  document.documentElement.setAttribute("data-theme", "dark");
})();
