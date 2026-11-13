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


def test_sunday_block_also_refreshes_the_stop_target_snapshot_without_ever_failing_eod():
    text = (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8")
    sunday = text[text.index('-eq 7 ]'):text.index("vg digest || true")]
    assert "backup.sh" in sunday and "vg risk-eval --save" in sunday
    assert "nice -n 10 timeout 2400 vg risk-eval --save > /dev/null || echo" in sunday   # low priority, bounded and best-effort: it can neither hold EOD up nor abort it
    assert sunday.index("backup.sh") < sunday.index("risk-eval")            # the backup is never delayed by it
    assert "nice -n 10 timeout 2400 vg research --save > /dev/null || echo" in sunday and sunday.index("risk-eval") < sunday.index("vg research")
    assert "|| true" not in sunday.split("vg research --save", 1)[1].split("\n", 1)[0]                  # bounded and best-effort, like risk-eval
