try {
  /* Search-as-you-type: /api/suggest after a short pause; arrows move, Enter opens the highlighted item, Escape closes.
     Enter with nothing highlighted submits the form as before (/search), so the box works without this script too.
     Wired to every search box that has a list: the top bar (q-global) and, since 22 Nov 2026, the big box on / (q-hero), which
     shipped without it for an hour and was missed at once. */
  function suggestBox(inputId, listId, optPrefix) {
    var input = document.getElementById(inputId), list = document.getElementById(listId);
    if (!input || !list || !window.fetch) return;
    var items = [], active = -1, timer = null, seq = 0;
    var KIND = { stock: "Stock", pattern: "Pattern", term: "Term" };
    function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); }
    function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1; }
    function mark(i) {
      var opts = list.querySelectorAll("[role=option]");
      Array.prototype.forEach.call(opts, function (o, j) { o.setAttribute("aria-selected", j === i ? "true" : "false"); });
      active = i;
      if (i >= 0 && opts[i]) { input.setAttribute("aria-activedescendant", opts[i].id); opts[i].scrollIntoView({ block: "nearest" }); }
      else input.removeAttribute("aria-activedescendant");
    }
    function render(data) {
      items = data.items || [];
      if (!items.length) { list.innerHTML = '<li class="sep" role="presentation">No match — press Enter to search everything</li>'; }
      else {
        list.innerHTML = items.map(function (it, i) {
          var price = it.kind === "stock" && (it.close || it.chg)
            ? '<span class="p">' + esc(it.close || "") + (it.chg ? ' <span class="' + esc(it.dir || "") + '">' + esc(it.chg) + "</span>" : "") + "</span>" : "";
          return '<li role="option" id="' + optPrefix + i + '" aria-selected="false" data-i="' + i + '"><span class="k">' + KIND[it.kind] +
            '</span><span class="l">' + esc(it.label) + "</span>" +
            (it.hsc ? '<span class="hscb" title="On the official high-shareholding-concentration (HSC) list: a risk marker">HSC</span>' : "") +
            '<span class="s">' + esc(it.sub) + "</span>" + price + "</li>";
        }).join("");
      }
      list.hidden = false; input.setAttribute("aria-expanded", "true"); active = -1;
    }
    function ask() {
      var q = input.value.trim(), mine = ++seq;
      if (!q) { close(); return; }
      fetch("/api/suggest?q=" + encodeURIComponent(q), { headers: { accept: "application/json" }, credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (d && mine === seq && input.value.trim()) render(d); })
        .catch(function () {});
    }
    function go(i) { if (items[i]) window.location.href = items[i].href; }
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(ask, 150); });
    input.addEventListener("keydown", function (e) {
      if (list.hidden) { if (e.key === "ArrowDown" && input.value.trim()) { ask(); e.preventDefault(); } return; }
      if (e.key === "ArrowDown") { mark(Math.min(active + 1, items.length - 1)); e.preventDefault(); }
      else if (e.key === "ArrowUp") { mark(Math.max(active - 1, -1)); e.preventDefault(); }
      else if (e.key === "Enter" && active >= 0) { e.preventDefault(); go(active); }
      else if (e.key === "Escape") { close(); e.preventDefault(); }
    });
    list.addEventListener("mousedown", function (e) {
      var li = e.target.closest ? e.target.closest("[role=option]") : null;
      if (li) { e.preventDefault(); go(+li.getAttribute("data-i")); }
    });
    input.addEventListener("blur", function () { setTimeout(close, 120); });
  }
  suggestBox("q-global", "q-sug", "q-opt-");
  suggestBox("q-hero", "q-hero-sug", "qh-opt-");
} catch (e) { if (window.console) console.error(e); }

try {
  /* Theme button: Auto -> Light -> Dark -> Auto. */
  (function () {
    var btn = document.getElementById("theme-btn"); if (!btn) return;
    var root = document.documentElement, order = ["auto", "light", "dark"];
    var labels = { auto: "◐ Auto", light: "☀ Light", dark: "☾ Dark" };
    function current() { var t = root.getAttribute("data-theme"); return t === "light" || t === "dark" ? t : "auto"; }
    function show() { var c = current(); btn.textContent = labels[c]; btn.setAttribute("aria-label", "Colour theme: " + c + ". Press to change."); }
    btn.addEventListener("click", function () {
      var next = order[(order.indexOf(current()) + 1) % order.length];
      if (next === "auto") root.removeAttribute("data-theme"); else root.setAttribute("data-theme", next);
      try { if (next === "auto") localStorage.removeItem("vg-theme"); else localStorage.setItem("vg-theme", next); } catch (e) {}
      show();
    });
    show();
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  /* Palette button: Azure Slate (default) -> Indigo -> Light -> Slate, kept in localStorage "vg-palette"; the <head> script applies it
     before paint. "Light" is stored as "neutral" so it never reads like the theme's light mode. */
  (function () {
    var btn = document.getElementById("palette-btn"); if (!btn) return;
    var root = document.documentElement;
    var order = ["azure", "indigo", "neutral", "slate"];
    var names = { azure: "Azure Slate", indigo: "Indigo", neutral: "Light", slate: "Slate" };
    function current() { var p = root.getAttribute("data-palette"); return order.indexOf(p) > 0 ? p : "azure"; }
    function show() { var c = current(); btn.textContent = "◆ " + names[c]; btn.setAttribute("aria-label", "Colour palette: " + names[c] + ". Press to change."); }
    btn.addEventListener("click", function () {
      var next = order[(order.indexOf(current()) + 1) % order.length];
      if (next === "azure") root.removeAttribute("data-palette"); else root.setAttribute("data-palette", next);
      try { if (next === "azure") localStorage.removeItem("vg-palette"); else localStorage.setItem("vg-palette", next); } catch (e) {}
      show();
    });
    show();
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  /* Ctrl K / Cmd K: jump to the search box at the top (as on most research sites). The home page has no top box, only the big one. */
  (function () {
    var q = document.getElementById("q-global") || document.getElementById("q-hero"); if (!q) return;
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "k" || e.key === "K")) { e.preventDefault(); q.focus(); q.select(); }
    });
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  /* Recent stocks: a stock page adds its code to localStorage "vg-recent" (newest first, unique, at most 6); the sidebar lists them.
     Codes only, no prices, so nothing new is read from the server. Built with textContent; blocked storage = no list. */
  (function () {
    var KEY = "vg-recent", MAX = 6, list = [];
    try { list = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { return; }
    if (!Array.isArray(list)) list = [];
    list = list.filter(function (t) { return typeof t === "string" && /^[A-Z0-9]{1,8}$/.test(t); });
    var m = location.pathname.match(/^\/stock\/([A-Za-z0-9]{1,8})\/?$/);
    if (m) {
      var code = m[1].toUpperCase();
      list = [code].concat(list.filter(function (t) { return t !== code; })).slice(0, MAX);
      try { localStorage.setItem(KEY, JSON.stringify(list)); } catch (e) {}
    }
    var nav = document.getElementById("recent"); if (!nav || !list.length) return;
    var ul = nav.querySelector("ul");
    list.forEach(function (t) {
      var li = document.createElement("li"), a = document.createElement("a");
      a.href = "/stock/" + encodeURIComponent(t); a.title = t;
      var ico = document.createElement("span"); ico.className = "ico"; ico.setAttribute("aria-hidden", "true"); ico.textContent = "↺";
      var lbl = document.createElement("span"); lbl.className = "lbl"; lbl.textContent = t;
      a.appendChild(ico); a.appendChild(lbl); li.appendChild(a); ul.appendChild(li);
    });
    nav.hidden = false;
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  /* Long lists on a phone: show the first 15 rows (a table may ask for fewer with data-keep, and a plain wide table opts in with data-fold),
     the rest behind one button, so the page stays short. A pattern's rows stay together: the fold falls where the next pattern starts.
     Without JavaScript, and on wide screens, every row stays visible. The server-paged screener is left alone. */
  (function () {
    [].slice.call(document.querySelectorAll("table.cards, table[data-fold]")).forEach(function (t) {
      if (t.id === "screener" || t.closest("#screener")) return;
      var KEEP = parseInt(t.getAttribute("data-keep") || t.getAttribute("data-fold"), 10) || 15;   /* big cards and wide tables ask for fewer */
      var rows = [].slice.call(t.querySelectorAll("tbody > tr")).filter(function (r) { return r.cells.length > 1 && !r.querySelector("#nomatch"); });   /* a one-cell row is a note, not data */
      if (rows.length <= KEEP + 5) return;
      var cut = KEEP;
      while (cut < rows.length) {                                       /* move to the start of the next group (a row whose first cell has content) */
        var c0 = rows[cut].cells[0];
        if (c0 && (c0.textContent.trim() || c0.querySelector("a, svg, img"))) break;
        cut++;
      }
      if (cut >= rows.length) return;
      rows.slice(cut).forEach(function (r) { r.classList.add("m-more"); });
      t.classList.add("cut");
      var b = document.createElement("button");
      b.type = "button"; b.className = "cut-btn";
      b.textContent = "Show all " + rows.length + " (" + (rows.length - cut) + " more)";
      b.addEventListener("click", function () {
        t.classList.remove("cut");
        b.parentNode.removeChild(b);
      });
      t.parentNode.insertBefore(b, t.nextSibling);
    });
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  /* Wide tables. A box (.panel, .table-scroll) whose table is wider than the box scrolls sideways. First try slimmer cell padding; if the
     table still does not fit, mark the box (class xscroll): sticky first column, edge shadows, a keyboard-focusable scroll region and a
     one-line hint. Re-checked when the window is resized or a folded section opens. Nothing here changes any number. */
  (function () {
    var made = [];
    function tableOf(b) {
      var ts = b.querySelectorAll("table");           /* table.cards is an ordinary table on wide screens; on phones it becomes cards and never overflows */
      for (var i = 0; i < ts.length; i++) if (ts[i].offsetWidth > b.clientWidth - 30) return ts[i];
      return null;
    }
    function over(b) { return b.scrollWidth > b.clientWidth + 2; }
    function edges(b) {
      b.classList.toggle("more-l", b.scrollLeft > 2);
      b.classList.toggle("more-r", b.scrollLeft + b.clientWidth < b.scrollWidth - 2);
    }
    function reset() {
      made.forEach(function (m) {
        m.box.classList.remove("xscroll", "xlite", "compact", "more-l", "more-r");
        if (m.hint && m.hint.parentNode) m.hint.parentNode.removeChild(m.hint);
        if (m.aria) { m.box.removeAttribute("tabindex"); m.box.removeAttribute("role"); m.box.removeAttribute("aria-label"); }
        if (m.fn) m.box.removeEventListener("scroll", m.fn);
      });
      made = [];
    }
    function run() {
      reset();
      [].slice.call(document.querySelectorAll(".panel, .table-scroll")).forEach(function (b) {
        if (!over(b) || !tableOf(b)) return;
        b.classList.add("compact");
        var t = tableOf(b);
        if (!over(b) || !t) { made.push({ box: b }); return; }          /* slimmer padding was enough */
        b.classList.add("xscroll");
        if (b.classList.contains("table-scroll")) b.classList.add("xlite");
        if (!over(b)) { made.push({ box: b }); return; }                /* the capped first column was enough: nothing to scroll, no hint */
        var h = null;
        if (!b.classList.contains("xlite")) {
          h = document.createElement("p");
          h.className = "xhint"; h.textContent = "Wide table: scroll sideways to see every column. The first column stays in view.";
          t.parentNode.insertBefore(h, t);
        }
        var aria = !b.hasAttribute("role");
        if (aria) {
          b.setAttribute("tabindex", "0"); b.setAttribute("role", "region");
          b.setAttribute("aria-label", (t.getAttribute("aria-label") || "Table") + ", scrolls sideways");
        }
        var fn = function () { edges(b); };
        b.addEventListener("scroll", fn, { passive: true });
        made.push({ box: b, hint: h, fn: fn, aria: aria });
        edges(b);
      });
    }
    var timer = null;
    function later() { clearTimeout(timer); timer = setTimeout(run, 150); }
    window.addEventListener("load", run); window.addEventListener("resize", later);
    document.addEventListener("toggle", later, true);
    if (document.readyState === "complete") run();
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  /* Sidebar: wide screens collapse to icons (remembered in localStorage); narrow screens use the Menu button instead. */
  (function () {
    var btn = document.getElementById("side-toggle"), root = document.documentElement; if (!btn) return;
    function collapsed() { return root.getAttribute("data-side") === "collapsed"; }
    function show() {
      var c = collapsed(); btn.setAttribute("aria-expanded", c ? "false" : "true");
      btn.setAttribute("aria-label", c ? "Expand the sidebar" : "Collapse the sidebar");
      var l = btn.querySelector(".lbl"); if (l) l.textContent = c ? "Expand" : "Collapse";
    }
    btn.addEventListener("click", function () {
      if (collapsed()) root.removeAttribute("data-side"); else root.setAttribute("data-side", "collapsed");
      try { if (collapsed()) localStorage.setItem("vg-side", "collapsed"); else localStorage.removeItem("vg-side"); } catch (e) {}
      show();
    });
    show();
  })();
} catch (e) { if (window.console) console.error(e); }

try {
  (function () {
    var btn = document.getElementById("menu-btn"), side = document.getElementById("sidebar");
    if (!btn || !side) return;
    function set(open) { side.classList.toggle("open", open); btn.setAttribute("aria-expanded", open ? "true" : "false"); }
    btn.addEventListener("click", function () { set(!side.classList.contains("open")); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && side.classList.contains("open")) { set(false); btn.focus(); }
    });
  })();
} catch (e) { if (window.console) console.error(e); }

/* Text columns read from the left. The stylesheet right-aligns every column after the first (right for numbers); a column whose
   cells are mostly words (a name, a verdict, a note) is marked t-left so its heading and cells line up on the left edge instead.
   Nothing here changes a number or a label. Skipped: tables with merged cells, the calendar and the coverage grid. */
try {
  (function () {
    var WORD = /[A-Za-z\u00C0-\u024F]{4,}/;
    [].slice.call(document.querySelectorAll("table")).forEach(function (t) {
      if (t.matches(".cal, .cov, .matrix") || t.querySelector("[colspan], [rowspan]")) return;
      var rows = [].slice.call(t.tBodies.length ? t.tBodies[0].rows : []);
      if (!rows.length || rows.length > 400) return;
      var cols = rows[0].cells.length;
      for (var c = 1; c < cols; c++) {
        var filled = 0, words = 0;
        for (var r = 0; r < rows.length; r++) {
          var cell = rows[r].cells[c]; if (!cell) continue;
          var txt = (cell.textContent || "").trim(); if (!txt) continue;
          filled++; if (WORD.test(txt)) words++;
        }
        if (filled && words / filled >= 0.6) {
          [].slice.call(t.rows).forEach(function (row) { var cell = row.cells[c]; if (cell) cell.classList.add("t-left"); });
        }
      }
    });
  })();
} catch (e) { if (window.console) console.error(e); }
