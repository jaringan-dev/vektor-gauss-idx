"""No test reaches a real database (conftest._no_live_database, 6 Dec 2026).

A page test that forgot to fake one loader used to open the database named in the machine's .env: on CI there is none and the connection
was refused at once, but on the owner's PC the address did not answer and psycopg.connect (no timeout) hung the whole suite for hours
(test_retail_research::test_home_boxes_follow_the_weekly_result, via the Top movers cards of `/`). Had the address answered, the test
would have read live data instead."""

import time

import pytest

psycopg = pytest.importorskip("psycopg")


def test_opening_the_database_fails_at_once_with_the_error_of_a_database_that_is_down():
    from vg.db import connect

    t0 = time.monotonic()
    with pytest.raises(psycopg.OperationalError, match="tests never open a real database"):
        with connect():
            pass
    assert time.monotonic() - t0 < 1.0                      # no network attempt at all, on any machine


def test_a_test_can_still_install_its_own_fake_database(monkeypatch):
    import vg.db

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(vg.db, "connect", lambda: _Conn())  # the pattern the page tests use (test_web_home, test_web_market ...)
    with vg.db.connect() as conn:
        assert isinstance(conn, _Conn)
