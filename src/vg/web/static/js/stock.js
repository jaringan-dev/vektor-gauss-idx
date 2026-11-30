/* Build "On this page" from the sections that were rendered (each has an id), grouped like the page's categories; a link to a folded section opens it. */
(function () {
  var toc = document.getElementById("toc"); if (!toc) return;
  var GROUPS = [
    ["Overview", [["price", "Price"], ["summary", "Summary"]]],
    ["Broker flow", [["broker-map", "Broker map"], ["flow", "Foreign flow"], ["broker-days", "Broker days"], ["groups", "By group"], ["retail-flow", "Retail"], ["bounds", "Bounds"], ["brokers", "Top brokers"]]],
    ["Signals", [["patterns", "Patterns"], ["broker-scoring", "Scoring"], ["historical-edge", "Edge history"]]],
    ["Price & risk", [["risk", "Price zones"], ["execution", "Liquidity"], ["last-sessions", "Last 10"]]],
    ["Ownership", [["holders1pct", "Holders >1%"], ["ownership", "KSEI"], ["filings", "Filings"], ["insider-feed", "Insider"]]],
    ["Fundamentals", [["financials", "Financials"], ["corp", "Corp. actions"]]]
  ];
  var secs = [], ul = document.createElement("ul"), links = {}, hold = 0;
  GROUPS.forEach(function (g) {
    var items = g[1].filter(function (x) { var el = document.getElementById(x[0]); return el && el.closest("main"); });
    if (!items.length) return;
    var li = document.createElement("li"), name = document.createElement("span"), inner = document.createElement("ul");
    li.className = "toc-group"; name.className = "toc-cat"; name.textContent = g[0];
    items.forEach(function (x) {
      var el = document.getElementById(x[0]), it = document.createElement("li"), a = document.createElement("a");
      a.href = "#" + x[0]; a.textContent = x[1]; links[x[0]] = a; secs.push(el);
      it.appendChild(a); inner.appendChild(it);
    });
    li.appendChild(name); li.appendChild(inner); ul.appendChild(li);
  });
  if (secs.length < 3) return;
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
