"""scripts/log_change.sh: appends one entry to the repo's daily note (a temp folder here), never invents a result. GNU date needed (Linux)."""
import os
import re
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "log_change.sh"


def _run(tmp_path, *args, env_extra=None):
    env = {**os.environ, "VG_NOTES_DIR": str(tmp_path / "notes"), **(env_extra or {})}
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30, check=False)


def test_syntax_and_default_folder_is_the_repos_daily_notes_never_the_home_folder():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], check=False).returncode == 0
    text = SCRIPT.read_text()
    assert '/daily-notes}"' in text and "/home/kris" not in text and "scp " not in text      # no hand copy to the server


def test_a_new_day_gets_a_header_and_one_entry_with_the_description_and_unfilled_result(tmp_path):
    r = _run(tmp_path, "tambah panel backfill")
    assert r.returncode == 0 and "Logged to" in r.stdout
    note = next((tmp_path / "notes").glob("*.md")).read_text(encoding="utf-8")
    assert re.match(r"# Catatan harian - \d{4}-\d{2}-\d{2} \(WIB\)\n", note)
    assert "- Perubahan: tambah panel backfill" in note and re.search(r"- Waktu: \d\d:\d\d WIB", note)
    assert "## Hasil\n- belum diisi" in note and "Status: OK" not in note            # a result is never filled in for the caller


def test_a_second_call_appends_and_keeps_the_first_entry(tmp_path):
    _run(tmp_path, "satu")
    _run(tmp_path, "dua")
    note = next((tmp_path / "notes").glob("*.md")).read_text(encoding="utf-8")
    assert note.count("# Catatan harian") == 1 and note.count("- Perubahan: ") == 2 and note.index("satu") < note.index("dua")


def test_no_description_is_a_usage_error_and_writes_nothing(tmp_path):
    r = _run(tmp_path)
    assert r.returncode == 2 and "usage" in r.stderr and not (tmp_path / "notes").exists()
    assert _run(tmp_path, "").returncode == 2
