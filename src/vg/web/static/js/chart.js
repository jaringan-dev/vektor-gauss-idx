/* Interactive charts: TradingView Lightweight Charts (vendored, static/js/lightweight-charts.standalone.production.js) on top of the server-built
   SVG pair. Every chart container is <div class="lwc" data-lwc="KIND" data-src="/api/chart/..." hidden> inside <div class="lwc-wrap" data-lwc-wrap>.
   Only after the data has arrived AND the chart has been drawn does this script un-hide the container and add `lwc-on` to the wrapper (CSS then
   hides the SVG). Anything that goes wrong leaves the SVG exactly as the server drew it. Text from the API is only ever put in with textContent.

   The stock price chart ("candles") is one chart with panes that share one time axis and one crosshair: price + volume, then (daily interval only,
   and only when the page has the data) the Bandar Power Index, net foreign flow with its running total over what is on screen, and the number of
   patterns flagged per day, and the domestic retail brokers' net per day (the certain part, with its 5-session average). The SVG pieces these panes replace carry data-lwc-part="bpi|flow" and are hidden only while their pane is drawn.

   The other pages hand their series over inside the page itself (<script type="application/json" class="lwc-data"> next to the container, written by the
   same view that drew the SVG): `bars` (patterns flagged per session), `index` (one index's closes, ranges and the summary line switch in the browser)
   and `inventory` (the running net of ten brokers with the closing price underneath). */
(function () {
  "use strict";
  var LW = window.LightweightCharts;
  if (!LW || !window.fetch) return;                                     // library missing/blocked: the SVG stays

  var charts = [];                                                       // mounted contexts; a theme change rebuilds them from their cached data
  var BPI_BAND = 10;
  var BPI_COLOR = "#84cc16";                                             // the BPI line over the candles on /transaction-chart (lime green: not the candles' green (--pos) and not one of the broker groups' colours)
  var BPI_COLOR_LIGHT = "#4d7c0f";                                       // the same hue, darker, on a light panel: #84cc16 on white is 1.8:1 (a line needs 3:1, the label's white text 4.5:1)
  var AVG_N = 5;                                                         // sessions in the average line of the BPI and retail panes
  var RSI_LOW = 30, RSI_HIGH = 70;                                       // techflow.RSI_LOW / RSI_HIGH: the conventional bands, named only
  // [series key, legend name, colour (null = muted from the theme), dotted]: the panel's moving averages (technical.MA_PERIODS) and the Bollinger band
  var TA_LINES = [["sma20", "SMA 20", "#e0a100", false], ["sma50", "SMA 50", "#4f7cff", false], ["sma200", "SMA 200", "#a66cff", false],
                  ["bb_up", "Bollinger upper", null, true], ["bb_lo", "Bollinger lower", null, true]];

  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function palette() {                                                   // canvas cannot use var(): resolve the theme's own variables
    return { panel: css("--panel") || "#fff", fg: css("--fg") || "#111", muted: css("--muted") || "#666", border: css("--border") || "#ddd",
             pos: css("--pos") || "#15803d", neg: css("--neg") || "#b91c1c" };
  }
  function luminance(c) {                                                // relative luminance of "#rgb" / "#rrggbb" / "rgb(r, g, b)"; null when the colour is not one of those
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(c), v;
    if (m) { var h = m[1].length === 3 ? m[1].replace(/./g, "$&$&") : m[1]; v = [0, 2, 4].map(function (i) { return parseInt(h.slice(i, i + 2), 16); }); }
    else { var r = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/i.exec(c); if (!r) return null; v = [+r[1], +r[2], +r[3]]; }
    v = v.map(function (x) { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  }
  function bpiColors(p) {                                                // line colour and label text colour for the BPI, by the panel it sits on
    var l = luminance(p.panel);
    return l !== null && l > 0.5 ? { line: BPI_COLOR_LIGHT, text: "#ffffff" } : { line: BPI_COLOR, text: "#111827" };
  }
  var PHASE_ORDER = ["AKUMULASI", "MARKUP", "DISTRIBUSI", "MARKDOWN"];       // the engine's quadrant words, in the order the key lists them
  var PHASE_COLORS = { AKUMULASI: "#3b82f6", MARKUP: "#22c55e", DISTRIBUSI: "#f59e0b", MARKDOWN: "#ef4444" };    // blue, green, amber, red: bands behind the candles, kept faint (alpha below)
  function phaseAlpha(p) { var l = luminance(p.panel); return l !== null && l > 0.5 ? 0.2 : 0.16; }   // a light panel needs a little more tint to read
  function layoutTables(host) {                                          // the library lays its panes out in unnamed <table>s: layout, not data (the a11y audit flagged them)
    host.querySelectorAll("table").forEach(function (t) { t.setAttribute("role", "presentation"); });
  }
  function alpha(color, a) {                                             // #rgb / #rrggbb -> rgba(); anything else is returned as is
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color);
    if (!m) return color;
    var h = m[1].length === 3 ? m[1].replace(/./g, "$&$&") : m[1];
    return "rgba(" + parseInt(h.slice(0, 2), 16) + "," + parseInt(h.slice(2, 4), 16) + "," + parseInt(h.slice(4, 6), 16) + "," + a + ")";
  }
  function chartOptions(p, intraday) {
    var o = { layout: { background: { type: "solid", color: p.panel }, textColor: p.muted, attributionLogo: true },     // the logo = the licence's link
             grid: { vertLines: { color: alpha(p.border, 0.6) }, horzLines: { color: alpha(p.border, 0.6) } },
             rightPriceScale: { borderColor: p.border }, timeScale: { borderColor: p.border },
             crosshair: { mode: LW.CrosshairMode.Normal },
             // The wheel scrolls the PAGE, never the chart: a chart 600 px tall under the cursor must not trap the page (18 Nov, live check).
             // Zoom/pan stay: range buttons, drag, pinch, and dragging the price or time axis.
             handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
             handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true } };
    if (intraday) o.timeScale = Object.assign({}, o.timeScale, { timeVisible: true, secondsVisible: false });          // intraday: the axis shows the clock
    return o;
  }
  function candleOptions(p) {                                            // hollow = closed above the open, solid = closed below (not colour alone)
    return { upColor: p.panel, borderUpColor: p.pos, wickUpColor: p.pos, downColor: p.neg, borderDownColor: p.neg, wickDownColor: p.neg };
  }

  function fmt(n, max) { return Number(n).toLocaleString("en-US", { maximumFractionDigits: max === undefined ? 2 : max }); }
  function taFmt(n) { return fmt(n, Math.abs(n) >= 100 ? 0 : 2); }         // the averages and band in the legend: whole rupiah like the tables, cents only for prices under 100
  function compact(n) { return Number(n).toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 }); }
  function money(n) { return (n < 0 ? "-" : "+") + compact(Math.abs(n)); }          // rupiah, signed, short: +123.4B
  function iso(d) { return d.toISOString().slice(0, 10); }
  function key(t) {                                                      // a library time (string, or a {year,month,day} object) -> "YYYY-MM-DD"
    if (typeof t === "string") return t;
    if (typeof t === "number") return t;                                 // intraday bars: seconds, the exchange wall clock written as UTC
    if (t && typeof t === "object" && t.year) return t.year + "-" + String(t.month).padStart(2, "0") + "-" + String(t.day).padStart(2, "0");
    return "";
  }
  function label(t) { return typeof t === "number" ? new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ") : t; }
  function rangeFrom(last, k) {                                          // `last` = "YYYY-MM-DD" of the newest bar
    var d = new Date(last + "T00:00:00Z");
    if (k === "YTD") return d.getUTCFullYear() + "-01-01";
    var months = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12 }[k];
    d.setUTCMonth(d.getUTCMonth() - months);
    return iso(d);
  }
  function avgLine(rows, map) {                                          // AVG_N-session average of `value`; fills map[time] too
    var out = [];
    rows.forEach(function (r, i) {
      if (i < AVG_N - 1) return;
      var sum = 0;
      for (var j = i - AVG_N + 1; j <= i; j++) sum += rows[j].value;
      out.push({ time: r.time, value: sum / AVG_N });
      map[r.time] = sum / AVG_N;
    });
    return out;
  }
  function lastOnOrBefore(days, t) {                                     // the newest "YYYY-MM-DD" in the sorted `days` that is <= t, or null when t is before all of them
    var lo = 0, hi = days.length - 1, found = null;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      if (days[mid] <= t) { found = days[mid]; lo = mid + 1; } else hi = mid - 1;
    }
    return found;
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
  var INTRADAY = "No intraday candles for this stock yet: the trade recorder stores the minute open/close from 19 Nov 2026 on, so they appear after the next session";
  var IVS = { "15M": "15m", "1H": "1h", "1D": "1d", "1W": "1w" };            // button -> API interval

  function parts(on) {                                                   // show/hide the SVG pieces that a pane replaces (and the note that says so)
    Object.keys(on).forEach(function (name) {
      Array.prototype.forEach.call(document.querySelectorAll('[data-lwc-part="' + name + '"]'), function (el) {
        el.classList.toggle("lwc-hide", on[name]);
        if (on[name] && name === "flow") {                              // the flow pane is drawn, so its card and its tab go away
          var card = el.closest(".panel");
          if (card) {
            card.classList.add("lwc-hide");                             // hidden flag set by chart.js; its SVG stays only while the chart cannot draw
            var tab = document.querySelector('a[href="#' + card.id + '"]');
            if (tab) tab.hidden = true;                                 // the "On this page" tab for the flow card
          }
        }
      });
      Array.prototype.forEach.call(document.querySelectorAll('[data-lwc-note="' + name + '"]'), function (el) { el.hidden = !on[name]; });
    });
  }

  // `fresh`: the chart that is replaced was only just drawn (the first draw is built twice, so that the legend gets its first text). What it reports as its visible range at that
  // moment is the library's default (107 sessions in a 640 px chart, 267 in a 1600 px one), not the range that was just set, so the second draw applies the range again.
  function build(ctx, fresh) {                                           // (re)draw the whole chart from ctx.data; used for first draw, interval, theme
    var d = ctx.data, p = palette(), host = ctx.host;
    var keep = null, intra = ctx.interval === "15m" || ctx.interval === "1h";
    if (ctx.chart) {
      try { keep = !fresh && ctx.builtInterval === ctx.interval ? ctx.chart.timeScale().getVisibleRange() : null; } catch (e) { keep = null; }   // times of another interval mean nothing here
      ctx.chart.remove();
      ctx.chart = null;
    }
    if (ctx.bpiTag) { ctx.bpiTag.remove(); ctx.bpiTag = null; }          // the BPI label of the overlay is redrawn with the chart
    ctx.bpiUpdate = null;
    var daily = ctx.interval === "1d";
    var hasBpi = daily && ok(d.bpi, "bpi"), hasFlow = daily && ok(d.flow, "flow"), hasRet = daily && ok(d.retail, "retail"), hasPat = daily && ok(d.patterns, "patterns");
    var hasTx = daily && ok(d.txchart, "txchart");
    var hasPhase = daily && ok(d.phase, "phase") && ctx.phaseOn !== false;   // the quadrant bands behind the candles (the button can switch them off)
    var hasTa = daily && ok(d.ta, "rsi") && ctx.taOn !== false;
    var hasSmc = daily && smcOk(d.smc) && ctx.smcOn !== false;              // the SMC-style boxes and lines over the candles (/technical only)              // the "Technical × transactions" lines: SMAs and Bollinger over the candles, RSI in a pane
    var bpiOver = hasBpi && host.hasAttribute("data-bpi-over");           // /transaction-chart only: the BPI is a line over the candles (a scale of its own), not a pane under them
    var panesN = 1 + (hasTa ? 1 : 0) + (hasBpi && !bpiOver ? 1 : 0) + (hasRet ? 1 : 0) + (hasFlow ? 1 : 0) + (hasPat ? 1 : 0);          // the broker lines (hasTx) share the candle pane: no pane of their own
    host.style.height = Math.round(((Number(host.getAttribute("data-base-h")) || 330) + 120 * (panesN - 1)) * (window.matchMedia && window.matchMedia("(max-width:640px)").matches ? 0.85 : 1)) + "px";

    var chart = LW.createChart(host, Object.assign({ autoSize: true }, chartOptions(p, intra)));

    layoutTables(host);
    if (hasTx) chart.applyOptions({ leftPriceScale: { visible: true, borderColor: p.border, scaleMargins: { top: 0.08, bottom: 0.12 } } });   // the brokers' running net has a scale of its own, on the left
    var maps = { bpi: {}, bpiAvg: {}, ret: {}, retAvg: {}, retRange: {}, flow: {}, pat: {}, cum: {}, vol: {}, tx: {}, txDays: [], phase: {}, ta: {} };
    if (hasPhase) {                                                      // one full-height column per drawn day on a hidden scale of its own, added BEFORE the candles so it is painted behind them
      var phs = chart.addSeries(LW.HistogramSeries, { priceScaleId: "phase", lastValueVisible: false, priceLineVisible: false, base: 0,
                                                       autoscaleInfoProvider: function () { return { priceRange: { minValue: 0, maxValue: 1 } }; } }, 0);
      chart.priceScale("phase").applyOptions({ visible: false, scaleMargins: { top: 0, bottom: 0 } });
      var pa = phaseAlpha(p), prow = d.phase.series.phase, pruns = d.phase.runs || [], ri = 0;
      phs.setData(prow.map(function (r) {
        while (ri < pruns.length - 1 && r.time > pruns[ri].to) ri++;     // days and runs are both oldest first: the run that holds this day
        maps.phase[r.time] = pruns[ri] || null;
        return { time: r.time, value: 1, color: alpha(PHASE_COLORS[r.phase] || p.muted, pa) };
      }));
    }
    var cs = chart.addSeries(LW.CandlestickSeries, candleOptions(p));
    cs.setData(d.candles.series.candles);
    if (hasSmc) cs.attachPrimitive(smcPrimitive(d.smc, p));
    var vs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false, priceLineVisible: false });
    vs.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    vs.setData(d.candles.series.volume.map(function (r) { return { time: r.time, value: r.value, color: alpha(r.up === false ? p.neg : p.pos, 0.45) }; }));
    try {
      (JSON.parse(host.getAttribute("data-levels") || "[]") || []).forEach(function (l) {   // the risk plan's stop and targets, if the page has one
        cs.createPriceLine({ price: Number(l.price), color: l.kind === "stop" ? p.neg : p.pos, lineWidth: 1, lineStyle: LW.LineStyle.Dashed,
                             axisLabelVisible: true, title: String(l.label || "") });
      });
    } catch (e) { /* a malformed level list only costs the lines */ }

    d.candles.series.volume.forEach(function (r) { maps.vol[r.time] = r.value; });
    var pane = 1, stretch = [6], cum = null;
    if (hasTa) {                                                         // lines over the candles on the price scale, then the RSI pane under them
      TA_LINES.forEach(function (ln) {
        var rows = d.ta.series[ln[0]] || [];
        var s = chart.addSeries(LW.LineSeries, { color: ln[2] || alpha(p.muted, 0.9), lineWidth: ln[3] ? 1 : 2, lineStyle: ln[3] ? LW.LineStyle.Dotted : LW.LineStyle.Solid,
                                                  lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }, 0);
        s.setData(rows.map(function (r) { (maps.ta[r.time] = maps.ta[r.time] || {})[ln[0]] = r.value; return { time: r.time, value: r.value }; }));
      });
      var rsiS = chart.addSeries(LW.LineSeries, { color: alpha(p.fg, 0.9), lineWidth: 2, title: "RSI 14", lastValueVisible: false, priceLineVisible: false,
                                                   crosshairMarkerVisible: false, priceFormat: { type: "price", precision: 0, minMove: 1 },
                                                   autoscaleInfoProvider: function () { return { priceRange: { minValue: 0, maxValue: 100 } }; } }, pane);
      // 0-100 and nothing beyond: the pane's scale otherwise keeps the library's default margins (20% above), and the axis labelled 120 (seen live, 14 Dec 2026)
      rsiS.priceScale().applyOptions({ scaleMargins: { top: 0.04, bottom: 0.04 } });
      rsiS.setData(d.ta.series.rsi.map(function (r) { (maps.ta[r.time] = maps.ta[r.time] || {}).rsi = r.value; return { time: r.time, value: r.value }; }));
      [RSI_LOW, RSI_HIGH].forEach(function (v) {
        rsiS.createPriceLine({ price: v, color: alpha(p.muted, 0.8), lineWidth: 1, lineStyle: LW.LineStyle.Dotted, axisLabelVisible: true, title: "" });
      });
      pane++; stretch.push(2);
    }
    if (hasBpi && !bpiOver) {
      var bs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "price", precision: 1, minMove: 0.1 }, title: "BPI", lastValueVisible: false, priceLineVisible: false }, pane);
      var brows = d.bpi.series.bpi;
      bs.setData(brows.map(function (r) {                                // bars: one per session, green above +10, red below -10, grey between (as on the gauge)
        maps.bpi[r.time] = r.value;
        return { time: r.time, value: r.value, color: r.side === "pos" ? alpha(p.pos, 0.8) : r.side === "neg" ? alpha(p.neg, 0.8) : alpha(p.muted, 0.6) };
      }));
      var bl = chart.addSeries(LW.LineSeries, { color: alpha(p.fg, 0.9), lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
                                                 priceFormat: { type: "price", precision: 1, minMove: 0.1 } }, pane);   // the 5-session average, same scale as the bars
      bl.setData(avgLine(brows, maps.bpiAvg));
      [BPI_BAND, -BPI_BAND].forEach(function (v) {
        bs.createPriceLine({ price: v, color: alpha(p.muted, 0.8), lineWidth: 1, lineStyle: LW.LineStyle.Dotted, axisLabelVisible: false, title: "" });
      });
      pane++; stretch.push(2);
    }
    if (hasRet) {                                                        // domestic retail brokers' net per day, % of traded value: bars = the certain part, line = its average
      var rs = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "custom", formatter: function (v) { return fmt(v, 1) + "%"; }, minMove: 0.1 }, title: "Retail",
                                                      lastValueVisible: false, priceLineVisible: false }, pane);
      var rrows = d.retail.series.retail;
      rs.setData(rrows.map(function (r) {
        maps.ret[r.time] = r.value;
        maps.retRange[r.time] = r;
        return { time: r.time, value: r.value, color: r.side === "pos" ? alpha(p.pos, 0.8) : r.side === "neg" ? alpha(p.neg, 0.8) : alpha(p.muted, 0.6) };
      }));
      var rl = chart.addSeries(LW.LineSeries, { color: alpha(p.fg, 0.9), lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
                                                 priceFormat: { type: "custom", formatter: function (v) { return fmt(v, 1) + "%"; }, minMove: 0.1 } }, pane);
      rl.setData(avgLine(rrows, maps.retAvg));
      pane++; stretch.push(2);
    }
    if (bpiOver) {                                                       // the BPI over the candles: its 5-session average as one line (the day's own value is only in the legend: drawn as a line it made the chart too noisy), on a hidden scale of its own in the lower part
      var orows = d.bpi.series.bpi;
      orows.forEach(function (r) { maps.bpi[r.time] = r.value; });
      var lineOpts = { priceScaleId: "bpi", lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, priceFormat: { type: "price", precision: 1, minMove: 0.1 } };
      var bpi = bpiColors(p);
      var oa = chart.addSeries(LW.LineSeries, Object.assign({ color: bpi.line, lineWidth: 2 }, lineOpts), 0);
      var oavg = avgLine(orows, maps.bpiAvg);
      oa.setData(oavg);
      chart.priceScale("bpi").applyOptions({ visible: false, scaleMargins: { top: 0.55, bottom: 0.22 } });
      [BPI_BAND, 0, -BPI_BAND].forEach(function (v) {
        oa.createPriceLine({ price: v, color: alpha(bpi.line, v === 0 ? 0.7 : 0.45), lineWidth: 1, lineStyle: v === 0 ? LW.LineStyle.Dashed : LW.LineStyle.Dotted, axisLabelVisible: false, title: "" });
      });
      var tag = document.createElement("span");                         // the label of the line: "BPI" and the 5-session average on the last day on screen, at the right end of the line (the BPI scale itself is not drawn)
      tag.className = "lwc-tag";
      tag.style.background = bpi.line;
      tag.style.color = bpi.text;
      tag.hidden = true;
      host.appendChild(tag);
      ctx.bpiTag = tag;
      ctx.bpiUpdate = function () {
        try {
          var r = chart.timeScale().getVisibleRange(), to = r ? key(r.to) : "9999-99-99", row = null;
          oavg.forEach(function (x) { if (x.time <= to) row = x; });
          var y = row ? oa.priceToCoordinate(row.value) : null;
          if (y === null || y === undefined || y < 0 || y > host.clientHeight) { tag.hidden = true; return; }
          tag.textContent = "BPI " + (row.value > 0 ? "+" : "") + fmt(row.value, 1);
          tag.style.top = Math.round(y) + "px";
          tag.style.right = ((chart.priceScale("right").width() || 60) + 4) + "px";
          tag.hidden = false;
        } catch (e) { tag.hidden = true; }                               // a label that cannot be placed only costs the label
      };
      if (!ctx.bpiRO && window.ResizeObserver) { ctx.bpiRO = new ResizeObserver(function () { if (ctx.bpiUpdate) ctx.bpiUpdate(); }); ctx.bpiRO.observe(host); }
    }
    var txLines = [], txRows = [], txPool = {};
    if (hasTx) {                                                         // running net of each broker group, from zero at the left edge of the days on screen
      txRows = d.txchart.series.txchart;
      txPool = d.txchart.sultan_pool || {};
      var defs = [["foreign", "Foreign", "#4f7cff", false], ["retail", "Retail", "#e4572e", false], ["institution", "Institution", "#17bebb", false]];
      if (d.txchart.zombie_defined) defs.push(["zombie", "Zombi", "#a66cff", true]);
      defs.push(["sultan", "Sultan", "#c9a227", true]);
      defs.forEach(function (df) {
        var ls = chart.addSeries(LW.LineSeries, { color: df[2], lineWidth: 2, lineStyle: df[3] ? LW.LineStyle.Dashed : LW.LineStyle.Solid, priceScaleId: "left", title: df[1],
                                                   priceFormat: { type: "custom", formatter: money, minMove: 1 }, lastValueVisible: true, priceLineVisible: false,
                                                   crosshairMarkerVisible: false }, 0);       // pane 0 = over the candles, on the left scale; its label is the line's last value
        txLines.push({ key: df[0], label: df[1], series: ls });
      });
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

    // the broker groups' running net, over the days on screen: the sums start from zero at the first visible day, so every range button gives its own baseline.
    // A day without a complete broker table (null) is a gap: the line breaks and nothing is added. Sultan = the 3 biggest accumulators of the visible days,
    // ranked inside the pool the server sent (the 8 biggest of the whole stored period).
    var txBusy = false;
    function updateTx() {
      if (!txLines.length || txBusy) return;
      txBusy = true;
      try {
        var r = chart.timeScale().getVisibleRange();
        var from = r ? key(r.from) : "", to = r ? key(r.to) : "9999-99-99", idx = [];
        txRows.forEach(function (x, i) { if (x.time >= from && x.time <= to) idx.push(i); });
        var codes = Object.keys(txPool).map(function (c) { var t = 0; idx.forEach(function (i) { t += txPool[c][i] || 0; }); return [c, t]; })
          .filter(function (e) { return e[1] > 0; }).sort(function (a, b) { return b[1] - a[1] || (a[0] < b[0] ? -1 : 1); }).slice(0, 3).map(function (e) { return e[0]; });
        maps.tx = {};
        maps.txDays = [];                                                // the days on screen that have a complete table, oldest first (the legend falls back to them)
        idx.forEach(function (i) { if (txRows[i].foreign !== null && txRows[i].foreign !== undefined) maps.txDays.push(txRows[i].time); });
        txLines.forEach(function (ln) {
          var run = 0, out = [];
          idx.forEach(function (i) {
            var x = txRows[i], v = null;
            if (x.foreign !== null && x.foreign !== undefined) {         // a day with a complete table
              if (ln.key === "sultan") { v = 0; codes.forEach(function (c) { v += txPool[c][i] || 0; }); } else v = x[ln.key];
            }
            if (v === null || v === undefined) { out.push({ time: x.time }); return; }
            run += v;
            out.push({ time: x.time, value: run });
            (maps.tx[x.time] = maps.tx[x.time] || {})[ln.key] = run;
          });
          ln.series.setData(out);
        });
      } finally { txBusy = false; }
    }

    var candles = d.candles.series.candles;
    var newest = null;
    for (var i = candles.length - 1; i >= 0; i--) { if (candles[i].open !== undefined) { newest = i; break; } }
    function show(t, c) {                                                // t = "YYYY-MM-DD"; c = {open,high,low,close} or null
      if (!ctx.legend) return;
      if (!c) { ctx.legend.textContent = ""; return; }
      var line = label(t) + "  O " + fmt(c.open) + "  H " + fmt(c.high) + "  L " + fmt(c.low) + "  C " + fmt(c.close);
      if (maps.vol[t] !== undefined) line += "  Vol " + compact(maps.vol[t]);
      var ph = maps.phase[t];                                            // the quadrant of the run this day belongs to (a day outside every drawn run has none)
      if (ph) line += "  Quadrant " + ph.word + " (" + ph.from + " to " + ph.to + ", " + ph.n + " sessions)";
      if (maps.bpi[t] !== undefined) line += "  BPI " + (maps.bpi[t] > 0 ? "+" : "") + fmt(maps.bpi[t], 1) + (maps.bpiAvg[t] !== undefined ? " (" + AVG_N + "d avg " + (maps.bpiAvg[t] > 0 ? "+" : "") + fmt(maps.bpiAvg[t], 1) + ")" : "");
      if (maps.retRange[t] !== undefined) {
        var rr = maps.retRange[t], sg = function (v) { return (v > 0 ? "+" : "") + fmt(v, 1) + "%"; };
        line += rr.side === "unclear" ? "  Retail unclear (range " + sg(rr.lo) + " to " + sg(rr.hi) + ")"
                                      : "  Retail " + (rr.side === "pos" ? "buying" : "selling") + " certain " + sg(rr.value) + " (range " + sg(rr.lo) + " to " + sg(rr.hi) + ")"
                                        + (maps.retAvg[t] !== undefined ? " (" + AVG_N + "d avg " + sg(maps.retAvg[t]) + ")" : "") + ", non-retail the opposite";
      }
      if (maps.flow[t] !== undefined) line += "  Net foreign " + money(maps.flow[t]);
      if (maps.cum[t] !== undefined) line += "  Total on screen " + money(maps.cum[t]);
      var tx = lastOnOrBefore(maps.txDays, t);                           // a day without a complete broker table (or newer than the last one): show the last day that has one, and say which
      if (tx !== null && maps.tx[tx] !== undefined) line += "  Brokers (running net from the left edge" + (tx !== t ? ", as of " + tx : "") + ") " + txLines.map(function (ln) { return ln.label + " " + (maps.tx[tx][ln.key] === undefined ? "n/a" : money(maps.tx[tx][ln.key])); }).join(" · ");
      if (maps.pat[t] !== undefined) line += "  Patterns " + maps.pat[t];
      var ta = maps.ta[t];
      if (ta) line += TA_LINES.filter(function (ln) { return !ln[3] && ta[ln[0]] !== undefined; }).map(function (ln) { return "  " + ln[1] + " " + taFmt(ta[ln[0]]); }).join("")
                      + (ta.bb_up !== undefined ? "  Bollinger " + taFmt(ta.bb_lo) + " to " + taFmt(ta.bb_up) : "") + (ta.rsi !== undefined ? "  RSI " + fmt(ta.rsi, 0) : "");
      if (hasSmc) { var z = d.smc.zones; line += "  Premium " + taFmt(z.premium[0]) + "–" + taFmt(z.premium[1]) + "  Equilibrium " + taFmt(z.equilibrium[0]) + "–" + taFmt(z.equilibrium[1]) + "  Discount " + taFmt(z.discount[0]) + "–" + taFmt(z.discount[1]); }
      ctx.legend.textContent = line;
    }
    function showNewest() { show(newest === null ? "" : candles[newest].time, newest === null ? null : candles[newest]); }
    chart.subscribeCrosshairMove(function (param) {
      var t = param && param.time ? key(param.time) : "";
      var c = t && param.seriesData ? param.seriesData.get(cs) : null;
      if (c && c.open !== undefined) show(t, c); else showNewest();
    });
    chart.timeScale().subscribeVisibleTimeRangeChange(function () { updateCum(); updateTx(); showNewest(); if (ctx.bpiUpdate) ctx.bpiUpdate(); });

    ctx.chart = chart;
    ctx.last = d.candles.asof || candles[candles.length - 1].time;
    if (keep && keep.from && keep.to) {
      try { chart.timeScale().setVisibleRange(keep); } catch (e) { setRange(ctx, ctx.range, false); }
    } else if (intra) chart.timeScale().fitContent();                    // the newest sessions the server sent, all of them
    else setRange(ctx, ctx.range, false);
    ctx.builtInterval = ctx.interval;
    if (ctx.rangeSeg) Array.prototype.forEach.call(ctx.rangeSeg.children, function (b) {       // the 1M..All ranges are for daily and weekly bars
      b.disabled = intra;
      b.title = intra ? "Ranges apply to daily and weekly candles" : "";
    });
    updateCum();
    updateTx();
    showNewest();
    if (ctx.bpiUpdate) { ctx.bpiUpdate(); window.requestAnimationFrame(ctx.bpiUpdate); }   // once now, once after the scales have settled
    if (ctx.primary) parts({ bpi: hasBpi, flow: hasFlow, retail: hasRet, txchart: hasTx, phase: hasPhase });   // a second price chart on the page (the technical panel) leaves the SVGs and notes to the first
    phaseKey(ctx, p, hasPhase);
    taKey(ctx, p, hasTa);
    smcKey(ctx, p, hasSmc);
    if (ctx.phaseSeg) ctx.phaseSeg.firstChild.disabled = !daily;           // the bands are for daily candles
  }

  function phaseKey(ctx, p, on) {                                        // "Quadrant bands: [swatch] Accumulation ...": the words carry the meaning, the colour only helps
    var el = ctx.phaseKeyEl, d = ctx.data.phase;
    if (!on) { if (el) el.hidden = true; return; }
    if (!el) {
      el = document.createElement("div");
      el.className = "lwc-phasekey";
      ctx.host.parentNode.insertBefore(el, ctx.host.nextSibling);
      ctx.phaseKeyEl = el;
    }
    while (el.firstChild) el.removeChild(el.firstChild);
    var head = document.createElement("span");
    head.textContent = "Quadrant bands (" + ((d && d.min_run) || 3) + "+ sessions in a row): ";
    el.appendChild(head);
    PHASE_ORDER.forEach(function (k) {
      var item = document.createElement("span"), sw = document.createElement("i");
      item.className = "lwc-phaseitem";
      sw.setAttribute("aria-hidden", "true");
      sw.style.background = alpha(PHASE_COLORS[k], Math.min(1, phaseAlpha(p) * 3));      // the band's colour, a little stronger so the swatch can be seen
      item.appendChild(sw);
      item.appendChild(document.createTextNode((d && d.words && d.words[k]) || k));
      el.appendChild(item);
    });
    el.hidden = false;
  }

  function taKey(ctx, p, on) {                                           // "Lines: [swatch] SMA 20 ...": the words carry the meaning, the colour only helps
    var el = ctx.taKeyEl;
    if (!on) { if (el) el.hidden = true; return; }
    if (!el) {
      el = document.createElement("div");
      el.className = "lwc-phasekey";
      ctx.host.parentNode.insertBefore(el, ctx.host.nextSibling);
      ctx.taKeyEl = el;
    }
    while (el.firstChild) el.removeChild(el.firstChild);
    var head = document.createElement("span");
    head.textContent = "Lines (traded sessions only): ";
    el.appendChild(head);
    var d = ctx.data.ta;
    TA_LINES.filter(function (ln) { return ln[0] !== "bb_lo" && d.series[ln[0]] && d.series[ln[0]].length; }).forEach(function (ln) {   // only the lines drawn: a short history has no SMA 200
      var item = document.createElement("span"), sw = document.createElement("i");
      item.className = "lwc-phaseitem";
      sw.setAttribute("aria-hidden", "true");
      sw.style.background = ln[2] || alpha(p.muted, 0.9);
      item.appendChild(sw);
      item.appendChild(document.createTextNode(ln[3] ? "Bollinger 20/2 (dotted)" : ln[1]));
      el.appendChild(item);
    });
    var rsi = document.createElement("span");
    rsi.textContent = "RSI 14 in the pane below, dotted lines at " + RSI_LOW + " and " + RSI_HIGH;
    el.appendChild(rsi);
    el.hidden = false;
  }

  // ---------------------------------------------------------------------------------------------------------------- SMC-style drawings (vg.smc_view)
  function smcOk(b) { return !!(b && b.ok && b.zones); }
  function smcColors(p) {
    return { up: p.pos, down: p.neg, eq: p.muted, premium: p.neg, discount: p.pos };
  }
  // One canvas primitive on the candle series: boxes (zones, order blocks, fair value gaps) and the BOS / CHoCH lines, in price and time
  // coordinates, painted behind the candles. The library calls draw() on every repaint, so panning and zooming keep them in place.
  function smcPrimitive(s, p) {
    var chart = null, series = null, c = smcColors(p);
    function x(t) { var v = chart.timeScale().timeToCoordinate(t); return v === null ? null : v; }
    function y(v) { return series.priceToCoordinate(v); }
    function box(ctx, hr, vr, from, to, top, bottom, fill, stroke, label, right) {
      var x1 = x(from), x2 = x(to), y1 = y(top), y2 = y(bottom);
      if (x1 === null || x2 === null || y1 === null || y2 === null) return;
      var L = Math.round(Math.min(x1, x2) * hr), T = Math.round(Math.min(y1, y2) * vr), W = Math.max(1, Math.round(Math.abs(x2 - x1) * hr)), H = Math.max(1, Math.round(Math.abs(y2 - y1) * vr));
      ctx.fillStyle = fill; ctx.fillRect(L, T, W, H);
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = hr; ctx.strokeRect(L, T, W, H); }
      if (label) { ctx.fillStyle = stroke || fill; ctx.textAlign = right ? "right" : "left"; ctx.textBaseline = "middle"; ctx.fillText(label, right ? L + W - 4 * hr : L + 4 * hr, T + H / 2); }
    }
    var renderer = { draw: function (target) {
      target.useBitmapCoordinateSpace(function (scope) {
        var ctx = scope.context, hr = scope.horizontalPixelRatio, vr = scope.verticalPixelRatio, z = s.zones;
        ctx.save();
        ctx.font = Math.round(10 * vr) + "px sans-serif";
        box(ctx, hr, vr, z.from, z.to, z.premium[1], z.premium[0], alpha(c.premium, 0.12), alpha(c.premium, 0.7), "Premium", true);
        box(ctx, hr, vr, z.from, z.to, z.equilibrium[1], z.equilibrium[0], alpha(c.eq, 0.16), alpha(c.eq, 0.7), "Equilibrium", true);
        box(ctx, hr, vr, z.from, z.to, z.discount[1], z.discount[0], alpha(c.discount, 0.12), alpha(c.discount, 0.7), "Discount", true);
        (s.gaps || []).forEach(function (g) { box(ctx, hr, vr, g.from, g.to, g.top, g.bottom, alpha(c[g.side], 0.16), alpha(c[g.side], 0.45), "FVG", false); });   // fainter than an order block, with an edge so a thin gap is still seen
        (s.blocks || []).forEach(function (b) { box(ctx, hr, vr, b.from, b.to, b.top, b.bottom, alpha(c[b.side], b.mitigated ? 0.10 : 0.22), alpha(c[b.side], 0.8), "OB", false); });
        (s.breaks || []).forEach(function (b) {
          var x1 = x(b.from), x2 = x(b.to), yy = y(b.price);
          if (x1 === null || x2 === null || yy === null) return;
          var Y = Math.round(yy * vr) + 0.5;
          ctx.strokeStyle = alpha(c[b.side], 0.9); ctx.lineWidth = hr; ctx.setLineDash(b.kind === "CHoCH" ? [4 * hr, 3 * hr] : []);
          ctx.beginPath(); ctx.moveTo(x1 * hr, Y); ctx.lineTo(x2 * hr, Y); ctx.stroke(); ctx.setLineDash([]);
          ctx.fillStyle = alpha(c[b.side], 0.9); ctx.textAlign = "center"; ctx.textBaseline = b.side === "up" ? "bottom" : "top";
          ctx.fillText(b.kind, (x1 + x2) / 2 * hr, Y + (b.side === "up" ? -2 : 2) * vr);
        });
        ctx.restore();
      });
    } };
    var view = { zOrder: function () { return "bottom"; }, renderer: function () { return renderer; } };
    return { attached: function (a) { chart = a.chart; series = a.series; }, detached: function () { chart = series = null; },
             updateAllViews: function () {}, paneViews: function () { return [view]; }, smc: s };
  }
  function smcKey(ctx, p, on) {                                          // the words carry the meaning, the colour only helps
    var el = ctx.smcKeyEl;
    if (!on) { if (el) el.hidden = true; return; }
    if (!el) {
      el = document.createElement("div");
      el.className = "lwc-phasekey";
      ctx.host.parentNode.insertBefore(el, ctx.host.nextSibling);
      ctx.smcKeyEl = el;
    }
    while (el.firstChild) el.removeChild(el.firstChild);
    var head = document.createElement("span");
    head.textContent = "SMC-style drawings (swing " + ctx.data.smc.swing + " traded sessions, Not tested): ";
    el.appendChild(head);
    var c = smcColors(p);
    [[c.premium, "Premium (top 5% of the range)"], [c.eq, "Equilibrium (middle)"], [c.discount, "Discount (bottom 5%)"],
     [c.up, "OB / FVG after a rise"], [c.down, "OB / FVG after a fall"]].forEach(function (it) {
      var item = document.createElement("span"), sw = document.createElement("i");
      item.className = "lwc-phaseitem";
      sw.setAttribute("aria-hidden", "true");
      sw.style.background = alpha(it[0], 0.6);
      item.appendChild(sw);
      item.appendChild(document.createTextNode(it[1]));
      el.appendChild(item);
    });
    var lines = document.createElement("span");
    lines.textContent = "Lines: BOS solid, CHoCH dashed";
    el.appendChild(lines);
    el.hidden = false;
  }

  function setRange(ctx, k, press_) {
    ctx.range = k;
    try {
      if (k === "All") ctx.chart.timeScale().fitContent();
      else ctx.chart.timeScale().setVisibleRange({ from: rangeFrom(ctx.last, k), to: ctx.last });
    } catch (e) { ctx.chart.timeScale().fitContent(); }                 // a range with no bars in it: show everything rather than nothing
    if (press_ !== false && ctx.rangeSeg) press(ctx.rangeSeg, k);
  }

  var PANES = ["bpi", "flow", "retail", "txchart", "patterns", "phase", "ta", "smc"];                          // the extra panes the page can point at (data-src-<name>)
  function getJson(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }).catch(function () { return null; });
  }
  function load(ctx, interval) {                                         // fetch what is needed for `interval`, then (re)draw; the old chart stays on failure
    var urls = [getJson(ctx.src + "?interval=" + interval)];
    if (interval === "1d") PANES.forEach(function (k) {
      urls.push(ctx.data[k] !== undefined || !ctx.extra[k] ? Promise.resolve(ctx.data[k]) : getJson(ctx.extra[k]));
    });
    return Promise.all(urls).then(function (r) {
      if (!ok(r[0], "candles") || !r[0].series.candles.some(function (c) { return c.open !== undefined; })) return false;
      ctx.data.candles = r[0];
      if (interval === "1d") { PANES.forEach(function (k, i) { ctx.data[k] = r[i + 1] || null; }); }
      ctx.interval = interval;
      build(ctx);
      return true;
    });
  }

  var stockMounts = 0;
  function mountStock(host) {
    var ctx = { host: host, src: host.getAttribute("data-src"), interval: "1d", range: "6M", data: {}, chart: null, legend: null,
                extra: {}, primary: stockMounts++ === 0 };
    PANES.forEach(function (k) { ctx.extra[k] = host.getAttribute("data-src-" + k); });
    PANES.forEach(function (k) { if (ctx.extra[k] && ctx.extra[k].charAt(0) !== "/") ctx.extra[k] = null; });   // same-origin paths only
    host.hidden = false;                                                 // a hidden node has no size; the chart needs one to draw
    return load(ctx, "1d").then(function (done) {
      if (!done) { host.hidden = true; return false; }
      var tools = document.createElement("div");
      tools.className = "lwc-tools";
      var info = ctx.data.candles && ctx.data.candles.intraday;         // the daily answer says whether minute open/close exist for this stock
      var has = !!(info && info.days > 0);
      ctx.intervalSeg = group("Candle interval", [{ k: "15M", off: has ? null : INTRADAY }, { k: "1H", off: has ? null : INTRADAY }, { k: "1D" }, { k: "1W" }], "1D", function (k) {
        var iv = IVS[k];
        if (!iv || iv === ctx.interval) return;
        load(ctx, iv).then(function (okay) { if (okay) press(ctx.intervalSeg, k); });      // a failed fetch keeps the chart and the pressed button as they were
      });
      ctx.rangeSeg = group("Range", ["1M", "3M", "6M", "YTD", "1Y", "All"].map(function (k) { return { k: k }; }), ctx.range, function (k) { setRange(ctx, k); });
      tools.appendChild(ctx.intervalSeg);
      tools.appendChild(ctx.rangeSeg);
      if (ok(ctx.data.phase, "phase")) {                                 // one button: the quadrant bands on or off (on by default); the range on screen stays
        ctx.phaseSeg = group("Quadrant bands", [{ k: "Quadrants" }], "Quadrants", function () {
          ctx.phaseOn = ctx.phaseOn === false;
          ctx.phaseSeg.firstChild.setAttribute("aria-pressed", ctx.phaseOn === false ? "false" : "true");
          build(ctx, false);                                             // not 'fresh': the range on screen is kept
        });
        tools.appendChild(ctx.phaseSeg);
      }
      if (ok(ctx.data.ta, "rsi")) {                                      // one button: the technical lines and the RSI pane on or off (on by default)
        ctx.taSeg = group("Technical lines", [{ k: "Indicators" }], "Indicators", function () {
          ctx.taOn = ctx.taOn === false;
          ctx.taSeg.firstChild.setAttribute("aria-pressed", ctx.taOn === false ? "false" : "true");
          build(ctx, false);
        });
        tools.appendChild(ctx.taSeg);
      }
      if (smcOk(ctx.data.smc)) {                                         // one button: the SMC-style drawings on or off (on by default)
        ctx.smcSeg = group("SMC drawings", [{ k: "SMC" }], "SMC", function () {
          ctx.smcOn = ctx.smcOn === false;
          ctx.smcSeg.firstChild.setAttribute("aria-pressed", ctx.smcOn === false ? "false" : "true");
          build(ctx, false);
        });
        tools.appendChild(ctx.smcSeg);
      }
      ctx.legend = document.createElement("div");                        // above the chart (not over it): it must never cover the price axis
      ctx.legend.className = "lwc-legend";
      host.parentNode.insertBefore(tools, host);
      host.parentNode.insertBefore(ctx.legend, host);
      build(ctx, true);                                                  // the legend exists now: draw again so it gets its first text (and the range again, see build)
      var title = host.getAttribute("data-title");                       // the page's heading described the 90-session picture
      var h2 = title && host.closest(".panel") && host.closest(".panel").querySelector("h2");
      if (h2) h2.textContent = title;
      charts.push(ctx);
      return true;
    });
  }

  // ---------------------------------------------------------------------------------------------------------------- pages that embed their data
  function inlineData(host) {
    var el = host.parentNode && host.parentNode.querySelector("script.lwc-data");
    try { return el ? JSON.parse(el.textContent) : null; } catch (e) { return null; }
  }
  function sizeHost(host, px) { host.style.height = Math.round(px * (window.matchMedia && window.matchMedia("(max-width:640px)").matches ? 0.85 : 1)) + "px"; }
  function makeLegend(host) {                                            // above the chart (not over it), directly before it
    var legend = document.createElement("div");
    legend.className = "lwc-legend";
    host.parentNode.insertBefore(legend, host);
    return legend;
  }
  function dropChart(ctx) { if (ctx.chart) { ctx.chart.remove(); ctx.chart = null; } }

  function mountBars(host) {                                             // /pattern/{tag}: stocks flagged on each session
    var d = inlineData(host);
    if (!d || !d.points || d.points.length < 2) return Promise.resolve(false);
    var ctx = { host: host, chart: null, legend: null };
    host.hidden = false;
    ctx.legend = makeLegend(host);
    var m = {};
    d.points.forEach(function (r) { m[r.time] = r.value; });
    var last = d.points[d.points.length - 1].time;
    function draw() {
      dropChart(ctx);
      var p = palette();
      sizeHost(host, 260);
      var chart = LW.createChart(host, Object.assign({ autoSize: true }, chartOptions(p)));
      layoutTables(host);
      var s = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "price", precision: 0, minMove: 1 }, color: alpha(p.fg, 0.6), lastValueVisible: false, priceLineVisible: false });
      s.setData(d.points);
      function show(t) { ctx.legend.textContent = t + "  " + (d.label || "Value") + " " + fmt(m[t], 0); }
      show(last);
      chart.subscribeCrosshairMove(function (param) { var t = param && param.time ? key(param.time) : ""; show(m[t] !== undefined ? t : last); });
      chart.timeScale().fitContent();
      ctx.chart = chart;
    }
    draw();
    ctx.rebuild = draw;
    charts.push(ctx);
    return Promise.resolve(true);
  }

  function mountIndex(host) {                                            // /indices?code=...: one index's closes; the range buttons work in the browser
    var d = inlineData(host);
    if (!d || !d.points || d.points.length < 2 || !d.ranges || !d.ranges.length) return Promise.resolve(false);
    var panel = host.closest(".panel") || document;
    var ctx = { host: host, chart: null, legend: null, range: d.range || "1Y" };
    var pts = d.points, last = pts[pts.length - 1].time, byTime = {};
    pts.forEach(function (r) { byTime[r.time] = r.value; });
    host.hidden = false;
    var tools = document.createElement("div");
    tools.className = "lwc-tools";
    var daysOf = {};
    d.ranges.forEach(function (r) { daysOf[r[0]] = r[1]; });                // [["1M", 31], ...]: a list, because the page's JSON writer sorts object keys
    var seg = group("Range", d.ranges.map(function (r) { return { k: r[0] }; }), ctx.range, function (k) { setRange(k); });
    tools.appendChild(seg);
    host.parentNode.insertBefore(tools, host);
    ctx.legend = makeLegend(host);
    function stat(name, text, cls) {
      Array.prototype.forEach.call(panel.querySelectorAll('[data-stat="' + name + '"]'), function (el) { el.textContent = text; if (cls !== undefined) el.className = cls; });
    }
    function two(n) { return Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
    function refresh() {                                                 // the summary line and the colour follow what is on screen
      var r = ctx.chart.timeScale().getVisibleRange();
      var from = r ? key(r.from) : "", to = r ? key(r.to) : "9999-99-99";
      var sel = pts.filter(function (x) { return x.time >= from && x.time <= to; });
      if (sel.length < 2) return;
      var first = sel[0].value, end = sel[sel.length - 1].value, lo = first, hi = first;
      sel.forEach(function (x) { lo = Math.min(lo, x.value); hi = Math.max(hi, x.value); });
      var chg = first ? end / first - 1 : 0, col = end >= first ? ctx.p.pos : ctx.p.neg;
      ctx.series.applyOptions({ lineColor: col, topColor: alpha(col, 0.18), bottomColor: alpha(col, 0) });
      stat("start", sel[0].time); stat("end", sel[sel.length - 1].time); stat("n", String(sel.length));
      stat("lo", two(lo)); stat("hi", two(hi));
      stat("span", (chg >= 0 ? "+" : "") + (chg * 100).toFixed(2) + "%", chg > 0 ? "pos" : chg < 0 ? "neg" : "");
    }
    function setRange(k) {
      ctx.range = k;
      var days = daysOf[k];
      try {
        if (!days || days >= 20000) ctx.chart.timeScale().fitContent();
        else { var f = new Date(last + "T00:00:00Z"); f.setUTCDate(f.getUTCDate() - days); ctx.chart.timeScale().setVisibleRange({ from: iso(f), to: last }); }
      } catch (e) { ctx.chart.timeScale().fitContent(); }
      press(seg, k);
      refresh();
    }
    function draw() {
      dropChart(ctx);
      var p = palette();
      ctx.p = p;
      sizeHost(host, 320);
      var chart = LW.createChart(host, Object.assign({ autoSize: true }, chartOptions(p)));
      layoutTables(host);
      ctx.series = chart.addSeries(LW.AreaSeries, { lineColor: p.pos, topColor: alpha(p.pos, 0.18), bottomColor: alpha(p.pos, 0), lineWidth: 2,
                                                    priceFormat: { type: "price", precision: 2, minMove: 0.01 }, lastValueVisible: true, priceLineVisible: false });
      ctx.series.setData(pts);
      chart.subscribeCrosshairMove(function (param) {
        var t = param && param.time ? key(param.time) : "";
        if (!byTime[t]) t = last;
        ctx.legend.textContent = t + "  Close " + two(byTime[t]);
      });
      chart.timeScale().subscribeVisibleTimeRangeChange(refresh);
      ctx.chart = chart;
      ctx.legend.textContent = last + "  Close " + two(byTime[last]);
      setRange(ctx.range);
    }
    draw();
    ctx.rebuild = draw;
    charts.push(ctx);
    parts({ "idx-ranges": true });
    return Promise.resolve(true);
  }

  function mountInventory(host) {                                        // /inventory: running net of ten brokers, daily price candles underneath (6 Dec 2026)
    var d = inlineData(host);
    if (!d || !d.days || d.days.length < 2 || !d.lines || !d.lines.length) return Promise.resolve(false);
    var ctx = { host: host, chart: null, legend: null, only: null };   // only = the code of the one broker shown, null = all (kept across a theme redraw)
    host.hidden = false;
    ctx.legend = makeLegend(host);
    var fv = d.unit === "lot" ? function (v) { return (v < 0 ? "-" : "+") + fmt(Math.abs(v), 0); } : money;
    var ohlc = d.ohlc || [];
    var hasCandle = ohlc.some(function (b) { return !!b; });           // a day without an open is null: no candle, never an open made up
    var hasClose = hasCandle || d.closes.some(function (c) { return c !== null && c !== undefined; });
    var idx = {};
    d.days.forEach(function (t, i) { idx[t] = i; });
    function pick(code) { ctx.only = ctx.only === code ? null : code; if (ctx.isolate) ctx.isolate(); }
    var rowBtn = {};                                                     // the broker codes in the table under the chart become the same switch
    var panel = host.closest(".panel"), table = panel && panel.querySelector("table[data-inv-table]");
    if (table) table.querySelectorAll("td[data-broker]").forEach(function (td) {
      var code = td.getAttribute("data-broker"), b = document.createElement("button");
      b.type = "button";
      b.className = "inv-pick";
      b.textContent = code;
      b.title = "Show only " + code + " on the chart; click again to show every broker";
      b.addEventListener("click", function () { pick(code); });
      var last = td.lastChild;                                           // the code text after the line swatch
      if (last && last.nodeType === 3) td.removeChild(last);
      td.appendChild(b);
      rowBtn[code] = b;
    });
    function draw() {
      dropChart(ctx);
      var p = palette();
      sizeHost(host, hasCandle ? 480 : hasClose ? 420 : 340);              // candles need more height than a close line to be read
      var chart = LW.createChart(host, Object.assign({ autoSize: true }, chartOptions(p)));
      layoutTables(host);
      var series = [];
      d.lines.forEach(function (ln) {
        // the broker's code beside the end of its line (a dot = it kept to one side, see inventory.steady), its running total in the line's colour on the price axis (6 Dec 2026)
        var s = chart.addSeries(LW.LineSeries, { color: ln.color, lineWidth: 2, lineStyle: ln.dash ? LW.LineStyle.Dashed : LW.LineStyle.Solid, title: ln.code + (ln.steady ? " \u25cf" : ""),
                                                 priceFormat: { type: "custom", formatter: fv, minMove: 1 }, lastValueVisible: true, priceLineVisible: false }, 0);
        s.setData(d.days.map(function (t, i) { return ln.vals[i] === null || ln.vals[i] === undefined ? { time: t } : { time: t, value: ln.vals[i] }; }));   // null = a day without a complete table: a gap
        series.push(s);
      });
      if (hasCandle) {
        var cs = chart.addSeries(LW.CandlestickSeries, Object.assign(candleOptions(p), { title: "Price", priceFormat: { type: "price", precision: 0, minMove: 1 },
                                                                                       lastValueVisible: false, priceLineVisible: false }), 1);
        cs.setData(d.days.map(function (t, i) { var b = ohlc[i]; return b ? { time: t, open: b.open, high: b.high, low: b.low, close: b.close } : { time: t }; }));
      } else if (hasClose) {
        var cl = chart.addSeries(LW.LineSeries, { color: alpha(p.fg, 0.85), lineWidth: 1, title: "Close", priceFormat: { type: "price", precision: 0, minMove: 1 },
                                                  lastValueVisible: false, priceLineVisible: false }, 1);
        cl.setData(d.days.map(function (t, i) { return d.closes[i] === null || d.closes[i] === undefined ? { time: t } : { time: t, value: d.closes[i] }; }));
      }
      if (hasClose) try { var all = chart.panes(); all[0].setStretchFactor(5); all[1].setStretchFactor(hasCandle ? 3 : 2); } catch (e) { /* default pane heights */ }
      while (ctx.legend.firstChild) ctx.legend.removeChild(ctx.legend.firstChild);
      var vals = [], items = [], head = document.createElement("span");
      head.className = "lwc-key";
      ctx.legend.appendChild(head);
      function isolate() {                                               // one broker picked: only its line (and its axis label) stays; the scale fits it
        d.lines.forEach(function (ln, j) {
          var on = !ctx.only || ctx.only === ln.code;
          series[j].applyOptions({ visible: on });
          items[j].setAttribute("aria-pressed", ctx.only === ln.code ? "true" : "false");
          items[j].classList.toggle("off", !on);
          var rb = rowBtn[ln.code];
          if (rb) { rb.setAttribute("aria-pressed", ctx.only === ln.code ? "true" : "false"); rb.classList.toggle("off", !on); }
        });
      }
      ctx.isolate = isolate;
      d.lines.forEach(function (ln) {                                    // one coloured entry per broker; the number follows the crosshair; a click shows only that broker, a second click all
        var item = document.createElement("button"), dot = document.createElement("i"), code = document.createElement("span"), val = document.createElement("b");
        item.type = "button";
        item.className = "lwc-key";
        item.title = "Show only " + ln.code + "; click again to show every broker";
        item.addEventListener("click", function () { pick(ln.code); });
        dot.style.borderTopColor = ln.color;
        dot.className = ln.dash ? "dash" : "";
        code.textContent = ln.code + " ";
        item.appendChild(dot); item.appendChild(code); item.appendChild(val);
        ctx.legend.appendChild(item);
        vals.push(val);
        items.push(item);
      });
      isolate();
      function show(t) {
        var i = idx[t] === undefined ? d.days.length - 1 : idx[t];
        var b = ohlc[i];
        head.textContent = d.days[i] + (b ? "  O " + fmt(b.open, 0) + "  H " + fmt(b.high, 0) + "  L " + fmt(b.low, 0) + "  C " + fmt(b.close, 0)
                                          : d.closes[i] !== null && d.closes[i] !== undefined ? "  Close " + fmt(d.closes[i], 0) : "");
        d.lines.forEach(function (ln, j) { vals[j].textContent = ln.vals[i] === null || ln.vals[i] === undefined ? "no data" : fv(ln.vals[i]); });
      }
      show(d.days[d.days.length - 1]);
      chart.subscribeCrosshairMove(function (param) { show(param && param.time ? key(param.time) : d.days[d.days.length - 1]); });
      chart.timeScale().fitContent();
      ctx.chart = chart;
    }
    draw();
    ctx.rebuild = draw;
    charts.push(ctx);
    return Promise.resolve(true);
  }

  function retheme() { charts.forEach(function (c) { try { if (c.rebuild) c.rebuild(); else build(c); } catch (e) { /* keep the old drawing */ } }); }

  var MOUNT = { candles: mountStock, bars: mountBars, index: mountIndex, inventory: mountInventory };

  function mount(host) {
    var wrap = host.closest("[data-lwc-wrap]");
    var fn = MOUNT[host.getAttribute("data-lwc")];
    var src = host.getAttribute("data-src");
    var inline = wrap && wrap.querySelector("script.lwc-data");
    if (!wrap || !fn || (!inline && (!src || src.charAt(0) !== "/"))) return;           // data inside the page, or a same-origin path
    fn(host).then(function (done) { if (done) wrap.classList.add("lwc-on"); else host.hidden = true; })
      .catch(function () { host.hidden = true; });                        // network/draw failure: the SVG was never hidden
  }

  function start() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-lwc]"), mount);
    new MutationObserver(retheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-palette"] });   // mode or palette changed: redraw in the new colours
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      if (mq.addEventListener) mq.addEventListener("change", retheme);
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
