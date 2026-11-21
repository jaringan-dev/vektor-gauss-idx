"""Audit batch 3 (ruleset 2026-11-21.1, an amendment in place decided by the owner on 21 Nov 2026).

* dormant foreign houses are no longer padded as unseen members of the certain foreign bounds (engine, scoring, stock page);
* the tags whose rule changed restart their forward clock at the new version (ruleset.FORWARD_RESTARTS, engine.EVAL_SOURCE);
* the KSEI-* v1 tags are left out of every verdict (ruleset.VERDICT_RETIRED).
"""

from __future__ import annotations

import inspect
from datetime import date

import pytest

pytest.importorskip("psycopg")

from vg import broker_bounds, engine, research, risk_eval, ruleset
from vg.engine import scoring as sc
from vg.sources.vektorgauss import FOREIGN_BROKERS, FOREIGN_DORMANT_FROM, RETAIL_BROKERS, foreign_bound_cohort
from vg.web import glossary

DORMANT = {c for c, _ in FOREIGN_DORMANT_FROM}


# ---- dormant foreign houses ---------------------------------------------------------------------------------------

def test_dormant_codes_stay_foreign_for_side_flag():
    """A dormant house that does show up (broker_flows: CS on SRIL, MS on TRAM, 15 Oct 2026) is still foreign."""
    assert DORMANT <= FOREIGN_BROKERS
    assert DORMANT == {"ML", "DB", "MS", "CG", "CS"}


def test_cohort_drops_dormant_houses_from_their_date():
    on = date(2026, 11, 20)
    assert foreign_bound_cohort(on) == FOREIGN_BROKERS - DORMANT
    assert "CS" in foreign_bound_cohort(date(2023, 10, 10))       # last day CS appears in the full table
    assert "CS" not in foreign_bound_cohort(date(2023, 10, 11))
    assert "ML" not in foreign_bound_cohort(date(2023, 1, 2))


def test_a_dormant_house_seen_that_day_is_counted():
    assert "MS" in foreign_bound_cohort(date(2026, 10, 15), {"MS", "YP"})
    assert "YP" not in foreign_bound_cohort(date(2026, 10, 15), {"MS", "YP"})   # seen codes never widen the cohort beyond foreign houses


def _full_ladder(cut: float = 10.0):
    """25 rungs a side, none of them foreign, so every foreign house is unseen and worth [0, cut] on each side."""
    codes = [f"Z{i:02d}" for i in range(25)]
    return [("B", c, cut + i) for i, c in enumerate(codes)] + [("S", c, cut + i) for i, c in enumerate(codes)]


def test_unseen_dormant_houses_no_longer_widen_the_foreign_interval():
    levels = _full_ladder(cut=10.0)
    old = broker_bounds.cohort_net_bounds([], levels, FOREIGN_BROKERS)
    new = broker_bounds.cohort_net_bounds([], levels, foreign_bound_cohort(date(2026, 11, 20)))
    assert old.width == pytest.approx(2 * 10.0 * len(FOREIGN_BROKERS))
    assert new.width == pytest.approx(old.width - 2 * 10.0 * len(DORMANT))


class _Cur:
    """Answers score_ticker's SELECTs by table name."""

    def __init__(self, price, flows, levels):
        self.price, self.flows, self.levels, self._last = price, flows, levels, ""

    def execute(self, sql, params=None):
        self._last = sql

    def fetchone(self):
        return (self.price,)

    def fetchall(self):
        if "FROM broker_flows" in self._last:
            return self.flows
        if "FROM broker_levels" in self._last:
            return self.levels
        return []


def test_score_ticker_bounds_the_foreign_institutions_without_dormant_houses():
    levels = _full_ladder(cut=10.0)
    s = sc.score_ticker(_Cur(1_000.0, [], levels), "BBCA", date(2026, 11, 20))
    lo, hi = s.divergence.foreign_institutions
    n_active = len(foreign_bound_cohort(date(2026, 11, 20)) - RETAIL_BROKERS)
    assert hi - lo == pytest.approx(2 * 10.0 * n_active)


def test_engine_and_stock_page_use_the_dated_cohort():
    assert "foreign_bound_cohort(d0, seen)" in inspect.getsource(engine._broker_metrics)
    from vg.web import stock
    assert "foreign_bound_cohort(d," in inspect.getsource(stock)


def test_the_dormant_list_and_the_cohort_rule_are_part_of_the_ruleset():
    assert "vg.sources.vektorgauss.FOREIGN_DORMANT_FROM" in ruleset.constants()
    assert "vg.sources.vektorgauss.foreign_bound_cohort" in ruleset.code_sources()


# ---- forward clock restart ----------------------------------------------------------------------------------------

def test_restart_versions_are_registered():
    versions = {h[0] for h in ruleset.RULESET_HISTORY}
    for version, tags in ruleset.FORWARD_RESTARTS:
        assert version in versions and tags


def test_every_price_conditioned_tag_restarts():
    """price_chg_5d changed (reference-price adjustment), so every tag whose rule reads the 5-day direction restarts its forward clock."""
    restarted = {t for _v, tags in ruleset.FORWARD_RESTARTS for t in tags}
    assert research.PRICE_CONDITIONED <= restarted


def test_every_tag_on_the_certain_foreign_bounds_restarts():
    restarted = {t for _v, tags in ruleset.FORWARD_RESTARTS for t in tags}
    assert {"BROKER2-ASING-AKUM", "BROKER2-ASING-DIST", "BROKER2-DOMISILI-KONFIRM", "BROKER2-DOMISILI-DIVERGEN", "FOREIGN-INST2"} <= restarted
    assert "DOM-RETAIL2" not in restarted          # the retail cohort's bounds did not change


def test_restarted_tags_are_real_tags():
    known = set(glossary.TAGS)
    for _v, tags in ruleset.FORWARD_RESTARTS:
        assert set(tags) <= known, set(tags) - known


def test_eval_source_filters_old_rows_of_restarted_tags_in_the_forward_part_only():
    pre, fwd = engine.EVAL_SOURCE.split("UNION ALL")
    cond = ruleset.forward_restart_sql("ss")
    assert cond in fwd and "ruleset_version" not in pre
    assert "COALESCE(ss.ruleset_version, '') < '2026-11-21.1'" in cond    # NULL (before BL-01) counts as old
    assert "'MARKUP'" in cond and "'FOREIGN-INST2'" in cond


# ---- KSEI v1 retired from the verdicts ----------------------------------------------------------------------------

def test_ksei_v1_tags_are_retired_from_every_verdict():
    assert set(ruleset.VERDICT_RETIRED) == {"KSEI-INST-AKUM", "KSEI-RITEL-EXIT", "KSEI-KONFIRM", "KSEI-DIVERGEN"}
    pre, fwd = engine.EVAL_SOURCE.split("UNION ALL")
    assert ruleset.verdict_retired_sql("tag") in pre
    assert ruleset.verdict_retired_sql("ss.tag") in fwd
    assert "verdict_retired_sql('sl.tag')" in inspect.getsource(risk_eval)


def test_the_retired_tags_still_fire_and_are_still_stored():
    """Retiring is about the verdict pages only: the engine keeps emitting the tags so their history does not break."""
    c = engine.Components(ticker="X", close=1.0)
    c.ksei_inst_d3m, c.ksei_indiv_d3m = 0.02, -0.02
    assert {"KSEI-INST-AKUM", "KSEI-RITEL-EXIT"} <= set(engine._classify(c))


def test_the_glossary_says_they_are_retired():
    for tag in ruleset.VERDICT_RETIRED:
        assert "Retired from the verdict pages" in glossary.TAGS[tag].caveat, tag


def test_the_v2_replacements_are_not_retired():
    assert not {"KSEI2-INST-AKUM", "KSEI2-RITEL-EXIT", "KSEI2-KONFIRM", "KSEI2-DIVERGEN"} & set(ruleset.VERDICT_RETIRED)
