-- Indexes built with CREATE INDEX CONCURRENTLY (writes to the table go on while it builds). `vg init-db` runs this file after
-- db/schema.sql, ONE statement at a time in autocommit (CONCURRENTLY cannot run inside a transaction); vg.db.run_concurrent_indexes.
-- An interrupted build leaves an INVALID index that IF NOT EXISTS would skip for ever: the runner drops such an index and builds it again.
-- One statement per entry, each ending with a semicolon. Only CREATE INDEX CONCURRENTLY IF NOT EXISTS belongs here.

-- signal_log by ticker (stock page history, /api/chart pattern strip): its primary key leads with session_date, so a per-ticker read was a
-- parallel scan of 2.46M rows, ~370 ms per stock chart (audit stage 3, 21 Nov 2026).
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_signal_log_ticker_date ON signal_log (ticker, session_date);
