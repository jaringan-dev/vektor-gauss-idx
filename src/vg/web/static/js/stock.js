/* Build "On this page" from the sections that were rendered (each has an id); a link to a folded section opens it. */
(function () {
  var toc = document.getElementById("toc"); if (!toc) return;
  var LABELS = { "price": "Overview", "summary": "Summary", "broker-map": "Broker map", "flow": "Foreign flow", "broker-days": "Broker days", "groups": "By group", "bounds": "Bounds",
                 "broker-scoring": "Scoring", "historical-edge": "Edge history", "patterns": "Patterns", "risk": "Price zones",
                 "last-sessions": "Last 10", "brokers": "Top brokers", "holders1pct": "Holders >1%", "ownership": "Ownership", "filings": "Filings", "corp": "Corp. actions" };
  var secs = [].filter.call(document.querySelectorAll("main .panel[id]"), function (s) { return LABELS[s.id]; });
  if (secs.length < 3) return;
  var ul = document.createElement("ul"), links = {}, hold = 0;
  secs.forEach(function (s) {
    var li = document.createElement("li"), a = document.createElement("a");
    a.href = "#" + s.id; a.textContent = LABELS[s.id]; links[s.id] = a;
    li.appendChild(a); ul.appendChild(li);
  });
  toc.appendChild(ul); toc.hidden = false;

  function openFor(id) { var el = document.getElementById(id); if (el && el.tagName === "DETAILS") el.open = true; }
  function mark(a) { for (var k in links) links[k].removeAttribute("aria-current"); a.setAttribute("aria-current", "location"); }
  toc.addEventListener("click", function (e) {
    var a = e.target.closest("a"); if (!a) return;
    openFor(a.hash.slice(1)); mark(a);   /* the last sections can never scroll to the top, so mark the clicked one directly */
    hold = Date.now() + 1200;             /* ...and let the jump finish before scrolling takes over again */
  });
  if (location.hash) openFor(location.hash.slice(1));

  /* Sit just under the sticky top bar and freshness strip, and keep jumped-to headings clear of all three. */
  function place() {
    var nav = parseFloat(getComputedStyle(document.body).getPropertyValue("--topnav-h")) || 0;
    var strip = document.querySelector(".strip");
    var st = strip && getComputedStyle(strip).position === "sticky" ? strip.getBoundingClientRect().height : 0;
    toc.style.top = (nav + st) + "px";
    document.documentElement.style.scrollPaddingTop = (nav + st + toc.getBoundingClientRect().height + 8) + "px";
  }
  place(); addEventListener("resize", place);

  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting || Date.now() < hold) return;
        var a = links[e.target.id]; mark(a);
        ul.scrollLeft = a.offsetLeft - ul.offsetLeft - (ul.clientWidth - a.offsetWidth) / 2;   /* sideways only: never moves the page */
      });
    }, { rootMargin: "-25% 0px -65% 0px" });
    secs.forEach(function (s) { io.observe(s); });
    addEventListener("scroll", function () {        /* back above the first section: nothing is "current" */
      if (Date.now() >= hold && secs[0].getBoundingClientRect().top > innerHeight * 0.35)
        for (var k in links) links[k].removeAttribute("aria-current");
    }, { passive: true });
  }
})();

/* Next steps: a step whose section is not on this page (no broker map, no ownership data) is left out. */
try {
  Array.prototype.forEach.call(document.querySelectorAll(".next-steps a[href^='#']"), function (a) {
    if (!document.getElementById(a.getAttribute("href").slice(1))) a.parentNode.hidden = true;
  });
} catch (e) { if (window.console) console.error(e); }

/* Broker distribution: pointing at (or tabbing to) a box brings its ribbons forward and dims the rest; a tap or Enter keeps it until the next tap. */
try {
  Array.prototype.forEach.call(document.querySelectorAll(".bdist-svg"), function (svg) {
    var lock = null;
    function show(nd) {
      var code = nd.getAttribute("data-c"), key = nd.getAttribute("data-side") === "f" ? "data-f" : "data-t", other = {};
      svg.classList.add("hl");
      Array.prototype.forEach.call(svg.querySelectorAll(".rb"), function (r) {
        var on = r.getAttribute(key) === code; r.classList.toggle("on", on);
        if (on) other[r.getAttribute(key === "data-f" ? "data-t" : "data-f")] = 1;
      });
      Array.prototype.forEach.call(svg.querySelectorAll(".nd"), function (n) {
        n.classList.toggle("on", n === nd || (n.getAttribute("data-side") !== nd.getAttribute("data-side") && !!other[n.getAttribute("data-c")]));
      });
    }
    function clear() {
      if (lock) return show(lock);
      svg.classList.remove("hl");
      Array.prototype.forEach.call(svg.querySelectorAll(".on"), function (n) { n.classList.remove("on"); });
    }
    function nodeOf(e) { return e.target.closest ? e.target.closest(".nd") : null; }
    svg.addEventListener("mouseover", function (e) { var n = nodeOf(e); if (n) show(n); });
    svg.addEventListener("mouseout", function (e) { if (nodeOf(e)) clear(); });
    svg.addEventListener("focusin", function (e) { var n = nodeOf(e); if (n) show(n); });
    svg.addEventListener("focusout", function () { clear(); });
    function toggle(n) { lock = lock === n ? null : n; lock ? show(n) : clear(); }
    svg.addEventListener("click", function (e) { var n = nodeOf(e); if (n) toggle(n); else { lock = null; clear(); } });
    svg.addEventListener("keydown", function (e) { var n = nodeOf(e); if (n && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(n); } });
  });
} catch (e) { if (window.console) console.error(e); }
