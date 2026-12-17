"""Is the system actually running? One set of checks, two outputs: the Telegram status message and the dashboard's /health page.

Rule of thumb behind it: a system that fails SILENTLY is worse than one that fails loudly. So

  * `build_checks` is pure: facts in, a list of ok/warn/bad checks out (unit-tested);
  * `gather` collects the facts and never raises: anything it cannot check becomes a visible WARN, not a missing line;
  * the Telegram message is sent every day at fixed times, so the ABSENCE of a message is itself the alarm when the whole
    machine is off (add an external dead-man's switch, see README "Uptime monitoring", for that case);
  * OK messages are sent silently, problems with a notification sound.
"""

from __future__ import annotations

import html
import re
import json
import shutil
from datetime import date, datetime, timedelta

OK, WARN, BAD = "ok", "warn", "bad"
_RANK = {OK: 0, WARN: 1, BAD: 2}
_ICON = {OK: "✅", WARN: "⚠️", BAD: "🔴"}
_MARK = {OK: "✓", WARN: "⚠", BAD: "✖"}

DEEP_BUDGET = 15000
DEEP_START, DEEP_END = date(2023, 1, 2), date(2026, 6, 2)
DEEP_WARN_HOURS, DEEP_BAD_HOURS = 30, 60
BACKUP_WARN_DAYS, BACKUP_BAD_DAYS = 8, 16   # backup.sh is due every 6 days (tried each morning): 8 = two mornings missed
DISK_WARN_PCT, DISK_BAD_PCT = 15.0, 7.0
SNAPSHOT_WARN_DAYS = 10
# edge_inference_v1 is rebuilt by every EOD (scripts/eod.sh), AFTER the evening status report, so a failure is only seen here the next
# morning. 4 days covers a weekend plus a holiday (audit stage 3 #3, 21 Nov 2026).
DAILY_SNAPSHOT_WARN_DAYS = 4
FAILED_RUNS_WARN = 5
# Untracked files that belong in the app folder on the server and are not code (shadow-mode env, the deploy's pyproject hash).
APP_TREE_IGNORE = frozenset({".env.shadow", ".pyproject.sha1"})
SNAPSHOT_NAME = "status_last_v1"
DEEP_SNAPSHOT_NAME = "deep_progress_v1"


class Check:
    __slots__ = ("level", "name", "text")

    def __init__(self, level: str, name: str, text: str) -> None:
        self.level, self.name, self.text = level, name, text

    def as_dict(self) -> dict:
        return {"level": self.level, "name": self.name, "text": self.text, "mark": _MARK[self.level]}

    def __repr__(self) -> str:  # pragma: no cover
        return f"Check({self.level}, {self.name!r}, {self.text!r})"


def worst(levels) -> str:
    return max(levels, key=_RANK.__getitem__, default=OK)


def _age_hours(iso: str | None, now: datetime) -> float | None:
    if not iso:
        return None
    t = datetime.fromisoformat(iso)
    if t.tzinfo is None and now.tzinfo is not None:
        t = t.replace(tzinfo=now.tzinfo)
    return (now - t).total_seconds() / 3600


def _ago(hours: float | None) -> str:
    if hours is None:
        return "never"
    if hours < 1:
        return "under an hour ago"
    if hours < 48:
        return f"{hours:.0f} h ago"
    return f"{hours / 24:.0f} days ago"


# ---------------------------------------------------------------------------------------
# Pure part
# ---------------------------------------------------------------------------------------

def deep_progress(deep: dict | None) -> dict | None:
    """Numbers for the K7 backfill progress bar, or None when unknown."""
    if not deep or deep.get("total_days") in (None, 0):
        return None
    total, pend = deep["total_days"], deep["pending_days"]
    return {"done_days": total - pend, "total_days": total, "pending_days": pend, "pending_calls": deep["pending_calls"],
            "pct": round(100 * (total - pend) / total), "nights": (deep["pending_calls"] / DEEP_BUDGET) if deep["pending_calls"] else 0.0}


def _recovered_note(f: dict) -> str:
    """"; N earlier failures were recovered by a later run (...)" when failures of the last 24 h were healed by a later successful run of the same job and
    day (18 Nov 2026: the feed was down during the EOD, the nightly catch-up ran it again, and the page kept warning for a day). They are named, never hidden."""
    rec = f.get("recovered_24h") or {}
    n = sum(rec.values())
    if not n:
        return ""
    top = ", ".join(f"{k} ×{v}" for k, v in sorted(rec.items(), key=lambda kv: -kv[1])[:3])
    return f"; {n} earlier failure{'s were' if n != 1 else ' was'} recovered by a later run ({top})"


# Same wording as sources.idx.relay_down(): curl error 7 on the local SOCKS port of VG_IDX_PROXY.
_RELAY_DOWN_SQL = ("error ILIKE '%over proxy%' AND (error ILIKE '%failed to connect%' OR error ILIKE '%could not connect%')")


def build_checks(f: dict) -> list[Check]:
    now: datetime = f["now"]
    out: list[Check] = []
    for it in f.get("strip", []):
        out.append(Check(it["level"], it["label"], it["text"]))

    failed = f.get("failed_24h") or {}
    n_failed = sum(failed.values())
    if f.get("blocked_24h"):
        out.append(Check(BAD, "Quality gate", f"blocked the compute step {f['blocked_24h']}× in the last 24 h (inputs were broken)"))
    elif n_failed >= FAILED_RUNS_WARN:
        top = ", ".join(f"{k} ×{v}" for k, v in sorted(failed.items(), key=lambda kv: -kv[1])[:3])
        out.append(Check(WARN, "Collector errors", f"{n_failed} failed runs in the last 24 h ({top}){_recovered_note(f)}"))
    else:
        out.append(Check(OK, "Collector errors", f"{n_failed} failed run{'s' if n_failed != 1 else ''} in the last 24 h{_recovered_note(f)}"))
    if f.get("relay_down_24h"):
        top = ", ".join(f"{k} ×{v}" for k, v in sorted(f["relay_down_24h"].items(), key=lambda kv: -kv[1])[:3])
        out.append(Check(BAD, "Home relay", f"IDX steps could not connect through the home relay in the last 24 h ({top}); "
                                            "not a Cloudflare block, the data is missing until the relay is back (is the home PC on? Task VektorGauss-Relay)"))
    if f.get("source_blocked_24h"):
        top = ", ".join(f"{k} ×{v}" for k, v in sorted(f["source_blocked_24h"].items(), key=lambda kv: -kv[1])[:3])
        out.append(Check(WARN, "Source blocked", f"a data source refused the request in the last 24 h ({top}); the quality gate is not involved"))

    for level, name, text in f.get("watch") or []:               # vg.watch: did every collection run, the recorder, the feed allowance
        out.append(Check(level, name, html.escape(text)))

    deep = f.get("deep")
    prog = deep_progress(deep)
    if prog is not None:
        last = deep.get("last")
        age = _age_hours(last["started_at"], now) if last else None
        if prog["pending_calls"] == 0:
            out.append(Check(OK, "Broker history (K7)", "complete: every day from 2023 is filled"))
        elif prog["done_days"] == 0 and last is None:
            out.append(Check(OK, "Broker history (K7)", f"not started yet ({prog['pending_calls']:,} calls to fetch)"))
        elif age is None or age > DEEP_BAD_HOURS:
            out.append(Check(BAD, "Broker history (K7)", f"has not run for {_ago(age)}; {prog['pending_days']} days still to fetch"))
        elif age > DEEP_WARN_HOURS:
            out.append(Check(WARN, "Broker history (K7)", f"last run {_ago(age)} (a night was missed?); {prog['pending_days']} days to fetch"))
        elif last["status"] != "ok":
            out.append(Check(WARN, "Broker history (K7)", f"last run ended with an error: {html.escape(str(last.get('error') or ''))[:120]}"))
        else:
            out.append(Check(OK, "Broker history (K7)", f"{prog['pct']}% done, ~{prog['nights']:.1f} nights left; last run {_ago(age)}"))

    bk = f.get("backup")
    if bk is not None:
        if bk.get("tag") is None:
            out.append(Check(WARN, "Backup", "no backup release found on GitHub"))
        else:
            level = BAD if bk["age_days"] > BACKUP_BAD_DAYS else WARN if bk["age_days"] > BACKUP_WARN_DAYS else OK
            out.append(Check(level, "Backup", f"{bk['tag']} ({bk['age_days']:.0f} days old)"))

    if f.get("dashboard") is not None:
        out.append(Check(OK if f["dashboard"] else WARN, "Dashboard", "answering on :8787" if f["dashboard"] else "not answering on :8787"))

    d = f.get("disk_free_pct")
    if d is not None:
        gb, where = f.get("disk_free_gb"), f.get("disk_where")
        text = (f"{where} " if where else "") + f"{d:.0f}% free" + (f" ({gb:.1f} GB)" if gb is not None else "")
        out.append(Check(BAD if d < DISK_BAD_PCT else WARN if d < DISK_WARN_PCT else OK, "Disk", text))

    tree = f.get("app_tree")
    if tree is not None:
        ch = tree["changed"]
        if ch:
            shown = ", ".join(ch[:4]) + (f" and {len(ch) - 4} more" if len(ch) > 4 else "")
            out.append(Check(WARN, "App folder", f"{len(ch)} change{'s' if len(ch) != 1 else ''} not in git ({shown}): the server runs code that "
                                                 "is not committed. Commit it from the repo and deploy, or move scratch files out of the app folder"))
        else:
            out.append(Check(OK, "App folder", "matches git (nothing uncommitted)"))

    lag = ksei_lag_check(f.get("ksei_lag"))
    if lag is not None:
        out.append(lag)

    for name, label, warn_days in (("risk_eval_v1", "Stop/target test", SNAPSHOT_WARN_DAYS), ("research_v1", "Edge analysis", SNAPSHOT_WARN_DAYS),
                                   ("edge_inference_v1", "Edge inference (nightly)", DAILY_SNAPSHOT_WARN_DAYS)):
        iso = (f.get("snapshots") or {}).get(name)
        if iso is not None:
            age = _age_hours(iso, now) / 24
            out.append(Check(WARN if age > warn_days else OK, label, f"refreshed {age:.0f} day{'' if round(age) == 1 else 's'} ago" if age >= 1 else "refreshed today"))

    for msg in f.get("errors", []):
        out.append(Check(WARN, "Status check", msg))
    return out


KSEI_LIVE_MAX_DAYS = 31     # a month stored later than this after its month end came from a backfill: its lag says nothing about KSEI


def ksei_lag_check(fact: dict | None) -> Check | None:
    """KSEI2 counts a month-end file as available `engine.KSEI_PUBLISH_LAG_DAYS` (7) days after month end, even when it was stored later
    (audit stage 1 #7, 20 Nov 2026): only two live months had been seen (5 and 6 days). A newest month stored live more than 7 days after
    its month end means that assumption let sessions use a file before it was public. `fact`: {"month_end": iso date, "lag_days": int},
    the days from month end to the (WIB) date the newest month was stored. None or a backfilled month (lag > KSEI_LIVE_MAX_DAYS) = no check."""
    from .engine import KSEI_PUBLISH_LAG_DAYS

    if not fact or fact.get("lag_days") is None:
        return None
    lag, month = int(fact["lag_days"]), fact.get("month_end")
    if lag > KSEI_LIVE_MAX_DAYS:
        return None
    if lag > KSEI_PUBLISH_LAG_DAYS:
        return Check(WARN, "KSEI lag", f"month {month} was stored {lag} days after month end, later than the {KSEI_PUBLISH_LAG_DAYS} days "
                                       "KSEI2 assumes: sessions in between could read it before it was public (a later re-fetch also moves this date)")
    return Check(OK, "KSEI lag", f"month {month} stored {lag} days after month end (KSEI2 assumes at most {KSEI_PUBLISH_LAG_DAYS})")


def _ksei_lag_fact() -> dict | None:
    """The newest KSEI month-end and how many days after it it was stored (WIB date of fetched_at minus month_end). Read-only."""
    from .db import connect
    from .outcomes2 import WIB

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT month_end, min(fetched_at) FROM ownership_monthly GROUP BY 1 ORDER BY 1 DESC LIMIT 1")
        row = cur.fetchone()
    if not row or row[1] is None:
        return None
    month_end, fetched = row
    return {"month_end": month_end.isoformat(), "lag_days": (fetched.astimezone(WIB).date() - month_end).days}


def headline(checks: list[Check]) -> tuple[str, str]:
    bad = sum(1 for c in checks if c.level == BAD)
    warn = sum(1 for c in checks if c.level == WARN)
    if bad:
        return BAD, f"{bad} problem{'s' if bad != 1 else ''}" + (f", {warn} warning{'s' if warn != 1 else ''}" if warn else "")
    if warn:
        return WARN, f"{warn} warning{'s' if warn != 1 else ''}"
    return OK, "All systems normal"


def _bar(pct: int, width: int = 10) -> str:
    filled = round(width * pct / 100)
    return "█" * filled + "░" * (width - filled)


def telegram_text(f: dict, checks: list[Check], kind: str) -> tuple[str, str]:
    """(level, HTML text). `kind`: 'morning' | 'evening' | 'backfill'."""
    level, head = headline(checks)
    when = f["now"].strftime("%a %-d %b %H:%M") if hasattr(f["now"], "strftime") else str(f["now"])
    label = {"morning": "morning status", "evening": "after-EOD status", "backfill": "backfill status"}.get(kind, "status")
    lines = [f"{_ICON[level]} <b>Vektor Gauss — {label}</b> · {when}", head]
    attention = [c for c in checks if c.level != OK]
    if attention:
        lines += ["", "<b>Needs attention</b>"] + [f"{_MARK[c.level]} <b>{html.escape(c.name)}</b>: {html.escape(c.text)}" for c in attention]
    data = [c for c in checks if c.level == OK and c.name in ("EOD", "Prices", "Broker", "KSEI")]
    if data:
        lines += ["", "<b>Data</b>", " · ".join(f"✓ {html.escape(c.name)} {html.escape(c.text)}" for c in data)]
    prog = deep_progress(f.get("deep"))
    if prog is not None and prog["pending_calls"]:
        last = (f.get("deep") or {}).get("last")
        tail = ""
        if last:
            tail = f"\nLast run: {last.get('calls', 0):,} calls, {last['status']}, {_ago(_age_hours(last['started_at'], f['now']))}"
        lines += ["", "<b>Broker history (K7)</b>",
                  f"{_bar(prog['pct'])} {prog['pct']}% · {prog['pending_days']} of {prog['total_days']} days left · ~{prog['pending_calls']:,} calls · ~{prog['nights']:.1f} nights" + tail]
    other = [c for c in checks if c.level == OK and c.name in ("Backup", "Dashboard", "Disk", "Edge analysis", "Stop/target test", "Collector errors")]
    if other:
        lines += ["", "<b>Other</b>", " · ".join(f"{html.escape(c.name)}: {html.escape(c.text)}" for c in other)]
    return level, "\n".join(lines)


def should_be_silent(level: str, kind: str) -> bool:
    """OK reports from the evening and backfill runs are delivered without a notification sound; everything else is loud."""
    return level == OK and kind in ("evening", "backfill")


# ---------------------------------------------------------------------------------------
# Collection (never raises)
# ---------------------------------------------------------------------------------------

def _try(errors: list[str], what: str, fn, default=None):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 — a failed check must show up as a warning, not vanish
        errors.append(f"could not check {what}: {type(exc).__name__}: {str(exc)[:80]}")
        return default


_FAIL_LABEL = re.compile(r"(?:/broker-summary/|/broker-accumulation/|code=)([A-Z0-9]{3,6})\b")      # the stock named in a feed error's URL
_OK_LABEL = re.compile(r"^([A-Z0-9]{3,6})(?:\s|$)")                                              # the stock a successful per-stock run notes in its text


def resolve_failures(rows: list[tuple]) -> dict[str, int]:
    """Pure. Which failed runs were healed by a later successful run of the same job and day: {phase: failed runs that are recovered}.
    rows = (phase, batch_date, status, error, started_at) for the failed runs ('error') and the successful ones ('ok') of the last 24 h.
    The rule cannot hide a failure that nothing healed:
      * a failure that names its stock (a feed URL) is healed only by a LATER ok run that names the SAME stock, or by a later ok run that names no
        stock (a partial or whole-day run); each of those unnamed runs heals at most ONE stock;
      * a failure that names no stock (an aborted whole-day run) is healed by any later ok run of the job and day;
      * every failure of a healed stock counts (a stock that failed 4 times and then worked: 4 recovered runs)."""
    groups: dict[tuple, dict] = {}
    for phase, day, status, error, at in rows:
        g = groups.setdefault((phase, day), {"fail": [], "ok": []})
        if status == "error":
            m = _FAIL_LABEL.search(error or "")
            g["fail"].append((at, m.group(1) if m else None))
        elif status == "ok":
            m = _OK_LABEL.match((error or "").strip())
            g["ok"].append((at, m.group(1) if m else None))
    recovered: dict[str, int] = {}
    for (phase, _day), g in groups.items():
        last: dict[str | None, datetime] = {}
        count: dict[str | None, int] = {}
        for at, label in g["fail"]:
            last[label] = max(last.get(label, at), at)
            count[label] = count.get(label, 0) + 1
        unnamed = sorted(at for at, label in g["ok"] if label is None)          # runs that can heal one stock each
        used: set[int] = set()
        for label, t in sorted(last.items(), key=lambda kv: kv[1]):
            healed = False
            if label is None:
                healed = any(at > t for at, _l in g["ok"])
            else:
                healed = any(at > t and lb == label for at, lb in g["ok"])
                if not healed:
                    for i, at in enumerate(unnamed):
                        if i not in used and at > t:
                            used.add(i)
                            healed = True
                            break
            if healed:
                recovered[phase] = recovered.get(phase, 0) + count[label]
    return recovered


def _run_log_facts(now: datetime) -> dict:
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT phase, status, count(*) FROM run_log WHERE started_at > now() - interval '24 hours' "
                    "AND status IN ('error', 'blocked') GROUP BY 1, 2")
        failed, blocked, source_blocked = {}, 0, {}
        for phase, status, n in cur.fetchall():
            if status == "blocked" and phase == "quality_gate":
                blocked += n                                    # only the EOD gate's own verdict stops compute
            elif status == "blocked":
                source_blocked[phase] = source_blocked.get(phase, 0) + n   # a source refused us (HTTP 403/1020): not the gate
            else:
                failed[phase] = failed.get(phase, 0) + n
        recovered: dict[str, int] = {}
        if failed:                                              # which of those failures a later successful run of the same job and day has healed
            cur.execute("SELECT phase, batch_date, status, error, started_at FROM run_log WHERE started_at > now() - interval '24 hours' "
                        "AND phase = ANY(%s) AND status IN ('error', 'ok')", (sorted(failed),))
            recovered = resolve_failures(cur.fetchall())
        failed = {p: n - recovered.get(p, 0) for p, n in failed.items() if n - recovered.get(p, 0) > 0}
        relay_down: dict[str, int] = {}                         # failures that only say the home relay was unreachable (curl error 7): not a source refusal
        cur.execute("SELECT phase, status, count(*), max(started_at) FROM run_log WHERE started_at > now() - interval '24 hours' "
                    f"AND status IN ('error', 'blocked') AND {_RELAY_DOWN_SQL} GROUP BY 1, 2")
        relay_rows = cur.fetchall()
        last_relay: dict[str, datetime] = {}
        for phase, status, n, last in relay_rows:
            bucket = source_blocked if status == "blocked" and phase != "quality_gate" else failed
            if bucket.get(phase):
                bucket[phase] = max(0, bucket[phase] - n)
                if not bucket[phase]:
                    del bucket[phase]
            relay_down[phase] = relay_down.get(phase, 0) + n
            last_relay[phase] = max(last, last_relay.get(phase, last))
        if relay_down:                                          # a later ok run of the same job means the relay came back and healed it
            cur.execute("SELECT phase, max(started_at) FROM run_log WHERE started_at > now() - interval '24 hours' "
                        "AND status = 'ok' AND phase = ANY(%s) GROUP BY 1", (sorted(relay_down),))
            for phase, ok_at in cur.fetchall():
                if ok_at > last_relay[phase]:
                    del relay_down[phase]
        cur.execute("SELECT phase, status, rows_affected, error, started_at FROM run_log WHERE phase = 'broker_deep' "
                    "ORDER BY started_at DESC LIMIT 1")
        row = cur.fetchone()
        last_deep = None if not row else {"status": row[1], "calls": row[2], "error": row[3], "started_at": row[4].isoformat()}
        cur.execute("SELECT DISTINCT ON (phase) phase, status, rows_affected, started_at FROM run_log "
                    "WHERE started_at > now() - interval '3 days' ORDER BY phase, started_at DESC")
        recent = sorted(({"phase": p, "status": s, "rows": r, "started_at": t.isoformat()} for p, s, r, t in cur.fetchall()),
                        key=lambda x: x["started_at"], reverse=True)
        cur.execute("SELECT name, computed_at FROM analysis_snapshot WHERE name IN ('risk_eval_v1', 'research_v1', 'edge_inference_v1')")
        snaps = {n: t.isoformat() for n, t in cur.fetchall()}
    return {"failed_24h": failed, "recovered_24h": recovered, "blocked_24h": blocked,
            "source_blocked_24h": source_blocked, "relay_down_24h": relay_down, "last_deep": last_deep, "recent_runs": recent, "snapshots": snaps}


def _disk_fact() -> tuple[float, float, str]:
    """(free %, free GB, label) of the disk that can actually fill up. Under WSL that is the HOST drive (VG_HOST_DRIVE, /mnt/c): the
    distro's virtual disk grows there, and `/` inside WSL reports hundreds of GB free even when C: is full (11 Nov 2026: `/` said 93%
    free while C: had 8%, the night after C: filled up and took WSL and Postgres down). Elsewhere (the VPS) it is `/`."""
    import os

    host = os.environ.get("VG_HOST_DRIVE", "/mnt/c")
    path, label = (host, "C:" if host == "/mnt/c" else host) if os.path.isdir(host) else ("/", "")
    u = shutil.disk_usage(path)
    return 100.0 * u.free / u.total, u.free / 1024**3, label


def _backup_fact(now: datetime, repo: str) -> dict | None:
    import subprocess

    # artifacts-* releases (incremental raw archive) are never pruned: look far enough back to still see the backup-* ones
    p = subprocess.run(["gh", "release", "list", "--repo", repo, "--limit", "200", "--json", "tagName,createdAt"],
                       capture_output=True, text=True, timeout=25)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[:80] or "gh failed")
    tags = [(r["tagName"], r["createdAt"]) for r in json.loads(p.stdout) if r["tagName"].startswith("backup-")]
    if not tags:
        return {"tag": None, "age_days": 0.0}
    # the tag date (backup-YYYY-MM-DD) is the day the backup was taken; the release's own createdAt is the tagged commit's date
    tag = max(t for t, _c in tags)
    taken = date.fromisoformat(tag[len("backup-"):])
    return {"tag": tag, "age_days": float((now.date() - taken).days)}


def _dashboard_fact() -> bool:
    import httpx

    try:
        return httpx.get("http://127.0.0.1:8787/healthz", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


def _app_tree_fact() -> dict | None:
    """Files changed or added in the app folder that git does not have (17 Nov 2026: the live folder had been edited by hand for a day,
    so the repo and the server disagreed and a deploy would have dropped a page). None when the folder is not a git checkout."""
    import subprocess
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    if not (repo / ".git").exists():
        return None
    res = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=normal"],
                         capture_output=True, text=True, timeout=15, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"git status failed: {res.stderr.strip()[:120]}")
    changed = [ln[3:].strip('"') for ln in res.stdout.splitlines() if ln[3:].strip('"') not in APP_TREE_IGNORE]
    return {"changed": changed}


def _quota_fact() -> dict | None:
    """The feed's daily allowance, from the headers of one cheap call (price of one stock = 1 call). None when no feed is configured."""
    from . import feedcalls
    from .config import CONFIG

    if not CONFIG.feed_base_url or not CONFIG.feed_api_key:
        return None
    r = feedcalls.get(CONFIG.feed_base_url + "/api/price/BBCA", headers={"X-API-Key": CONFIG.feed_api_key, "Accept": "application/json"},
                  timeout=CONFIG.http_timeout)
    if r.status_code == 429:
        return {"remaining": 0, "limit": int(r.headers.get("x-ratelimit-limit") or 0) or None}
    r.raise_for_status()

    def num(name: str):
        v = r.headers.get(name)
        return int(v) if v and v.isdigit() else None

    return {"remaining": num("x-ratelimit-remaining"), "limit": num("x-ratelimit-limit")}


def _logged_calls_today(now: datetime) -> int:
    """Requests the vg commands have logged today (WIB) in feed_call_log (written when a command ends, so a run in progress is not in it yet)."""
    from zoneinfo import ZoneInfo

    from .db import connect

    day = now.astimezone(ZoneInfo("Asia/Jakarta")).date()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT coalesce(sum(calls), 0) FROM feed_call_log WHERE day = %s", (day,))
        return int(cur.fetchone()[0])


def quota_with_age(saved_quota: dict | None, as_of: datetime | None, logged_now: int | None) -> dict | None:
    """The allowance reading saved by the last full `vg status`, tagged with when it was made and what is logged now, so `watch.assess_quota`
    can say how old it is and estimate what is left. A reading saved before this existed (no `logged_today`) only gets its age. Pure."""
    if not saved_quota:
        return saved_quota
    out = dict(saved_quota)
    if as_of is not None:
        out["as_of"] = as_of.isoformat()
        out["logged_now"] = logged_now
    return out


def _deep_plan() -> dict:
    from . import collect

    # Same order as the nightly script: the liquid phase first, then the sticky/radar extras (`phase` says which).
    res = collect.backfill_broker_deep(DEEP_START, DEEP_END, budget=0, plan_only=True, liquid_first=True)
    return {"total_days": res["days_total"], "pending_days": res["pending_days"], "pending_calls": res["pending_calls"],
            "phase": res["phase"]}


def gather(now: datetime | None = None, *, full: bool = True) -> dict:
    """Collect the facts. `full=False` (used by the dashboard) skips the slow or external probes (GitHub, the 800-day backfill plan)
    and reuses what the last `vg status` run saved."""
    from . import watch
    from .config import CONFIG
    from .web import freshness as fr

    now = now or datetime.now().astimezone()
    errors: list[str] = []
    f: dict = {"now": now, "strip": [], "errors": errors}
    strip = _try(errors, "data freshness", lambda: fr.build_strip(fr.load_inputs()))
    if strip:
        f["strip"] = [{"label": i.label, "text": i.text, "level": i.level} for i in strip]
    rl = _try(errors, "run log", lambda: _run_log_facts(now), {})
    f.update({k: v for k, v in rl.items() if k != "last_deep"})
    last_saved = _try(errors, "saved status", load_snapshot, None)
    saved = (last_saved[0] if last_saved else {}) or {}
    deep_plan = _try(errors, "broker backfill plan", _deep_plan) if full else saved.get("deep_plan")
    if deep_plan:
        f["deep"] = {**deep_plan, "last": rl.get("last_deep")}
    if full:
        f["backup"] = _try(errors, "backups", lambda: _backup_fact(now, getattr(CONFIG, "backup_repo", "jaringan-dev/vektor-gauss-idx")))
        f["dashboard"] = _try(errors, "dashboard", _dashboard_fact)
    else:
        f["backup"], f["dashboard"] = saved.get("backup"), True          # a page that renders is the dashboard answering
    if full:
        f["quota"] = _try(errors, "feed allowance", _quota_fact)
        if f["quota"]:                       # the calls the vg commands had logged today at this moment: a later page view subtracts what came after
            f["quota"] = {**f["quota"], "logged_today": _try(errors, "feed call log", lambda: _logged_calls_today(now))}
    else:
        f["quota"] = quota_with_age(saved.get("quota"), last_saved[1] if last_saved else None,
                                    _try(errors, "feed call log", lambda: _logged_calls_today(now)))
    watch_facts = _try(errors, "collector runs", lambda: watch.load(now))
    f["watch"] = [list(t) for t in watch.checks(watch_facts, f["quota"])] if (watch_facts is not None or f["quota"]) else []
    f["app_tree"] = _try(errors, "app folder", _app_tree_fact)
    f["ksei_lag"] = _try(errors, "KSEI lag", _ksei_lag_fact)
    disk = _try(errors, "disk", _disk_fact)
    if disk:
        f["disk_free_pct"], f["disk_free_gb"], f["disk_where"] = disk
    return f


def to_jsonable(f: dict) -> dict:
    out = dict(f)
    out["now"] = f["now"].isoformat()
    return out


def save_snapshot(f: dict, checks: list[Check]) -> None:
    from .db import connect

    payload = {"facts": to_jsonable(f), "checks": [c.as_dict() for c in checks],
               "deep_plan": ({k: f["deep"][k] for k in ("total_days", "pending_days", "pending_calls")} if f.get("deep") else None),
               "backup": f.get("backup"), "quota": f.get("quota")}
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload)))


def load_snapshot():
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None


def log_deep_run(calls: int, error: str | None) -> None:
    """Record a `vg broker-deep` run so the status report can tell a missed night from a quiet one."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) VALUES ('broker_deep', %s, %s, %s, %s, now())",
            (date.today(), "error" if error else "ok", calls, error))


def report(kind: str = "morning", *, full: bool = True) -> tuple[str, str, dict, list[Check]]:
    f = gather(full=full)
    checks = build_checks(f)
    level, text = telegram_text(f, checks, kind)
    return level, text, f, checks
