"""Weekly backup wiring (checklist G11). scripts/backup.sh runs from eod.sh with `|| true`, so a wrong
target fails silently every Sunday — these pin the target to the live repo."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE_REPO = "jaringan-dev/vektor-gauss-idx"
DEAD_REPO = "jaringan-bot/vektor-gauss"          # account suspended: every `gh release create` is a 404


def _code(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_backup_default_repo_is_the_live_one():
    m = re.search(r'^REPO="\$\{VG_BACKUP_REPO:-([^}]+)\}"', _code(ROOT / "scripts" / "backup.sh"), re.M)
    assert m, "REPO default line not found in scripts/backup.sh"
    assert m.group(1) == LIVE_REPO


def test_env_example_does_not_override_with_the_dead_repo():
    """backup.sh sources .env, so a copied .env.example would silently re-point the backup."""
    m = re.search(r"^VG_BACKUP_REPO=(\S+)", _code(ROOT / ".env.example"), re.M)
    assert m and m.group(1) == LIVE_REPO


def test_no_script_still_targets_the_dead_repo():
    for p in (ROOT / "scripts").glob("*.sh"):
        assert DEAD_REPO not in _code(p), p.name


def test_eod_refreshes_the_edge_inference_snapshot_last_and_never_blocks_or_fails_the_run():
    text = (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8")
    i = text.index("vg edge-inference")
    block = text[text.rindex("if [", 0, i):text.index("fi\n", i)]
    assert 'MODE" != shadow' in block                                        # shadow has no side effects
    assert "nice -n 10 timeout 1200 vg edge-inference --reps 1000 --save" in block and "||" in block   # bounded, low priority, best-effort
    assert text.index("vg digest || true") < i                               # nothing the owner waits for is delayed by it
    assert text.index("vg status --telegram --kind evening") < i
    assert i < text.index('-n "${VG_HEALTHCHECK_URL:-}"') and i < text.index("----- done")   # inside the run, before the ping and the "done" line


def test_weekly_script_refreshes_the_stop_target_snapshot_without_ever_failing():
    # The Sunday jobs moved out of eod.sh (the Sunday EOD is now skipped: the exchange is closed) into scripts/weekly.sh.
    sunday = (ROOT / "scripts" / "weekly.sh").read_text(encoding="utf-8")
    assert "backup.sh" in sunday and "vg risk-eval --save" in sunday
    assert "nice -n 10 timeout 2400 vg risk-eval --save > /dev/null || echo" in sunday   # low priority, bounded and best-effort
    assert sunday.index("backup.sh") < sunday.index("risk-eval")            # the backup is never delayed by it
    assert "nice -n 10 timeout 2400 vg research --save > /dev/null || echo" in sunday and sunday.index("risk-eval") < sunday.index("vg research")
    assert "|| true" not in sunday.split("vg research --save", 1)[1].split("\n", 1)[0]                  # bounded and best-effort, like risk-eval
    assert "-eq 7 ]" not in (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8")     # eod.sh no longer carries the Sunday block


def test_eod_is_skipped_on_non_trading_days_but_still_pings_and_weekly_runs_on_sunday():
    eod = (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8")
    guard = (ROOT / "scripts" / "_trading_day_guard.sh").read_text(encoding="utf-8")
    assert "_trading_day_guard.sh" in eod and eod.index("_trading_day_guard.sh") < eod.index("vg init-db")   # before any collector
    assert "! vg is-trading-day" in guard and "VG_EOD_FORCE" in guard and "!= shadow" in guard and "exit 0" in guard
    assert "VG_HEALTHCHECK_URL" in guard                                   # the outside monitor still hears from the machine
    cron = (ROOT / "deploy" / "vps" / "crontab").read_text(encoding="utf-8")
    assert "scripts/weekly.sh" in cron and "20 19 * * 7" in cron