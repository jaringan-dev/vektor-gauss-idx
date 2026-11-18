"""Offline tests for the vektorgauss broker-summary source."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from vg.sources import vektorgauss
from vg.sources.vektorgauss import VgBrokerSummarySource

# Trimmed from a real 2026-09-27 response: one foreign house (YU=CGS, in the seed
# FOREIGN_BROKERS set) and one domestic (NI=BNI). nval = bval - sval.
_SAMPLE = (
    b'{"stock_code":"BBCA","brokers":['
    b'{"broker_code":"YU","broker_name":"CGS INTERNATIONAL SEKURITAS INDONESIA",'
    b'"bval":245992925000,"bvol":39450200,"bfrq":3068,"sfrq":199,'
    b'"sval":7515232500,"svol":1205400,"nval":238477692500,"nvol":38244800},'
    b'{"broker_code":"NI","broker_name":"BNI SEKURITAS",'
    b'"bval":16204435000,"bvol":2598600,"bfrq":359,"sfrq":148,'
    b'"sval":1830130000,"svol":293100,"nval":14374305000,"nvol":2305500}]}'
)


def test_parse_maps_fields_and_derives_avg():
    rows = VgBrokerSummarySource._parse(_SAMPLE)
    assert len(rows) == 2
    yu = next(r for r in rows if r.broker_code == "YU")
    assert yu.buy_val == Decimal("245992925000")
    assert yu.buy_freq == Decimal("3068")
    assert yu.net_val == Decimal("238477692500")
    # buy_avg = buy_val / buy_vol (IDR per share)
    assert yu.buy_avg == Decimal("245992925000") / Decimal("39450200")


def test_origin_flag_from_static_map():
    rows = {r.broker_code: r for r in VgBrokerSummarySource._parse(_SAMPLE)}
    assert "YU" in vektorgauss.FOREIGN_BROKERS
    assert rows["YU"].side_flag == "F"      # seeded foreign house
    assert rows["NI"].side_flag == "D"      # not in the map -> domestic


def test_all_rows_are_all_board():
    for r in VgBrokerSummarySource._parse(_SAMPLE):
        assert r.board == "ALL"             # feed does not split RG/NG/TN


def test_fetch_injected_ok():
    src = VgBrokerSummarySource()
    src._download = lambda ticker, on_date=None: _SAMPLE
    res = src.fetch(date(2026, 9, 27), "bbca")
    assert res.status == "ok"
    assert res.ticker == "BBCA"             # normalized upper
    assert len(res.rows) == 2
    assert res.source_tier == 3


def test_fetch_empty_is_no_data():
    src = VgBrokerSummarySource()
    src._download = lambda ticker, on_date=None: b'{"stock_code":"XXXX","brokers":[]}'
    res = src.fetch(date(2026, 9, 27), "XXXX")
    assert res.status == "no_data"
    assert res.rows == []


def test_fetch_latest_day_path_calls_download_without_a_date():
    """Back-compat guard: the default path must call _download(ticker) with NO extra argument
    (db37921 once broke this by always passing on_date=, which erred every one-arg override)."""
    src = VgBrokerSummarySource()
    seen = []
    src._download = lambda ticker, **kw: seen.append(kw) or _SAMPLE
    assert src.fetch(date(2026, 9, 27), "BBCA").status == "ok"
    assert seen == [{}]


def test_fetch_use_date_pins_the_requested_day():
    src = VgBrokerSummarySource()
    seen = []
    src._download = lambda ticker, on_date=None: seen.append(on_date) or _SAMPLE
    res = src.fetch(date(2026, 7, 15), "BBCA", use_date=True)
    assert res.status == "ok"
    assert seen == [date(2026, 7, 15)]


def _dated(end: str) -> bytes:
    return _SAMPLE.replace(b'{"stock_code":"BBCA",', b'{"stock_code":"BBCA","broker_end_date":"' + end.encode() + b'",', 1)


def test_fetch_refuses_a_table_the_feed_dated_for_another_day():
    """2026-11-03 19:19: the 'latest day' call still served 2 Nov and it was stored under 3 Nov (every row a copy)."""
    src = VgBrokerSummarySource()
    src._download = lambda ticker, **kw: _dated("2026-11-02")
    res = src.fetch(date(2026, 11, 3), "BBCA")
    assert res.status == "no_data" and not res.rows and "stale" in res.detail and "2026-11-02" in res.detail


def test_fetch_accepts_a_table_dated_for_the_requested_day_and_one_without_a_date():
    src = VgBrokerSummarySource()
    src._download = lambda ticker, **kw: _dated("2026-11-03")
    assert src.fetch(date(2026, 11, 3), "BBCA").status == "ok"
    src._download = lambda ticker, **kw: _SAMPLE                     # no date in the response: nothing to compare, accept
    assert src.fetch(date(2026, 11, 3), "BBCA").status == "ok"


def test_download_sends_start_equals_end_only_for_a_dated_pull(monkeypatch):
    captured = {}

    class _Resp:
        status_code = 200
        content = b"{}"

        def raise_for_status(self):
            pass

    def fake_get(url, headers=None, params=None, timeout=None):
        captured["params"] = params
        return _Resp()

    monkeypatch.setattr(vektorgauss.httpx, "get", fake_get)
    monkeypatch.setattr(vektorgauss.CONFIG, "feed_base_url", "http://feed.test")
    monkeypatch.setattr(vektorgauss.CONFIG, "feed_api_key", "k")
    src = VgBrokerSummarySource()

    src._download("bbca", on_date=date(2026, 7, 15))
    assert captured["params"] == {"start_date": "2026-07-15", "end_date": "2026-07-15"}

    src._download("bbca")
    assert captured["params"] is None       # latest-day request carries no date parameters


class _Reply:
    def __init__(self, status: int):
        self.status_code = status
        self.content = b"{}"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise vektorgauss.httpx.HTTPStatusError(
                f"{self.status_code}", request=None, response=self)  # type: ignore[arg-type]


def _feed_that_answers(monkeypatch, *answers):
    """Make httpx.get return/raise `answers` in order; returns the list of calls made."""
    calls: list[int] = []
    queue = list(answers)

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append(1)
        a = queue.pop(0)
        if isinstance(a, Exception):
            raise a
        return _Reply(a)

    monkeypatch.setattr(vektorgauss.httpx, "get", fake_get)
    monkeypatch.setattr(vektorgauss.time, "sleep", lambda s: None)
    monkeypatch.setattr(vektorgauss.CONFIG, "feed_base_url", "http://feed.test")
    monkeypatch.setattr(vektorgauss.CONFIG, "feed_api_key", "k")
    return calls


def test_download_asks_again_after_a_502_and_after_a_dropped_connection(monkeypatch):
    calls = _feed_that_answers(monkeypatch, 502, vektorgauss.httpx.ConnectError("dns"), 200)
    assert VgBrokerSummarySource()._download("BBCA") == b"{}"
    assert len(calls) == 3


def test_download_gives_up_after_three_tries_and_reports_the_502(monkeypatch):
    calls = _feed_that_answers(monkeypatch, 502, 502, 502)
    res = VgBrokerSummarySource().fetch(date(2026, 11, 4), "BBCA")
    assert res.status == "error" and "502" in res.detail
    assert len(calls) == 3


def test_download_raises_the_network_error_when_every_try_drops(monkeypatch):
    err = vektorgauss.httpx.ConnectError("dns")
    calls = _feed_that_answers(monkeypatch, err, err, err)
    res = VgBrokerSummarySource().fetch(date(2026, 11, 4), "BBCA")
    assert res.status == "error" and "ConnectError" in res.detail
    assert len(calls) == 3


def test_download_does_not_retry_a_4xx(monkeypatch):
    calls = _feed_that_answers(monkeypatch, 429)
    res = VgBrokerSummarySource().fetch(date(2026, 11, 4), "BBCA")
    assert res.status == "error" and "429" in res.detail
    assert len(calls) == 1                  # quota/ban: asking again would only make it worse


# --- broker inventory (broker-accumulation) ---------------------------------
_INV = (
    b'{"stock_code":"BBCA","start_date":"2026-06-03","end_date":"2026-06-04",'
    b'"series":[{"broker_code":"AK","broker_name":"UBS","points":['
    b'{"date":"2026-06-03","nval":-99362772500,"nvol":-17556000,"cum_nval":-99362772500,"bavg":5646.05,"savg":5650.26},'
    b'{"date":"2026-06-04","nval":10000000,"nvol":1600,"cum_nval":-99352772500,"bavg":5660.0,"savg":5655.0}]}]}'
)


def test_inventory_parse_cumulative_and_fields():
    from vg.sources.vektorgauss import VgBrokerInventorySource
    rows = VgBrokerInventorySource._parse(_INV)
    assert len(rows) == 2
    r0, r1 = rows
    assert r0.broker_code == "AK"
    assert str(r0.bar_date) == "2026-06-03"
    assert r0.net_val == Decimal("-99362772500")
    assert r0.cum_net_val == Decimal("-99362772500")
    # running inventory carries forward
    assert r1.cum_net_val == Decimal("-99352772500")


def test_inventory_fetch_injected():
    from datetime import date
    from vg.sources.vektorgauss import VgBrokerInventorySource
    src = VgBrokerInventorySource()
    src._download = lambda t: _INV
    res = src.fetch("bbca")
    assert res.status == "ok" and res.ticker == "BBCA" and res.source_tier == 3
    assert len(res.rows) == 2


# --- done-details local aggregation ----------------------------------------
def test_done_ticks_aggregate_by_price_with_aggressor_and_foreign():
    from vg.sources.vektorgauss import _agg_done_ticks
    ticks = [
        {"market_board": "RG", "price_num": 6225, "qty_num": 10, "value_raw": 6_225_000,
         "action": "BUY", "buyer_type": "F", "seller_type": "D"},
        {"market_board": "RG", "price_num": 6225, "qty_num": 5, "value_raw": 3_112_500,
         "action": "SELL", "buyer_type": "D", "seller_type": "F"},
        {"market_board": "NG", "price_num": 6200, "qty_num": 100, "value_raw": 62_000_000,
         "action": "BUY", "buyer_type": "D", "seller_type": "D"},
    ]
    agg: dict = {}
    _agg_done_ticks(ticks, agg)
    rg = agg[("RG", 6225)]
    assert rg["qty"] == 15 and rg["trades"] == 2
    assert rg["ba"] == 10 and rg["sa"] == 5          # aggressor split
    assert rg["fb"] == 10 and rg["fs"] == 5          # foreign buy/sell split
    assert agg[("NG", 6200)]["qty"] == 100


def test_done_details_keeps_every_page_raw_and_they_unpack_to_the_same_ticks(monkeypatch):
    """User directive 10 Nov 2026: the ticks are the research record; done_by_price is only an aggregate of them."""
    pages = {
        1: b'{"total_pages":2,"date":"2026-11-06","data":[{"market_board":"RG","price_num":6225,"qty_num":10,"value_raw":62250,"action":"BUY"}]}',
        2: b'{"total_pages":2,"data":[{"market_board":"RG","price_num":6200,\n"qty_num":5,"value_raw":31000,"action":"SELL"}]}',
    }

    class _Resp:
        status_code = 200

        def __init__(self, body):
            self.content = body

        def raise_for_status(self):
            pass

    monkeypatch.setattr(vektorgauss.httpx, "get", lambda url, headers=None, params=None, timeout=None: _Resp(pages[params["page"]]))
    monkeypatch.setattr(vektorgauss.CONFIG, "feed_base_url", "http://feed.test")
    monkeypatch.setattr(vektorgauss.CONFIG, "feed_api_key", "k")
    res = vektorgauss.VgDoneDetailsSource().fetch("BBCA", None)
    assert res.status == "ok" and res.pages_fetched == 2 and res.raw_ext == "jsonl.gz"
    back = vektorgauss.unpack_pages(res.raw_bytes)
    assert [p["data"][0]["price_num"] for p in back] == [6225, 6200] and back[1]["data"][0]["qty_num"] == 5
    assert vektorgauss.pack_pages([pages[1]]) == vektorgauss.pack_pages([pages[1]])     # deterministic: identical pages dedupe
    assert vektorgauss.pack_pages([]) is None
