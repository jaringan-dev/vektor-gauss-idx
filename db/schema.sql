-- Vektor Gauss — canonical schema (Phase 1)
-- Idempotent: safe to run repeatedly (`vg init-db`).
-- Source tiers (see PRINSIP-DATA.md): 0 = IDX/KSEI/OJK direct, 1 = licensed
-- redistributor, 2 = commercial aggregator (needs cross-validation), 3 = scraped
-- retail platform (never in production).

-- ---------------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS trading_calendar (
    session_date  DATE PRIMARY KEY,
    confirmed_by  TEXT NOT NULL,            -- which source's data confirmed this was a trading day
    confirmed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tickers (
    ticker      TEXT PRIMARY KEY,           -- IDX code, e.g. 'BBRI'
    name        TEXT,
    sector      TEXT,                       -- filled later from another source
    is_idx250   BOOLEAN,                    -- filled later
    first_seen  DATE,
    last_seen   DATE,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Company profile observations (sector, sub-sector, industry, listing board/status), one row per ticker per observation day. The table
-- existed only in the production database until 20 Nov 2026 (audit stage 2 #4); this DDL matches it. As of that day it holds two
-- observations (2026-09-09 and 2026-10-03, source 'idx_company_profiles') and `tickers.sector` equals the latest one. NO loader for it
-- is in the repo yet, so research.py's sector control is one snapshot applied to the whole history (not point-in-time).
CREATE TABLE IF NOT EXISTS ticker_profile_history (
    ticker          TEXT NOT NULL,
    observed_on     DATE NOT NULL,
    sector          TEXT,
    sub_sector      TEXT,
    industry        TEXT,
    sub_industry    TEXT,
    listing_board   TEXT,
    listing_status  TEXT,
    source          TEXT NOT NULL,
    PRIMARY KEY (ticker, observed_on)
);
CREATE INDEX IF NOT EXISTS idx_profile_hist_ticker ON ticker_profile_history (ticker, observed_on DESC);

-- ---------------------------------------------------------------------------
-- Time series — prices & flow (Phase 1: IDX Stock Summary, Tier 0)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS price_bars (
    session_date        DATE NOT NULL,
    ticker              TEXT NOT NULL,
    prev                NUMERIC,
    open                NUMERIC,
    first_trade         NUMERIC,
    high                NUMERIC,
    low                 NUMERIC,
    close               NUMERIC,
    change              NUMERIC,
    volume              NUMERIC,            -- shares
    value               NUMERIC,            -- IDR, all boards
    frequency           NUMERIC,
    -- Foreign flow as reported by IDX (shares). NOTE: whether this is all-boards
    -- or regular-only is UNVERIFIED — see PRINSIP-DATA.md A / README.
    foreign_buy_vol     NUMERIC,
    foreign_sell_vol    NUMERIC,
    -- Negotiated / cash board, broken out by IDX. Compute flow on (all - nonreg).
    nonreg_volume       NUMERIC,
    nonreg_value        NUMERIC,
    nonreg_frequency    NUMERIC,
    listed_shares       NUMERIC,
    tradable_shares     NUMERIC,
    weight_for_index    NUMERIC,
    index_individual    NUMERIC,
    bid                 NUMERIC,
    bid_volume          NUMERIC,
    offer               NUMERIC,
    offer_volume        NUMERIC,
    remarks             TEXT,               -- IDX special-notation string
    delisting_date      DATE,
    source              TEXT NOT NULL,
    source_tier         SMALLINT NOT NULL,
    fetched_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker)
);
CREATE INDEX IF NOT EXISTS idx_price_bars_ticker_date ON price_bars (ticker, session_date DESC);

-- IDX Index Summary (Tier 0). 'COMPOSITE' = IHSG. ~45 indices/day.
CREATE TABLE IF NOT EXISTS index_bars (
    session_date  DATE NOT NULL,
    index_code    TEXT NOT NULL,
    prev          NUMERIC,
    high          NUMERIC,
    low           NUMERIC,
    close         NUMERIC,
    change        NUMERIC,
    num_stock     NUMERIC,
    volume        NUMERIC,
    value         NUMERIC,
    frequency     NUMERIC,
    market_capital NUMERIC,
    source        TEXT NOT NULL,
    source_tier   SMALLINT NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, index_code)
);
CREATE INDEX IF NOT EXISTS idx_index_bars_code_date ON index_bars (index_code, session_date DESC);

-- ---------------------------------------------------------------------------
-- Ownership (KSEI BalanceposEfek month-end file, Tier 0) — monthly.
-- Share counts. local_institution = local total - local individual.
-- detail JSONB holds the full 9-category L/F breakdown + price + sec_num +
-- scripless_pct. holders_count is NOT in this file (NULL until sourced elsewhere).
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ownership_monthly (
    month_end           DATE NOT NULL,
    ticker              TEXT NOT NULL,
    local_individual    NUMERIC,
    local_institution   NUMERIC,
    foreign_total       NUMERIC,
    detail              JSONB,              -- {price, sec_num, local:{...}, foreign:{...}, scripless_pct}
    holders_count       NUMERIC,
    source              TEXT NOT NULL,
    source_tier         SMALLINT NOT NULL,
    fetched_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (month_end, ticker)
);
CREATE INDEX IF NOT EXISTS idx_ownership_ticker ON ownership_monthly (ticker, month_end DESC);

-- Corporate actions. Two sources feed this:
--  * ksei_ca_schedule  — KSEI schedule_ca_keseluruhan_<year>.xls (HTML): cash/stock
--    dividends, rights distributions, mergers. type = normalized 'Type of CA'.
--  * derived_from_price_bars — share_count_change events inferred from a jump in
--    price_bars.listed_shares (splits/bonus/rights that KSEI's schedule omits).
-- ex_date: the date the price/share series goes ex (recording_date for KSEI rows;
-- the session_date of the listed_shares jump for derived rows).
CREATE TABLE IF NOT EXISTS corp_actions (
    ticker           TEXT NOT NULL,
    ex_date          DATE NOT NULL,
    type             TEXT NOT NULL,     -- cash_dividend, stock_dividend, rights, merger, share_count_change, ...
    ratio            NUMERIC,           -- share adjustment factor (new/old) where applicable
    cum_date         DATE,
    distribution_date DATE,
    exercise_ratio   TEXT,              -- raw KSEI ratio strings (e.g. "5 : 1")
    proceed_ratio    TEXT,
    issuer           TEXT,
    notes            TEXT,
    source           TEXT NOT NULL,
    source_tier      SMALLINT NOT NULL,
    fetched_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, ex_date, type, source)
);
CREATE INDEX IF NOT EXISTS idx_corp_actions_ticker ON corp_actions (ticker, ex_date DESC);

-- Corporate-event ANNOUNCEMENTS from the IDX announcement feed (src/vg/sources/idx_events.py, src/vg/corpevents.py): buy-back, public
-- expose, stock split, RUPS, capital increase. Title, date and link only; nothing inside the PDFs is read. Shown on the stock page;
-- the engine does not read it.
CREATE TABLE IF NOT EXISTS corp_events (
    no_pengumuman     TEXT PRIMARY KEY,          -- IDX NoPengumuman, unique per announcement
    ticker            TEXT NOT NULL,
    announced_at      TIMESTAMPTZ NOT NULL,      -- TglPengumuman (WIB)
    announced_date    DATE NOT NULL,
    event_type        TEXT NOT NULL,             -- buyback_plan, public_expose_plan, rups_call, stock_split_notice, ... (idx_events.classify)
    title             TEXT NOT NULL,
    subject           TEXT,
    jenis             TEXT,
    pdf_url           TEXT,                      -- first attachment
    raw               JSONB,                     -- the pengumuman node + attachments as IDX sent them
    source            TEXT NOT NULL,
    source_tier       SMALLINT NOT NULL,
    fetched_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_corp_events_ticker_date ON corp_events (ticker, announced_date DESC);

-- Ownership-disclosure filings (Tier 0): >5% substantial shareholders and
-- director/commissioner ("insider") ownership changes, POJK 4/2024, filed via
-- KSEI AKSes and published on the IDX announcement feed
-- (/primary/ListedCompany/GetAnnouncement, keyword "LAPORAN KEPEMILIKAN").
-- Phase A stores filing metadata + archives the KSEI PDF form. Phase B parses
-- the PDFs into disclosure_holdings.
CREATE TABLE IF NOT EXISTS disclosure_filings (
    no_pengumuman     TEXT PRIMARY KEY,          -- IDX NoPengumuman, unique per filing
    ticker            TEXT NOT NULL,
    filed_at          TIMESTAMPTZ NOT NULL,      -- TglPengumuman (WIB)
    filed_date        DATE NOT NULL,             -- filed_at::date — the engine bucket key
    title             TEXT,                      -- JudulPengumuman
    subject           TEXT,                      -- PerihalPengumuman (raw)
    party             TEXT,                      -- reporting party parsed from subject (heuristic)
    jenis             TEXT,                      -- JenisPengumuman
    pdf_url           TEXT,                      -- first attachment FullSavePath
    pdf_artifact_path TEXT,                      -- local archived copy (raw_artifacts.path)
    raw               JSONB,                     -- full pengumuman node + attachments[]
    source            TEXT NOT NULL,
    source_tier       SMALLINT NOT NULL,
    fetched_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_disclosure_ticker_date ON disclosure_filings (ticker, filed_date DESC);
CREATE INDEX IF NOT EXISTS idx_disclosure_filed_date  ON disclosure_filings (filed_date DESC);

-- ---------------------------------------------------------------------------
-- Disclosure PDF parse (Phase B, src/vg/sources/disclosure_pdf.py). One row
-- per transaction line in the filing's table; row_seq=0 with all
-- transaction_*/price/etc NULL when the per-row table didn't structurally
-- parse (rare — the header fields above it are regexed independently and
-- still land here, since shares_before/after alone is enough for the
-- INSIDER-*/SUBSTANTIAL-* direction tags in engine.py).
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS disclosure_holdings (
    no_pengumuman         TEXT NOT NULL REFERENCES disclosure_filings(no_pengumuman),
    row_seq               SMALLINT NOT NULL,
    ticker                TEXT NOT NULL,
    filed_date            DATE NOT NULL,          -- denormalized from disclosure_filings
    reporter_name         TEXT,
    is_insider            BOOLEAN,                -- Anggota Direksi/Dewan Komisaris
    position              TEXT,                   -- Jabatan
    is_controller         BOOLEAN,                -- Keterangan Pengendali
    shares_before         NUMERIC,
    shares_after          NUMERIC,
    voting_rights_before  NUMERIC,                -- fraction, e.g. 0.000346 == 0.0346%
    voting_rights_after   NUMERIC,
    transaction_type      TEXT,                   -- raw Indonesian label, e.g. "Pembelian"
    direction             TEXT,                   -- 'buy' | 'sell' | 'other'
    ownership_status      TEXT,                   -- Langsung / Tidak Langsung
    direct_investor       TEXT,
    shares_qty            NUMERIC,                -- this row's transaction volume
    share_class           TEXT,
    price                 NUMERIC,
    transaction_date      DATE,
    purpose               TEXT,
    source                TEXT NOT NULL,
    source_tier           SMALLINT NOT NULL,
    parsed_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (no_pengumuman, row_seq)
);
CREATE INDEX IF NOT EXISTS idx_disclosure_holdings_ticker_date ON disclosure_holdings (ticker, filed_date DESC);

-- ---------------------------------------------------------------------------
-- Paper-trading simulation (src/vg/paper.py) — HANDOFF.md's "keep a manual
-- spreadsheet" ask for FLOAT-ASING-PADAT / TIKET-BESAR-AKUM, automated.
-- One row per (ticker, tag, signal_date): entry/SL/target computed the same
-- way as digest.py's trade line, then walked forward against price_bars
-- until stop or target is hit or MAX_HOLD_DAYS elapses. A different lens
-- than signal_log's fixed-horizon returns -- "would this SL/target trade
-- plan have actually worked", trade by trade.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS paper_trades (
    id            BIGSERIAL PRIMARY KEY,
    ticker        TEXT NOT NULL,
    tag           TEXT NOT NULL,
    signal_date   DATE NOT NULL,
    entry         NUMERIC NOT NULL,          -- close on signal_date
    atr14         NUMERIC NOT NULL,
    stop_loss     NUMERIC NOT NULL,
    target        NUMERIC NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open',   -- 'open' | 'win' | 'loss' | 'timeout'
    resolved_date DATE,
    exit_price    NUMERIC,                   -- stop/target price on win/loss; last close on timeout
    r_multiple    NUMERIC,                   -- (exit-entry)/(entry-stop_loss), signed
    days_held     INT,                       -- trading days from signal_date to resolved_date
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (ticker, tag, signal_date)
);
CREATE INDEX IF NOT EXISTS idx_paper_trades_status ON paper_trades (status);
CREATE INDEX IF NOT EXISTS idx_paper_trades_tag     ON paper_trades (tag, signal_date DESC);

-- ---------------------------------------------------------------------------
-- Trading-halt announcements (src/vg/sources/trading_halt.py). Metadata
-- only, no PDF — the announcement title is enough. Lets the digest say WHY a
-- watchlist ticker didn't trade instead of a bare "tidak diperdagangkan".
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS trading_halts (
    no_pengumuman TEXT PRIMARY KEY,
    ticker        TEXT NOT NULL,
    filed_at      TIMESTAMPTZ NOT NULL,
    filed_date    DATE NOT NULL,
    title         TEXT,
    is_halt       BOOLEAN NOT NULL,      -- true = the halt notice itself; false = a related follow-up
    source        TEXT NOT NULL,
    source_tier   SMALLINT NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_trading_halts_ticker_date ON trading_halts (ticker, filed_date DESC);

-- ---------------------------------------------------------------------------
-- Broker summary (Phase 1.5+, Tier 1 preferred). Defined now, left empty.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS broker_flows (
    session_date  DATE NOT NULL,
    ticker        TEXT NOT NULL,
    broker_code   TEXT NOT NULL,
    side_flag     TEXT,                     -- 'D' | 'F' | NULL
    buy_val       NUMERIC,
    sell_val      NUMERIC,
    buy_vol       NUMERIC,
    sell_vol      NUMERIC,
    buy_avg       NUMERIC,
    sell_avg      NUMERIC,
    board         TEXT,                     -- 'RG' | 'NG' | 'TN' | 'ALL'
    source        TEXT NOT NULL,
    source_tier   SMALLINT NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, broker_code, board)
);

-- Per-broker daily net + running inventory (cum_net_val) over a trailing window,
-- from the VG feed's broker-accumulation endpoint (~80 td, top brokers per ticker,
-- Tier 3). HISTORICAL (unlike broker_flows which is latest-day only). Powers the
-- Transaction / Inventory / Compare-Inventory charts and Broker-Stalker views.
CREATE TABLE IF NOT EXISTS broker_inventory (
    session_date  DATE NOT NULL,
    ticker        TEXT NOT NULL,
    broker_code   TEXT NOT NULL,
    broker_name   TEXT,
    net_val       NUMERIC,               -- that day's net value (IDR)
    net_vol       NUMERIC,               -- that day's net volume (shares)
    cum_net_val   NUMERIC,               -- running inventory = cumulative net value
    buy_avg       NUMERIC,               -- avg buy price that day
    sell_avg      NUMERIC,               -- avg sell price that day
    source        TEXT NOT NULL,
    source_tier   SMALLINT NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, broker_code)
);
CREATE INDEX IF NOT EXISTS idx_broker_inventory_ticker ON broker_inventory (ticker, broker_code, session_date);

-- Done-by-price aggregate (Tier 3). One done-details fetch (paginated, expensive)
-- is aggregated LOCALLY into price-level buckets so it is paid for once and never
-- re-fetched. Per (day, ticker, board, price): volume/value/trades + aggressor
-- split (action BUY/SELL = HAKA/HAKI) + foreign split (buyer/seller_type F).
-- This is the compact data layer for the Done Detail Visualization.
CREATE TABLE IF NOT EXISTS done_by_price (
    session_date        DATE NOT NULL,
    ticker              TEXT NOT NULL,
    board               TEXT NOT NULL,          -- RG | NG | TN
    price_num           BIGINT NOT NULL,
    qty                 NUMERIC,                -- total lots done at this price
    value               NUMERIC,                -- IDR
    trades              INT,                    -- number of done ticks
    buy_aggressor_qty   NUMERIC,                -- action=BUY (offer lifted, HAKA)
    sell_aggressor_qty  NUMERIC,                -- action=SELL (bid hit, HAKI)
    foreign_buy_qty     NUMERIC,                -- buyer_type=F
    foreign_sell_qty    NUMERIC,                -- seller_type=F
    source              TEXT NOT NULL,
    source_tier         SMALLINT NOT NULL,
    fetched_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, board, price_num)
);
CREATE INDEX IF NOT EXISTS idx_done_by_price_ticker ON done_by_price (ticker, session_date);

CREATE TABLE IF NOT EXISTS broker_affiliation_groups (
    group_id     TEXT NOT NULL,
    broker_code  TEXT NOT NULL,
    group_name   TEXT,
    version      INT NOT NULL DEFAULT 1,
    valid_from   DATE NOT NULL,
    PRIMARY KEY (group_id, broker_code, version)
);

-- ---------------------------------------------------------------------------
-- Engine output (Phase 1 §5–6). NFF is in IDR (split-robust). All windows are
-- trading days. price_chg_5d / rs are computed on split-adjusted closes.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS signal_components (
    session_date            DATE NOT NULL,
    ticker                  TEXT NOT NULL,
    close                   NUMERIC,
    atr14                   NUMERIC,     -- 14-day ATR, for mechanical stop-loss / target
    price_chg_5d            NUMERIC,
    nff_d0                  NUMERIC,
    nff_w1                  NUMERIC,
    nff_w2                  NUMERIC,
    nff_w3                  NUMERIC,
    nff_w4                  NUMERIC,
    foreign_consistency_10d SMALLINT,
    vol_surge               NUMERIC,
    rs_ihsg_5d              NUMERIC,
    rs_ihsg_10d             NUMERIC,
    rs_ihsg_20d             NUMERIC,
    nonreg_ratio            NUMERIC,
    ksei_foreign_trend_3m   TEXT,        -- up | down | flat | nodata (sign of ksei_foreign_d3m)
    ksei_retail_trend_3m    TEXT,        -- (sign of ksei_indiv_d3m)
    ksei_foreign_d3m        NUMERIC,     -- 3-month change in %foreign of the scripless base (fraction)
    ksei_inst_d3m           NUMERIC,     -- 3-month change in %local-institution
    ksei_indiv_d3m          NUMERIC,     -- 3-month change in %local-individual (retail)
    quadrant                TEXT,        -- AKUMULASI | MARKUP | DISTRIBUSI | MARKDOWN | NETRAL
    data_flags              TEXT[] NOT NULL DEFAULT '{}',  -- CROSSING-TINGGI, KSEI-DIVERGEN, SHARE_COUNT_CHANGE, RECON_FAIL, ...
    computed_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker)
);

CREATE TABLE IF NOT EXISTS signal_log (
    session_date    DATE NOT NULL,
    ticker          TEXT NOT NULL,
    tag             TEXT NOT NULL,
    layer           TEXT NOT NULL DEFAULT 'probation',   -- 'probation' | 'weighted'
    close           NUMERIC,
    ret_h1          NUMERIC,
    ret_h3          NUMERIC,
    ret_h5          NUMERIC,
    ret_h10         NUMERIC,
    ret_vs_ihsg_h5  NUMERIC,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, tag)
);

-- Equal-weight universe forward returns per trading day — the benchmark a tag's
-- edge is measured against (IHSG is large-cap-weighted, not the tradeable
-- universe). Filled by `vg backfill-outcomes`. `*_liquid` = restricted to names
-- that traded > LIQUID_VALUE_IDR that day.
CREATE TABLE IF NOT EXISTS market_breadth (
    session_date    DATE PRIMARY KEY,
    n_all           INT,
    ret_h1_all      NUMERIC,
    ret_h3_all      NUMERIC,
    ret_h5_all      NUMERIC,
    ret_h10_all     NUMERIC,
    hit_h5_all      NUMERIC,
    n_liquid        INT,
    ret_h5_liquid   NUMERIC,
    hit_h5_liquid   NUMERIC,
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Outcome v2 (audit 2026-11-07, src/vg/outcomes2.py): entry at the VWAP of t+1 (the signal only exists after the close),
-- total-return basis from IDX's own reference-price resets (splits, bonus, rights) + cash-dividend factors. ret2c_h5 = the
-- same basis entered at the signal-day close, for comparison with v1. ret2_at = when the row was resolved (also when it got
-- no entry because nobody traded on t+1). v1 columns above are never touched by v2.
ALTER TABLE signal_log ADD COLUMN IF NOT EXISTS ret2_h1  NUMERIC;
ALTER TABLE signal_log ADD COLUMN IF NOT EXISTS ret2_h3  NUMERIC;
ALTER TABLE signal_log ADD COLUMN IF NOT EXISTS ret2_h5  NUMERIC;
ALTER TABLE signal_log ADD COLUMN IF NOT EXISTS ret2_h10 NUMERIC;
ALTER TABLE signal_log ADD COLUMN IF NOT EXISTS ret2c_h5 NUMERIC;
ALTER TABLE signal_log ADD COLUMN IF NOT EXISTS ret2_at  TIMESTAMPTZ;

-- The v2 benchmark: equal-weight universe (every stock that traded on the signal day), SAME formula as signal_log.ret2_*.
CREATE TABLE IF NOT EXISTS market_breadth2 (
    session_date    DATE PRIMARY KEY,
    n_all           INT,
    ret2_h1_all     NUMERIC,
    ret2_h3_all     NUMERIC,
    ret2_h5_all     NUMERIC,
    ret2_h10_all    NUMERIC,
    hit2_h5_all     NUMERIC,
    ret2c_h5_all    NUMERIC,
    n_liquid        INT,
    ret2_h5_liquid  NUMERIC,
    hit2_h5_liquid  NUMERIC,
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Outcome v2 for EVERY stock-day that traded (not only signalled ones), same formula as signal_log.ret2_*. Rebuilt whole by
-- `vg backfill-outcomes2`; market_breadth2 is its daily average and research.py's size x liquidity buckets read it.
CREATE TABLE IF NOT EXISTS ret2_daily (
    session_date    DATE NOT NULL,
    ticker          TEXT NOT NULL,
    value           NUMERIC,
    r1              NUMERIC,
    r3              NUMERIC,
    r5              NUMERIC,
    r10             NUMERIC,
    rc5             NUMERIC,
    PRIMARY KEY (session_date, ticker)
);
-- 20-session return, same formula (VWAP of t+1 in, adjusted close at t+20 out); NULL for the last 20 sessions. Added 18 Nov 2026 for
-- research.py's 20-day horizon (the monthly "number of shareholders" test). `backfill-outcomes2` rebuilds the whole table each run.
ALTER TABLE ret2_daily ADD COLUMN IF NOT EXISTS r20 NUMERIC;
-- Was the 5-session exit day a traded session (volume > 0)? False = the exit price is a close carried over a session without trades
-- (suspension or no buyer/seller), so r5 measures a price nobody traded at. research.py's sensitivity mode can leave those rows out.
-- Added 20 Nov 2026 (audit stage 1 #6); filled by `backfill-outcomes2`, NULL until its next run.
ALTER TABLE ret2_daily ADD COLUMN IF NOT EXISTS x5_traded BOOLEAN;

-- Every tag as FIRST computed (audit 2026-11-07, B13). `compute` re-runs the last ~5 days every night and rewrites the
-- unresolved signal_log rows with data that arrived later (e.g. a KSEI month published days after the session), so
-- signal_log cannot tell what was known at the time. This table only ever gains rows (INSERT ... ON CONFLICT DO NOTHING,
-- never updated or deleted except its ret2_* outcome columns): captured_at is when the tag first appeared. The forward
-- test counts a tag only if it was captured before 08:00 WIB of the next calendar day (before the next open), from
-- engine.FREEZE_SINCE on. Outcome columns are filled by `vg backfill-outcomes2` exactly like signal_log.ret2_*.
CREATE TABLE IF NOT EXISTS signal_snapshot (
    session_date    DATE NOT NULL,
    ticker          TEXT NOT NULL,
    tag             TEXT NOT NULL,
    captured_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ret2_h1         NUMERIC,
    ret2_h3         NUMERIC,
    ret2_h5         NUMERIC,
    ret2_h10        NUMERIC,
    ret2c_h5        NUMERIC,
    ret2_at         TIMESTAMPTZ,
    PRIMARY KEY (session_date, ticker, tag)
);
-- The signal ruleset that produced the row (audit BL-01, 12 Nov 2026): src/vg/ruleset.py RULESET_VERSION and the sha256 fingerprint of every
-- threshold, window and tag-producing function at that moment. NULL = captured before this was recorded (sessions 9-11 Nov 2026 and earlier).
ALTER TABLE signal_snapshot ADD COLUMN IF NOT EXISTS ruleset_version TEXT;
ALTER TABLE signal_snapshot ADD COLUMN IF NOT EXISTS ruleset_hash    TEXT;

-- Real free float per issuer per month, from the monthly registry report (LBRE) each company files with IDX (src/vg/freefloat.py,
-- `vg collect-free-float`). free_float_shares excludes controller, affiliates, treasury, lock-up etc. (listing rule I-A).
-- first_announced_at = when the month was FIRST published (a later KOREKSI replaces the figures but not this time), so a
-- session only uses a month once it was public. consistent = the stated % matches shares / listed within rounding.
CREATE TABLE IF NOT EXISTS free_float_monthly (
    ticker                  TEXT NOT NULL,
    month_end               DATE NOT NULL,
    free_float_shares       NUMERIC NOT NULL,
    listed_shares           NUMERIC NOT NULL,
    free_float_pct          NUMERIC NOT NULL,
    prev_free_float_shares  NUMERIC,
    prev_listed_shares      NUMERIC,
    holders_sid             INT,
    consistent              BOOLEAN NOT NULL,
    is_correction           BOOLEAN NOT NULL DEFAULT false,
    no_pengumuman           TEXT NOT NULL,
    announced_at            TIMESTAMP NOT NULL,          -- IDX announcement time (WIB, as IDX gives it)
    first_announced_at      TIMESTAMP NOT NULL,
    pdf_url                 TEXT,
    fetched_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, month_end)
);

-- Holder count of the month and of the month before, both from the SAME report (one definition, so holders/holders_prev - 1 is a clean change),
-- and the row they came from: 'pemilik_sid' (new template) or 'jumlah_pemegang_saham' (older reports; same two-month block, not known
-- to count the same thing, so never compare levels across the two). holders_sid above is the current SID count only.
ALTER TABLE free_float_monthly ADD COLUMN IF NOT EXISTS holders       INT;
ALTER TABLE free_float_monthly ADD COLUMN IF NOT EXISTS holders_prev  INT;
ALTER TABLE free_float_monthly ADD COLUMN IF NOT EXISTS holders_basis TEXT;

-- Data-quality flags on signals whose INPUT was known to be broken at the time (src/vg/flags.py, `vg flag-signals`; rebuilt
-- whole). signal_log is never changed: evaluations show the edge with and without the flagged rows.
CREATE TABLE IF NOT EXISTS signal_flags (
    session_date    DATE NOT NULL,
    ticker          TEXT NOT NULL,
    tag             TEXT NOT NULL,
    flags           TEXT[] NOT NULL,
    PRIMARY KEY (session_date, ticker, tag)
);

-- ---------------------------------------------------------------------------
-- Operational
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS raw_artifacts (
    id          BIGSERIAL PRIMARY KEY,
    source      TEXT NOT NULL,
    logical_date DATE,                      -- the market date the artifact is about
    path        TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    bytes       INT NOT NULL,
    fetched_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, logical_date, sha256)
);

CREATE TABLE IF NOT EXISTS run_log (
    run_id        BIGSERIAL PRIMARY KEY,
    phase         TEXT NOT NULL,            -- 'collect_price', 'collect_index', ...
    batch_date    DATE,
    status        TEXT NOT NULL,            -- 'ok' | 'no_data' | 'date_mismatch' | 'blocked' | 'error'
    rows_affected INT NOT NULL DEFAULT 0,
    error         TEXT,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_run_log_phase_date ON run_log (phase, batch_date DESC);

-- ---------------------------------------------------------------------------
-- Additive migrations — `CREATE TABLE IF NOT EXISTS` above does not alter an
-- existing table, so new columns on old databases go here. All idempotent.
-- ---------------------------------------------------------------------------

ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS ksei_foreign_d3m NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS ksei_inst_d3m    NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS ksei_indiv_d3m   NUMERIC;

-- Phase 1.25 — signals from price_bars fields the engine didn't use before.
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS avg_ticket        NUMERIC;  -- value / frequency (IDR per trade)
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS avg_ticket_z      NUMERIC;  -- z vs own trailing ~20d
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bid_offer_imb     NUMERIC;  -- (bidvol - offervol) / (bidvol + offervol) at close
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS float_ratio       NUMERIC;  -- tradable_shares / listed_shares
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS foreign_float_5d  NUMERIC;  -- 5d foreign net shares / tradable_shares

-- Ownership-disclosure filing counts (disclosure_filings), trailing trading-day windows.
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS disclosure_5d     SMALLINT;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS disclosure_20d    SMALLINT;

-- Phase 1.5 — the broker-summary feed (vektorgauss) carries per-side transaction
-- FREQUENCY, which the original broker_flows shape omitted. freq enables avg-ticket
-- (buy_val/buy_freq) — the "positioning vs churn" signal. net_* stored as reported.
ALTER TABLE broker_flows ADD COLUMN IF NOT EXISTS buy_freq  NUMERIC;
ALTER TABLE broker_flows ADD COLUMN IF NOT EXISTS sell_freq NUMERIC;
ALTER TABLE broker_flows ADD COLUMN IF NOT EXISTS net_val   NUMERIC;
ALTER TABLE broker_flows ADD COLUMN IF NOT EXISTS net_vol   NUMERIC;

-- Broker-house foreign flow signals (engine.py). Foreign-BROKER net (IDR) is a
-- different measure than the domicile-based nff_* columns above — cross-checked,
-- never summed. bkr_cr3 = top-3 net buyers / all net buyers (0..1).
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_foreign_net_d0 NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_foreign_net_5d NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_cr3            NUMERIC;

-- Heuristic participant classifier (INFERENCE — see RETAIL_BROKERS). Foreign-inst
-- vs domestic-retail net (IDR), top-buyer concentration, and who the dominant
-- net-buyer ("bandar candidate") broker is.
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_foreign_inst_net NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_dom_retail_net   NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_cr1              NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_top_buyer        TEXT;

-- ---------------------------------------------------------------------------
-- ARSITEKTUR-DATA-v1 Phase 0 (K1/K2). Idempotent, like everything above.
-- ---------------------------------------------------------------------------
-- Lineage: which raw bytes + which parser produced a row (find a bad parser version, re-parse the raw).
ALTER TABLE broker_flows ADD COLUMN IF NOT EXISTS raw_sha        TEXT;
ALTER TABLE broker_flows ADD COLUMN IF NOT EXISTS parser_version TEXT;

-- The feed's ranked GROSS ladder (top-25 buyers and top-25 sellers). `broker_flows` only ever held the
-- top-20 NET buyers, so the sell side — and therefore any distribution signal — was invisible.
CREATE TABLE IF NOT EXISTS broker_levels (
    session_date   DATE NOT NULL,
    ticker         TEXT NOT NULL,
    side           CHAR(1) NOT NULL CHECK (side IN ('B', 'S')),   -- gross Buyer | gross Seller
    rank           SMALLINT NOT NULL,                              -- 1 = largest on that side
    broker_code    TEXT NOT NULL,
    broker_name    TEXT,
    val            NUMERIC,                                        -- IDR gross on that side
    vol            NUMERIC,
    freq           NUMERIC,
    avg_price      NUMERIC,
    source         TEXT NOT NULL,
    source_tier    SMALLINT NOT NULL,
    raw_sha        TEXT,
    parser_version TEXT,
    fetched_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, side, rank)
);
CREATE INDEX IF NOT EXISTS idx_broker_levels_ticker ON broker_levels (ticker, session_date);

-- Certain-bounds foreign broker net (see engine._foreign_net_bounds). NULL = ladder not available.
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_foreign_net_lo NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bkr_foreign_net_hi NUMERIC;

-- Broker scoring (src/vg/engine/scoring.py), PROBATION / weight 0. All nullable, additive: existing columns and the
-- primary key are untouched. NULL = the inputs for that measure did not exist that day (no ladder, no done rows, ...).
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bpi3             NUMERIC;   -- Bandar Power Index, top-3: cr3_buy - cr3_sell, in [-1, 1]
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bpi5             NUMERIC;   -- ... top-5
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS bpi_overlap3     SMALLINT;  -- brokers in BOTH the top-3 buyers and top-3 sellers (0-3)
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS aggr_haka_share  NUMERIC;   -- HAKA / (HAKA + HAKI), regular board, in [0, 1]
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS aggr_ratio       NUMERIC;   -- HAKA / HAKI (NULL when HAKI = 0)
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS aggr_coverage    NUMERIC;   -- (HAKA + HAKI) / qty: share of volume that carries an aggressor flag
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS retail_net_lo    NUMERIC;   -- certain bounds on the retail-broker cohort's net (IDR)
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS retail_net_hi    NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS finst_net_lo     NUMERIC;   -- ... and on foreign institutions (foreign houses that are not retail)
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS finst_net_hi     NUMERIC;
ALTER TABLE signal_components ADD COLUMN IF NOT EXISTS retail_div_state TEXT;      -- retail_buying_institutions_selling | ... | indeterminate

-- K3: price adjustment from corporate actions (src/vg/adjust.py). price_bars stays RAW.
CREATE TABLE IF NOT EXISTS adj_factor (
    ticker     TEXT NOT NULL,
    ex_date    DATE NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('split', 'bonus', 'dividend')),
    factor     NUMERIC NOT NULL CHECK (factor > 0),     -- multiply bars BEFORE ex_date by this
    detail     TEXT,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, ex_date, kind)
);
-- Only bars that precede at least one event have a row; every other bar implicitly has factor 1.
CREATE TABLE IF NOT EXISTS price_adj (
    session_date  DATE NOT NULL,
    ticker        TEXT NOT NULL,
    split_factor  NUMERIC NOT NULL,   -- splits + bonus issues only (price continuity)
    total_factor  NUMERIC NOT NULL,   -- + cash dividends (total-return basis)
    PRIMARY KEY (session_date, ticker)
);
CREATE OR REPLACE VIEW price_bars_adj AS
SELECT p.session_date, p.ticker, p.close,
       COALESCE(a.split_factor, 1) AS split_factor,
       COALESCE(a.total_factor, 1) AS total_factor,
       p.close * COALESCE(a.split_factor, 1) AS close_adj,
       p.close * COALESCE(a.total_factor, 1) AS close_tr
FROM price_bars p LEFT JOIN price_adj a USING (session_date, ticker);

-- K5: why a price row was touched after ingest (src/vg/repair.py). NULL = untouched.
ALTER TABLE price_bars ADD COLUMN IF NOT EXISTS quality_note TEXT;

-- Slow, rarely-changing analyses computed offline (e.g. `vg risk-eval --save`) and read by the dashboard, so a page view
-- never triggers a multi-minute computation. One row per analysis name; the payload is self-describing JSON.
CREATE TABLE IF NOT EXISTS analysis_snapshot (
    name         TEXT PRIMARY KEY,
    computed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    payload      JSONB NOT NULL
);

-- Running-trade stream (`vg record-trades`, src/vg/tradeflow.py): every match order the exchange reported, summed per stock per
-- minute. The feed keeps no history, so this table only has the days the recorder was running. `minute` is minutes since 00:00
-- exchange time (09:15 = 555). buy/sell is the action the feed labels each trade with (documented as the aggressive side by the tick
-- rule - not yet verified here against done-details). Values are rupiah, lots are 1 lot = 100 shares.
CREATE TABLE IF NOT EXISTS trade_flow_1m (
    session_date DATE NOT NULL,
    ticker       TEXT NOT NULL,
    minute       SMALLINT NOT NULL,
    n_buy        INTEGER NOT NULL DEFAULT 0,
    n_sell       INTEGER NOT NULL DEFAULT 0,
    buy_lot      NUMERIC NOT NULL DEFAULT 0,
    sell_lot     NUMERIC NOT NULL DEFAULT 0,
    buy_val      NUMERIC NOT NULL DEFAULT 0,
    sell_val     NUMERIC NOT NULL DEFAULT 0,
    max_val      NUMERIC NOT NULL DEFAULT 0,      -- the biggest single trade in the minute
    px_high      NUMERIC NOT NULL,
    px_low       NUMERIC NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, minute)
);
CREATE INDEX IF NOT EXISTS idx_trade_flow_1m_day ON trade_flow_1m (session_date, minute);
-- Open/close of each minute (18 Nov 2026, forward-only: rows written before have NULLs and are never guessed). Chosen by the exchange sequence number
-- (`open_tn` the lowest seen, `close_tn` the highest), not by arrival order. They feed the 15M / 1H candles of the stock chart.
ALTER TABLE trade_flow_1m ADD COLUMN IF NOT EXISTS px_open NUMERIC;
ALTER TABLE trade_flow_1m ADD COLUMN IF NOT EXISTS open_tn TEXT;
ALTER TABLE trade_flow_1m ADD COLUMN IF NOT EXISTS px_close NUMERIC;
ALTER TABLE trade_flow_1m ADD COLUMN IF NOT EXISTS close_tn TEXT;

-- Same stream, a second view for the iceberg PROXY: how many fills of exactly `lots` lots went through at `price` on `side` during the
-- day, for fills of at least tradeflow.LOT_MIN lots (retail-size fills are not kept; they would multiply the table for nothing). An
-- iceberg is a LIMIT order that refills; we only see FILLS, with no broker code, so this can at most show "the same size kept trading at
-- the same price" - a proxy, never proof. Forward-only: started 2026-11-07, nothing before that can be rebuilt.
CREATE TABLE IF NOT EXISTS trade_lots_daily (
    session_date DATE NOT NULL,
    ticker       TEXT NOT NULL,
    side         CHAR(1) NOT NULL CHECK (side IN ('B', 'S')),
    price        NUMERIC NOT NULL,
    lots         NUMERIC NOT NULL,
    n            INTEGER NOT NULL,
    first_minute SMALLINT NOT NULL,
    last_minute  SMALLINT NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker, side, price, lots)
);

-- The trade tape (13 Nov 2026): the same stream trade by trade, for the live list on /running-trade. A RING plus a keeper: trades that are
-- not `big` live only tradeflow.TAPE_RING_MINUTES (pruned by the recorder), trades of at least tradeflow.TAPE_BIG_VALUE rupiah stay for
-- research. `id` is the arrival order (the page polls "after id"); `tn` is the exchange trade number, unique per session so a trade
-- the feed repeats after a reconnect is stored once. `at` is the exchange clock, `recv_at` when we stored it (the page's delay).
CREATE TABLE IF NOT EXISTS trade_tape (
    id           BIGSERIAL PRIMARY KEY,
    session_date DATE NOT NULL,
    tn           TEXT NOT NULL,
    ticker       TEXT NOT NULL,
    side         CHAR(1) NOT NULL CHECK (side IN ('B', 'S')),
    at           TIME NOT NULL,
    price        NUMERIC NOT NULL,
    lots         NUMERIC NOT NULL,
    value        NUMERIC NOT NULL,
    big          BOOLEAN NOT NULL DEFAULT false,
    recv_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (session_date, tn)
);
CREATE INDEX IF NOT EXISTS idx_trade_tape_big ON trade_tape (session_date, id) WHERE big;
CREATE INDEX IF NOT EXISTS idx_trade_tape_ticker ON trade_tape (ticker, id);

-- Research only (`vg research-patterns`, src/vg/pattern_research.py): every stock-day on which a home-screen badge (web/patterns.py)
-- WOULD have been drawn, over the whole price history. Rebuilt whole on every run; nothing reads it for signals. Labels are P-*, not tags.
-- Tag rows of the uptrend x accumulation-signs test (`vg research-uptrend`), rebuilt on every run. One row per variant, horizon (the
-- rights exclusion depends on it), day, stock and tag.
CREATE UNLOGGED TABLE IF NOT EXISTS uptrend_events (
    variant      TEXT NOT NULL,
    h            SMALLINT NOT NULL,
    session_date DATE NOT NULL,
    ticker       TEXT NOT NULL,
    tag          TEXT NOT NULL,
    PRIMARY KEY (variant, h, session_date, ticker, tag)
);

CREATE UNLOGGED TABLE IF NOT EXISTS pattern_events (
    session_date DATE NOT NULL,
    ticker       TEXT NOT NULL,
    tag          TEXT NOT NULL,
    PRIMARY KEY (session_date, ticker, tag)
);

-- Research only (`vg research-broker`, src/vg/broker_research.py): the PRE-REGISTERED broker test (CHECKPOINT.md, 8 Nov 2026). Every
-- liquid stock-day from 2023-01-02 with a B-* label (🏦 net buyer, 5-session BPI quintile). Rebuilt whole on every run; not tags.
CREATE UNLOGGED TABLE IF NOT EXISTS broker_test_events (
    session_date DATE NOT NULL,
    ticker       TEXT NOT NULL,
    tag          TEXT NOT NULL,
    PRIMARY KEY (session_date, ticker, tag)
);

-- The user's own watchlist, kept from the dashboard (/today). It starts EMPTY and is only ever filled by the user: nothing is added from
-- configuration. VG_WATCHLIST in .env is a different thing (which stocks the nightly collection pulls tick data for).
CREATE TABLE IF NOT EXISTS user_watchlist (
    ticker    TEXT PRIMARY KEY,
    added_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- COMPLETE per-broker table (feed all_data=true): every broker that traded the stock that day, so buy value = sell value for the day.
-- `broker_flows` keeps only the 20 biggest NET buyers (no sellers) and feeds the BROKER-* signals; this table feeds the broker stalker and
-- inventory pages only, and nothing computed from `broker_flows` reads it. Collected by `vg collect-broker-full`.
CREATE TABLE IF NOT EXISTS broker_flows_full (
    session_date  DATE NOT NULL,
    ticker        TEXT NOT NULL,
    broker_code   TEXT NOT NULL,
    side_flag     TEXT,                     -- 'D' | 'F' from the static foreign-broker list
    buy_val       NUMERIC,
    sell_val      NUMERIC,
    buy_vol       NUMERIC,
    sell_vol      NUMERIC,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, session_date, broker_code)
);
ALTER TABLE broker_flows_full ADD COLUMN IF NOT EXISTS raw_sha TEXT;   -- lineage: the archived response (raw_artifacts.sha256), 10 Nov 2026
CREATE INDEX IF NOT EXISTS broker_flows_full_broker ON broker_flows_full (broker_code, session_date);
CREATE INDEX IF NOT EXISTS broker_flows_full_day ON broker_flows_full (session_date);

-- Official HSC list (Kepemilikan Saham Terkonsentrasi Tinggi, IDX + KSEI, since 2 Apr 2026): one row per add / remove announcement,
-- so the list on ANY day can be rebuilt (no look-ahead). From the exchange's own page (`vg collect-hsc`, sources/hsc.py). A risk
-- marker on the dashboard only: no tag, signal or forward test reads it.
CREATE TABLE IF NOT EXISTS hsc_events (
    ticker        TEXT NOT NULL,
    action        TEXT NOT NULL CHECK (action IN ('ADD', 'REMOVE')),
    event_at      TIMESTAMP NOT NULL,       -- the exchange's date (WIB)
    description   TEXT,
    pdf_url       TEXT,
    source        TEXT NOT NULL,
    source_tier   SMALLINT NOT NULL,
    raw_sha       TEXT,                     -- the archived page it was read from
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, action, event_at)
);

-- Shareholders above 1% of every listed stock, monthly (KSEI data published by IDX on the "Data Kepemilikan Saham" page since
-- 3 Mar 2026; `vg collect-holders1pct`, src/vg/holders1pct.py). One row per line of the workbook; row_seq (order within the stock)
-- is the key because investor names are not guaranteed unique. controller = 'CONTROLLER' / 'AFFILIATE OF THE CONTROLLER' (from the
-- issuer's LBRE of the month before, in the file since Nov 2026), origin = 'L' / 'F' / NULL (special scrip account). Shares, not lots.
-- Shown on the stock page only; nothing in the engine reads it.
CREATE TABLE IF NOT EXISTS holders_1pct (
    month_end       DATE NOT NULL,
    ticker          TEXT NOT NULL,
    row_seq         INT NOT NULL,
    issuer          TEXT,
    investor        TEXT NOT NULL,
    classification  TEXT,
    controller      TEXT,
    origin          TEXT,
    nationality     TEXT,
    domicile        TEXT,
    scripless       BIGINT,
    scrip           BIGINT,
    total           BIGINT,
    pct             NUMERIC,
    source_url      TEXT,
    raw_sha         TEXT,
    source          TEXT NOT NULL,
    source_tier     SMALLINT NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (month_end, ticker, row_seq)
);
CREATE INDEX IF NOT EXISTS idx_holders_1pct_ticker ON holders_1pct (ticker, month_end DESC);


-- Feed REST calls actually sent, per WIB day, `vg` command and endpoint (src/vg/feedcalls.py). Retries count (the feed counts each request).
-- Written when a command ends; read by `vg feed-calls`. Measures the quota use that was only estimated before (decision due before 1 Dec 2026).
CREATE TABLE IF NOT EXISTS feed_call_log (
    day        DATE NOT NULL,
    command    TEXT NOT NULL,
    endpoint   TEXT NOT NULL,
    calls      INTEGER NOT NULL DEFAULT 0,
    failed     INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (day, command, endpoint)
);

-- ---------------------------------------------------------------------------
-- Company data from the arjum feed (src/vg/sources/arjum_company.py, src/vg/arjum_collect.py), added 26 Nov 2026.
-- Shown on the stock and movers pages only; nothing in the engine, the ruleset or outcomes2 reads these tables (OBSERVATION-CHECKLIST.md).
-- Every response is also kept raw (raw_artifacts); raw_sha points at the stored file.
-- ---------------------------------------------------------------------------

-- Whole-market snapshot (`vg collect-market-cap`, ~20 requests of 50 stocks): the feed's own market cap, listed shares and turnover ratio.
CREATE TABLE IF NOT EXISTS market_cap_daily (
    session_date    DATE NOT NULL,
    ticker          TEXT NOT NULL,
    name            TEXT,
    close           NUMERIC,
    listed_shares   NUMERIC,
    market_cap      NUMERIC,                -- rupiah
    turnover_ratio  NUMERIC,                -- the feed's fraction (0.000733 = 0.0733%)
    raw_sha         TEXT,
    source          TEXT NOT NULL,
    source_tier     SMALLINT NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker)
);
CREATE INDEX IF NOT EXISTS idx_market_cap_ticker ON market_cap_daily (ticker, session_date DESC);

-- Financial statements (`vg collect-financials`): one row per stock, statement type, period kind and period. `data` is the feed's nested
-- accounts exactly as received (the account names differ by sector: a bank's income statement is not a manufacturer's). quarter 0 = annual.
CREATE TABLE IF NOT EXISTS financial_statements (
    ticker          TEXT NOT NULL,
    report_type     TEXT NOT NULL,          -- INCOME_STATEMENT | BALANCE_SHEET | CASH_FLOW_REPORT
    period          TEXT NOT NULL,          -- quarterly | annually
    year            SMALLINT NOT NULL,
    quarter         SMALLINT NOT NULL DEFAULT 0,
    label           TEXT,                   -- 'Q1 2026'
    data            JSONB NOT NULL,
    feed_fetched_at TEXT,                   -- when the feed itself last refreshed the period (its string)
    raw_sha         TEXT,
    source          TEXT NOT NULL,
    source_tier     SMALLINT NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_type, period, year, quarter)
);

-- Directors' and commissioners' transactions (`vg collect-insiders`). The feed gives no id: row_hash = same stock, day, person, action,
-- size and price. Numbers are parsed from the feed's strings; percentages keep the feed's unit.
CREATE TABLE IF NOT EXISTS insider_trades (
    ticker              TEXT NOT NULL,
    trade_date          DATE NOT NULL,
    name                TEXT NOT NULL,
    action_type         TEXT,               -- buy | sell | cross (the feed's words)
    nationality         TEXT,
    previous_value      NUMERIC,            -- shares
    previous_percentage NUMERIC,
    current_value       NUMERIC,
    current_percentage  NUMERIC,
    changes_value       NUMERIC,
    changes_percentage  NUMERIC,
    price               NUMERIC,
    broker_code         TEXT,
    badges              TEXT[] NOT NULL DEFAULT '{}',
    row_hash            TEXT NOT NULL,
    raw_sha             TEXT,
    source              TEXT NOT NULL,
    source_tier         SMALLINT NOT NULL,
    fetched_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, row_hash)
);
CREATE INDEX IF NOT EXISTS idx_insider_trades_ticker_date ON insider_trades (ticker, trade_date DESC);

-- How far each stock's insider pages have been read (pages come newest first, 15 rows each; the first request learns `total`).
CREATE TABLE IF NOT EXISTS insider_fetch_state (
    ticker          TEXT PRIMARY KEY,
    total           INTEGER,
    total_pages     INTEGER,
    pages_done      INTEGER NOT NULL DEFAULT 0,
    complete        BOOLEAN NOT NULL DEFAULT false,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The feed's own daily rankings (`vg collect-movers`, after the close): top gainers/losers by change, and the top lists by value, lots
-- and frequency. A snapshot of the feed's answer for that day, not recomputed here.
CREATE TABLE IF NOT EXISTS feed_movers_daily (
    session_date    DATE NOT NULL,
    category        TEXT NOT NULL,          -- chg | value | lot | freq
    list_name       TEXT NOT NULL,          -- gainers | losers | the feed's key for the other categories
    rank            SMALLINT NOT NULL,
    ticker          TEXT NOT NULL,
    last_price      NUMERIC,
    change          NUMERIC,
    change_pct      NUMERIC,
    freq            NUMERIC,
    lot             NUMERIC,
    value           NUMERIC,
    market_status   TEXT,
    raw_sha         TEXT,
    source          TEXT NOT NULL,
    source_tier     SMALLINT NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, category, list_name, rank)
);

-- The codes on the feed's screener list for a day (`vg collect-screener`). Only code and name: the feed's buckets, summaries and
-- 'potential' are its own untested claims, worded as advice, and stay only in the raw archive.
CREATE TABLE IF NOT EXISTS feed_screener_daily (
    session_date    DATE NOT NULL,
    ticker          TEXT NOT NULL,
    name            TEXT,
    raw_sha         TEXT,
    source          TEXT NOT NULL,
    source_tier     SMALLINT NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_date, ticker)
);

-- Statement requests the feed answered with nothing (HTTP 404/422 or an empty list): remembered so the stock is not asked again on every run
-- (26 Nov 2026: 15 stocks, among them WIKA and WSKT, have no statements in the feed and would have cost 3 requests each per run). Asked again
-- once the marker is older than arjum_collect.NO_DATA_RETRY_DAYS, because a new listing gets its first statements later.
CREATE TABLE IF NOT EXISTS financial_no_data (
    ticker       TEXT NOT NULL,
    report_type  TEXT NOT NULL,
    period       TEXT NOT NULL,
    checked_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    detail       TEXT,
    PRIMARY KEY (ticker, report_type, period)
);
