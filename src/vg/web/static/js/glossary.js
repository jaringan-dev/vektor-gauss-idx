try {
  /* Explain-in-place: a click (or Enter) on any dotted term opens a card; without JS the link goes to /guide. */
  (function () {
    var data = {};
    try { data = JSON.parse(document.getElementById("gl-data").textContent || "{}"); } catch (e) {}
    var card = document.createElement("div");
    card.id = "gl-card"; card.setAttribute("role", "dialog"); card.setAttribute("aria-label", "Term explanation"); card.hidden = true;
    document.body.appendChild(card);
    var current = null;
    function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); }
    function firstSentence(s) { var i = s.indexOf(". "); return i > 0 ? s.slice(0, i + 1) : s; }
    Array.prototype.forEach.call(document.querySelectorAll("a[data-term]"), function (a) {
      var d = data[a.getAttribute("data-term")];
      if (d && !a.getAttribute("title")) a.setAttribute("title", firstSentence(d.short));
      a.setAttribute("aria-haspopup", "dialog");
    });
    function close() { if (current) { current.removeAttribute("aria-expanded"); current = null; } card.hidden = true; }
    function open(a) {
      var d = data[a.getAttribute("data-term")];
      if (!d) return false;
      var h = "<b>" + esc(d.name) + "</b><p>" + esc(d.short) + "</p>";
      if (d.how) h += '<p><span class="lbl">How it is calculated / the rule</span>' + esc(d.how) + "</p>";
      if (d.caveat) h += '<p><span class="lbl">Keep in mind</span>' + esc(d.caveat) + "</p>";
      var isTag = String(a.getAttribute("data-term")).indexOf("tag:") === 0;
      h += '<a class="more" href="' + esc(a.getAttribute("href")) + '">' + (isTag ? "Open the pattern page ›" : "Read in the Guide ›") + "</a>";
      card.innerHTML = h; card.hidden = false;
      var r = a.getBoundingClientRect(), x = r.left + window.scrollX, y = r.bottom + window.scrollY + 6;
      var maxX = window.scrollX + document.documentElement.clientWidth - card.offsetWidth - 12;
      card.style.left = Math.max(window.scrollX + 12, Math.min(x, maxX)) + "px"; card.style.top = y + "px";
      a.setAttribute("aria-expanded", "true"); current = a;
      card.tabIndex = -1; card.focus({ preventScroll: true });   // announce and let keyboard users reach the card; Escape returns to the term
      return true;
    }
    document.addEventListener("click", function (e) {
      var a = e.target.closest ? e.target.closest("a[data-term]") : null;
      if (a && !(e.ctrlKey || e.metaKey || e.shiftKey)) {
        if (current === a) { e.preventDefault(); close(); return; }
        if (open(a)) e.preventDefault();
        return;
      }
      if (!card.hidden && !(e.target.closest && e.target.closest("#gl-card"))) close();
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !card.hidden) { var a = current; close(); if (a) a.focus(); } });
  })();
} catch (e) { if (window.console) console.error(e); }
