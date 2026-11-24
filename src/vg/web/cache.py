"""Tiny thread-safe TTL cache for slow, rarely-changing read queries (checklist B1).

Why: the tracker's in-sample table runs `engine.eval_tags()` over the whole history
(~2.9s) on every page load, yet the answer only changes after `vg compute` /
`vg backfill-outcomes`. We cache it, invalidate on a cheap `version` token, and always
report WHEN the value was computed so the page never hides that it is cached
(RENCANA-UI-UX §2: honest numbers).

Pure stdlib, no DB — unit-testable with an injected clock.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Hashable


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
        `compute` runs outside the lock so one slow query never blocks other keys; two
        simultaneous cold requests may both compute — harmless for read-only queries.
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
        entry = self._store(key, compute, version)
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
        except Exception:  # noqa: BLE001 — a failed rebuild keeps the old value; the next visit tries again
            pass
        finally:
            with self._lock:
                self._refreshing.discard(key)

    @staticmethod
    def _thread(fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True, name="vg-cache-refresh").start()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
