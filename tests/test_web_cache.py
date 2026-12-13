"""TTLCache (vg.web.cache) — pure, injected clock, no DB."""

import pytest

from vg.web.cache import TTLCache


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _cache(ttl=600):
    clock = Clock()
    return TTLCache(ttl, clock=clock, wall=lambda: 5_000_000 + clock.t), clock


def test_second_call_within_ttl_is_a_hit_and_does_not_recompute():
    cache, _ = _cache()
    calls = []
    v1, _, hit1 = cache.get_or_compute("k", lambda: calls.append(1) or "A")
    v2, _, hit2 = cache.get_or_compute("k", lambda: calls.append(1) or "B")
    assert (v1, hit1) == ("A", False)
    assert (v2, hit2) == ("A", True)
    assert len(calls) == 1


def test_expires_after_ttl():
    cache, clock = _cache(ttl=600)
    cache.get_or_compute("k", lambda: "old")
    clock.t += 601
    v, _, hit = cache.get_or_compute("k", lambda: "new")
    assert (v, hit) == ("new", False)


def test_still_fresh_just_before_ttl():
    cache, clock = _cache(ttl=600)
    cache.get_or_compute("k", lambda: "old")
    clock.t += 599
    assert cache.get_or_compute("k", lambda: "new")[2] is True


def test_version_change_invalidates_even_inside_ttl():
    """backfill-outcomes changes the version token -> numbers must be recomputed at once."""
    cache, _ = _cache()
    cache.get_or_compute("k", lambda: "v1-data", version=("ts1", 100))
    v, _, hit = cache.get_or_compute("k", lambda: "v2-data", version=("ts2", 101))
    assert (v, hit) == ("v2-data", False)


def test_fresh_flag_bypasses_cache_and_refreshes_it():
    cache, _ = _cache()
    cache.get_or_compute("k", lambda: "old")
    v, _, hit = cache.get_or_compute("k", lambda: "forced", fresh=True)
    assert (v, hit) == ("forced", False)
    assert cache.get_or_compute("k", lambda: "x")[0] == "forced"


def test_keys_are_independent():
    cache, _ = _cache()
    cache.get_or_compute(("tracker", None), lambda: "insample")
    v, _, hit = cache.get_or_compute(("tracker", "2026-09-04"), lambda: "forward")
    assert (v, hit) == ("forward", False)


def test_reports_when_value_was_computed():
    cache, clock = _cache()
    _, t_first, _ = cache.get_or_compute("k", lambda: "A")
    clock.t += 120
    _, t_again, hit = cache.get_or_compute("k", lambda: "B")
    assert hit is True
    assert t_again == t_first  # still the ORIGINAL computation time, not "now"


def test_failed_compute_raises_and_is_not_cached():
    cache, _ = _cache()

    def boom():
        raise RuntimeError("db down")

    with pytest.raises(RuntimeError):
        cache.get_or_compute("k", boom)
    v, _, hit = cache.get_or_compute("k", lambda: "recovered")
    assert (v, hit) == ("recovered", False)


def test_clear():
    cache, _ = _cache()
    cache.get_or_compute("k", lambda: "A")
    cache.clear()
    assert cache.get_or_compute("k", lambda: "B")[2] is False


# ---- stale-while-revalidate (13 Nov 2026): a visitor never waits for a rebuild once a value exists -------------------------------------

def _swr(ttl=600):
    clock = Clock()
    queued = []
    cache = TTLCache(ttl, clock=clock, wall=lambda: 5_000_000 + clock.t, serve_stale=True, background=queued.append)
    return cache, clock, queued


def test_stale_value_is_returned_at_once_and_rebuilt_in_the_background():
    cache, clock, queued = _swr(ttl=600)
    cache.get_or_compute("k", lambda: "old")
    clock.t += 601
    calls = []
    v, wall, hit = cache.get_or_compute("k", lambda: calls.append(1) or "new")
    assert (v, hit) == ("old", True) and calls == []                   # answered from the old value, nothing computed yet
    assert wall == 5_000_000 + 1000.0                                  # still stamped with when it was really built
    assert len(queued) == 1
    queued.pop()()                                                     # the background rebuild runs
    v, _, hit = cache.get_or_compute("k", lambda: "never")
    assert (v, hit) == ("new", True) and calls == [1]


def test_only_one_rebuild_per_key_runs_at_a_time():
    cache, clock, queued = _swr(ttl=10)
    cache.get_or_compute("k", lambda: "old")
    clock.t += 11
    for _ in range(5):
        cache.get_or_compute("k", lambda: "new")
    assert len(queued) == 1
    queued.pop()()
    clock.t += 11
    cache.get_or_compute("k", lambda: "newer")                         # the key is free again once the rebuild finished
    assert len(queued) == 1


def test_a_changed_version_is_also_served_stale_while_it_rebuilds():
    cache, _, queued = _swr()
    cache.get_or_compute("k", lambda: "v1", version=1)
    v, _, hit = cache.get_or_compute("k", lambda: "v2", version=2)
    assert (v, hit) == ("v1", True) and len(queued) == 1
    queued.pop()()
    assert cache.get_or_compute("k", lambda: "x", version=2)[0] == "v2"


def test_the_first_computation_still_blocks_and_fresh_still_forces_a_rebuild():
    cache, _, queued = _swr()
    assert cache.get_or_compute("k", lambda: "A") == ("A", 5_000_000 + 1000.0, False)
    v, _, hit = cache.get_or_compute("k", lambda: "B", fresh=True)
    assert (v, hit) == ("B", False) and queued == []


def test_a_failed_background_rebuild_keeps_the_old_value_and_allows_another_try():
    cache, clock, queued = _swr(ttl=10)
    cache.get_or_compute("k", lambda: "old")
    clock.t += 11

    def boom():
        raise RuntimeError("db down")

    cache.get_or_compute("k", boom)
    queued.pop()()                                                     # swallowed, nothing raised
    v, _, hit = cache.get_or_compute("k", lambda: "retry")
    assert (v, hit) == ("old", True) and len(queued) == 1              # still the old value, and a new rebuild was queued


def test_a_failed_background_rebuild_is_logged_with_its_error(caplog):
    """Review 13 Dec 2026: the failure used to be swallowed without a trace, so a page could serve old data for hours unseen."""
    cache, clock, queued = _swr(ttl=10)
    cache.get_or_compute("stock:BBCA", lambda: "old")
    clock.t += 11

    def boom():
        raise RuntimeError("db down")

    cache.get_or_compute("stock:BBCA", boom)
    with caplog.at_level("ERROR", logger="vg.web.cache"):
        queued.pop()()
    recs = [r for r in caplog.records if r.name == "vg.web.cache"]
    assert len(recs) == 1 and "stock:BBCA" in recs[0].getMessage()
    assert recs[0].exc_info and "db down" in str(recs[0].exc_info[1])   # the traceback is in the log


def test_the_default_cache_is_unchanged_it_blocks_on_expiry():
    cache, clock = _cache(ttl=10)
    cache.get_or_compute("k", lambda: "old")
    clock.t += 11
    assert cache.get_or_compute("k", lambda: "new") == ("new", 5_000_000 + clock.t, False)


def test_max_entries_drops_the_oldest_first():
    clock = Clock()
    cache = TTLCache(600, clock=clock, wall=lambda: clock.t, max_entries=3)
    for i in range(5):
        clock.t += 1
        cache.get_or_compute(i, lambda i=i: i)
    assert sorted(cache._entries) == [2, 3, 4]


# ---- new data waits, old data does not (24 Nov 2026) --------------------------------------------------------------------------------
# The pages pass the newest run_log id as the version. A changed id means the evening run wrote new rows: showing the old value then made
# the owner reload twice after every EOD. A plain expiry with the same id is still answered at once.

def _swr_wait(ttl=600):
    clock = Clock()
    queued = []
    cache = TTLCache(ttl, clock=clock, wall=lambda: 5_000_000 + clock.t, serve_stale=True, background=queued.append,
                     wait_on_new_version=True)
    return cache, clock, queued


def test_new_data_version_is_rebuilt_while_the_visitor_waits():
    cache, _, queued = _swr_wait()
    cache.get_or_compute("k", lambda: "before the run", version=100)
    v, _, hit = cache.get_or_compute("k", lambda: "after the run", version=101)
    assert (v, hit) == ("after the run", False) and queued == []       # the first visit after the run already sees the new rows
    assert cache.get_or_compute("k", lambda: "never", version=101)[:3:2] == ("after the run", True)


def test_same_data_version_past_the_ttl_is_still_served_stale():
    cache, clock, queued = _swr_wait(ttl=300)
    cache.get_or_compute("k", lambda: "built", version=7)
    clock.t += 301
    v, _, hit = cache.get_or_compute("k", lambda: "rebuilt", version=7)
    assert (v, hit) == ("built", True) and len(queued) == 1            # nothing changed in the data: no visitor waits


def test_without_the_flag_a_new_version_is_still_served_stale():
    cache, _, queued = _swr()                                          # the eval cache keeps its old behaviour (2.9 s rebuild)
    cache.get_or_compute("k", lambda: "v1", version=1)
    assert cache.get_or_compute("k", lambda: "v2", version=2)[0] == "v1" and len(queued) == 1


def test_two_cold_requests_for_the_same_key_compute_once():
    # 6 Dec 2026: after a restart the warm-up thread and the first visitor both ran the tracker's queries; side by side on the 2-core
    # VPS each took twice as long (first visit 43 s). The second request must wait for the first one's result.
    import threading

    c = TTLCache(ttl_seconds=60)
    started, release, calls, got = threading.Event(), threading.Event(), [], []

    def slow():
        calls.append(1)
        started.set()
        release.wait(5)
        return "rows"

    first = threading.Thread(target=lambda: got.append(c.get_or_compute("k", slow, version=1)[0]))
    first.start()
    assert started.wait(5)
    second = threading.Thread(target=lambda: got.append(c.get_or_compute("k", slow, version=1)[0]))
    second.start()
    second.join(0.2)
    assert second.is_alive()                       # waiting for the first computation, not running its own
    release.set()
    first.join(5)
    second.join(5)
    assert len(calls) == 1 and got == ["rows", "rows"]


def test_a_waiter_computes_itself_when_the_first_computation_fails():
    import threading

    c = TTLCache(ttl_seconds=60)
    started, release, got = threading.Event(), threading.Event(), []

    def boom():
        started.set()
        release.wait(5)
        raise RuntimeError("db down")

    def run_first():
        try:
            c.get_or_compute("k", boom)
        except RuntimeError:
            got.append("first failed")

    first = threading.Thread(target=run_first)
    first.start()
    assert started.wait(5)
    second = threading.Thread(target=lambda: got.append(c.get_or_compute("k", lambda: "ok")[0]))
    second.start()
    release.set()
    first.join(5)
    second.join(5)
    assert sorted(got) == ["first failed", "ok"]


def test_a_different_version_does_not_wait_for_the_old_one():
    import threading

    c = TTLCache(ttl_seconds=60)
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return "old"

    t = threading.Thread(target=lambda: c.get_or_compute("k", slow, version=1))
    t.start()
    assert started.wait(5)
    assert c.get_or_compute("k", lambda: "new", version=2)[0] == "new"      # did not block on version 1
    release.set()
    t.join(5)
