/* Interactive charts: TradingView Lightweight Charts (vendored, static/js/lightweight-charts.standalone.production.js) on top of the server-built
   SVG pair. Every chart container is <div class="lwc" data-lwc="KIND" data-src="/api/chart/..." hidden> inside <div class="lwc-wrap">.
   Only after the data has arrived AND the chart has been drawn does this script un-hide the container and add `lwc-on` to the wrapper (CSS then
   hides the SVG). Anything that goes wrong leaves the SVG exactly as the server drew it. Text from the API is only ever put in with textContent. */
(function () {
  "use strict";
  var LW = window.LightweightCharts;
  if (!LW || !window.fetch) return;                                     // library missing/blocked: the SVG stays

  var charts = [];                                                       // {chart, series, el, ...}: re-themed on a theme change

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
             crosshair: { mode: LW.CrosshairMode.Normal } };
  }
  function candleOptions(p) {                                            // hollow = closed above the open, solid = closed below (not colour alone)
    return { upColor: p.panel, borderUpColor: p.pos, wickUpColor: p.pos, downColor: p.neg, borderDownColor: p.neg, wickDownColor: p.neg };
  }
  function volumeData(rows, p) {
    return rows.map(function (r) {
      return { time: r.time, value: r.value, color: alpha(r.up === false ? p.neg : p.pos, 0.45) };
    });
  }

  function fmt(n, max) { return Number(n).toLocaleString("en-US", { maximumFractionDigits: max === undefined ? 2 : max }); }
  function compact(n) { return Number(n).toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 }); }
  function iso(d) { return d.toISOString().slice(0, 10); }
  function rangeFrom(last, key) {                                        // `last` = "YYYY-MM-DD" of the newest bar
    var d = new Date(last + "T00:00:00Z");
    if (key === "YTD") return d.getUTCFullYear() + "-01-01";
    var months = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12 }[key];
    d.setUTCMonth(d.getUTCMonth() - months);
    return iso(d);
  }

  function addRangeButtons(wrap, host, ctx) {
    var tools = document.createElement("div");
    tools.className = "lwc-tools";
    var seg = document.createElement("span");
    seg.className = "seg";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Range");
    ["1M", "3M", "6M", "YTD", "1Y", "All"].forEach(function (key) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = key;
      b.setAttribute("aria-pressed", key === ctx.range ? "true" : "false");
      b.addEventListener("click", function () { setRange(ctx, key, seg); });
      seg.appendChild(b);
    });
    tools.appendChild(seg);
    host.parentNode.insertBefore(tools, host);
  }
  function setRange(ctx, key, seg) {
    ctx.range = key;
    try {
      if (key === "All") ctx.chart.timeScale().fitContent();
      else ctx.chart.timeScale().setVisibleRange({ from: rangeFrom(ctx.last, key), to: ctx.last });
    } catch (e) { ctx.chart.timeScale().fitContent(); }                 // a range with no bars in it: show everything rather than nothing
    if (seg) Array.prototype.forEach.call(seg.children, function (b) { b.setAttribute("aria-pressed", b.textContent === key ? "true" : "false"); });
  }

  function mountCandles(host, body) {
    var wrap = host.closest("[data-lwc-wrap]");
    var s = body.series || {};
    var candles = s.candles || [];
    if (!candles.some(function (c) { return c.open !== undefined; })) return false;
    var p = palette();
    host.hidden = false;                                                 // a hidden node has no size; the chart needs one to draw
    var chart = LW.createChart(host, Object.assign({ autoSize: true }, chartOptions(p)));
    var cs = chart.addSeries(LW.CandlestickSeries, candleOptions(p));
    cs.setData(candles);
    var vs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false, priceLineVisible: false });
    vs.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    vs.setData(volumeData(s.volume || [], p));
    var lines = [];                                                       // kept so a theme change can recolour them
    try {
      (JSON.parse(host.getAttribute("data-levels") || "[]") || []).forEach(function (l) {   // the risk plan's stop and targets, if the page has one
        var stop = l.kind === "stop";
        lines.push({ stop: stop, line: cs.createPriceLine({ price: Number(l.price), color: stop ? p.neg : p.pos, lineWidth: 1, lineStyle: LW.LineStyle.Dashed,
                                                             axisLabelVisible: true, title: String(l.label || "") }) });
      });
    } catch (e) { /* a malformed level list only costs the lines */ }

    var legend = document.createElement("div");                           // above the chart (not over it): it must never cover the price axis
    legend.className = "lwc-legend";
    var last = body.asof || candles[candles.length - 1].time;
    function show(row, vol) {
      if (!row || row.open === undefined) { legend.textContent = ""; return; }
      legend.textContent = row.time + "  O " + fmt(row.open) + "  H " + fmt(row.high) + "  L " + fmt(row.low) + "  C " + fmt(row.close) +
        (vol !== undefined && vol !== null ? "  Vol " + compact(vol) : "");
    }
    var newest = null;
    for (var i = candles.length - 1; i >= 0; i--) { if (candles[i].open !== undefined) { newest = i; break; } }
    var newestVol = (s.volume || [])[newest] ? s.volume[newest].value : null;
    show(candles[newest], newestVol);
    chart.subscribeCrosshairMove(function (param) {
      if (!param || !param.time || !param.seriesData) { show(candles[newest], newestVol); return; }
      var c = param.seriesData.get(cs), v = param.seriesData.get(vs);
      if (!c) { show(candles[newest], newestVol); return; }
      show({ time: String(param.time), open: c.open, high: c.high, low: c.low, close: c.close }, v ? v.value : null);
    });

    var ctx = { chart: chart, candle: cs, volume: vs, host: host, last: last, range: "6M", kind: "candles", rows: s.volume || [], lines: lines };
    addRangeButtons(wrap, host, ctx);
    host.parentNode.insertBefore(legend, host);                           // after the buttons, directly above the chart
    setRange(ctx, "6M", null);
    var title = host.getAttribute("data-title");                          // the page's heading described the 90-session picture
    var h2 = title && host.closest(".panel") && host.closest(".panel").querySelector("h2");
    if (h2) h2.textContent = title;
    charts.push(ctx);
    return true;
  }

  function retheme() {
    var p = palette();
    charts.forEach(function (c) {
      c.chart.applyOptions(chartOptions(p));
      c.candle.applyOptions(candleOptions(p));
      c.volume.setData(volumeData(c.rows, p));
      c.lines.forEach(function (l) { l.line.applyOptions({ color: l.stop ? p.neg : p.pos }); });
    });
  }

  var MOUNT = { candles: mountCandles };

  function mount(host) {
    var wrap = host.closest("[data-lwc-wrap]");
    var fn = MOUNT[host.getAttribute("data-lwc")];
    var src = host.getAttribute("data-src");
    if (!wrap || !fn || !src || src.charAt(0) !== "/") return;           // same-origin paths only
    fetch(src, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (body) {
      if (!body || !body.ok) return;                                      // {"ok": false, ...}: keep the SVG
      if (fn(host, body)) wrap.classList.add("lwc-on");
      else host.hidden = true;
    }).catch(function () { host.hidden = true; });                        // network/draw failure: the SVG was never hidden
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
