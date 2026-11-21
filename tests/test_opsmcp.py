"""`vg ops-mcp` (src/vg/opsmcp.py): what the chat agent may and may not do. No database, no network, no Telegram here."""
from __future__ import annotations

import fcntl
import inspect
import os
import re
from datetime import datetime

import pytest

from vg import opsmcp
from vg.__main__ import build_parser


@pytest.fixture
def ops(tmp_path, monkeypatch):
    """A clean pending-code store, a recorder in place of Telegram, a recorder in place of `vg` sub-processes, no EOD running."""
    sent: list[str] = []
    ran: list[list[str]] = []
    monkeypatch.setenv("VG_OPS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(opsmcp, "_deliver_code", sent.append)
    monkeypatch.setattr(opsmcp, "run_vg", lambda argv, timeout=120: ran.append(argv) or "ok")
    monkeypatch.setattr(opsmcp, "eod_running", lambda lock=None: False)
    monkeypatch.setattr(opsmcp, "in_eod_window", lambda now=None: False)
    monkeypatch.setattr(opsmcp, "REQUEST_GAP", 0)
    return sent, ran


def _code(sent: list[str]) -> str:
    return re.search(r"<b>(\d{6})</b>", sent[-1]).group(1)


# ---- the tool list ----------------------------------------------------------------------------------------------------------------

def test_the_tool_list_is_fixed_and_has_no_shell_or_file_tool():
    names = [f.__name__ for f in opsmcp.TOOLS]
    assert names == ["status", "digest_pratinjau", "evaluasi_sinyal", "paper_report", "musiman", "kepemilikan", "kalkulator_posisi",
                     "mutu_data", "audit_data", "hasil_riset", "log", "riwayat_run", "sistem", "rencana_backfill", "watchlist",
                     "skema", "sql_baca", "minta_aksi", "jalankan_aksi"]
    assert all(f.__doc__ for f in opsmcp.TOOLS)                   # the docstring is what the model reads
    assert list(opsmcp.ACTIONS) == ["kirim_digest", "kirim_status", "restart_web", "jalankan_ulang_eod", "isi_harga_satu_saham",
                                    "watchlist_tambah", "watchlist_hapus"]


def test_every_action_is_named_in_the_request_tool_description():
    assert all(name in opsmcp.minta_aksi.__doc__ for name in opsmcp.ACTIONS)


def test_read_tools_only_run_commands_that_spend_no_quota_and_send_nothing(ops):
    _sent, ran = ops
    opsmcp.digest_pratinjau()
    opsmcp.digest_pratinjau(mingguan=True)
    opsmcp.evaluasi_sinyal("2026-11-09")
    opsmcp.paper_report()
    opsmcp.musiman("ihsg")
    opsmcp.kepemilikan("bbca", 999)
    opsmcp.kalkulator_posisi(1000, 950, 1100)
    opsmcp.audit_data()
    opsmcp.rencana_backfill()
    assert ran == [["digest", "--dry-run"], ["digest", "--dry-run", "--weekly"], ["eval", "--since", "2026-11-09"], ["paper-report"],
                   ["season", "IHSG"], ["ownership", "BBCA", "--months", "60"],
                   ["calc", "--entry", "1000.0", "--sl", "950.0", "--target", "1100.0"], ["audit-data"],
                   ["broker-deep", "--plan", "--liquid-first"], ["broker-illiquid", "--plan"]]
    parser = build_parser()
    for argv in ran:                                              # each one is a real `vg` command line
        parser.parse_args(argv)


@pytest.mark.parametrize("bad", ["BBCA; rm -rf /", "--all", "BB", "../../etc", "BBCA --apply", ""])
def test_a_stock_code_is_four_letters_or_digits_and_nothing_else(ops, bad):
    _sent, ran = ops
    for tool in (opsmcp.musiman, opsmcp.kepemilikan):
        assert opsmcp.safe(tool)(bad).startswith("GALAT")
    assert ran == []


def test_a_bad_date_never_reaches_the_command_line(ops):
    _sent, ran = ops
    assert opsmcp.safe(opsmcp.evaluasi_sinyal)("2026-11-09 --save").startswith("GALAT")
    assert ran == []


# ---- confirmation codes -----------------------------------------------------------------------------------------------------------

def test_an_action_runs_only_with_the_code_the_owner_received(ops):
    sent, ran = ops
    answer = opsmcp.minta_aksi("kirim_digest", "mingguan")
    code = _code(sent)
    assert code not in answer                                     # the model is told a code was sent, never what it is
    assert "kirim_digest mingguan" in sent[-1]                    # the owner sees exactly what the code approves
    assert ran == []
    assert opsmcp.jalankan_aksi(code).startswith("[kirim_digest mingguan]")
    assert ran == [["digest", "--weekly"]]


def test_a_code_works_once(ops):
    sent, ran = ops
    opsmcp.minta_aksi("kirim_digest")
    code = _code(sent)
    opsmcp.jalankan_aksi(code)
    assert "Tidak ada aksi" in opsmcp.jalankan_aksi(code)
    assert ran == [["digest"]]


def test_three_wrong_codes_cancel_the_request(ops):
    sent, ran = ops
    opsmcp.minta_aksi("kirim_digest")
    code = _code(sent)
    wrong = "000000" if code != "000000" else "111111"
    assert "Sisa percobaan: 2" in opsmcp.jalankan_aksi(wrong)
    assert "Sisa percobaan: 1" in opsmcp.jalankan_aksi(wrong)
    assert "dibatalkan" in opsmcp.jalankan_aksi(wrong)
    assert "Tidak ada aksi" in opsmcp.jalankan_aksi(code)         # even the right code is dead now
    assert ran == []


def test_a_code_expires(ops, monkeypatch):
    sent, ran = ops
    opsmcp.minta_aksi("kirim_digest")
    code = _code(sent)
    real = opsmcp.time.time
    monkeypatch.setattr(opsmcp.time, "time", lambda: real() + opsmcp.CODE_TTL + 1)
    assert "kedaluwarsa" in opsmcp.jalankan_aksi(code)
    assert ran == []


def test_a_new_request_replaces_the_old_code_and_its_action(ops):
    sent, ran = ops
    opsmcp.minta_aksi("kirim_digest")
    old = _code(sent)
    opsmcp.minta_aksi("isi_harga_satu_saham", "bbca")
    new = _code(sent)
    if old != new:
        assert "Kode salah" in opsmcp.jalankan_aksi(old)
    assert opsmcp.jalankan_aksi(new).startswith("[isi_harga_satu_saham BBCA]")
    assert ran == [["collect-price-history", "--ticker", "BBCA"]]


def test_the_stored_request_holds_a_hash_not_the_code_and_is_private(ops):
    sent, _ran = ops
    opsmcp.minta_aksi("kirim_digest")
    f = opsmcp._state_file()
    assert _code(sent) not in f.read_text()
    assert (f.stat().st_mode & 0o777) == 0o600


def test_unknown_actions_and_bad_arguments_send_no_code(ops):
    sent, _ran = ops
    assert "tidak ada" in opsmcp.minta_aksi("broker_deep")
    for name, arg in (("isi_harga_satu_saham", "--all"), ("restart_web", "now"), ("kirim_digest", "--date 2026-01-01")):
        assert opsmcp.safe(opsmcp.minta_aksi)(name, arg).startswith("GALAT")
    assert sent == []


def test_repeated_requests_are_slowed_down(ops, monkeypatch):
    sent, _ran = ops
    monkeypatch.setattr(opsmcp, "REQUEST_GAP", 20)
    opsmcp.minta_aksi("kirim_digest")
    assert "Tunggu" in opsmcp.minta_aksi("kirim_digest")
    assert len(sent) == 1


def test_no_telegram_means_no_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("VG_OPS_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(opsmcp, "eod_running", lambda lock=None: False)
    from vg import telegram

    monkeypatch.setattr(telegram.CONFIG, "telegram_bot_token", "")
    assert "GALAT" in opsmcp.safe(opsmcp.minta_aksi)("kirim_digest")
    assert opsmcp._load_pending() is None


# ---- guards -----------------------------------------------------------------------------------------------------------------------

def test_the_dashboard_is_not_restarted_in_the_eod_window(ops, monkeypatch):
    sent, _ran = ops
    monkeypatch.setattr(opsmcp, "in_eod_window", lambda now=None: True)
    assert "jendela EOD" in opsmcp.minta_aksi("restart_web")
    assert sent == []


def test_feed_and_eod_actions_are_refused_while_the_eod_runs_even_after_the_code_was_sent(ops, monkeypatch):
    sent, ran = ops
    opsmcp.minta_aksi("jalankan_ulang_eod")
    code = _code(sent)
    monkeypatch.setattr(opsmcp, "eod_running", lambda lock=None: True)
    assert "EOD sedang berjalan" in opsmcp.jalankan_aksi(code)
    assert "EOD sedang berjalan" in opsmcp.minta_aksi("isi_harga_satu_saham", "BBCA")
    assert ran == []


def test_the_eod_window_is_1845_to_2130_jakarta_time():
    at = lambda h, m: datetime(2026, 11, 16, h, m, tzinfo=opsmcp.WIB)
    assert [opsmcp.in_eod_window(at(*t)) for t in ((18, 44), (18, 45), (21, 29), (21, 30))] == [False, True, True, False]


def test_the_lock_check_sees_a_held_lock_and_never_creates_the_file(tmp_path):
    lock = tmp_path / "vg-eod.lock"
    assert opsmcp.eod_running(lock) is False
    assert not lock.exists()
    lock.touch()
    assert opsmcp.eod_running(lock) is False
    fd = os.open(lock, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        assert opsmcp.eod_running(lock) is True
    finally:
        os.close(fd)
    assert opsmcp.eod_running(lock) is False


# ---- SQL --------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sql", ["DELETE FROM price_bars", "select 1; drop table x", "UPDATE x SET a=1", "  ", "COPY x TO '/tmp/a'",
                                 "INSERT INTO x VALUES (1)", "CREATE TABLE y ()", "selectx 1"])
def test_only_one_select_statement_is_accepted(sql):
    with pytest.raises(ValueError):
        opsmcp.check_select(sql)


def test_a_select_or_with_passes_and_loses_its_trailing_semicolon():
    assert opsmcp.check_select(" SELECT 1 ; ") == "SELECT 1"
    assert opsmcp.check_select("with a as (select 1) select * from a").startswith("with")


def test_the_server_is_told_to_stop_after_201_rows():
    q = opsmcp.bounded("select * from broker_levels -- all of it")
    assert q.startswith("SELECT * FROM (\n") and q.endswith(f"\n) AS _q LIMIT {opsmcp.SQL_ROWS + 1}")
    assert opsmcp.SQL_ROWS + 1 == 201
    assert q.splitlines()[-1] == ") AS _q LIMIT 201"                      # the trailing comment ends on its own line


def test_sql_baca_sends_only_the_bounded_query(monkeypatch):
    sent = []

    class _Cur:
        description = (type("D", (), {"name": "x"})(),)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, *a):
            sent.append(sql)

        def fetchmany(self, n):
            return [(i,) for i in range(n)]

    class _Conn(_Cur):
        def cursor(self):
            return _Cur()

    monkeypatch.setattr(opsmcp, "_ro_connect", lambda: _Conn())
    out = opsmcp.sql_baca("select x from broker_levels")
    assert sent == [opsmcp.bounded("select x from broker_levels")]
    assert "lebih dari 200 baris" in out


def test_sql_is_off_until_the_read_only_role_is_configured(monkeypatch):
    monkeypatch.delenv("VG_OPS_RO_DATABASE_URL", raising=False)
    out = opsmcp.safe(opsmcp.sql_baca)("select 1")
    assert out.startswith("GALAT") and "VG_OPS_RO_DATABASE_URL" in out      # never falls back to the read-write role


# ---- output hygiene ---------------------------------------------------------------------------------------------------------------

def test_secrets_never_leave_in_a_tool_result(monkeypatch):
    from vg.config import CONFIG

    monkeypatch.setattr(CONFIG, "telegram_bot_token", "1234567890:AAExampleExampleExampleExampleExample")
    monkeypatch.setattr(CONFIG, "feed_api_key", "plainlookingkey123")
    monkeypatch.setattr(CONFIG, "database_url", "postgresql://vg:s3cretPW99@localhost:5432/vektorgauss")
    dirty = ("POST https://api.telegram.org/bot1234567890:AAExampleExampleExampleExampleExample/sendMessage failed\n"
             "X-API-Key: sk_live_abcDEF123456\nkey plainlookingkey123 used\n"
             "dsn postgresql://vg:s3cretPW99@localhost:5432/vektorgauss\nother postgres://u:hunter2hunter2@db/x\nVG_WEB_PASSWORD=abc123456789xyz")
    clean = opsmcp.redact(dirty)
    for secret in ("AAExample", "sk_live_abc", "plainlookingkey123", "s3cretPW99", "hunter2hunter2", "abc123456789xyz"):
        assert secret not in clean
    assert "api.telegram.org" in clean and "localhost:5432/vektorgauss" in clean      # the useful part survives


def test_the_log_tool_reads_only_the_four_known_logs_and_redacts_them(tmp_path, monkeypatch):
    monkeypatch.setattr(opsmcp.Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / "eod.log").write_text("\n".join(f"line {i}" for i in range(500)) + "\ncurl bot1234567890:AAExampleExampleExampleExampleExample\n")
    out = opsmcp.safe(opsmcp.log)("eod", 10)
    assert out.splitlines()[0] == "line 491" and "AAExample" not in out and len(out.splitlines()) == 10
    for name in ("../.env", "/etc/passwd", ".env", "eod.log"):
        assert opsmcp.safe(opsmcp.log)(name).startswith("GALAT")
    assert "belum ada" in opsmcp.log("weekly")


def test_long_output_is_cut_and_says_so():
    out = opsmcp.safe(lambda: "x" * 50_000)()
    assert len(out) < opsmcp.MAX_CHARS + 100 and "dipotong" in out


def test_a_failing_tool_answers_with_a_message_instead_of_raising():
    def boom() -> str:
        raise RuntimeError("connection to postgresql://vg:topsecretpw@h/db failed")

    out = opsmcp.safe(boom)()
    assert out.startswith("GALAT (RuntimeError)") and "topsecretpw" not in out


def test_the_wrapper_keeps_the_signature_the_mcp_schema_is_built_from():
    assert list(inspect.signature(opsmcp.safe(opsmcp.kepemilikan)).parameters) == ["ticker", "bulan"]


# ---- the server -------------------------------------------------------------------------------------------------------------------

def test_the_server_offers_exactly_these_tools_over_mcp():
    pytest.importorskip("mcp")
    import asyncio
    import sys
    from pathlib import Path

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    src = str(Path(opsmcp.__file__).resolve().parents[1])
    params = StdioServerParameters(command=sys.executable, args=["-m", "vg", "ops-mcp"], env={**os.environ, "PYTHONPATH": src})

    async def go():
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            bad = await session.call_tool("musiman", {"ticker": "BBCA; id"})
            return tools, bad

    tools, bad = asyncio.run(go())
    assert [t.name for t in tools] == [f.__name__ for f in opsmcp.TOOLS]
    assert all(t.description for t in tools)
    schema = tools[5].model_dump(by_alias=True)["inputSchema"]     # by alias: SDK 1.x names the attribute inputSchema, 2.x input_schema
    assert schema["required"] == ["ticker"] and set(schema["properties"]) == {"ticker", "bulan"}
    assert bad.content[0].text.startswith("GALAT (ValueError)")
