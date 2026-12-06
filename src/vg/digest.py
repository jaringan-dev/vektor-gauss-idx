"""Build the Telegram EOD digest and the weekly eval message.

RENCANA-FASE-1 §7. Plain, no trade calls (no target / stop-loss / BUY-SELL) —
a data-reading tool. Data-quality flags are surfaced so you know when a day's
numbers can't be trusted (PRINSIP-DATA §C).
"""

from __future__ import annotations

import html
from datetime import date

from . import engine, paper
from .config import CONFIG
from .db import connect

_TREND = {"up": "↑", "down": "↓", "flat": "→", "nodata": "?"}


def _idr(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e12:
        return f"{x / 1e12:+.1f}T".replace(".", ",")
    if a >= 1e9:
        return f"{x / 1e9:+.1f}B".replace(".", ",")
    if a >= 1e6:
        return f"{x / 1e6:+.0f}Jt".replace(".", ",")
    return f"{x:+.0f}"


def _pct(x: float | None, dp: int = 1) -> str:
    return f"{x * 100:+.{dp}f}%".replace(".", ",") if x is not None else "n/a"


def _f(x) -> float | None:
    return float(x) if x is not None else None


def _price(v) -> str:
    return f"{float(v):,.0f}".replace(",", ".") if v is not None else "?"


def _prev_trading_day(cur, session_date: date) -> date | None:
    cur.execute(
        "SELECT session_date FROM trading_calendar WHERE session_date < %s "
        "ORDER BY session_date DESC LIMIT 1",
        (session_date,),
    )
    row = cur.fetchone()
    return row[0] if row else None


def _tags_by_ticker(cur, session_date: date, tickers: list[str]) -> dict[str, set[str]]:
    if not tickers:
        return {}
    cur.execute(
        "SELECT ticker, tag FROM signal_log WHERE session_date = %s AND ticker = ANY(%s)",
        (session_date, tickers),
    )
    out: dict[str, set[str]] = {}
    for t, tag in cur.fetchall():
        out.setdefault(t, set()).add(tag)
    return out


def _halt_status(cur, session_date: date, tickers: list[str]) -> dict[str, tuple[date, str]]:
    """Ticker -> (filed_date, title) for tickers whose most recent halt-related
    announcement on/before session_date is the halt notice itself (not a later
    reopening/recovery-plan follow-up) — i.e. presumed still suspended."""
    if not tickers:
        return {}
    cur.execute(
        """
        SELECT DISTINCT ON (ticker) ticker, filed_date, title, is_halt
        FROM trading_halts
        WHERE ticker = ANY(%s) AND filed_date <= %s
        ORDER BY ticker, filed_date DESC, filed_at DESC
        """,
        (tickers, session_date),
    )
    return {t: (d, title) for t, d, title, is_halt in cur.fetchall() if is_halt}


_FLOW_TAGS = ("AKUM-ASING", "DISTRIBUSI-ASING", "MARKUP", "MARKDOWN")


def _halt_note(ticker: str, halt: tuple[date, str] | None, volume) -> str | None:
    """The WATCHLIST line for a stock that is presumed suspended, or None. The exchange summary keeps a suspended stock as a row with
    the last price and volume 0 (checked on the VPS, 26 Nov 2026: ADHI, WIKA, BTPN), so "no row today" alone never catches it:
    volume 0 or a missing row, together with a halt notice that was not followed by a reopening, counts."""
    if halt is None or (volume is not None and float(volume) > 0):
        return None
    halt_date, halt_title = halt
    reason = (halt_title or "").strip()
    if len(reason) > 60:
        reason = reason[:57] + "..."
    return f"▪️ <b>{ticker}</b>  — disuspend sejak {halt_date:%d %b %Y}" + (f" ({reason})" if reason else "")


def _primary(tags: set[str]) -> str | None:
    for t in _FLOW_TAGS:
        if t in tags:
            return t
    return None


def _reading(prim: str | None, tags: set[str]) -> str | None:
    """One neutral line about what the flow tags say; None when there is nothing to say.

    A description of the data, never an instruction: no BUY/SELL/ADD/REDUCE/AVOID, no stop-loss, no target, no lot size
    (audit BL-03, 12 Nov 2026: the digest must not read as investment advice; a regression test scans for those words).
    """
    if prim == "AKUM-ASING":
        return "bacaan data: arus asing masuk bersih"
    if prim == "MARKUP":
        return "bacaan data: harga naik bersama arus asing"
    if prim == "DISTRIBUSI-ASING":
        return "bacaan data: arus asing keluar bersih"
    if prim == "MARKDOWN":
        return "bacaan data: harga turun bersama arus asing keluar"
    if "KSEI-DIVERGEN" in tags:
        return "bacaan data: arus harian dan kepemilikan KSEI bertentangan"
    return None


_QUAD_EMOJI = {
    "MARKUP": "📈",
    "AKUMULASI": "🟢",
    "DISTRIBUSI": "🔻",
    "MARKDOWN": "📉",
    "NETRAL": "▪️",
}

# Confirmation annotations read positive (KSEI agrees with the flow signal);
# everything else on the KSEI / crossing family is a caution.
_ANNOT_OK = {"KSEI-KONFIRM"}


def _annot(tag: str) -> str:
    if tag in _ANNOT_OK:
        return "✅ " + tag
    if tag.startswith("KSEI") or tag == "CROSSING-TINGGI":
        return "⚠️ " + tag
    return tag


def _hr(label: str) -> str:
    return f"<b>━━━━━  {label}  ━━━━━</b>"


def manual_watchlist() -> list[str]:
    """The stocks the user keeps on the dashboard's /market page (table user_watchlist). Nothing is filled in for them: an empty
    list means the digest has no WATCHLIST section. Unreadable (table not created yet) counts as empty, never as a crash."""
    from .web import watchlist as _wl  # stdlib + db only; does not need the `web` extra

    try:
        return _wl.load()
    except Exception:  # noqa: BLE001 - a digest without the section beats no digest
        return []


SUMMARY_N = 5                   # rows in each market-summary list (the home page boxes show 5 too)
DOMINANT_N = 10                 # rows of the one-broker-over-half list; the rest is counted and linked


def _tk(ticker: str, site: str) -> str:
    """The stock code in bold, a link to its page on the dashboard when `site` is set (Telegram HTML)."""
    t = html.escape(ticker)
    return f'<a href="{html.escape(site)}/stock/{t}"><b>{t}</b></a>' if site else f"<b>{t}</b>"


def _px(px: dict, ticker: str) -> str:
    """'9.850  +1,2%' from {ticker: (close, prev)} (the session's price bar); '' when the stock has no bar."""
    close, prev = px.get(ticker, (None, None))
    if close is None:
        return ""
    chg = (close / prev - 1) if prev else None
    return f"{_price(close)}  {_pct(chg)}"


def _share(x: float | None) -> str:
    return f"{x * 100:.0f}%" if x is not None else "n/a"


_SIGN_SHORT = {"bpi5": "BPI 5 sesi", "buyer": "pembeli teratas sama", "net": "broker net konsisten", "haka": "HAKA dominan",
               "retail": "ritel lepas, institusi ambil"}


def load_summary(sd: date) -> dict:
    """The market-summary lists of session `sd`, read with the dashboard's own code so the message and the site show the same stocks:
    `web.home` (BPI, Accumulation signs agree, foreign and retail flow boxes) and `web.dominant` (one broker on more than half of the
    buying). READ-ONLY. Each source fails on its own: its error name is kept under "errors" and printed in the message."""
    out: dict = {"errors": {}, "px": {}}
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT ticker, close, prev FROM price_bars WHERE session_date = %s", (sd,))
            out["px"] = {t: (_f(c), _f(p)) for t, c, p in cur.fetchall()}
    except Exception as exc:  # noqa: BLE001 - shown in the message
        out["errors"]["px"] = type(exc).__name__
    try:
        from .web import home

        v = home.build_view(home.load(sd))
        rows = v["rows"]
        bpi = sorted((r for r in rows if r["liquid"] and r["bpi_raw"] is not None), key=lambda r: (-r["bpi_raw"], r["ticker"]))
        out["bpi"] = [{"t": r["ticker"], "bpi": r["bpi_raw"], "live": r["bpi_live"]} for r in bpi[:SUMMARY_N]]
        out["n_bpi"] = len(bpi)
        out["agree"] = [{"t": r["ticker"], "agree": r["ev"]["agree"], "known": r["ev"]["known"], "keys": r["ev"]["agree_keys"],
                         "bpi5": r["bpi5d_raw"]} for r in v["clusters"]["agree"][:SUMMARY_N]]
        out["n_agree"] = v["clusters"]["n_agree"]
        if v.get("foreign_error"):
            out["errors"]["foreign"] = v["foreign_error"]
        elif v.get("foreign"):
            f = v["foreign"]
            out["foreign"] = {k: [{"t": r["ticker"], "net": r["net"], "share": r["share"]} for r in f[k][:SUMMARY_N]] for k in ("buy", "sell")}
            out["foreign"].update(n_buy=f["n_buy"], n_sell=f["n_sell"], n_sessions=f["n_sessions"])
        if v.get("retail_error"):
            out["errors"]["retail"] = v["retail_error"]
        elif v.get("retail"):
            rf = v["retail"]
            out["retail"] = {k: [{"t": r["ticker"], "net": r["net"], "share": r["share"]} for r in rf[k][:SUMMARY_N]] for k in ("buy", "sell")}
            out["retail"].update(n_buy=rf["n_buy"], n_sell=rf["n_sell"], n_sessions=rf["n_sessions"])
    except Exception as exc:  # noqa: BLE001 - shown in the message; the rest of the digest still goes out
        out["errors"]["home"] = type(exc).__name__
    try:
        from .web import dominant

        raw = dominant.load(sd)
        dv = dominant.build_view(raw, [], dominant.DEFAULT_MIN_VALUE)
        out["dominant"] = {"day": raw.get("day"), "min_value": dominant.DEFAULT_MIN_VALUE, "n": len(dv["buys"]),
                           "rows": [{"t": r["ticker"], "code": r["code"], "share": r["share_raw"], "crossing": r["crossing"]}
                                    for r in dv["buys"][:DOMINANT_N]]}
    except Exception as exc:  # noqa: BLE001
        out["errors"]["dominant"] = type(exc).__name__
    return out


def _err(errors: dict, *keys: str) -> str | None:
    for k in keys:
        if k in errors:
            return f"   <i>tidak bisa dibaca ({html.escape(errors[k])})</i>"
    return None


def summary_lines(d: dict, site: str = "") -> list[str]:
    """Pure. The MARKET SUMMARY block from `load_summary`'s dict. Every stock code links to its page; each list says its window and
    rule in one short line. Descriptive only (no advice words; nothing here has passed the forward test)."""
    px, errors = d.get("px") or {}, d.get("errors") or {}
    L: list[str] = ["", _hr("MARKET SUMMARY")]

    def section(title: str, sub: str) -> None:
        L.append("")
        L.append(f"<b>{title}</b>")
        L.append(f"<i>{sub}</i>")

    def row(i: int, t: str, rest: str) -> None:
        p = _px(px, t)
        L.append(f"{i}. {_tk(t, site)}  {p}  ·  {rest}" if p else f"{i}. {_tk(t, site)}  ·  {rest}")

    section("BPI tertinggi", "saham likuid (nilai &gt; Rp5B), BPI 3 broker teratas sesi ini")
    e = _err(errors, "home")
    if e:
        L.append(e)
    elif not d.get("bpi"):
        L.append("   belum ada BPI untuk sesi ini")
    for i, r in enumerate(d.get("bpi") or [], 1):
        row(i, r["t"], f"BPI {r['bpi'] * 100:+.1f} poin".replace(".", ",") + (" (dihitung)" if r.get("live") else ""))

    section("Tanda akumulasi sepakat", "3+ tanda broker searah tanpa peringatan; urut jumlah tanda, lalu BPI 5 sesi")
    if e:
        L.append(e)
    elif not d.get("agree"):
        L.append("   tidak ada saham hari ini")
    for i, r in enumerate(d.get("agree") or [], 1):
        b5 = f"  ·  BPI 5s {r['bpi5'] * 100:+.1f}".replace(".", ",") if r.get("bpi5") is not None else ""
        signs = ", ".join(_SIGN_SHORT.get(k, k) for k in r.get("keys") or [])
        row(i, r["t"], f"{r['agree']}/{r['known']} tanda{b5}" + (f"\n      <i>{signs}</i>" if signs else ""))

    f = d.get("foreign")
    nf = f["n_sessions"] if f else 5
    for side, title in (("buy", "Asing beli bersih"), ("sell", "Asing jual bersih")):
        section(title, f"{nf} sesi sebelum sesi terakhir, rupiah terbesar dulu")
        e = _err(errors, "home", "foreign")
        if e:
            L.append(e)
        elif not f or not f[side]:
            L.append("   tidak ada saham yang lolos batas (5% nilai atau Rp50B)")
        for i, r in enumerate((f or {}).get(side) or [], 1):
            row(i, r["t"], f"{_idr(r['net'])}  ({_share(abs(r['share']))} nilai)")

    rf = d.get("retail")
    nr = rf["n_sessions"] if rf else 15
    for side, title, sub in (("sell", "Non-retail flow", "broker ritel jual bersih, institusi dan asing di sisi lain"),
                             ("buy", "Retail flow", "broker ritel beli bersih")):
        section(title, f"{sub}; {nr} sesi, rupiah terbesar dulu")
        e = _err(errors, "home", "retail")
        if e:
            L.append(e)
        elif not rf or not rf[side]:
            L.append("   tidak ada saham yang lolos batas (5% nilai atau Rp50B)")
        for i, r in enumerate((rf or {}).get(side) or [], 1):
            row(i, r["t"], f"ritel {_idr(r['net'])}  ({_share(abs(r['share']))} nilai)")

    dm = d.get("dominant")
    when = f"sesi {dm['day']:%d %b}" if dm and dm.get("day") else "sesi terakhir"
    section("Satu broker &gt; 50% pembelian", f"{when}, nilai transaksi Rp1B+, tabel broker lengkap")
    e = _err(errors, "dominant")
    if e:
        L.append(e)
    elif not dm or not dm["rows"]:
        L.append("   tidak ada saham")
    for i, r in enumerate((dm or {}).get("rows") or [], 1):
        cross = f"  ·  ⚠️ crossing {r['crossing']}" if r.get("crossing") else ""
        row(i, r["t"], f"{html.escape(r['code'])} {_share(r['share'])} dari pembelian{cross}")
    if dm and dm["n"] > len(dm["rows"]):
        more = f"+{dm['n'] - len(dm['rows'])} saham lain"
        L.append(f'   <a href="{html.escape(site)}/dominant-broker">{more}</a>' if site else f"   {more}")
    if "px" in errors:
        L.append(f"<i>harga sesi tidak bisa dibaca ({html.escape(errors['px'])})</i>")
    return L


def watch_lines(t: str, *, close, prev, quad, cons, nff0, nff1, bkr_net, cr3, tags: set[str], prim: str | None,
                held: bool, changed: bool, site: str = "") -> list[str]:
    """Pure. One watchlist stock in two lines (a third only when the flow tags have a reading)."""
    chg = (close / prev - 1) if (close and prev) else None
    head = f"{_QUAD_EMOJI.get(quad or '', '▪️')} {_tk(t, site)}  {_price(close)}  <b>{_pct(chg)}</b>"
    if quad:
        head += f"  ·  {quad}"
    if cons is not None:
        head += f"  ·  asing {cons}/10"
    if held:
        head += "  📌"
    if changed:
        head += "  ⚡"
    sub = f"   asing hari ini {_idr(nff0)}  ·  1 mgg {_idr(nff1)}"
    if bkr_net is not None:
        sub += f"  ·  broker asing {_idr(bkr_net)}"
        if cr3 is not None:
            sub += f"  ·  CR3 {cr3 * 100:.0f}%"
    if tags:
        sub += f"  ·  {len(tags)} tag"
    out = [head, sub]
    rd = _reading(prim, tags)
    if rd:
        out.append("   " + rd)
    return out


def daily_buttons(site: str) -> list[list[tuple[str, str]]] | None:
    """URL buttons under the EOD message: the full lists behind each summary section. None without a site address."""
    if not site:
        return None
    return [[("Dashboard", f"{site}/"), ("Ranking", f"{site}/ranking")],
            [("Retail flow", f"{site}/retail-flow"), ("Broker > 50%", f"{site}/dominant-broker")],
            [("Watchlist", f"{site}/market"), ("Screener", f"{site}/screener")]]


def build_daily(session_date: date | None = None) -> str:
    wl = manual_watchlist()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM price_bars")
        latest_price = cur.fetchone()[0]
        sd = session_date or latest_price
        if sd is None:
            return "VEKTOR GAUSS: belum ada data price_bars."

        cur.execute("SELECT max(session_date) FROM index_bars")
        latest_index = cur.fetchone()[0]
        cur.execute("SELECT max(month_end) FROM ownership_monthly")
        latest_own = cur.fetchone()[0]

        ok_price = latest_price == sd
        ok_index = latest_index == sd
        ksei_str = f"{latest_own:%b %Y}" if latest_own else "-"

        L: list[str] = []
        L.append(f"\U0001F4CA  <b>VEKTOR GAUSS</b>  ·  EOD {sd:%d %b %Y}")
        L.append(
            f"harga {'✅' if ok_price else '⚠️'}  ·  "
            f"indeks {'✅' if ok_index else '⚠️'}  ·  "
            f"KSEI {ksei_str}"
        )
        if not ok_price:
            L.append(
                f"⚠️ harga terbaru = {latest_price} (bukan {sd}). "
                "Jangan analisa data lama."
            )

        # -- market summary (the same lists as the dashboard's home page and /dominant-broker) ----------
        L.extend(summary_lines(load_summary(sd), CONFIG.site_url))

        # -- watchlist: two lines a stock; the full tag list is on the stock page -----------------
        tags_today = _tags_by_ticker(cur, sd, wl)
        prev = _prev_trading_day(cur, sd)
        tags_prev = _tags_by_ticker(cur, prev, wl) if prev else {}
        held = set(CONFIG.holdings)

        if wl:
            cur.execute(
                """
                SELECT pb.ticker, pb.close, pb.prev, sc.nff_d0, sc.nff_w1,
                       sc.foreign_consistency_10d, sc.quadrant,
                       sc.bkr_foreign_net_d0, sc.bkr_cr3, pb.volume
                FROM price_bars pb
                LEFT JOIN signal_components sc
                       ON sc.session_date = pb.session_date AND sc.ticker = pb.ticker
                WHERE pb.session_date = %s AND pb.ticker = ANY(%s)
                """,
                (sd, wl),
            )
            byt = {r[0]: r for r in cur.fetchall()}
            halts = _halt_status(cur, sd, wl)
            L.append("")
            L.append(_hr("WATCHLIST"))
            for t in wl:
                r = byt.get(t)
                note = _halt_note(t, halts.get(t), r[-1] if r is not None else None)
                if note:
                    L.append(note)
                    continue
                if r is None:
                    L.append(f"▪️ {_tk(t, CONFIG.site_url)}  — tidak diperdagangkan")
                    continue
                _, close, prv, nff0, nff1, cons, quad, bkr_net, bkr_cr3, _vol = r
                tset = tags_today.get(t, set())
                prim = _primary(tset)
                changed = bool(prev) and _primary(tags_prev.get(t, set())) != prim
                L.extend(watch_lines(t, close=_f(close), prev=_f(prv), quad=quad, cons=cons, nff0=_f(nff0), nff1=_f(nff1),
                                     bkr_net=_f(bkr_net), cr3=_f(bkr_cr3), tags=tset, prim=prim,
                                     held=t in held, changed=changed, site=CONFIG.site_url))

        # The per-tag count table (SINYAL HARI INI) was taken off on 6 Dec 2026 (owner's request); the counts are on the dashboard.

    L.append("")
    legend = "⚡ tag utama berubah dari sesi lalu"
    if held:
        legend += "   ·   📌 posisi Anda"
    L.append(f"<i>{legend}</i>")

    foot = (
        "<i>Analisis data publik IDX/KSEI untuk pemakaian pribadi. "
        "Sinyal masih tahap uji (bobot 0). Market summary deskriptif: belum ada daftar yang lulus uji forward."
    )
    foot += "</i>"
    L.append(foot)
    return "\n".join(L)


def _eval_table(stats: list[dict]) -> str:
    rows = [f"{'tag':<17}{'n':>7}{'edgeH5':>9}{'hit':>5}{'uHit':>5}{'nLiq':>7}{'edgeH5L':>9}"]
    for s in stats:
        rows.append(
            f"{s['tag']:<17}{s['n']:>7}"
            f"{_pct(s['edge_h5'], 2):>9}"
            f"{(s['hit_rate'] or 0) * 100:>4.0f}%{(s['univ_hit_rate'] or 0) * 100:>4.0f}%"
            f"{s['n_liquid'] or 0:>7}{_pct(s['edge_h5_liquid'], 2):>9}"
        )
    return html.escape("\n".join(rows), quote=False)


def _paper_table(rows: list[dict]) -> str:
    lines = [f"{'tag':<19} {'open':>7} {'win':>7} {'loss':>7} {'timeout':>7} {'winrate':>7} {'avgR':>6}"]
    for r in rows:
        wr = f"{r['win_rate'] * 100:.0f}%" if r["win_rate"] is not None else "  -"
        avg_r = f"{r['avg_r_resolved']:+.2f}" if r["avg_r_resolved"] is not None else "  -"
        lines.append(
            f"{r['tag']:<19} {r['n_open']:>7} {r['n_win']:>7} {r['n_loss']:>7} "
            f"{r['n_timeout']:>7} {wr:>7} {avg_r:>6}"
        )
    return html.escape("\n".join(lines), quote=False)


def build_weekly_eval() -> str:
    stats = engine.eval_tags()
    if not stats:
        return (
            "\U0001F4C8 <b>VEKTOR GAUSS — EVAL MINGGUAN</b>\n"
            "Belum ada baris signal_log yang matang (butuh ~2 minggu data + backfill-outcomes)."
        )
    parts = [
        "\U0001F4C8 <b>VEKTOR GAUSS — EVAL MINGGUAN</b>",
        "<b>in-sample (seluruh riwayat) — BRUTO, sebelum biaya</b>",
        f"<pre>{_eval_table(stats)}</pre>",
    ]
    if CONFIG.forward_since:
        fwd = engine.eval_tags(CONFIG.forward_since)
        if fwd:
            parts.append(f"<b>forward (sejak {CONFIG.forward_since}) — BRUTO, sebelum biaya</b>")
            parts.append(f"<pre>{_eval_table(fwd)}</pre>")
        else:
            parts.append(
                f"<i>forward (sejak {CONFIG.forward_since}): belum ada baris matang.</i>"
            )
    parts.append(
        "<i>Semua angka tabel BRUTO (sebelum biaya): edgeH5 = return 5 hari tag minus rata-rata universe hari yang sama. "
        "hit/uHit = % positif tag vs universe. nLiq/edgeH5L = idem untuk saham "
        "&gt;Rp5B/hari. 'Lulus' ke lapis berbobot butuh n≥300 sinyal pada ≥60 hari bersinyal (FORWARD-REGISTER §5), edge jelas "
        "SETELAH biaya (~150-190bp).</i>"
    )

    paper_rows = paper.report()
    if any(r["n_open"] + r["n_win"] + r["n_loss"] + r["n_timeout"] for r in paper_rows):
        parts.append("\n<b>PAPER TRADING</b> (simulasi mekanis berbasis ATR, bukan saran)")
        parts.append(f"<pre>{_paper_table(paper_rows)}</pre>")
        parts.append(
            "<i>winrate = win/(win+loss), timeout tak dihitung. avgR = realized "
            f"R-multiple. Posisi simulasi ditutup paling lama {paper.MAX_HOLD_DAYS} hari bursa. Probation — "
            "informasional, bukan gate forward-test itu sendiri.</i>"
        )

    return "\n".join(parts)
