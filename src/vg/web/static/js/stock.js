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
