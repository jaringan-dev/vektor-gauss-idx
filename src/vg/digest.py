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

        # -- watchlist --------------------------------------------------
        tags_today = _tags_by_ticker(cur, sd, wl)
        prev = _prev_trading_day(cur, sd)
        tags_prev = _tags_by_ticker(cur, prev, wl) if prev else {}
        held = set(CONFIG.holdings)

        if wl:
            cur.execute(
                """
                SELECT pb.ticker, pb.close, pb.prev, sc.atr14, sc.nff_d0, sc.nff_w1,
                       sc.foreign_consistency_10d, sc.quadrant, sc.ksei_foreign_trend_3m,
                       sc.avg_ticket_z, sc.data_flags, sc.bkr_foreign_net_d0, sc.bkr_cr3, pb.volume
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
                L.append("")
                r = byt.get(t)
                note = _halt_note(t, halts.get(t), r[-1] if r is not None else None)
                if note:
                    L.append(note)
                    continue
                if r is None:
                    L.append(f"▪️ <b>{t}</b>  — tidak diperdagangkan")
                    continue
                _, close, prv, atr, nff0, nff1, cons, quad, kf, atz, flags, bkr_net, bkr_cr3, _vol = r
                chg1 = (float(close) / float(prv) - 1) if (close and prv) else None
                tset = tags_today.get(t, set())
                prim = _primary(tset)
                changed = bool(prev) and _primary(tags_prev.get(t, set())) != prim
                ann = sorted(x for x in tset if x not in _FLOW_TAGS)

                head = (
                    f"{_QUAD_EMOJI.get(quad or '', '▪️')} <b>{t}</b>"
                    f"   {_price(close)}   <b>{_pct(chg1)}</b>"
                )
                if t in held:
                    head += "   📌"
                if changed:
                    head += "   ⚡"
                L.append(head)

                ctx: list[str] = []
                if quad:
                    ctx.append(quad)
                if cons is not None:
                    ctx.append(f"asing {cons}/10")
                ctx.append(f"KSEI %asing {_TREND.get(kf, '?')}")
                if atz is not None and abs(float(atz)) >= 1.0:
                    ctx.append(f"tiket z{float(atz):+.1f}".replace(".", ","))
                if prim in ("AKUM-ASING", "DISTRIBUSI-ASING"):
                    ctx.append(f"<b>{prim}</b>")
                L.append("   " + "  ·  ".join(ctx))

                L.append(
                    f"   Asing bersih — hari ini {_idr(_f(nff0))}"
                    f"   ·   1 minggu terakhir {_idr(_f(nff1))}"
                )

                # Broker-house foreign net + concentration (vektorgauss feed) — a
                # different lens than the domicile-based "Asing bersih" above.
                bn = _f(bkr_net)
                if bn is not None:
                    bline = f"   Broker asing net {_idr(bn)}"
                    cr = _f(bkr_cr3)
                    if cr is not None:
                        bline += f"  ·  CR3 {cr * 100:.0f}%"
                    L.append(bline)

                marks = [_annot(a) for a in ann]
                for fl in flags or []:
                    if fl not in ann and fl != "CROSSING-TINGGI":
                        marks.append("⚠️ " + fl)
                if marks:
                    L.append("   " + "  ·  ".join(marks))

                rd = _reading(prim, tset)
                if rd:
                    L.append("   " + rd)

        # -- radar ----------------------------------------------------
        radar_tags = list(CONFIG.radar_tags)
        if radar_tags:
            cur.execute(
                """
                SELECT sl.ticker,
                       string_agg(DISTINCT sl.tag, ', ' ORDER BY sl.tag) AS tags,
                       sc.nff_w1, sc.atr14, pb.close, pb.prev,
                       sc.bkr_foreign_net_d0, sc.bkr_cr3
                FROM signal_log sl
                JOIN signal_components sc
                  ON sc.session_date = sl.session_date AND sc.ticker = sl.ticker
                JOIN price_bars pb
                  ON pb.session_date = sl.session_date AND pb.ticker = sl.ticker
                WHERE sl.session_date = %s AND sl.tag = ANY(%s)
                  AND NOT (sl.ticker = ANY(%s))
                GROUP BY sl.ticker, sc.nff_w1, sc.atr14, pb.close, pb.prev,
                         sc.bkr_foreign_net_d0, sc.bkr_cr3
                ORDER BY sc.nff_w1 DESC NULLS LAST
                LIMIT 12
                """,
                (sd, radar_tags, wl or [""]),
            )
            radar = cur.fetchall()
            if radar:
                L.append("")
                L.append(_hr("RADAR"))
                L.append("<i>" + " / ".join(radar_tags) + "  ·  di luar watchlist</i>")
                for t, tags, nff1, _atr, close, prv, bkr_net, bkr_cr3 in radar:
                    cf = _f(close)
                    chg1 = (cf / float(prv) - 1) if (cf and prv) else None
                    L.append("")
                    L.append(f"<b>{t}</b>   {_price(close)}   <b>{_pct(chg1)}</b>")
                    sub = f"   Asing bersih 1 minggu terakhir {_idr(_f(nff1))}   ·   {tags}"
                    # Broker-house foreign net + concentration (vektorgauss, Tier 3) —
                    # the measure that fires BROKER-ASING-AKUM; distinct from nff.
                    bn = _f(bkr_net)
                    if bn is not None:
                        line = f"\n   Broker asing net {_idr(bn)}"
                        cr = _f(bkr_cr3)
                        if cr is not None:
                            line += f"  ·  CR3 {cr * 100:.0f}%"
                        sub += line
                    L.append(sub)

        # -- totals ---------------------------------------------------
        cur.execute(
            "SELECT tag, count(*) FROM signal_log WHERE session_date = %s GROUP BY tag",
            (sd,),
        )
        counts = sorted(cur.fetchall(), key=lambda r: (-r[1], r[0]))
        if counts:
            w = max(len(tag) for tag, _ in counts)
            body = "\n".join(f"{tag.ljust(w)}  {n:>3}" for tag, n in counts)
            L.append("")
            L.append(_hr("SINYAL HARI INI"))
            L.append(f"<pre>{html.escape(body, quote=False)}</pre>")

    L.append("")
    legend = "⚡ tag utama berubah dari sesi lalu"
    if held:
        legend += "   ·   📌 posisi Anda"
    L.append(f"<i>{legend}</i>")

    foot = (
        "<i>Analisis data publik IDX/KSEI untuk pemakaian pribadi. "
        "Sinyal masih tahap uji (bobot 0)."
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
        parts.append("\n<b>PAPER TRADING</b> (simulasi mekanis berbasis ATR, bukan sinyal aksi)")
        parts.append(f"<pre>{_paper_table(paper_rows)}</pre>")
        parts.append(
            "<i>winrate = win/(win+loss), timeout tak dihitung. avgR = realized "
            f"R-multiple. Hold maks {paper.MAX_HOLD_DAYS} hari bursa. Probation — "
            "informasional, bukan gate forward-test itu sendiri.</i>"
        )

    return "\n".join(parts)
