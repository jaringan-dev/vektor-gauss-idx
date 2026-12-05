(function () {   /* Rp / % view of the two retail boxes: both lists are already in the page, this only shows one of them */
  var KEY = "vg-rf-view";
  function show(box, view) {
    box.querySelectorAll("[data-rf-view]").forEach(function (el) { el.hidden = el.getAttribute("data-rf-view") !== view; });
    box.querySelectorAll("[data-rf-set]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-rf-set") === view ? "true" : "false"); });
  }
  var saved = "rp";
  try { saved = localStorage.getItem(KEY) === "pct" ? "pct" : "rp"; } catch (e) {}
  document.querySelectorAll("[data-rf-box]").forEach(function (box) {
    var toggle = box.querySelector(".rf-toggle");
    if (!toggle) return;
    toggle.hidden = false;
    show(box, saved);
    toggle.addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-rf-set]");
      if (!b) return;
      var view = b.getAttribute("data-rf-set");
      document.querySelectorAll("[data-rf-box]").forEach(function (x) { show(x, view); });   /* both boxes switch together */
      try { localStorage.setItem(KEY, view); } catch (e) {}
    });
  });
})();
