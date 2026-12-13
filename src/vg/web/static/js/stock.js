/* Build "On this page" in two levels from the sections that were rendered (each has an id): a row of categories, in the same
   names and order as the category headers in the page, and under it the links of the category you are in. A link to a folded section opens it. */
(function () {
  var toc = document.getElementById("toc"); if (!toc) return;
  var GROUPS = [
    ["Overview", [["price", "Price"], ["summary", "Summary"]]],
    ["Broker flow", [["broker-map", "Broker map"], ["flow", "Foreign flow"], ["broker-days", "Broker days"], ["groups", "By group"], ["txchart", "Transaction chart"], ["retail-flow", "Retail"], ["bounds", "Bounds"], ["brokers", "Top brokers"]]],
    ["Signals & evidence", [["patterns", "Patterns"], ["broker-scoring", "Scoring"], ["historical-edge", "Edge history"]]],
    ["Price, risk & execution", [["technical", "Technical"], ["risk", "Price zones"], ["execution", "Liquidity"], ["last-sessions", "Last 10"]]],
    ["Ownership", [["holders1pct", "Holders >1%"], ["ownership", "KSEI"], ["filings", "Filings"], ["insider-feed", "Insider"]]],
    ["Fundamentals & actions", [["financials", "Financials"], ["corp", "Corp. actions"]]]
  ];
  var secs = [], links = {}, owner = {}, tabs = [], subs = [], cur = -1, hold = 0;
  var bar = document.createElement("div"); bar.className = "toc-tabs";
  GROUPS.forEach(function (g) {
    var items = g[1].filter(function (x) { var el = document.getElementById(x[0]); return el && el.closest("main"); });
    if (!items.length) return;
    var gi = subs.length, tab = document.createElement("button"), ul = document.createElement("ul");
    tab.type = "button"; tab.textContent = g[0]; tab.dataset.g = gi;
    ul.className = "toc-sub"; ul.hidden = true;
    items.forEach(function (x) {
      var el = document.getElementById(x[0]), it = document.createElement("li"), a = document.createElement("a");
      a.href = "#" + x[0]; a.textContent = x[1]; links[x[0]] = a; owner[x[0]] = gi; secs.push(el);
      it.appendChild(a); ul.appendChild(it);
    });
    tabs.push(tab); subs.push(ul); bar.appendChild(tab);
  });
  if (secs.length < 3) return;
  toc.appendChild(bar); subs.forEach(function (u) { toc.appendChild(u); }); toc.hidden = false;

  /* The bar's height can change with the category in view (a category with one link vs. seven), so it is measured again after each switch. */
  function show(gi) {
    if (gi === cur) return;
    cur = gi;
    tabs.forEach(function (t, i) { if (i === gi) t.setAttribute("aria-current", "true"); else t.removeAttribute("aria-current"); subs[i].hidden = i !== gi; });
    place();
  }
  function openFor(id) { var el = document.getElementById(id); if (el && el.tagName === "DETAILS") el.open = true; }
  function mark(a) {
    for (var k in links) links[k].removeAttribute("aria-current");
    a.setAttribute("aria-current", "location"); show(owner[a.hash.slice(1)]);
  }
  toc.addEventListener("click", function (e) {
    var t = e.target.closest("button");
    if (t && toc.contains(t)) {                                  /* a category: go to its first link that is still shown */
      var first = Array.prototype.filter.call(subs[+t.dataset.g].querySelectorAll("a"), function (x) { return !x.hidden; })[0];
      if (first) first.click(); else show(+t.dataset.g);
      return;
    }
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
  show(0); addEventListener("resize", place);

  /* Arriving with #section in the address (a link such as /stock/BBCA#technical): the browser scrolls there smoothly with the padding
     of before this bar existed, so the heading ended under the bar (BBCA 13 Dec 2026: panel at 121 px, bar 196 px tall), and that
     animation outlives any jump made while the page loads. So: mark the section (the bar takes its category's height), then wait until the
     page has loaded and the scrolling has stopped, and if the heading is still out of place jump once, without animation. Never after the
     reader has scrolled, tapped or pressed a key. */
  var start = location.hash.slice(1);
  if (links[start]) {
    var target = document.getElementById(start), touched = false, lastY = -1, tries = 0;
    ["wheel", "touchstart", "keydown", "mousedown"].forEach(function (k) {
      addEventListener(k, function () { touched = true; }, { once: true, passive: true });
    });
    mark(links[start]); hold = Date.now() + 1200;
    var settle = function () {
      if (touched) return;
      var y = window.scrollY;
      if (y !== lastY && tries++ < 30) { lastY = y; setTimeout(settle, 150); return; }      /* still moving: look again (at most ~4.5 s) */
      var want = parseFloat(document.documentElement.style.scrollPaddingTop) || 0;
      if (Math.abs(target.getBoundingClientRect().top - want) > 4) {
        mark(links[start]); hold = Date.now() + 1200;
        target.scrollIntoView({ block: "start", behavior: "instant" });
      }
    };
    if (document.readyState === "complete") settle(); else addEventListener("load", settle, { once: true });
  }

  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting || Date.now() < hold) return;
        var a = links[e.target.id]; mark(a);
        var ul = subs[owner[e.target.id]];
        ul.scrollLeft = a.offsetLeft - ul.offsetLeft - (ul.clientWidth - a.offsetWidth) / 2;   /* sideways only: never moves the page */
      });
    }, { rootMargin: "-25% 0px -65% 0px" });
    secs.forEach(function (s) { io.observe(s); });
    addEventListener("scroll", function () {        /* back above the first section: nothing is "current" */
      if (Date.now() >= hold && secs[0].getBoundingClientRect().top > innerHeight * 0.35) {
        for (var k in links) links[k].removeAttribute("aria-current");
        show(0);
      }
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
