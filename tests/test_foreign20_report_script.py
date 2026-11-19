"""The interim-report schedule of the foreign-houses forward test: four dated cron lines and a script that only works in 2027, reads stored rows, and is not a decision."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_crontab_has_the_four_dated_interim_reports_at_22_00():
    cron = (ROOT / "deploy" / "vps" / "crontab").read_text(encoding="utf-8")
    lines = [ln for ln in cron.splitlines() if "foreign20_report.sh" in ln and not ln.startswith("#")]
    assert [ln.split()[:5] for ln in lines] == [["0", "22", "28", "2", "*"], ["0", "22", "31", "5", "*"], ["0", "22", "31", "8", "*"], ["0", "22", "30", "11", "*"]]
    assert all("foreign20_report.log" in ln and "$VG_HOME/scripts/foreign20_report.sh" in ln for ln in lines)
    eod = next(ln for ln in cron.splitlines() if "scripts/eod.sh" in ln and not ln.startswith("#"))
    assert eod.split()[:2] != ["0", "22"]                                    # nothing else shares the minute with the EOD line


def test_the_script_only_runs_in_2027_saves_the_report_and_never_calls_it_a_decision():
    sh = (ROOT / "scripts" / "foreign20_report.sh").read_text(encoding="utf-8")
    assert '"$(date +%Y)" = "2027"' in sh and "research-foreign20" in sh and "--save" in sh and "timeout" in sh
    assert "bukan keputusan" in sh and "30 effective blocks" in sh
    assert "collect" not in sh and "feed" in sh.lower()                      # the header says it reads stored rows only; no collector is called
    assert "set -u" in sh and "exit $rc" in sh
