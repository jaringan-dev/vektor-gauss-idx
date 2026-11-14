(function () {
  var q = document.getElementById("gq");
  var items = Array.prototype.slice.call(document.querySelectorAll(".gl-item"));
  q.addEventListener("input", function () {
    var t = q.value.trim().toLowerCase();
    items.forEach(function (el) { el.style.display = !t || (el.getAttribute("data-q") || "").indexOf(t) !== -1 ? "" : "none"; });
  });
  if (location.hash) { var el = document.getElementById(location.hash.slice(1)); if (el) { el.scrollIntoView(); el.style.background = "var(--prob-bg)"; } }
})();
