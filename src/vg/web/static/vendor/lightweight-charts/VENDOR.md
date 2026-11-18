# TradingView Lightweight Charts (vendored)

- Package: `lightweight-charts` **5.3.0**, license Apache-2.0 (`LICENSE` next to this file).
- File: `src/vg/web/static/js/lightweight-charts.standalone.production.js` (the `dist/` standalone production build, unmodified).
- SHA-256 of that file: `338a625ece52c5b85fb026e222dad5d0f365f745060afbfae96bda91636142e9` (pinned by `tests/test_web_chartapi.py`).
- Source: `https://registry.npmjs.org/lightweight-charts/-/lightweight-charts-5.3.0.tgz` (downloaded 18 Nov 2026; tarball SHA-1 `f4a90dca971cf0727f9bbaceb1e5090cb3b5b4c9`
  matches the registry). Served from this site, never from a CDN (decision of 18 Nov 2026; CSP `script-src 'self'`).
- Attribution (package README, "License" section): the attribution notice of `NOTICE` and a link to <https://www.tradingview.com/> must be available on the page
  that uses the library. The chart option `layout.attributionLogo` (left ON in `chart.js`) shows that link on the chart itself and satisfies the link requirement.
  `NOTICE` (from the v5.3.0 tag of the GitHub repository; the npm tarball does not contain it) is next to this file; its text and a link to it are in the footer of /stock. The page templates carry no
  external hyperlink (tests/test_web_auth.py forbids one), so the tradingview.com link is the logo that the library draws itself.

## Upgrading
Download the new tarball, check its SHA-1 against the registry, replace the JS file, update the version and both hashes here, run the web tests, and look at
/stock in light and dark themes (candles, volume, range buttons, crosshair, TradingView logo).
