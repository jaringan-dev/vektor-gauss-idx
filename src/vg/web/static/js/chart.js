/* Interactive charts: TradingView Lightweight Charts (vendored, static/js/lightweight-charts.standalone.production.js) on top of the server-built
   SVG pair. Every chart container is <div class="lwc" data-lwc="KIND" data-src="/api/chart/..." hidden> inside <div class="lwc-wrap" data-lwc-wrap>.
   Only after the data has arrived AND the chart has been drawn does this script un-hide the container and add `lwc-on` to the wrapper (CSS then
   hides the SVG). Anything that goes wrong leaves the SVG exactly as the server drew it. Text from the API is only ever put in with textContent.

   The stock price chart ("candles") is one chart with panes that share one time axis and one crosshair: price + volume, then (daily interval only,
   and only when the page has the data) the Bandar Power Index, net foreign flow with its running total over what is on screen, and the number of
   patterns flagged per day. The SVG pieces these panes replace carry data-lwc-part="bpi|flow" and are hidden only while their pane is drawn. */
(function () {
  "use strict";
  var LW = window.LightweightCharts;
  if (!LW || !window.fetch) return;                                     // library missing/blocked: the SVG stays

  var charts = [];                                                       // mounted contexts; a theme change rebuilds them from their cached data
  var BPI_BAND = 10;

  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function palette() {                                                   // canvas cannot use var(): resolve the theme's own variables
    return { panel: css("--panel") || "#fff", fg: css("--fg") || "#111", muted: css("--muted") || "#666", border: css("--border") || "#ddd",
             pos: css("--pos") || "#15803d", neg: css("--neg") || "#b91c1c" };
  }
  function alpha(color, a) {                                             // #rgb / #rrggbb -> rgba(); anything else is returned as is
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color);
    if (!m) return color;
    var h = m[1].length === 3 ? m[1].replace(/./g, "$&$&") : m[1];
    return "rgba(" + parseInt(h.slice(0, 2), 16) + "," + parseInt(h.slice(2, 4), 16) + "," + parseInt(h.slice(4, 6), 16) + "," + a + ")";
  }
  function chartOptions(p) {
    return { layout: { background: { type: "solid", color: p.panel }, textColor: p.muted, attributionLogo: true },     // the logo = the licence's link
             grid: { vertLines: { color: alpha(p.border, 0.6) }, horzLines: { color: alpha(p.border, 0.6) } },
             rightPriceScale: { borderColor: p.border }, timeScale: { borderColor: p.border },
             crosshair: { mode: LW.CrosshairMode.Normal },
             // The wheel scrolls the PAGE, never the chart: a chart 600 px tall under the cursor must not trap the page (18 Nov, live check).
             // Zoom/pan stay: range buttons, drag, pinch, and dragging the price or time axis.
             handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
             handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true } };
  }
  function candleOptions(p) {                                            // hollow = closed above the open, solid = closed below (not colour alone)
    return { upColor: p.panel, borderUpColor: p.pos, wickUpColor: p.pos, downColor: p.neg, borderDownColor: p.neg, wickDownColor: p.neg };
  }

  function fmt(n, max) { return Number(n).toLocaleString("en-US", { maximumFractionDigits: max === undefined ? 2 : max }); }
  function compact(n) { return Number(n).toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 }); }
  function money(n) { return (n < 0 ? "-" : "+") + compact(Math.abs(n)); }          // rupiah, signed, short: +123.4B
  function iso(d) { return d.toISOString().slice(0, 10); }
  function key(t) {                                                      // a library time (string, or a {year,month,day} object) -> "YYYY-MM-DD"
    if (typeof t === "string") return t;
    if (t && typeof t === "object" && t.year) return t.year + "-" + String(t.month).padStart(2, "0") + "-" + String(t.day).padStart(2, "0");
    return "";
  }
  function rangeFrom(last, k) {                                          // `last` = "YYYY-MM-DD" of the newest bar
    var d = new Date(last + "T00:00:00Z");
    if (k === "YTD") return d.getUTCFullYear() + "-01-01";
    var months = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12 }[k];
    d.setUTCMonth(d.getUTCMonth() - months);
    return iso(d);
  }
  function ok(body, name) { return body && body.ok && body.series && body.series[name] && body.series[name].length; }

  function press(seg, label) {
    Array.prototype.forEach.call(seg.children, function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-k") === label ? "true" : "false"); });
  }
  function group(label, items, current, onPick) {
    var seg = document.createElement("span");
    seg.className = "seg";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", label);
    items.forEach(function (it) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = it.k;
      b.setAttribute("data-k", it.k);
      b.setAttribute("aria-pressed", it.k === current ? "true" : "false");
      if (it.off) { b.disabled = true; b.title = it.off; }
      else b.addEventListener("click", function () { onPick(it.k); });
      seg.appendChild(b);
    });
    return seg;
  }

  // ---------------------------------------------------------------------------------------------------------------- the stock price chart
  var INTRADAY = "Intraday candles need the minute open/close that the trade recorder will store from now on; they are not built yet";

  function parts(on) {                                                   // show/hide the SVG pieces that a pane replaces (and the note that says so)
    Object.keys(on).forEach(function (name) {
      Array.prototype.forEach.call(document.querySelectorAll('[data-lwc-part="' + name + '"]'), function (el) { el.classList.toggle("lwc-hide", on[name]); });
      Array.prototype.forEach.call(document.querySelectorAll('[data-lwc-note="' + name + '"]'), function (el) { el.hidden = !on[name]; });
    });
  }

  function build(ctx) {                                                  // (re)draw the whole chart from ctx.data; used for first draw, interval, theme
    var d = ctx.data, p = palette(), host = ctx.host;
    var keep = null;
    if (ctx.chart) {
      try { keep = ctx.chart.timeScale().getVisibleRange(); } catch (e) { keep = null; }
      ctx.chart.remove();
      ctx.chart = null;
    }
    var daily = ctx.interval === "1d";
    var hasBpi = daily && ok(d.bpi, "bpi"), hasFlow = daily && ok(d.flow, "flow"), hasPat = daily && ok(d.patterns, "patterns");
    var panesN = 1 + (hasBpi ? 1 : 0) + (hasFlow ? 1 : 0) + (hasPat ? 1 : 0);
    host.style.height = Math.round((330 + 120 * (panesN - 1)) * (window.matchMedia && window.matchMedia("(max-width:640px)").matches ? 0.85 : 1)) + "px";

    var chart = LW.createChart(host, Object.assign({ autoSize: true }, chartOptions(p)));
    var cs = chart.addSeries(LW.CandlestickSeries, candleOptions(p));
    cs.setData(d.candles.series.candles);
    var vs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false, priceLineVisible: false });
    vs.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    vs.setData(d.candles.series.volume.map(function (r) { return { time: r.time, value: r.value, color: alpha(r.up === false ? p.neg : p.pos, 0.45) }; }));
    try {
      (JSON.parse(host.getAttribute("data-levels") || "[]") || []).forEach(function (l) {   // the risk plan's stop and targets, if the page has one
        cs.createPriceLine({ price: Number(l.price), color: l.kind === "stop" ? p.neg : p.pos, lineWidth: 1, lineStyle: LW.LineStyle.Dashed,
                             axisLabelVisible: true, title: String(l.label || "") });
      });
    } catch (e) { /* a malformed level list only costs the lines */ }

    var maps = { bpi: {}, flow: {}, pat: {}, cum: {}, vol: {} };
    d.candles.series.volume.forEach(function (r) { maps.vol[r.time] = r.value; });
    var pane = 1, stretch = [6], cum = null;
    if (hasBpi) {
      var bs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "price", precision: 1, minMove: 0.1 }, title: "BPI", lastValueVisible: false, priceLineVisible: false }, pane);
      bs.setData(d.bpi.series.bpi.map(function (r) {
        maps.bpi[r.time] = r.value;
        return { time: r.time, value: r.value, color: r.side === "pos" ? alpha(p.pos, 0.85) : r.side === "neg" ? alpha(p.neg, 0.85) : alpha(p.muted, 0.6) };
      }));
      [BPI_BAND, -BPI_BAND].forEach(function (v) {
        bs.createPriceLine({ price: v, color: alpha(p.muted, 0.8), lineWidth: 1, lineStyle: LW.LineStyle.Dotted, axisLabelVisible: false, title: "" });
      });
      pane++; stretch.push(2);
    }
    if (hasFlow) {
      var fs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "custom", formatter: money, minMove: 1 }, title: "Net foreign", lastValueVisible: false, priceLineVisible: false }, pane);
      fs.setData(d.flow.series.flow.map(function (r) {
        maps.flow[r.time] = r.value;
        return { time: r.time, value: r.value, color: alpha(r.value >= 0 ? p.pos : p.neg, 0.8) };
      }));
      cum = chart.addSeries(LW.LineSeries, { color: alpha(p.fg, 0.85), lineWidth: 1, priceScaleId: "cum", lastValueVisible: false, priceLineVisible: false,
                                              crosshairMarkerVisible: false }, pane);
      cum.priceScale().applyOptions({ scaleMargins: { top: 0.1, bottom: 0.1 }, visible: false });
      pane++; stretch.push(2);
    }
    if (hasPat) {
      var ps = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "price", precision: 0, minMove: 1 }, title: "Patterns", lastValueVisible: false, priceLineVisible: false }, pane);
      ps.setData(d.patterns.series.patterns.map(function (r) { maps.pat[r.time] = r.value; return { time: r.time, value: r.value, color: alpha(p.muted, 0.7) }; }));
      stretch.push(1);
    }
    try { var all = chart.panes(); stretch.forEach(function (f, i) { if (all[i]) all[i].setStretchFactor(f); }); } catch (e) { /* default pane heights */ }

    // the running total of the net foreign flow, over the days on screen (what the SVG did over its 90 sessions)
    var rows = hasFlow ? d.flow.series.flow : [];
    var busy = false;
    function updateCum() {
      if (!cum || busy) return;
      busy = true;
      try {
        var r = chart.timeScale().getVisibleRange();
        var from = r ? key(r.from) : "", to = r ? key(r.to) : "9999-99-99", run = 0, out = [];
        maps.cum = {};
        rows.forEach(function (x) { if (x.time >= from && x.time <= to) { run += x.value; out.push({ time: x.time, value: run }); maps.cum[x.time] = run; } });
        cum.setData(out);
      } finally { busy = false; }
    }

    var candles = d.candles.series.candles;
    var newest = null;
    for (var i = candles.length - 1; i >= 0; i--) { if (candles[i].open !== undefined) { newest = i; break; } }
    function show(t, c) {                                                // t = "YYYY-MM-DD"; c = {open,high,low,close} or null
      if (!ctx.legend) return;
      if (!c) { ctx.legend.textContent = ""; return; }
      var line = t + "  O " + fmt(c.open) + "  H " + fmt(c.high) + "  L " + fmt(c.low) + "  C " + fmt(c.close);
      if (maps.vol[t] !== undefined) line += "  Vol " + compact(maps.vol[t]);
      if (maps.bpi[t] !== undefined) line += "  BPI " + (maps.bpi[t] > 0 ? "+" : "") + fmt(maps.bpi[t], 1);
      if (maps.flow[t] !== undefined) line += "  Net foreign " + money(maps.flow[t]);
      if (maps.cum[t] !== undefined) line += "  Total on screen " + money(maps.cum[t]);
      if (maps.pat[t] !== undefined) line += "  Patterns " + maps.pat[t];
      ctx.legend.textContent = line;
    }
    function showNewest() { show(newest === null ? "" : candles[newest].time, newest === null ? null : candles[newest]); }
    chart.subscribeCrosshairMove(function (param) {
      var t = param && param.time ? key(param.time) : "";
      var c = t && param.seriesData ? param.seriesData.get(cs) : null;
      if (c && c.open !== undefined) show(t, c); else showNewest();
    });
    chart.timeScale().subscribeVisibleTimeRangeChange(function () { updateCum(); showNewest(); });

    ctx.chart = chart;
    ctx.last = d.candles.asof || candles[candles.length - 1].time;
    if (keep && keep.from && keep.to) {
      try { chart.timeScale().setVisibleRange(keep); } catch (e) { setRange(ctx, ctx.range, false); }
    } else setRange(ctx, ctx.range, false);
    updateCum();
    showNewest();
    parts({ bpi: hasBpi, flow: hasFlow });
  }

  function setRange(ctx, k, press_) {
    ctx.range = k;
    try {
      if (k === "All") ctx.chart.timeScale().fitContent();
      else ctx.chart.timeScale().setVisibleRange({ from: rangeFrom(ctx.last, k), to: ctx.last });
    } catch (e) { ctx.chart.timeScale().fitContent(); }                 // a range with no bars in it: show everything rather than nothing
    if (press_ !== false && ctx.rangeSeg) press(ctx.rangeSeg, k);
  }

  function getJson(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }).catch(function () { return null; });
  }
  function load(ctx, interval) {                                         // fetch what is needed for `interval`, then (re)draw; the old chart stays on failure
    var urls = [getJson(ctx.src + "?interval=" + interval)];
    if (interval === "1d") ["bpi", "flow", "patterns"].forEach(function (k) {
      urls.push(ctx.data[k] !== undefined || !ctx.extra[k] ? Promise.resolve(ctx.data[k]) : getJson(ctx.extra[k]));
    });
    return Promise.all(urls).then(function (r) {
      if (!ok(r[0], "candles") || !r[0].series.candles.some(function (c) { return c.open !== undefined; })) return false;
      ctx.data.candles = r[0];
      if (interval === "1d") { ctx.data.bpi = r[1] || null; ctx.data.flow = r[2] || null; ctx.data.patterns = r[3] || null; }
      ctx.interval = interval;
      build(ctx);
      return true;
    });
  }

  function mountStock(host) {
    var ctx = { host: host, src: host.getAttribute("data-src"), interval: "1d", range: "6M", data: {}, chart: null, legend: null,
                extra: { bpi: host.getAttribute("data-src-bpi"), flow: host.getAttribute("data-src-flow"), patterns: host.getAttribute("data-src-patterns") } };
    ["bpi", "flow", "patterns"].forEach(function (k) { if (ctx.extra[k] && ctx.extra[k].charAt(0) !== "/") ctx.extra[k] = null; });   // same-origin paths only
    host.hidden = false;                                                 // a hidden node has no size; the chart needs one to draw
    return load(ctx, "1d").then(function (done) {
      if (!done) { host.hidden = true; return false; }
      var tools = document.createElement("div");
      tools.className = "lwc-tools";
      ctx.intervalSeg = group("Candle interval", [{ k: "15M", off: INTRADAY }, { k: "1H", off: INTRADAY }, { k: "1D" }, { k: "1W" }], "1D", function (k) {
        var iv = k === "1W" ? "1w" : "1d";
        if (iv === ctx.interval) return;
        load(ctx, iv).then(function (okay) { if (okay) press(ctx.intervalSeg, k); });      // a failed fetch keeps the chart and the pressed button as they were
      });
      ctx.rangeSeg = group("Range", ["1M", "3M", "6M", "YTD", "1Y", "All"].map(function (k) { return { k: k }; }), ctx.range, function (k) { setRange(ctx, k); });
      tools.appendChild(ctx.intervalSeg);
      tools.appendChild(ctx.rangeSeg);
      ctx.legend = document.createElement("div");                        // above the chart (not over it): it must never cover the price axis
      ctx.legend.className = "lwc-legend";
      host.parentNode.insertBefore(tools, host);
      host.parentNode.insertBefore(ctx.legend, host);
      build(ctx);                                                        // the legend exists now: draw again so it gets its first text
      var title = host.getAttribute("data-title");                       // the page's heading described the 90-session picture
      var h2 = title && host.closest(".panel") && host.closest(".panel").querySelector("h2");
      if (h2) h2.textContent = title;
      charts.push(ctx);
      return true;
    });
  }

  function retheme() { charts.forEach(function (c) { try { build(c); } catch (e) { /* keep the old drawing */ } }); }

  var MOUNT = { candles: mountStock };

  function mount(host) {
    var wrap = host.closest("[data-lwc-wrap]");
    var fn = MOUNT[host.getAttribute("data-lwc")];
    var src = host.getAttribute("data-src");
    if (!wrap || !fn || !src || src.charAt(0) !== "/") return;           // same-origin paths only
    fn(host).then(function (done) { if (done) wrap.classList.add("lwc-on"); else host.hidden = true; })
      .catch(function () { host.hidden = true; });                        // network/draw failure: the SVG was never hidden
  }

  function start() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-lwc]"), mount);
    new MutationObserver(retheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      if (mq.addEventListener) mq.addEventListener("change", retheme);
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
