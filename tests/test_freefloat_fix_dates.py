"""freefloat.fix_dates: rows of free_float_monthly that look public before their own report (14 Dec 2026: 1,096 rows). No database, no
network: an in-memory table answers the module's SQL, the archive is a temporary folder, parse_lbre / report_period are stubbed per file."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from vg import freefloat as ff

FIG = ff.LbreFigures(free_float_shares=400.0, listed_shares=1000.0, free_float_pct=40.0, prev_free_float_shares=None,
                     prev_listed_shares=None, holders_sid=10, consistent=True, holders=10, holders_prev=9, holders_basis=ff.BASIS_SID)
SEP, OCT, NOV = date(2026, 9, 30), date(2026, 10, 31), date(2026, 11, 30)


def _row(no, at, first=None, url="https://idx/x.pdf"):
    return {"no": no, "at": at, "first": first or at, "url": url, "corr": False}


class _Cur:
    def __init__(self, db):
        self.db, self.rowcount, self._rows = db, 1, []

    def execute(self, sql="", params=None, *a, **k):
        t = self.db["table"]
        if "o.announced_at = b.first_announced_at" in sql:                      # case 1: early first time, own report after month end
            self._rows = sorted(((tk, m, r["first"], r["at"], any(o == tk and om != m and orow["at"] == r["first"] for (o, om), orow in t.items()))
                                 for (tk, m), r in t.items() if r["first"].date() <= m < r["at"].date()),
                                key=lambda x: (x[1], x[0]))
        elif sql.startswith("UPDATE free_float_monthly SET first_announced_at = %s"):
            new, tk, m = params
            t[(tk, m)]["first"] = new
        elif sql.startswith("SELECT ticker, month_end, no_pengumuman, announced_at, is_correction"):
            self._rows = sorted(((tk, m, r["no"], r["at"], r["corr"]) for (tk, m), r in t.items() if r["at"].date() <= m),
                                key=lambda x: (x[1], x[0]))
        elif sql.startswith("SELECT path FROM raw_artifacts"):
            self._rows = [(p,) for p in self.db["artifacts"]]
        elif sql.startswith("SELECT first_announced_at, announced_at FROM free_float_monthly"):
            r = t.get(params)
            self._rows = [(r["first"], r["at"])] if r else []
        elif sql.startswith("SELECT pdf_url"):
            self._rows = [(t[params]["url"],)]
        elif "INSERT INTO free_float_monthly" in sql:
            assert "announced_at < EXCLUDED.announced_at" in sql                  # fix_dates always uses the strictly-later rule
            key, old = (params["t"], params["m"]), t.get((params["t"], params["m"]))
            self.rowcount = 0 if old and old["at"] >= params["at"] else 1
            if self.rowcount:
                t[key] = {"no": params["no"], "at": params["at"], "first": min(params["at"], old["first"]) if old else params["at"],
                          "url": params["url"], "corr": params["corr"]}
        elif sql.startswith("UPDATE free_float_monthly SET first_announced_at = LEAST"):
            r = t.get((params["t"], params["m"]))
            if r:
                r["first"] = min(r["first"], params["at"])
        elif sql.startswith("DELETE FROM free_float_monthly"):
            tk, m, no = params
            if t.get((tk, m), {}).get("no") == no:
                del t[(tk, m)]
        elif sql.startswith("SELECT count(*) FROM free_float_monthly"):
            self._rows = [(sum(1 for (_tk, m), r in t.items() if r["first"].date() <= m),)]
        else:
            raise AssertionError(f"unexpected SQL: {sql[:70]}")

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return _Cur(self.db)

    def transaction(self):
        return _Cur(self.db)

    def commit(self):
        self.db["commits"] += 1

    def rollback(self):
        self.db["rollbacks"] += 1

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def rig(tmp_path, monkeypatch):
    import vg.config
    import vg.db
    import vg.engine
    import vg.sources.disclosure as disc

    db = {"table": {}, "artifacts": [], "commits": 0, "rollbacks": 0, "logs": []}
    texts: dict[str, tuple] = {}

    def add_day(day, ticker, no, at):
        import json
        folder = tmp_path / ff.RAW_SOURCE / day
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / "list.json"
        replies = json.loads(f.read_text())["Replies"] if f.exists() else []
        replies.append({"pengumuman": {"Kode_Emiten": ticker, "NoPengumuman": no, "TglPengumuman": at,
                                       "JudulPengumuman": "Laporan Bulanan Registrasi Pemegang Efek"}, "attachments": []})
        f.write_text(json.dumps({"Replies": replies}))

    def add_pdf(stem, name, fig, month):
        (tmp_path / ff.RAW_PDF_SOURCE / stem).mkdir(parents=True, exist_ok=True)
        (tmp_path / ff.RAW_PDF_SOURCE / stem / name).write_bytes(name.encode())
        texts[name] = (fig, (month, "period"))

    class NoFeed:
        def __init__(self, *a, **k):
            raise AssertionError("fix_dates must not touch IDX")

    monkeypatch.setattr(vg.config.CONFIG, "artifact_dir", tmp_path)
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn(db))
    monkeypatch.setattr(vg.engine, "_log", lambda cur, phase, d, status, n, note: db["logs"].append((phase, status, n)))
    monkeypatch.setattr(disc, "IdxDisclosureSource", NoFeed)
    monkeypatch.setattr(ff, "_pdf_text", lambda blob: blob.decode())
    monkeypatch.setattr(ff, "parse_lbre", lambda text: texts[text][0])
    monkeypatch.setattr(ff, "report_period", lambda text, at=None: texts[text][1])
    db["add_day"] = add_day
    return db, add_pdf


def test_a_first_time_borrowed_from_another_month_becomes_the_rows_own_time(rig):
    # JMAS: the October report (704, 10 Nov) was once filed as November; November's own report (763) came on 9 Dec.
    db, _ = rig
    t = db["table"]
    t[("JMAS", OCT)] = _row("704", datetime(2026, 11, 10, 16, 51))
    t[("JMAS", NOV)] = _row("763", datetime(2026, 12, 9, 13, 52), first=datetime(2026, 11, 10, 16, 51))
    s = ff.fix_dates(apply=True)
    assert t[("JMAS", NOV)]["first"] == datetime(2026, 12, 9, 13, 52) and t[("JMAS", OCT)]["first"] == datetime(2026, 11, 10, 16, 51)
    assert s["borrowed"] == ["JMAS 2026-11-30: first 2026-11-10 16:51 -> 2026-12-09 13:52 (the stored report; stored report 2026-12-09)"]
    assert s["remaining"] == 0
    assert db["commits"] == 1 and db["logs"] == [("fix_free_float_dates", "ok", 1)]


def test_an_early_time_no_stored_month_holds_also_becomes_the_rows_own_time_and_is_listed_apart(rig):
    # 14 Dec 2026: 213 rows left after the first run (e.g. KAEF Oct-2026, first 9 Oct): the announcement that set the time was overwritten.
    db, _ = rig
    db["table"][("ABCD", NOV)] = _row("9", datetime(2026, 12, 9, 10), first=datetime(2026, 11, 20, 10))   # no other month holds 20 Nov
    s = ff.fix_dates(apply=True)
    assert s["borrowed"] == [] and s["unmatched"] == ["ABCD 2026-11-30: first 2026-11-20 10:00 -> 2026-12-09 10:00 (the stored report; stored report 2026-12-09)"]
    assert db["table"][("ABCD", NOV)]["first"] == datetime(2026, 12, 9, 10) and s["remaining"] == 0 and db["logs"] == [("fix_free_float_dates", "ok", 1)]


def test_a_first_time_after_the_month_end_is_never_moved(rig):
    db, _ = rig
    db["table"][("ABCD", NOV)] = _row("9", datetime(2026, 12, 9, 10), first=datetime(2026, 12, 2, 10))    # published 2 Dec, corrected 9 Dec
    s = ff.fix_dates(apply=True)
    assert s["borrowed"] == s["unmatched"] == [] and db["table"][("ABCD", NOV)]["first"] == datetime(2026, 12, 2, 10)


def test_a_misfiled_row_moves_to_the_month_its_pdf_names_and_the_wrong_month_row_goes(rig):
    db, add_pdf = rig
    db["table"][("PPRE", OCT)] = _row("075", datetime(2026, 10, 22, 10, 25))      # announced 22 Oct, filed as October
    add_pdf("PPRE-075", "p.pdf", FIG, SEP)
    s = ff.fix_dates(apply=True)
    assert ("PPRE", OCT) not in db["table"] and db["table"][("PPRE", SEP)]["no"] == "075"
    assert db["table"][("PPRE", SEP)]["url"] == "https://idx/x.pdf"               # the stored URL is kept (same announcement)
    assert s["moved"] == ["PPRE 075 (2026-10-22): 2026-10-31 -> 2026-09-30"]


def test_a_misfiled_row_whose_right_month_holds_a_later_report_is_dropped_and_that_report_kept(rig):
    db, add_pdf = rig
    db["table"][("KAEF", date(2027, 8, 31))] = _row("003", datetime(2026, 2, 5, 14, 51))
    db["table"][("KAEF", date(2026, 1, 31))] = _row("003a", datetime(2026, 2, 6, 9))
    add_pdf("KAEF-003", "k.pdf", FIG, date(2026, 1, 31))
    s = ff.fix_dates(apply=True)
    assert ("KAEF", date(2027, 8, 31)) not in db["table"] and db["table"][("KAEF", date(2026, 1, 31))]["no"] == "003a"
    assert db["table"][("KAEF", date(2026, 1, 31))]["first"] == datetime(2026, 2, 5, 14, 51)      # published from the first report
    assert s["moved"] == ["KAEF 003 (2026-02-05): 2027-08-31 -> 2026-01-31; that month keeps its later report"]


def test_rows_that_still_get_the_same_month_or_have_no_pdf_are_left_and_listed(rig):
    db, add_pdf = rig
    db["table"][("MEJA", date(2026, 12, 31))] = _row("001", datetime(2026, 12, 9, 12))
    db["table"][("SMSM", OCT)] = _row("0303", datetime(2026, 10, 22, 9))
    add_pdf("MEJA-001", "m.pdf", FIG, date(2026, 12, 31))
    s = ff.fix_dates(apply=True)
    assert s["same_month"] == ["MEJA 2026-12-31 001 (period)"] and s["left"] == ["SMSM 2026-10-31 0303: no archived PDF"]
    assert set(db["table"]) == {("MEJA", date(2026, 12, 31)), ("SMSM", OCT)}


def test_without_apply_it_rolls_back_and_logs_nothing(rig):
    db, _ = rig
    db["table"][("JMAS", OCT)] = _row("704", datetime(2026, 11, 10, 16, 51))
    db["table"][("JMAS", NOV)] = _row("763", datetime(2026, 12, 9, 13, 52), first=datetime(2026, 11, 10, 16, 51))
    s = ff.fix_dates()
    assert len(s["borrowed"]) == 1 and db["rollbacks"] == 1 and db["commits"] == 0 and db["logs"] == []


def test_the_first_time_is_the_earliest_archived_report_of_that_month_after_its_end(rig):
    # KARW Feb-2024: the stored report is a correction 356 days late; the March 2024 announcement that filed February is the first.
    db, add_pdf = rig
    feb = date(2024, 2, 29)
    db["table"][("KARW", feb)] = _row("K9", datetime(2025, 2, 18, 10), first=datetime(2024, 2, 9, 10))
    db["add_day"]("2024-02-09", "KARW", "KX", "2024-02-09T10:00:00")      # on/before the month end: never a first time, whatever it says
    add_pdf("KARW-KX", "kx.pdf", FIG, feb)
    db["add_day"]("2024-03-04", "KARW", "K0", "2024-03-04T09:00:00")      # a report the rules file under January: not this month
    db["add_day"]("2024-03-08", "KARW", "K1", "2024-03-08T15:00:00")      # February's report
    db["add_day"]("2024-03-08", "KARW", "K2", "2024-03-08T17:00:00")      # a later one the same day: not the earliest
    db["add_day"]("2024-03-11", "KARW", "K3", "2024-03-11T15:00:00")      # a later day: not the earliest
    db["add_day"]("2024-03-08", "OTHR", "O1", "2024-03-08T09:00:00")      # another issuer, earlier, February: ignored
    add_pdf("KARW-K0", "k0.pdf", FIG, date(2024, 1, 31))
    add_pdf("KARW-K1", "k1.pdf", FIG, feb)
    add_pdf("KARW-K2", "k2.pdf", FIG, feb)
    add_pdf("KARW-K3", "k3.pdf", FIG, feb)
    add_pdf("OTHR-O1", "o1.pdf", FIG, feb)
    s = ff.fix_dates(apply=True)
    assert db["table"][("KARW", feb)]["first"] == datetime(2024, 3, 8, 15) and s["from_earlier"] == 1
    assert s["unmatched"] == ["KARW 2024-02-29: first 2024-02-09 10:00 -> 2024-03-08 15:00 (earliest report K1; stored report 2025-02-18)"]


def test_an_archived_report_without_a_table_or_pdf_is_not_taken_as_the_first(rig):
    db, add_pdf = rig
    db["table"][("ABCD", NOV)] = _row("9", datetime(2026, 12, 20, 10), first=datetime(2026, 11, 20, 10))
    db["add_day"]("2026-12-03", "ABCD", "1", "2026-12-03T10:00:00")       # no archived PDF
    db["add_day"]("2026-12-04", "ABCD", "2", "2026-12-04T10:00:00")       # PDF without a free-float table
    add_pdf("ABCD-2", "a2.pdf", None, NOV)
    s = ff.fix_dates(apply=True)
    assert db["table"][("ABCD", NOV)]["first"] == datetime(2026, 12, 20, 10) and s["from_earlier"] == 0 and s["no_pdf"] == 0


def test_recheck_moves_a_repaired_first_time_earlier_to_the_earliest_report_and_touches_nothing_else(rig):
    # The 822 rows of the first run got the stored report's time; when that report is a late correction, the earlier one is the first.
    db, add_pdf = rig
    t = db["table"]
    t[("AAAA", OCT)] = _row("A9", datetime(2026, 12, 1, 10))                                   # repaired: first = stored report
    t[("BBBB", OCT)] = _row("B9", datetime(2026, 11, 20, 10), first=datetime(2026, 11, 5, 9))  # already earlier than any report found
    t[("CCCC", OCT)] = _row("C1", datetime(2026, 10, 5, 9))                                     # not listed: early, but not rechecked
    db["add_day"]("2026-11-09", "AAAA", "A1", "2026-11-09T10:00:00")
    db["add_day"]("2026-11-10", "BBBB", "B1", "2026-11-10T10:00:00")
    add_pdf("AAAA-A1", "a1.pdf", FIG, OCT)
    add_pdf("BBBB-B1", "b1.pdf", FIG, OCT)
    s = ff.fix_dates(apply=True, recheck=[("AAAA", OCT), ("BBBB", OCT), ("ZZZZ", OCT)])
    assert t[("AAAA", OCT)]["first"] == datetime(2026, 11, 9, 10) and t[("BBBB", OCT)]["first"] == datetime(2026, 11, 5, 9)
    assert t[("CCCC", OCT)]["first"] == datetime(2026, 10, 5, 9) and ("CCCC", OCT) in t           # the other steps did not run
    assert s["rechecked"] == 2 and s["recheck_missing"] == ["ZZZZ 2026-10-31"]
    assert s["recheck_moved"] == ["AAAA 2026-10-31: first 2026-12-01 10:00 -> 2026-11-09 10:00 (earliest report A1; stored report 2026-12-01)"]
    assert db["logs"] == [("fix_free_float_dates", "ok", 1)]
