"""BL-42 (audit D19a): the production server's address is not written in the tracked files of this public repo; notes say `<VPS-IP>`.
Masked 20 Nov 2026 at the owner's request. Older commits still contain it (history is not rewritten), and the site's DNS record
publishes it anyway: this keeps it out of new text, nothing more. The address is assembled here so this file does not contain it."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ADDRESS = ".".join(("43", "173", "51", "206"))


def test_no_tracked_file_contains_the_server_address():
    try:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    hits = []
    for name in files:
        p = ROOT / name
        try:
            if ADDRESS in p.read_text(encoding="utf-8", errors="ignore"):
                hits.append(name)
        except (IsADirectoryError, FileNotFoundError):
            continue
    assert hits == [], f"server address written in: {hits} (use <VPS-IP>)"
