"""The raw-archive rule (user directive 10 Nov 2026): data pulled from an API is kept for research, never only its parsed rows.

Two guards a new collector cannot slip past unnoticed:
  * every source class hands its raw bytes to the collector (its fetch result has a `raw_bytes` field);
  * every module that calls a source also stores raw bytes (artifacts.store, directly or through a helper that does).
"""

from __future__ import annotations

import dataclasses
import importlib
import inspect
import pkgutil
import re
import typing
from pathlib import Path

import vg.sources as sources_pkg

SRC = Path(__file__).resolve().parents[1] / "src" / "vg"
# Calls that reach an external API from a collector module.
_FETCH = re.compile(r"Source\([^)]*\)\.fetch\(|\bsrc\.fetch_pdf\(|\bsrc\._download\(|ws_connect\(")
# Ways a module keeps the bytes: the archive itself, collect.py's helper, brokerfull's helper, the recorder's tape.
_STORE = re.compile(r"artifacts\.store\(|_store_raw\(|\barchive\(|RawTape\(")


def _source_classes():
    for m in pkgutil.iter_modules(sources_pkg.__path__):
        mod = importlib.import_module(f"vg.sources.{m.name}")
        for name, cls in inspect.getmembers(mod, inspect.isclass):
            if cls.__module__ == mod.__name__ and callable(getattr(cls, "fetch", None)):
                yield f"{m.name}.{name}", cls


def test_every_source_returns_its_raw_bytes():
    missing = []
    for name, cls in _source_classes():
        result = typing.get_type_hints(cls.fetch).get("return")
        if not (dataclasses.is_dataclass(result) and "raw_bytes" in {f.name for f in dataclasses.fields(result)}):
            missing.append(f"{name} -> {getattr(result, '__name__', result)}")
    assert not missing, f"fetch results without raw_bytes (keep the response bytes for the archive): {missing}"


def test_every_module_that_calls_an_api_also_archives_the_bytes():
    offenders = []
    for py in sorted(SRC.rglob("*.py")):
        if "sources" in py.parts or "web" in py.parts:
            continue                                  # sources fetch (they return the bytes); web pages never call an API
        text = py.read_text(encoding="utf-8")
        if _FETCH.search(text) and not _STORE.search(text):
            offenders.append(str(py.relative_to(SRC)))
    assert not offenders, f"modules that fetch from an API without archiving raw bytes: {offenders}"


def test_the_rule_detector_sees_a_violation():
    assert _FETCH.search("res = VgFooSource().fetch(day)") and not _STORE.search("rows = parse(res)")
    assert _STORE.search("art = _store_raw(res.source, sd, res.raw_bytes)")
