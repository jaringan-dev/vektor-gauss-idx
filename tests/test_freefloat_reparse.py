"""freefloat.reparse_archive: store the LBRE announcements that are missing from free_float_monthly, read from the raw archive only (13 Dec 2026:
BAJA's October corrections of 27-30 Nov gave "no table" with the parser of then and were never read again). No database, no network: the archive
is a temporary folder, connect is stubbed, and parse_lbre / report_period are stubbed per file so the storing rule is what is tested."""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from vg import freefloat as ff

FIG = ff.LbreFigures(free_float_shares=400.0, listed_shares=1000.0, free_float_pct=40.0, prev_free_float_shares=None,
                     prev_listed_shares=None, holders_sid=10, consistent=True, holders=10, holders_prev=9, holders_basis=ff.BASIS_SID)
OCT, SEP = date(2026, 10, 31), date(2026, 9, 30)


class _Cur:
    def __init__(self, db):
        self.db, self.rowcount, self._rows = db, 1, []

    def execute(self, sql="", params=None, *a, **k):
        if sql.startswith("SELECT ticker, month_end, no_pengumuman, announced_at, free_float_pct, free_float_shares, holders FROM free_float_monthly"):
            self._rows = [(t, m, n, at, *self.db["figs"].get((t, m), (None, None, None))) for (t, m), (n, at) in self.db["table"].items()]
        elif sql.startswith("SELECT path FROM raw_artifacts"):
            self._rows = [(p,) for p in self.db["artifacts"]]
        elif "INSERT INTO free_float_monthly" in sql:
            key, old = (params["t"], params["m"]), self.db["table"].get((params["t"], params["m"]))
            strict = "announced_at < EXCLUDED.announced_at" in sql                # the ON CONFLICT ... WHERE rule, as the SQL states it
            assert strict or "announced_at <= EXCLUDED.announced_at" in sql
            self.rowcount = 0 if old and (old[1] >= params["at"] if strict else old[1] > params["at"]) else 1
            if self.rowcount:
                self.db["table"][key] = (params["no"], params["at"])
                self.db["urls"][key] = params["url"]
                self.db["figs"][key] = (params["pc"], params["ff"], params["h"])
        elif sql.startswith("UPDATE free_float_monthly SET first_announced_at"):
            pass
        else:
            raise AssertionError(f"unexpected SQL: {sql[:60]}")

    def fetchall(self):
        return self._rows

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


def _reply(ticker, no, at, n_urls=1, correction=False):
    return {"pengumuman": {"Kode_Emiten": ticker, "NoPengumuman": no, "TglPengumuman": at,
                           "JudulPengumuman": ("Koreksi " if correction else "") + "Laporan Bulanan Registrasi Pemegang Efek"},
            "attachments": [{"FullSavePath": f"https://idx/{ticker}-{no}-{i}.pdf"} for i in range(n_urls)]}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    import vg.config
    import vg.db
    import vg.engine
    import vg.sources.disclosure as disc

    lists, pdfs = tmp_path / ff.RAW_SOURCE, tmp_path / ff.RAW_PDF_SOURCE
    db = {"table": {}, "urls": {}, "figs": {}, "artifacts": [], "commits": 0, "rollbacks": 0, "logs": []}
    texts: dict[str, tuple] = {}                     # file name -> (figures or None, (month, how))

    def add_day(day, replies):
        (lists / day).mkdir(parents=True, exist_ok=True)
        (lists / day / "aaaa.json").write_text(json.dumps({"Replies": replies}))

    def add_pdf(stem, name, fig, month):
        (pdfs / stem).mkdir(parents=True, exist_ok=True)
        (pdfs / stem / name).write_bytes(name.encode())
        db["artifacts"].append(f"data/artifacts/{ff.RAW_PDF_SOURCE}/{stem}/{name}")
        texts[name] = (fig, (month, "period"))

    class NoFeed:
        def __init__(self, *a, **k):
            raise AssertionError("reparse_archive must not touch IDX")

    monkeypatch.setattr(vg.config.CONFIG, "artifact_dir", tmp_path)
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn(db))
    monkeypatch.setattr(vg.engine, "_log", lambda cur, phase, end, status, n, note: db["logs"].append((phase, status, n)))
    monkeypatch.setattr(disc, "IdxDisclosureSource", NoFeed)
    monkeypatch.setattr(ff, "_pdf_text", lambda blob: blob.decode())
    monkeypatch.setattr(ff, "parse_lbre", lambda text: texts[text][0])
    monkeypatch.setattr(ff, "report_period", lambda text, at=None: texts[text][1])
    return db, add_day, add_pdf


def test_a_missing_correction_is_stored_from_the_archive_and_replaces_the_older_report(rig):
    db, add_day, add_pdf = rig
    db["table"][("BAJA", OCT)] = ("BAJA-137", datetime(2026, 11, 10, 9))                     # the first October report, stored
    add_day("2026-11-27", [_reply("BAJA", "BAJA-140", "2026-11-27T16:00:00", correction=True), _reply("BAJA", "BAJA-137", "2026-11-10T09:00:00")])
    add_pdf("BAJA-BAJA-140", "c140.pdf", FIG, OCT)
    s = ff.reparse_archive(date(2026, 11, 26), date(2026, 11, 30), apply=True)
    assert s["already"] == 1 and s["stored"] == 1 and s["replaced"] == ["BAJA 2026-10-31 BAJA-140 (2026-11-27); was BAJA-137 (2026-11-10); free float ?% -> 40%, holders None -> 10"]
    assert db["table"][("BAJA", OCT)][0] == "BAJA-140" and db["urls"][("BAJA", OCT)] == "https://idx/BAJA-BAJA-140-0.pdf"
    assert db["commits"] == 1 and db["rollbacks"] == 0 and db["logs"] == [("reparse_free_float", "ok", 1)]


def test_without_apply_nothing_is_kept_and_nothing_is_logged(rig):
    db, add_day, add_pdf = rig
    add_day("2026-11-27", [_reply("KPIG", "K1", "2026-11-27T10:00:00")])
    add_pdf("KPIG-K1", "k1.pdf", FIG, OCT)
    s = ff.reparse_archive(date(2026, 11, 27), date(2026, 11, 27))
    assert s["inserted"] == ["KPIG 2026-10-31 K1 (2026-11-27)"] and db["rollbacks"] == 1 and db["commits"] == 0 and db["logs"] == []


def test_an_older_report_never_replaces_a_later_one_already_stored(rig):
    db, add_day, add_pdf = rig
    db["table"][("PART", OCT)] = ("P9", datetime(2026, 12, 2, 9))
    add_day("2026-11-28", [_reply("PART", "P5", "2026-11-28T09:00:00")])
    add_pdf("PART-P5", "p5.pdf", FIG, OCT)
    s = ff.reparse_archive(date(2026, 11, 28), date(2026, 11, 28), apply=True)
    assert s["kept_newer"] == ["PART 2026-10-31 P5 (2026-11-28); the month keeps P9 (2026-12-02 09:00), same time or later"] and db["table"][("PART", OCT)][0] == "P9"
    assert s["stored"] == 1 and db["logs"] == [("reparse_free_float", "ok", 0)]          # run_log counts rows that changed, not reports read


def test_files_are_read_in_download_order_and_a_url_only_when_files_and_attachments_match(rig):
    db, add_day, add_pdf = rig
    add_day("2026-11-27", [_reply("SIMP", "S1", "2026-11-27T10:00:00", n_urls=2), _reply("BINA", "B1", "2026-11-27T11:00:00", n_urls=3)])
    no_holders = ff.LbreFigures(**{**FIG.__dict__, "holders": None, "holders_prev": None, "holders_basis": None})
    add_pdf("SIMP-S1", "zz.pdf", no_holders, OCT)      # downloaded first (oldest raw_artifacts row) although it sorts last by name
    add_pdf("SIMP-S1", "aa.pdf", FIG, OCT)
    add_pdf("BINA-B1", "b.pdf", FIG, SEP)              # 1 archived file for 3 attachments: which URL is unknown
    s = ff.reparse_archive(date(2026, 11, 27), date(2026, 11, 27), apply=True)
    assert db["urls"][("SIMP", OCT)] == "https://idx/SIMP-S1-1.pdf"   # pick_figures: the second file in download order has the holder block
    assert db["urls"][("BINA", SEP)] is None and s["stored"] == 2


def test_no_archived_pdf_and_no_table_are_listed_not_guessed(rig):
    db, add_day, add_pdf = rig
    add_day("2026-11-26", [_reply("AAAA", "A1", "2026-11-26T10:00:00"), _reply("CCCC", "C1", "2026-11-26T11:00:00")])
    add_pdf("CCCC-C1", "c.pdf", None, OCT)
    s = ff.reparse_archive(date(2026, 11, 26), date(2026, 11, 26), apply=True)
    assert s["no_pdf_list"] == ["AAAA A1"] and s["no_table_list"] == ["CCCC C1"] and s["stored"] == 0 and db["table"] == {}


def test_a_report_made_at_the_same_time_as_the_stored_one_never_replaces_it(rig):
    # A guard, not a fix for a seen case: two reports stamped with the same time give no order, so the stored one stays. (14 Dec 2026: the
    # same-DAY replacements of the dry run, e.g. TPIA 095 16:40 -> 095A 16:56 -> 095B 17:15, are KOREKSI announced later and do replace.)
    db, add_day, add_pdf = rig
    db["table"][("TPIA", SEP)] = ("095", datetime(2023, 7, 5, 9))
    add_day("2023-07-05", [_reply("TPIA", "095A", "2023-07-05T09:00:00"), _reply("TPIA", "095", "2023-07-05T09:00:00")])
    add_pdf("TPIA-095A", "t95a.pdf", FIG, SEP)
    s = ff.reparse_archive(date(2023, 7, 5), date(2023, 7, 5), apply=True)
    assert db["table"][("TPIA", SEP)][0] == "095" and s["replaced"] == [] and len(s["kept_newer"]) == 1


def test_a_later_report_with_the_same_figures_is_counted_as_such(rig):
    db, add_day, add_pdf = rig
    db["table"][("INTA", OCT)] = ("127A", datetime(2026, 11, 10, 9))
    db["figs"][("INTA", OCT)] = (40.0, 400.0, 10)
    add_day("2026-11-20", [_reply("INTA", "127B", "2026-11-20T09:00:00")])
    add_pdf("INTA-127B", "i127b.pdf", FIG, OCT)
    s = ff.reparse_archive(date(2026, 11, 20), date(2026, 11, 20), apply=True)
    assert s["replaced_same"] == 1 and s["replaced"][0].endswith("; same figures")


def test_collect_keeps_its_own_rule_for_same_time_reports():
    seen = []

    class Rec:
        rowcount = 1

        def execute(self, sql="", params=None):
            seen.append(sql)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class C:
        def transaction(self):
            return Rec()

    a = {"ticker": "AAAA", "no": "1", "at": datetime(2026, 11, 10, 9), "correction": False}
    stats = {k: 0 for k in ("no_table", "month_rejected", "month_from_correction", "month_over_period", "month_year_fixed", "month_stale",
                            "month_guessed", "inconsistent", "stored", "errors")} | {"first_error": ""}
    assert ff._store_figures(C(), Rec(), a, (FIG, "u", (OCT, "period")), stats)
    assert "announced_at <= EXCLUDED.announced_at" in seen[0]
