"""Plain-English glossary: the single source of truth for every term the dashboard shows.

RENCANA-ROMBAK-UI-v3 §2/§4. The dashboard was written for its author and used research jargon (span, edge H5, uHit,
CR3 …) with no explanation. Every column header, quadrant, status and pattern (tag) is defined HERE, once, and the
templates only reference keys (`{{ term('cr3', 'CR3') }}`), so a new term cannot reach the screen unexplained — a test
fails when a template uses a key that is missing here or when the engine emits a tag that has no entry in `TAGS`.

Writing rules: ordinary words first, the original term second; one honest caveat where it matters; never a buy/sell
instruction. Thresholds quoted in `TAGS[...].rule` mirror the constants in `engine/__init__.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .status import MIN_SIGNAL_DAYS, MIN_SIGNALS


@dataclass(frozen=True)
class Term:
    key: str
    name: str          # plain name shown in the popover title
    short: str         # 1–2 sentences, plain
    group: str
    how: str = ""      # how it is computed, one line
    caveat: str = ""   # what it does NOT tell you


@dataclass(frozen=True)
class TagInfo:
    tag: str
    name: str          # plain-language name
    what: str          # one sentence: what the pattern says
    rule: str          # the exact trigger, in words
    family: str
    caveat: str = ""


GROUPS = (
    ("reading", "Reading the stock lists"),
    ("quadrant", "Quadrants: price direction and foreign flow"),
    ("concepts", "Core concepts"),
    ("report", "Track record (forward test)"),
    ("data", "Data health"),
    ("risk", "Price zones and risk"),
    ("research", "Is the edge real?"),
    ("technical", "Technical readings"),
)

# Engine quadrant value (database, Indonesian) -> glossary key + English display word.
QUADRANTS = {
    "AKUMULASI": ("q_accumulation", "Accumulation"),
    "MARKUP": ("q_markup", "Markup"),
    "DISTRIBUSI": ("q_distribution", "Distribution"),
    "MARKDOWN": ("q_markdown", "Markdown"),
    "NETRAL": ("q_neutral", "Neutral"),
}

# Every quadrant label reads foreign flow only (owner, 6 Dec 2026: "Accumulation" was read as accumulation by non-retail investors).
_FOREIGN_ONLY = ("Foreign investors only (IDX data by domicile). Who was on the other side, domestic retail or local institutions, is under "
                 "Broker flow on the stock page.")

_T = [
    # ---- reading the stock lists ---------------------------------------------------------------------------
    Term("change_today", "Change today", "How much the closing price moved today compared with yesterday's close.", "reading",
         how="(today's close / yesterday's close) − 1"),
    Term("foreign_today", "Foreign flow today", "Foreign investors' buying minus their selling in this stock today. "
         "Positive means foreigners bought more than they sold.", "reading",
         how="(foreign buy volume − foreign sell volume) × the day's average price, from IDX's stock summary.",
         caveat="Based on the investor's domicile as reported by IDX. It is not a per-broker figure, so it can differ from the "
                "broker-based 'foreign' number."),
    Term("foreign_1w", "Foreign flow, 1 week", "Net foreign flow summed over the five trading days before the session shown; that "
         "session itself is not included (it is 'Foreign flow today'). Shows whether foreigners had been moving in or out over the "
         "week leading up to it.", "reading",
         how="Sum of daily net foreign flow over the 5 trading days before the session (the engine's nff_w1 = days 1-5 back; "
             "day 0, the session itself, is not added)."),
    Term("broker_net", "Foreign broker net", "Net buying by the brokers classed as foreign in this stock today, from per-broker trade data.",
         "reading", how="Sum of net buying across brokers classified as foreign.",
         caveat="This older measure only adds up net buyers, so it can miss the true figure. For a figure that is guaranteed "
                "correct see 'certain bounds' on the stock page."),
    Term("cr3", "Top-3 broker share (CR3)", "The share of net buying taken by the three biggest buying brokers. "
         "The higher it is, the more concentrated the buying is in a few brokers.", "reading",
         how="Net buying of the top 3 brokers ÷ total net buying of all buying brokers.",
         caveat="High concentration does not by itself mean a 'big player' is involved; thinly traded stocks are often dominated by few brokers."),
    Term("consistency", "Consistent days (out of 10)", "Out of the last 10 trading days, how many had net foreign buying. "
         "The more days point the same way, the less likely it is a one-day accident.", "reading",
         how="Count of days with positive net foreign flow in the last 10 days."),
    Term("ksei", "Foreign ownership trend (KSEI)", "Direction of the foreign ownership share over the last three months according to KSEI "
         "data (↑ up, ↓ down, → flat).", "reading",
         how="Change in the foreign percentage of the scripless base, latest month vs three months earlier.",
         caveat="KSEI data is monthly and late, so it is a cross-check, not a daily signal."),
    Term("pattern", "Pattern", "A feature detected in today's data by a fixed rule (for example, foreigners buying while the price falls). "
         "Every pattern has its own track record on the Track record page.", "reading",
         caveat="A pattern describes data. It is not an instruction to trade."),
    Term("quadrant", "Quadrant", "A one-word summary of two things: the 5-day price direction and the net flow of foreign investors over "
         "the week before the session. Only foreign investors count: domestic retail and local institutions are not part of the label.",
         "quadrant",
         how="Price up/down/flat uses a ±2% band over 5 days. Foreign flow is the sign of the net foreign flow of the 5 sessions before the "
             "session shown (IDX data by investor domicile: foreign institutions and foreign individuals together; the session itself is "
             "shown apart as 'Foreign flow today').",
         caveat="When foreigners are net buyers, domestic investors as a whole were net sellers by the same amount, but the label cannot "
                "say whether they were retail or local institutions. That split, by broker house rather than end client, is under Broker "
                "flow on the stock page."),
    # ---- quadrants ---------------------------------------------------------------------------------------------
    Term("q_accumulation", "Accumulation", "Price is down or flat, yet foreign investors were net buyers over the week: foreigners took in "
         "the shares that domestic investors (retail, local institutions or both) sold.", "quadrant",
         caveat="Foreign investors only: it does not mean institutions in general were buying. Only a description of two numbers; the "
                "price can keep falling."),
    Term("q_markup", "Markup", "Price is up and foreign investors were net buyers over the week: the rise is accompanied by foreign buying.",
         "quadrant", caveat=_FOREIGN_ONLY),
    Term("q_distribution", "Distribution", "Price is up, but foreign investors were net sellers over the week: foreigners sold into the rise, "
         "and domestic investors (retail, local institutions or both) bought what they sold.", "quadrant",
         caveat="Foreign investors only. Only a description of two numbers, not a forecast of a decline."),
    Term("q_markdown", "Markdown", "Price is down or flat and foreign investors were net sellers over the week.", "quadrant", caveat=_FOREIGN_ONLY),
    Term("q_neutral", "Neutral", "Not in any of the four quadrants above (for example, zero net foreign flow).", "quadrant"),
    # ---- concepts -----------------------------------------------------------------------------------------------
    Term("net_flow", "Net buying / net selling", "Net buying means total purchases exceeded total sales over the period; net selling is the "
         "reverse. It describes flow, not a recommendation.", "concepts"),
    Term("liquid", "Liquid stock", "A stock that traded more than Rp5 billion on the day. It is easier to buy and sell without moving the "
         "price, so its numbers are more reliable.", "concepts",
         caveat="Every \"liquid\" filter on the site uses this line (engine.LIQUID_VALUE_IDR). A few pages also use a different floor, and "
                "each names it next to its list: Sector rotation averages Rp5 billion over 20 sessions; Foreign and Retail flow need at least "
                "Rp1 billion a session on average. The research pages use their own pre-registered universe."),
    Term("float", "Free float", "The part of a company's shares that the public can actually trade, excluding controlling holders.", "concepts"),
    Term("broker", "Broker", "A securities firm that executes trades. Per-broker data shows who bought or sold the most, but one broker "
         "serves many clients, so it is not the identity of a single party.", "concepts"),
    Term("certain_bounds", "Certain bounds", "The sell side we cannot see in full is represented by a range that is guaranteed to contain the "
         "truth, rather than a single guess. Example: 'between −6.3% and −0.1% of traded value' means the real value is somewhere in that range.",
         "concepts", how="Per broker: the visible side is exact; the hidden side is bounded between 0 and the smallest visible value."),
    Term("group_flow", "Net flow by group", "Brokers split into three groups (foreign houses, domestic retail brokers, all others) and each group's net "
         "buying or selling shown per day as a range that is guaranteed to contain the truth. The three groups always add up to zero.", "concepts",
         how="Foreign and retail groups use the certain bounds of their listed brokers; 'all others' is minus the sum of the other two.",
         caveat="Groups come from the broker's code, not from who its client is: one broker serves many kinds of clients, so 'retail' and "
                "'institution' are estimates. 'All others' mixes local institutions, bank-backed houses and small brokers."),
    Term("roundtrip", "Round-trip trading", "Value that the same broker both bought and sold on the day. Shown as a share of the day's traded value, "
         "as a floor: at least this much.", "concepts",
         how="For each broker whose buy and sell are both visible: the smaller of the two, summed over brokers.",
         caveat="It counts a broker's own clients trading against each other as well as market-making or intraday trading, and the data cannot "
                "tell which, so a high value is not proof of a market maker."),
    Term("bpi", "Bandar Power Index", "How much more concentrated the buying is than the selling. The share of the day's traded value bought by the "
         "three biggest buyers, minus the share sold by the three biggest sellers, in percentage points.", "concepts",
         how="top-3 buyers' bought value / traded value, minus top-3 sellers' sold value / traded value. The top-5 version works the same way.",
         caveat="Positive means a few brokers did the buying while the selling was spread out. It is not proof that one party is accumulating, "
                "least of all when the same brokers appear on both sides (see shared top-3 brokers). It is measured on broker codes, not clients, "
                "and it has not been forward-tested yet."),
    Term("topbuyer", "Biggest buyer's share", "The share of the day's traded value bought by the single biggest buyer (gross, not net). "
         "Above 50% is marked 'over half'.", "concepts",
         how="the biggest buyer's bought value / the day's traded value, on the latest broker session.",
         caveat="Thinly traded stocks and crossing days often put more than half of the value with one broker code, and a broker code is many "
                "clients, not one party. When the same house is also a big seller, part of its buying may be crossing. Not tested as a signal."),
    Term("overlap3", "Shared top-3 brokers", "How many of the three biggest buyers are also among the three biggest sellers that day, from 0 to 3.", "concepts",
         caveat="Two or more usually means the same houses are on both sides (crossing, market making, or a broker serving buyers and sellers alike), "
                "which makes a high concentration much less informative. That is what the 'concentrated buying, but the same houses also sell' pattern flags."),
    Term("aggressor", "Aggressor ratio (HAKA / HAKI)", "Of the volume where the aggressor is known, the share where the buyer lifted the offer (HAKA) "
         "instead of the seller hitting the bid (HAKI). 50% is balanced.", "concepts",
         how="HAKA volume / (HAKA + HAKI) on the regular board; the ratio shown beside it is HAKA / HAKI.",
         caveat="It needs tick-by-tick order flow, which is collected only for the watchlist, so most stocks show N/A. Negotiated trades are left out "
                "because they have no spread to cross."),
    Term("retail_div", "Retail vs foreign institutions", "Whether the retail brokers and the foreign institutional brokers were net buyers or net sellers "
         "that day, each as a range that is guaranteed to contain the truth.", "concepts",
         how="Net of the listed retail broker codes and of the foreign institutional broker codes, from the certain bounds. A state is given only when "
             "the whole range of both sits on one side of zero.",
         caveat="Retail and institution come from the broker's code, not from its clients, so both are estimates (only a handful of codes count as retail). "
                "'Not settled by the data' is the usual answer, because the broker table hides part of the sell side."),
    Term("gross", "Gross buy / gross sell", "A broker's total bought (or sold) value for the day, without netting the two.", "concepts"),
    Term("ihsg", "IHSG (Jakarta Composite Index)", "The overall index of the Indonesian stock market.", "concepts"),
    # ---- track record ---------------------------------------------------------------------------------------------
    Term("forward_test", "Forward test", "Patterns are recorded as they appear and their results measured days later, with no rule changes. "
         "It is the most honest evidence because it cannot be polished after the outcome is known.", "report"),
    Term("in_sample", "Full history (in-sample)", "Pattern results over all past data. Tends to be too optimistic because rules were chosen while "
         "looking at that data, so it is context only and never used to judge a pass.", "report"),
    Term("n", "Number of occurrences (n)", "How many times the pattern has appeared. The fewer, the more likely the result is luck.", "report",
         caveat="Occurrences on the same day are related, so the number of truly independent observations is smaller than n."),
    Term("signal_days", "Signal days", "How many different sessions the pattern appeared on. Signals on the same day move together, so a "
         f"pattern needs at least {MIN_SIGNAL_DAYS} of them (and {MIN_SIGNALS} signals) before it is judged.", "report",
         how="FORWARD-REGISTER.md §5: below either minimum the result is Inconclusive."),
    Term("span", "Time span", "Calendar days between the pattern's first and last occurrence. Context only: the minimum that counts is "
         "signal days.", "report"),
    Term("edge", "Edge", "The average result of stocks that triggered the pattern minus the average result of all stocks on the same days. "
         "Positive means the pattern did better than the average stock.", "report",
         caveat="Not yet reduced by trading costs; see 'edge after costs'."),
    Term("edge_h1", "Edge after 1 day", "Edge measured 1 trading day after the pattern appeared.", "report"),
    Term("edge_h5", "Edge after 5 days", "Edge measured 5 trading days after the pattern appeared. This is the number that decides pass or fail.",
         "report"),
    Term("edge_trend", "Monthly trend of the 5-day edge",
         "One dot per calendar month: how far the pattern's 5-day edge sat above or below the market that month. Above the dashed line means it beat "
         "the market in that month. Every line in a table uses the same scale, so you can compare them.",
         "report",
         how="The same edge as the 5-day column (pattern return minus the market return on the same day), averaged within each month. "
             "Only occurrences whose 5-day result is known are counted, so the newest month is usually thin.",
         caveat="A hollow dot is a month with fewer than 30 occurrences: it is shown but never joined by a line, because a thin month can look "
                "like a trend by luck. A wiggle from month to month is normal noise; it is not a reason to trust or distrust a pattern."),
    Term("edge_h10", "Edge after 10 days", "Edge measured 10 trading days after the pattern appeared.", "report"),
    Term("hit", "Hit rate", "The percentage of occurrences that ended higher after 5 days.", "report"),
    Term("uhit", "Market hit rate", "The percentage of all stocks that ended higher after 5 days over the same period. The yardstick for the hit rate.",
         "report"),
    Term("n_liquid", "Occurrences in liquid stocks", "How many times the pattern appeared in stocks trading more than Rp5 billion a day.", "report"),
    Term("edge_h5_liquid", "Edge after 5 days, liquid stocks", "5-day edge using only liquid stocks, compared with the average liquid stock.",
         "report", caveat="The yardstick differs from the all-stock 5-day edge, so the two columns cannot be compared directly."),
    Term("edge_after_cost", "Edge after costs", "5-day edge minus the round-trip trading cost of about 1.7% (commission, tax, bid-ask spread). "
         "The site's screen marks a pattern Above cost only if this stays positive.", "report"),
    Term("status_pass", "Above cost (screen)", f"Enough data (n ≥ {MIN_SIGNALS} on at least {MIN_SIGNAL_DAYS} signal days) and an average edge "
         "that stays positive after costs. Shown in green only from the first forward evaluation on (FORWARD-REGISTER.md §5: no claim before it).", "report",
         caveat="A screen on this site, not the forward register's verdict: the register uses a matched benchmark, a block bootstrap and a "
                "correction for testing 17 patterns, worked out once at the first forward evaluation, and its classes are Supported, Promising, "
                "No robust evidence and Inconclusive."),
    Term("status_fail", "Below cost (screen)", "Enough data to judge, but the average edge after costs is not positive. Shown just as prominently "
         "as Above cost. A screen, not the register's verdict.", "report"),
    Term("status_probation", "Inconclusive", f"Fewer than {MIN_SIGNALS} signals or fewer than {MIN_SIGNAL_DAYS} signal days, so the screen gives "
         "no reading either way. Neutral; not a proven signal.", "report", how="FORWARD-REGISTER.md §5 and §6 use the same word for a sample "
         "below the minimum."),
    Term("small_n", "Small n", f"Fewer than {MIN_SIGNALS} occurrences, too few to judge. A good-looking number from a sample this small is easy luck, "
         "so these patterns are sorted to the bottom.", "report"),
    Term("cost", "Trading cost", "Buy and sell commission, tax and the bid-ask spread. About 1.7% round trip is assumed when judging patterns.", "report"),
    # ---- data health ----------------------------------------------------------------------------------------------
    Term("eod", "EOD (end of day)", "The closing data of a trading day. 'EOD 3 Nov' means data up to the close of 3 Nov has been collected.", "data"),
    Term("data_price", "Price data", "How many stocks have a price for the day, compared with the normal count (about 960).", "data"),
    Term("data_broker", "Broker data", "How many stocks have per-broker trade data. Coverage is deliberately narrower (about 200 liquid stocks) "
         "than price data.", "data", caveat="Not a fault as long as it is at least 150 stocks."),
    Term("data_ksei", "KSEI data", "Monthly ownership data from KSEI. It is more than a month behind because it is published monthly.", "data"),
    Term("normal", "Normal count", "The median of the previous 60 trading days, used as the yardstick for healthy data.", "data"),
    Term("partial", "Partial", "The day's data is 50–90% of normal: some of it is missing.", "data"),
    Term("gap", "Gap", "The day's data is under 50% of normal: most of it is missing, so calculations for that day cannot be trusted.", "data"),
    # ---- risk plan -----------------------------------------------------------------------------------------------
    Term("excursion", "Worst dip and best run", "For each past day, how far the price went down (worst dip) and up (best run) from that day's close during the "
         "next 5 or 10 sessions, whatever happened in between. The page lists the levels the price reached in a given share of those windows.", "risk",
         how="Lowest low and highest high of the next 5 or 10 bars divided by the close, minus 1; the level is the share-quantile of these numbers for this stock only, "
             "over its last 750 sessions, applied to the latest close and rounded to the IDX tick.",
         caveat="A description of this stock's past, not a forecast. Windows overlap, so independent windows are about the count divided by the horizon. "
                "Not tested as a trading rule."),
    Term("broker_cost", "Biggest buyers' average price", "The value-weighted average price paid by the five largest gross buyers each day, over the last 5 or 10 sessions.",
         "risk", how="Sum of their bought value divided by the shares they bought (split-adjusted), from the stored top-25 buyer ladders.",
         caveat="Only the top 25 buyers per day are stored, so it is a lower bound of what everyone paid; negotiated trades can distort a day."),
    Term("reg_vwap", "Regular-board VWAP", "The average price of the day's trades weighted by size, over the last 5 or 10 sessions, with negotiated trades taken out.",
         "risk", how="(traded value - negotiated value) / (traded shares - negotiated shares), split-adjusted.",
         caveat="Empty when too few of the sessions have regular-board numbers."),
    Term("atr", "ATR (average daily range)", "How far the price typically moves in a day, averaged over 14 days. More volatile stocks have a larger ATR.",
         "risk", how="14-day average of the true range: the largest of (high − low) and the gap from yesterday's close.",
         caveat="Empty when a split or reverse split distorts the recent range."),
    # ---- technical readings (/stock "Technical × transactions", vg.technical; descriptive, Not tested) ------------------------
    Term("sma", "SMA (simple moving average)", "The average close of the last 20, 50 or 200 traded sessions. The page shows how far the "
         "latest close is above or below each average, and how much the 50-session average changed over 10 sessions.", "technical",
         how="Mean of the split-adjusted closes; sessions without trades are skipped, so 50 sessions means 50 traded sessions.",
         caveat="A description of past prices. Whether the close's position against an average says anything about the next days is Not tested here."),
    Term("rsi", "RSI 14 (relative strength index)", "A 0-100 measure of how large the recent up-days were against the recent down-days. "
         "70 or above is conventionally called the high range and 30 or below the low range.", "technical",
         how="Wilder's method: average gain and average loss of 14 sessions, smoothed as (previous × 13 + today) / 14; RSI = 100 − 100 / (1 + gain / loss).",
         caveat="The 70 / 30 bands are a convention, not a measured threshold on IDX data. Not tested here as a signal."),
    Term("macd", "MACD 12/26/9", "The gap between a 12-session and a 26-session exponential average of the close, and a 9-session average of "
         "that gap (the signal line). The histogram is the MACD minus its signal line.", "technical",
         how="Exponential averages seeded with a simple average, smoothing 2 / (n + 1); in rupiah, so it scales with the price.",
         caveat="Follows the price with a delay by construction. Not tested here as a signal."),
    Term("bollinger", "Bollinger bands 20/2", "A band of two standard deviations around the 20-session average close. The page shows where the "
         "close sits inside the band and whether the band is unusually narrow against the last 120 sessions.", "technical",
         how="Middle = SMA 20; upper and lower = middle ± 2 × the population standard deviation of the same 20 closes; width = (upper − lower) / middle.",
         caveat="A narrow band describes a quiet period; it does not say in which direction the price moves next. Not tested here."),
    Term("volume_ratio", "Volume against its average", "Today's traded shares divided by the average of the 20 sessions before today; 1.00× is an "
         "ordinary day. On-balance volume adds the day's volume on up-days and subtracts it on down-days.", "technical",
         how="Split-adjusted share volume; today is not part of its own average. Above 1.5× is called high and below 0.5× low on the page.",
         caveat="Volume counts all boards, including negotiated trades, which can make a single day look large."),
    Term("mech_stop", "Mechanical stop level", "Reference price minus 2 × ATR, rounded to the IDX tick size. A calculation from volatility, "
         "not a price prediction and not a guarantee.", "risk",
         caveat="Price can gap through this level, and a stop that is too close is often hit by ordinary movement."),
    Term("r_target", "Risk-multiple target (R)", "1R, 2R and 3R mean a gain of 1, 2 or 3 times the distance between the reference price and "
         "the stop level.", "risk", caveat="Targets are arithmetic only, not a forecast of where the price will go."),
    Term("position_size", "Position size (lots)", "The number of lots such that, if the stop level is hit, the loss does not exceed the share of "
         "capital you chose. 1 lot = 100 shares.", "risk",
         how="lots = (capital × risk%) ÷ ((price − stop + fee per share) × 100)"),
    Term("hold_10", "Hold 10 days", "Buying at the reference price and simply selling 10 trading days later, with no stop and no target. "
         "It is the yardstick the stop-and-target rule has to beat.", "risk",
         how="(close 10 trading days later ÷ reference price) − 1 − trading costs"),
    Term("stop_hit", "Stopped out", "The share of trades where price touched the stop level within 10 trading days. A gap down through the stop exits "
         "at the open, which is worse than planned.", "risk"),
    Term("target_hit", "Target reached", "The share of trades where price reached the target within 10 trading days before touching the stop. "
         "If both fall inside one day's range, the test assumes the stop was hit first.", "risk"),
    Term("time_exit", "Time exit", "Neither the stop nor the target was touched in 10 trading days, so the trade is closed at that day's close.", "risk"),
    Term("mae", "Worst dip (MAE)", "How far the price went against a trade before it closed, in units of R (R = the distance from the entry down to the stop). "
         "-1R means it reached the stop level; beyond -1R means a gap took it through the stop.", "risk",
         how="(lowest price before the exit - entry) / (entry - stop), averaged over the trades of one exit kind",
         caveat="Measured up to the bar before the exit plus the exit fill: a daily candle does not say whether its low or its high came first."),
    Term("mfe", "Best run (MFE)", "How far the price went in the trade's favour before it closed, in units of R. +2R means it got as far as the 2R target.", "risk",
         how="(highest price before the exit - entry) / (entry - stop), averaged over the trades of one exit kind",
         caveat="Same measuring limit as the worst dip."),
    Term("risk_parity", "Risk parity", "Sizing so that every trade risks the same share of the book: a trade with a stop twice as far away gets half the money. "
         "Without it a wide-stop trade moves the book more than a narrow-stop one for the same percentage result.", "risk",
         how="weight = 1 / (stop distance as a share of the entry price); the cohort result is the weighted average of its trades",
         caveat="Ignores position limits and whether the orders could be filled; results are booked only when each holding period ends."),
    Term("ambiguous_bar", "Ambiguous day", "A day whose high-to-low range contained both the stop and the target. A daily candle cannot say which came first, so the test "
         "replays those trades twice: stop first (the cautious case) and target first (the generous case).", "risk",
         caveat="If both cases give the same sign, the order does not matter for the conclusion."),
    Term("avg_net", "Average result after costs", "The average return of all the trades in the test after subtracting the round-trip trading cost "
         "(about 1.7%). Below zero means the typical trade lost money.", "risk"),
    Term("win_rate", "Winning trades", "The share of trades that ended above the reference price after costs.", "risk"),
    Term("ci95", "95% interval", "The range the true edge most likely lies in, given the data. If the whole range is above zero the edge is probably real; "
         "if it includes zero the data cannot tell it apart from luck.", "research",
         how="Resamples whole blocks of 5 trading days 2,000 times and takes the middle 95% of the results.",
         caveat="Wide intervals mean little data, not a weak pattern."),
    Term("eff_blocks", "Independent observations", "Signals on the same day, and 5-day returns on neighbouring days, move together, so 1,000 signals are not 1,000 pieces of evidence. "
         "This is roughly how many independent observations they amount to.", "research",
         how="Days that had at least one signal ÷ 5.", caveat="A rule of thumb, not an estimate. The two-way interval (by stock and time) is what accounts for the same stocks being flagged repeatedly."),
    Term("neutral_edge", "Size- and liquidity-matched edge", "The edge when each flagged stock is compared with stocks of the same size and the same liquidity on the same day, "
         "instead of with the whole market. It removes the effect of simply flagging small, jumpy stocks.", "research",
         caveat="Beta is not removed. Sector and past-return (momentum) are corrected in the separate sector + momentum adjusted column, as an additive correction rather than a joint regression."),
    Term("net_edge", "Edge after modelled costs", "The matched edge minus a cost estimated for each signal: commission, the tick-size spread, and market impact that grows when the stock "
         "is thin or volatile (assuming an order of Rp100 million).", "research",
         caveat="The impact term is an assumption, not a measurement."),
    Term("fdr_q", "False-discovery q-value", "Testing 26 patterns means a few will look good by pure luck. The q-value corrects for that: a pattern is only taken seriously if its q-value is "
         "below 0.10.", "research", how="Benjamini-Hochberg adjustment of the one-sided p-values across all patterns tested."),
    Term("folds_pos", "Folds with a positive edge", "The data is cut into half-year periods. This is the share of those periods in which the pattern's edge after costs was positive. "
         "A real edge should not depend on one good period.", "research",
         how="The last 10 trading days of each period are dropped so neighbouring periods do not share return windows."),
    Term("regime", "Market regime", "Whether the market was rising, falling or flat over the previous 60 trading days (the Composite index moving more than 3% up or down). "
         "A pattern that only works in one regime is a bet on that regime.", "research"),
    Term("rotation", "Relative rotation (RS-Ratio and RS-Momentum)",
         "Where a sector or stock stands against its benchmark. RS-Ratio says whether it is stronger (above 100) or weaker (below 100) than its own recent norm "
         "against the benchmark; RS-Momentum says whether that strength is rising (above 100) or fading (below 100).", "concepts",
         how="Relative strength = adjusted close / benchmark close. RS-Ratio = 100 x it / its moving average over the first window; RS-Momentum = 100 x RS-Ratio / "
             "its moving average over the second window. The tail shows the last few bars; quadrants are the side of 100 on each axis.",
         caveat="An approximation of the well-known relative rotation graph, not its proprietary formula, and a description of the past: it is not a forecast and "
                "has not been forward-tested. Stocks with thin trading are left out because their prices jump."),
    Term("ref_price", "Reference price", "The latest closing price, used as the calculation point. Not the price you will get when you trade.", "risk"),
]

TERMS: dict[str, Term] = {t.key: t for t in _T}

TAG_FAMILIES = {
    "flow": "Foreign flow and price",
    "ownership": "Ownership (KSEI and filings)",
    "broker": "Broker activity",
    "trades": "Trade patterns",
}

_TAGS = [
    TagInfo("AKUM-ASING", "Foreigners buying into weakness",
            "Price is flat or falling, yet foreigners keep buying on balance.",
            "5-day price flat/down; net foreign flow positive this week and last week; at least 6 of the last 10 days net foreign buying.", "flow"),
    TagInfo("DISTRIBUSI-ASING", "Foreigners selling into strength",
            "Price is rising, yet foreigners are net sellers and rarely buy.",
            "5-day price up more than 2%; 1-week net foreign flow negative; at most 3 of the last 10 days net foreign buying.", "flow"),
    TagInfo("MARKUP", "Price up with foreign buying", "Price is rising and foreigners were net buyers over the week.",
            "5-day price up more than 2% and 1-week net foreign flow positive.", "flow"),
    TagInfo("MARKDOWN", "Price down with foreign selling", "Price is falling and foreigners were net sellers over the week.",
            "5-day price down more than 2% and 1-week net foreign flow negative.", "flow"),
    TagInfo("KSEI-KONFIRM", "KSEI data agrees with foreign flow",
            "The monthly foreign ownership trend (KSEI) points the same way as the daily foreign flow that triggered the pattern.",
            "Appears with AKUM-ASING when the 3-month KSEI foreign share is rising, or with DISTRIBUSI-ASING when it is falling.", "ownership",
            "Old version; see KSEI2-KONFIRM. Retired from the verdict pages on 21 Nov 2026 (still recorded): it could use a KSEI monthly file before it was published."),
    TagInfo("KSEI-DIVERGEN", "KSEI data contradicts foreign flow",
            "The monthly foreign ownership trend (KSEI) points the opposite way from the daily foreign flow: worth caution.",
            "Appears with AKUM-ASING when the 3-month KSEI foreign share is falling, or with DISTRIBUSI-ASING when it is rising.", "ownership",
            "Old version; see KSEI2-DIVERGEN. Retired from the verdict pages on 21 Nov 2026 (still recorded): it could use a KSEI monthly file before it was published."),
    TagInfo("KSEI-INST-AKUM", "Local institutions raising their share", "The local institutional share rose over three months (KSEI data).",
            "Local institutional share up by more than 0.5 percentage points in 3 months.", "ownership",
            "Monthly and late data. Old version: the share is of the shares registered at KSEI, so it jumps when old paper shares "
            "are deposited (no trading involved), and it could use a month before it was published. See KSEI2-INST-AKUM. "
            "Retired from the verdict pages on 21 Nov 2026 (still recorded)."),
    TagInfo("KSEI-RITEL-EXIT", "Local retail holders shrinking", "The local individual investor share fell over three months (KSEI data).",
            "Local individual share down by more than 0.5 percentage points in 3 months.", "ownership",
            "Monthly and late data. Old version: can fire when old shares are deposited at KSEI, with no selling. See KSEI2-RITEL-EXIT."
            " Retired from the verdict pages on 21 Nov 2026 (still recorded): it could use a KSEI monthly file before it was published."),
    TagInfo("KSEI2-INST-AKUM", "Local institutions raising their share (checked)",
            "Same as the old version, but only from monthly files that were already published, and never across a month when a "
            "block of old shares was newly deposited at KSEI (which moves every percentage without any trading).",
            "Local institutional share up by more than 0.5 percentage points in 3 months; no month in the window with the "
            "KSEI-registered share of all shares moving 5 points or more.", "ownership", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("KSEI2-RITEL-EXIT", "Local retail holders shrinking (checked)",
            "Same as the old version, but only from published files and never across a block deposit at KSEI.",
            "Local individual share down by more than 0.5 percentage points in 3 months; no 5-point jump in the KSEI-registered share.",
            "ownership", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("KSEI2-KONFIRM", "KSEI data agrees with foreign flow (checked)",
            "Like the old KSEI agreement check, on the checked KSEI trend (published files only, no block deposits).",
            "With AKUM-ASING when the checked 3-month KSEI foreign share is rising, or with DISTRIBUSI-ASING when it is falling.",
            "ownership", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("KSEI2-DIVERGEN", "KSEI data contradicts foreign flow (checked)",
            "Like the old KSEI contradiction check, on the checked KSEI trend.",
            "With AKUM-ASING when the checked 3-month KSEI foreign share is falling, or with DISTRIBUSI-ASING when it is rising.",
            "ownership", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("FLOAT-ASING-PADAT", "Foreigners taking a big slice of the listed shares",
            "A week of net foreign buying equals a meaningful part of the stock's listed shares.",
            "5-day net foreign flow at least 1% of the 'tradable shares' figure from IDX.", "ownership",
            "Rare; small sample. Despite the name, the figure IDX supplies equals ALL listed shares for most stocks, so this is not "
            "measured against the free float (audit 7 Nov 2026)."),
    TagInfo("FLOAT2-ASING-PADAT", "Foreigners taking a big slice of the free float",
            "A week of net foreign buying equals a meaningful part of the shares that really trade freely: the free float the company "
            "itself reports each month (controller, affiliates, treasury and locked-up shares excluded).",
            "5-day net foreign flow at least 1% of the free float in the latest published monthly registry report (LBRE); not measured "
            "when the report is older than 75 days, inconsistent, or a corporate action has changed the share count since.",
            "ownership", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("LAPOR-KEPEMILIKAN-RAMAI", "Sudden burst of ownership filings",
            "Many ownership-change filings arrived in a short time; the direction is not known from this pattern alone.",
            "At least 3 filings in 5 trading days and at least 2× the 20-day average rate.", "ownership"),
    TagInfo("INSIDER-AKUM", "Insiders adding shares", "Today's filings show directors or commissioners adding shares.",
            "From the ownership filings parsed today.", "ownership", "Rare; small sample."),
    TagInfo("INSIDER-DIST", "Insiders reducing shares", "Today's filings show directors or commissioners reducing shares.",
            "From the ownership filings parsed today.", "ownership", "Rare; small sample."),
    TagInfo("SUBSTANTIAL-AKUM", "5%+ holder adding", "Today's filings show a holder of more than 5% adding to their stake.",
            "From the ownership filings parsed today.", "ownership", "Rare; small sample."),
    TagInfo("SUBSTANTIAL-DIST", "5%+ holder reducing", "Today's filings show a holder of more than 5% reducing their stake.",
            "From the ownership filings parsed today.", "ownership", "Rare; small sample."),
    TagInfo("INSIDER2-AKUM", "Insiders buying in the market",
            "Today's filings show directors or commissioners buying shares, counting only real market purchases.",
            "From today's parsed ownership filings; rows that are a repo (financing), an executed pledge, a gift, a transfer inside "
            "the group or options exercised are not counted (the v1 tag counted them).", "ownership",
            "New pattern (10 Nov 2026); forward test starts now. Rare; small sample."),
    TagInfo("INSIDER2-DIST", "Insiders selling in the market",
            "Today's filings show directors or commissioners selling shares, counting only real market sales.",
            "As INSIDER2-AKUM, selling side; repo placements and pledge executions are not counted as selling.", "ownership",
            "New pattern (10 Nov 2026); forward test starts now. Rare; small sample."),
    TagInfo("SUBSTANTIAL2-AKUM", "5%+ holder buying in the market",
            "Today's filings show a holder of more than 5% buying, counting only real market purchases.",
            "From today's parsed ownership filings; repo, pledge, gift, group-transfer and option rows are not counted.", "ownership",
            "New pattern (10 Nov 2026); forward test starts now. Rare; small sample."),
    TagInfo("SUBSTANTIAL2-DIST", "5%+ holder selling in the market",
            "Today's filings show a holder of more than 5% selling, counting only real market sales.",
            "As SUBSTANTIAL2-AKUM, selling side; taking shares back from a repo is not counted as buying either.", "ownership",
            "New pattern (10 Nov 2026); forward test starts now. Rare; small sample."),
    TagInfo("CROSSING-TINGGI", "Lots of negotiated trades",
            "A large part of the volume came from negotiated/crossing trades rather than the regular market, so regular price moves can mislead.",
            "Negotiated-board value above 20% of the day's total value.", "trades"),
    TagInfo("TIKET-BESAR-AKUM", "Unusually large trades while price is weak",
            "Average value per trade is far above this stock's habit while the price is flat or falling (a footprint of large buyers).",
            "Z-score of average value per trade at least 1.5 and 5-day price flat/down.", "trades"),
    TagInfo("TIKET-KECIL-MARKUP", "Many small trades while price rises",
            "The rise is driven by trades much smaller than usual (a footprint of retail crowding).",
            "Z-score of average value per trade at most −1 and 5-day price up.", "trades"),
    TagInfo("BROKER-ASING-AKUM", "Foreign brokers net buying into weakness (old measure)",
            "Foreign brokers are buying heavily on balance while the price is flat or falling.",
            "Foreign broker net buying at least 5% of the day's traded value and 5-day price flat/down.", "broker",
            "Uses a one-sided measure (net buyers only), so it can miss reality. See BROKER2-ASING-AKUM."),
    TagInfo("BROKER-ASING-DIST", "Foreign brokers net selling into strength (old measure)",
            "Foreign brokers are selling heavily on balance while the price rises.",
            "Foreign broker net selling at least 5% of the day's traded value and 5-day price up.", "broker",
            "One-sided measure; almost never fires because net sellers are not fully recorded. See BROKER2-ASING-DIST."),
    TagInfo("BROKER2-ASING-AKUM", "Foreign brokers certainly net buying into weakness",
            "Same as the old version but with certain bounds: the whole range of possibilities clears the 5% threshold.",
            "Lower bound of foreign broker net buying at least 5% of traded value and 5-day price flat/down.", "broker",
            "New pattern (2 Nov 2026); past results shown were computed backwards, not forward-tested."),
    TagInfo("BROKER2-ASING-DIST", "Foreign brokers certainly net selling into strength",
            "Same as the old version but with certain bounds: the whole range of possibilities is below −5%.",
            "Upper bound of foreign broker net flow at most −5% of traded value and 5-day price up.", "broker",
            "New pattern (2 Nov 2026); its direction is not yet proven and past results were computed backwards."),
    # The v1 names say "old one-sided measure" since 4 Dec 2026: over the 20 sessions to 3 Dec, 1,439 stock-days carried a v1 tag and the
    # opposite v2 tag together (all of them v1 vs v2, never one version against itself), and the pages read as if the data contradicted itself.
    TagInfo("BROKER-DOMISILI-KONFIRM", "Two foreign measures agree (old one-sided measure)",
            "Foreign flow by broker and foreign flow by IDX account domicile move the same way.",
            "Both measures at least 1% of traded value with the same sign.", "broker",
            "Old version: the broker side counts net buyers only, so it is almost never negative. See BROKER2-DOMISILI-KONFIRM."),
    TagInfo("BROKER-DOMISILI-DIVERGEN", "Two foreign measures disagree (old one-sided measure)",
            "Foreign flow by broker and by IDX account domicile contradict each other: the data sources do not agree.",
            "Both measures at least 1% of traded value with opposite signs.", "broker",
            "Old version: one-sided broker measure, so it mostly fires when domicile flow is negative. See BROKER2-DOMISILI-DIVERGEN."),
    TagInfo("BROKER2-DOMISILI-KONFIRM", "Two foreign measures agree (certain)",
            "Like the old check, but the broker side counts only when its certain range says which way foreign brokers went.",
            "Certain foreign-broker range entirely above +1% or below -1% of traded value, and domicile flow at least 1% the same way.",
            "broker", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("BROKER2-DOMISILI-DIVERGEN", "Two foreign measures disagree (certain)",
            "Like the old check, on the certain foreign-broker range.",
            "Certain foreign-broker range entirely beyond 1% one way, and domicile flow at least 1% the other way.",
            "broker", "New pattern (7 Nov 2026); forward test starts now."),
    TagInfo("FOREIGN-INST", "Foreign institutional brokers buying heavily",
            "Brokers typical of foreign institutions are net buying a large amount.",
            "Net buying of foreign institutional brokers at least 5% of the day's traded value.", "broker",
            "An estimate: one broker serves many clients. Old version: counts net buyers only, so it cannot see these brokers "
            "selling. See FOREIGN-INST2."),
    TagInfo("DOM-RETAIL", "Domestic retail brokers buying heavily",
            "Brokers that mostly serve domestic retail clients are net buying a large amount; usually a sign of retail crowding.",
            "Net buying of domestic retail brokers at least 5% of the day's traded value.", "broker",
            "An estimate, not a certain identity. Old version: one-sided (net buyers only). See DOM-RETAIL2."),
    TagInfo("FOREIGN-INST2", "Foreign institutional brokers certainly buying heavily",
            "Brokers typical of foreign institutions are net buying a large amount, by the certain range (buying and selling both seen).",
            "Lower bound of the foreign-institution brokers' net at least 5% of the day's traded value.", "broker",
            "An estimate of who the clients are; new pattern (7 Nov 2026), forward test starts now."),
    TagInfo("DOM-RETAIL2", "Retail brokers certainly buying heavily",
            "Brokers that mostly serve retail clients are net buying a large amount, by the certain range.",
            "Lower bound of the retail brokers' net at least 5% of the day's traded value.", "broker",
            "An estimate of who the clients are; new pattern (7 Nov 2026), forward test starts now."),
    TagInfo("BANDAR-CANDIDATE", "One broker dominating the buying",
            "One broker holds a large share of net buying with institution-sized tickets. A guess, not a fact.",
            "One broker at least 40% of net buying, average ticket at least Rp50 million, and its cumulative position not falling.", "broker",
            "Only an inference from data patterns."),
    TagInfo("AKUM-NETRAL-WASH", "Concentrated buying, but the same houses also sell",
            "The buy side looks concentrated, yet at least two of the three biggest buyers are also among the three biggest sellers, so it is not read as one hand accumulating.",
            "The top 3 buyers hold at least 10 points more of the day's traded value than the top 3 sellers (Bandar Power Index), and 2 or more brokers appear in both top-3 lists.", "broker",
            "Descriptive only. Crossing or market-making by the same houses looks like this too. Both thresholds are untested guesses."),
]

# Result of the offline check of 30 Nov 2026 (research/next_day_prob/, daily-notes/2026-11-30.md), added to the card as a note, never to the
# trigger rule. Per tag: average next-day and 5-day return against similar stocks (same sector, momentum, size, same day), and in how many of
# the 8 half-years 2023-2026 the next-day difference had the same direction. The 5-day figures after the modelled cost were below zero for all.
_OFFLINE_CHECK = {
    "FOREIGN-INST": (+0.15, +0.36, 8), "FOREIGN-INST2": (+0.20, +0.36, 8),
    "BROKER-ASING-AKUM": (+0.16, +0.35, 8), "BROKER2-ASING-AKUM": (+0.20, +0.36, 8),
    "BROKER-DOMISILI-KONFIRM": (+0.22, +0.39, 8), "BROKER2-DOMISILI-KONFIRM": (+0.08, +0.22, 8),
    "AKUM-ASING": (+0.11, +0.19, 8), "TIKET-BESAR-AKUM": (+0.12, +0.40, 7),
    "DOM-RETAIL": (-0.11, -0.12, 8), "DOM-RETAIL2": (-0.15, -0.15, 8), "DISTRIBUSI-ASING": (-0.13, -0.43, 7),
}


def _offline_note(d1: float, d5: float, halves: int) -> str:
    return (f"Offline check (30 Nov 2026, liquid stocks, 2023 to Nov 2026): against similar stocks of the same sector, momentum and size on the "
            f"same day, the next-day return averaged {d1:+.2f}% and the 5-day return {d5:+.2f}%, the same direction in {halves} of 8 half-years. "
            "After the modelled round-trip cost (about 1.2 to 1.4%) the 5-day result is below zero for all 29 tags tested, so this is a small difference, "
            "not a return. A one-off check, not forward-tested.")


_TAGS = [replace(t, caveat=(t.caveat + " " if t.caveat else "") + _offline_note(*_OFFLINE_CHECK[t.tag])) if t.tag in _OFFLINE_CHECK else t
         for t in _TAGS]
TAGS: dict[str, TagInfo] = {t.tag: t for t in _TAGS}


def term(key: str) -> Term | None:
    return TERMS.get(key)


def tag_info(tag: str) -> TagInfo | None:
    return TAGS.get(tag)


def plain_tag(tag: str) -> str:
    """Plain-language name for a tag, falling back to the raw code so an unknown tag never disappears."""
    t = TAGS.get(tag)
    return t.name if t else tag


def _successor(tag: str) -> str | None:
    """The newer 'certain bounds' version of an older tag (BROKER-X -> BROKER2-X, FOREIGN-INST -> FOREIGN-INST2), when one exists."""
    head, _, rest = tag.partition("-")
    for cand in (tag + "2", f"{head}2-{rest}" if rest else ""):
        if cand in TAGS:
            return cand
    return None


# Old tags hidden whenever ANY tag of the newer family fires, not only their own successor. The two DOMISILI versions answer one question
# (do the two foreign measures agree?) and v1's one-sided broker measure often gives the opposite answer: over the 20 sessions to 3 Dec 2026,
# 1,439 stock-days showed "disagree" (v1) next to "agree (certain)" (v2). Display only: both are still recorded and tracked.
_FAMILY_HIDES = {"BROKER-DOMISILI-KONFIRM": "BROKER2-DOMISILI-", "BROKER-DOMISILI-DIVERGEN": "BROKER2-DOMISILI-"}


def collapse_tags(codes) -> list[str]:
    """Drop an older tag when its newer 'certain' version fires on the same stock, so one finding does not read as two chips
    ('Two foreign measures disagree' next to 'Two foreign measures disagree (certain)'), and an old DOMISILI tag whenever any v2 DOMISILI
    tag fires. Both are still recorded and tracked."""
    codes = list(codes or [])
    have = set(codes)

    def hidden(c: str) -> bool:
        fam = _FAMILY_HIDES.get(c)
        return (_successor(c) or "") in have or bool(fam and any(h.startswith(fam) for h in have))

    return [c for c in codes if not hidden(c)]


def quad_key(quadrant: str | None) -> str | None:
    q = QUADRANTS.get(quadrant or "")
    return q[0] if q else None


def quad_word(quadrant: str | None) -> str:
    q = QUADRANTS.get(quadrant or "")
    return q[1] if q else "—"


def popover_data() -> dict:
    """What the browser needs to render a hint card: key -> {name, short, how, caveat}. Tags use the key `tag:<CODE>`."""
    out: dict[str, dict] = {k: {"name": t.name, "short": t.short, "how": t.how, "caveat": t.caveat} for k, t in TERMS.items()}
    for code, t in TAGS.items():
        out[f"tag:{code}"] = {"name": t.name, "short": t.what, "how": t.rule, "caveat": t.caveat, "code": code}
    return out


def split_tags(tag_string: str | None) -> list[str]:
    return [x.strip() for x in (tag_string or "").split(",") if x.strip()]


def install(env) -> None:
    """Expose the glossary helpers to a Jinja environment (the app's and the template tests')."""
    env.globals.update(plain_tag=plain_tag, split_tags=split_tags, collapse_tags=collapse_tags, quad_key=quad_key, quad_word=quad_word)
    env.globals.setdefault("static_url", lambda rel: f"/static/{rel}")     # the app installs the hashed version (app.static_url)
    env.globals.setdefault("hsc_info", lambda code: None)     # the app installs the real lookup (vg.hsc.info); templates alone show no badge
