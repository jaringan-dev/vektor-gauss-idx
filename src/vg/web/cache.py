"""Tiny thread-safe TTL cache for slow, rarely-changing read queries (checklist B1).

Why: the tracker's in-sample table runs `engine.eval_tags()` over the whole history
(~2.9s) on every page load, yet the answer only changes after `vg compute` /
`vg backfill-outcomes`. We cache it, invalidate on a cheap `version` token, and always
report WHEN the value was computed so the page never hides that it is cached
(RENCANA-UI-UX §2: honest numbers).

Pure stdlib, no DB — unit-testable with an injected clock.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Hashable

log = logging.getLogger(__name__)


@dataclass
class _Entry:
    mono: float       # monotonic time it was computed (for TTL)
    wall: float       # wall-clock epoch it was computed (for display)
    version: Any
    value: Any


class TTLCache:
    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        serve_stale: bool = False,
        background: Callable[[Callable[[], None]], None] | None = None,
        max_entries: int | None = None,
        wait_on_new_version: bool = False,
    ):
        """`serve_stale=True` (stale-while-revalidate, 13 Nov 2026): once a value exists, a visitor NEVER waits for the recompute. An expired
        (or version-changed) value is returned at once, flagged as a cache hit with its original computed-at stamp (the page still prints
        when the numbers were built), and ONE background thread per key rebuilds it. Only the very first computation blocks. `background`
        runs the refresh (default: a daemon thread); tests inject a synchronous one. `max_entries` bounds memory for caches keyed by something a
        visitor chooses (a ticker): past it the oldest entries are dropped first.

        `wait_on_new_version=True` (24 Nov 2026): a changed `version` means the stored data itself changed (the pages pass the newest
        run_log id), so the old value is wrong, not merely old: the visitor waits for the rebuild instead of being shown it. Only a plain
        expiry with the same version is still served stale. Without it, the first visit after the evening run showed the numbers from
        before the run and the owner had to reload twice."""
        self.ttl = ttl_seconds
        self.wait_on_new_version = wait_on_new_version
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._entries: dict[Hashable, _Entry] = {}
        self.serve_stale = serve_stale
        self.max_entries = max_entries
        self._refreshing: set[Hashable] = set()
        # Single flight (6 Dec 2026): {key: (version, Event)} of the computations a visitor is waiting for. A second visitor asking for
        # the same key and version while it runs waits for that result instead of starting the same queries again. On the 2-core VPS two
        # copies of the tracker's queries ran side by side took twice as long each (eval_tags 10 -> 21 s, load_stats 14 -> 22.5 s): the
        # first visit after a restart, racing the warm-up thread, took 43 s.
        self._inflight: dict[Hashable, tuple[Any, threading.Event]] = {}
        self._background = background or self._thread

    def get_or_compute(
        self,
        key: Hashable,
        compute: Callable[[], Any],
        *,
        version: Any = None,
        fresh: bool = False,
    ) -> tuple[Any, float, bool]:
        """Return (value, computed_at_epoch, was_cache_hit).

        A stored value is reused only if it is younger than the TTL AND its `version`
        token still matches the caller's current one AND `fresh` is not requested.
        `compute` runs outside the lock so one slow query never blocks other keys. Two simultaneous
        cold requests for the same key and version compute ONCE: the second waits for the first
        (single flight); if the first fails, the second computes itself. `fresh` always computes.
        """
        now = self._clock()
        start_refresh = False
        stale = None
        with self._lock:
            e = self._entries.get(key)
            if e is not None and not fresh:
                if e.version == version and now - e.mono < self.ttl:
                    return e.value, e.wall, True
                if self.serve_stale and not (self.wait_on_new_version and e.version != version):
                    # expired (or version moved on a cache that allows it): answer now, rebuild behind the visitor's back
                    if key not in self._refreshing:
                        self._refreshing.add(key)
                        start_refresh = True
                    stale = (e.value, e.wall, True)
        if stale is not None:
            if start_refresh:
                self._background(lambda: self._refresh(key, compute, version))
            return stale
        if fresh:
            entry = self._store(key, compute, version)
            return entry.value, entry.wall, False
        with self._lock:
            running = self._inflight.get(key)
            if running is not None and running[0] == version:
                done, leader = running[1], False
            else:
                done, leader = threading.Event(), True
                self._inflight[key] = (version, done)
        if not leader:
            done.wait()
            with self._lock:
                e = self._entries.get(key)
                if e is not None and e.version == version:
                    return e.value, e.wall, False
            entry = self._store(key, compute, version)          # the first computation failed: try ourselves (its error was its own)
            return entry.value, entry.wall, False
        try:
            entry = self._store(key, compute, version)
        finally:
            with self._lock:
                if self._inflight.get(key, (None, None))[1] is done:
                    del self._inflight[key]
            done.set()
        return entry.value, entry.wall, False

    def _store(self, key: Hashable, compute: Callable[[], Any], version: Any) -> _Entry:
        value = compute()
        entry = _Entry(self._clock(), self._wall(), version, value)
        with self._lock:
            self._entries[key] = entry
            if self.max_entries is not None and len(self._entries) > self.max_entries:
                for old in sorted(self._entries, key=lambda k: self._entries[k].mono)[: len(self._entries) - self.max_entries]:
                    del self._entries[old]
        return entry

    def _refresh(self, key: Hashable, compute: Callable[[], Any], version: Any) -> None:
        try:
            self._store(key, compute, version)
        except Exception:  # noqa: BLE001 — a failed rebuild keeps the old value; the next visit tries again, but the error is logged
            log.exception("cache: background rebuild of %r failed; the old value stays", key)
        finally:
            with self._lock:
                self._refreshing.discard(key)

    @staticmethod
    def _thread(fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True, name="vg-cache-refresh").start()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
