(function () {
  var body = document.getElementById("tape-body");
  if (!body || body.dataset.state === "past") return;           // a past session does not change
  var last = parseInt(body.dataset.last || "0", 10), paused = false, MAX = 200, timer = null;
  var badge = document.getElementById("tape-badge"), delay = document.getElementById("tape-delay"), btn = document.getElementById("tape-pause");
  function cell(tr, text, label, cls) {
    var td = document.createElement("td"); td.setAttribute("role", "cell"); td.dataset.label = label;
    if (cls) td.className = cls; td.textContent = text; tr.appendChild(td); return td;
  }
  function addRow(r) {                                            // textContent only: nothing from the server is ever parsed as HTML
    var tr = document.createElement("tr"); tr.setAttribute("role", "row"); tr.dataset.id = r.id;
    if (r.big) tr.className = "rt-big";
    var t = cell(tr, r.at, "Time", "key"); t.style.textAlign = "left";
    var s = cell(tr, "", "Stock"), a = document.createElement("a");
    a.href = "/stock/" + encodeURIComponent(r.ticker); a.textContent = r.ticker; s.appendChild(a);
    cell(tr, r.side === "buy" ? "Buy" : "Sell", "Side", r.side === "buy" ? "pos" : "neg");
    cell(tr, r.price, "Price"); cell(tr, r.lots, "Lots"); cell(tr, r.value + (r.big ? " (big)" : ""), "Value");
    body.insertBefore(tr, body.firstChild);
  }
  function show(d) {
    if (badge) { badge.className = "rt-status " + d.state; badge.textContent = d.text; }
    if (delay) delay.textContent = d.delay == null ? "" : "newest trade stored " + d.delay + " s ago";
  }
  function poll() {
    if (paused || document.hidden) return schedule(2000);
    var q = new URLSearchParams({ after: last, min: body.dataset.min, side: body.dataset.side, ticker: body.dataset.ticker });
    var live = false;
    fetch("/api/running-trade/tape?" + q.toString(), { headers: { Accept: "application/json" }, cache: "no-store", credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.error) { if (badge) { badge.className = "rt-status"; badge.textContent = "Cannot read the tape"; } return; }
        for (var i = d.rows.length - 1; i >= 0; i--) addRow(d.rows[i]);   // rows arrive newest first: add the oldest first
        while (body.children.length > MAX) body.removeChild(body.lastChild);
        last = Math.max(last, d.last_id); live = d.live; show(d);
      })
      .catch(function () { if (badge) { badge.className = "rt-status"; badge.textContent = "Connection lost, retrying"; } })
      .then(function () { schedule(live ? 2000 : 10000); });
  }
  function schedule(ms) { clearTimeout(timer); timer = setTimeout(poll, ms); }
  if (btn) btn.addEventListener("click", function () {
    paused = !paused; btn.setAttribute("aria-pressed", paused ? "true" : "false"); btn.textContent = paused ? "Resume" : "Pause";
    if (!paused) schedule(0);
  });
  schedule(body.dataset.state === "live" ? 2000 : 5000);
})();
