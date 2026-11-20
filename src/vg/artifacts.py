"""Raw artifact store: every source response saved to disk with a sha256,
recorded in raw_artifacts. Lets us recompute/replay without re-fetching."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import psycopg

from .config import CONFIG

ROOT = Path(__file__).resolve().parents[2]       # the checkout; a relative artifact_dir (the default ./data/artifacts) lives here


def on_disk(path: Path) -> Path:
    """Where a (possibly relative) archive path really is: relative paths are anchored at the checkout, never at the current
    directory. 16-17 Nov 2026 a backfill started from ~ wrote 16,804 vektorgauss_full files to ~/data/artifacts, outside the app
    folder and so outside the backup; their raw_artifacts rows (relative paths) pointed at nothing in the app folder."""
    return path if path.is_absolute() else ROOT / path


def store(
    source: str,
    logical_date: date | None,
    content: bytes,
    ext: str = "json",
    *,
    stem: str | None = None,
) -> tuple[Path, str, int]:
    """Write `content` to <artifact_dir>/<source>/<stem>/<sha256[:16]>.<ext> and return (path, sha256, bytes); `path` is the form
    recorded in raw_artifacts (relative to the checkout by default, see `on_disk`).
    `stem` defaults to the ISO date (or a hash prefix); pass it when a source stores several files per logical_date
    (one per ticker, one per filing).

    Never overwrites: every distinct response gets its own file (identical bytes dedupe), so each raw_artifacts row
    keeps pointing at the exact bytes it records (ARSITEKTUR-DATA-v1 K1). Until 1 Nov 2026 most sources wrote one path
    per ticker/date and rewrote it on every fetch; the first restore test (20 Nov 2026) found 842 such paths whose
    older rows no longer matched the file, with idx_disclosure and ksei_ca_schedule still doing it. There is no
    overwriting mode any more."""
    sha = hashlib.sha256(content).hexdigest()
    stem = stem or (logical_date.isoformat() if logical_date else sha[:16])
    path = CONFIG.artifact_dir / source / stem / f"{sha[:16]}.{ext.lstrip('.')}"   # as recorded (relative stays relative)
    real = on_disk(path)
    real.parent.mkdir(parents=True, exist_ok=True)
    if not real.exists():
        real.write_bytes(content)
    return path, sha, len(content)


def record(
    cur: psycopg.Cursor,
    source: str,
    logical_date: date | None,
    path: Path,
    sha256: str,
    n_bytes: int,
) -> None:
    cur.execute(
        """
        INSERT INTO raw_artifacts (source, logical_date, path, sha256, bytes)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (source, logical_date, sha256) DO UPDATE SET path = EXCLUDED.path, bytes = EXCLUDED.bytes
        """,
        (source, logical_date, str(path), sha256, n_bytes),
    )
