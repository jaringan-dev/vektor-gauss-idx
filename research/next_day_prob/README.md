# Next-day probability test (30 Nov 2026)

Offline, read-only research: can the probability that a stock rises the next day (or over 5 days) be estimated from EOD data? Result and numbers: `daily-notes/2026-11-30.md`. Verdict: a small, real, out-of-sample-stable edge in the foreign/broker accumulation tags (and the opposite for retail-dominated tags), far below the modelled round-trip cost, so not a usable "up tomorrow" signal.

Nothing here runs in the app. Queries are SELECT-only on stored rows (`price_bars`, `signal_log`, `tickers`); no feed calls, no quota.

## Run (from this folder)
1. Horizon 1 day: run `nd.sql` with `psql -q -v ON_ERROR_STOP=1 -f nd.sql > nd.csv` on the database (the VPS: `sudo -u postgres psql vektorgauss`). Then `python3 -I boot.py` (bucket table), `python3 -I q.py` (BH q-values over tags), `python3 -I wf.py` (per half-year stability and expanding-window walk-forward).
2. Horizon 5 days: `h5.sql` -> `h5.csv`, then `python3 -I h5.py` (two-way cluster-robust CI by stock x 5-day block via `vg.research.two_way`, BH q, walk-forward, cost from the `research.round_trip_cost` formula with ATR approximated by the 14-day mean of high-low).

The CSVs (`nd.csv` about 2 MB, `h5.csv` about 87 MB) are gitignored; regenerate them with the SQL.

## Method notes
- Universe: liquid stocks (value > Rp5B), 2023-01 to 2026-11. "Up" = close t+1 above prev t+1, so unchanged days count as not up.
- Controls (additive, same day): sector, 5-day and 20-day momentum up to t-1, value tercile.
- Entry is the close of day t; 5-day returns clipped at +-30%; tags overlap (one stock-day can carry several tags), so "tags passing" is not a count of independent findings.
