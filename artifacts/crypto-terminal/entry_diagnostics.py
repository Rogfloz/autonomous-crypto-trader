"""Bounded, durable rule-entry observations, separate from financial records."""
import json
import time
from market import PERIODS

SETTING = "entry_diagnostics_v1"
RETENTION = 86400
MAX_ROWS = 200
PREFIX = SETTING + ":minute:"


def bucket_key(now):
    return PREFIX + f"{int(now // 60):012d}"


def bar_time(snapshot, timeframe):
    candles = snapshot.get("candles") if snapshot else None
    if candles is None or candles.empty:
        return None
    closed = candles[candles.time + PERIODS[timeframe] <= time.time()]
    return int(closed.iloc[-1].time) if not closed.empty else None


def record(ledger, target, bar, category, reason, *, kind="blocked", evidence=None, now=None):
    """Minute compaction preserves check counts; bar identity survives restarts.

    No DDL or account writes. The ledger lock serializes the setting update in
    both PostgreSQL and isolated SQLite tests. Retention/caps are explicit in UI.
    """
    now = time.time() if now is None else now
    identity = [*target, bar, category, reason, kind]
    with ledger.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        # One small minute bucket per write rather than rewriting a day's data
        # while holding the same short transaction lock used by paper fills.
        key = bucket_key(now)
        saved = db.execute("SELECT value FROM pilot_settings WHERE key=?", (key,)).fetchone()
        state = json.loads(saved[0]) if saved else {"rows": []}
        rows = state["rows"]
        row = next((r for r in reversed(rows)
                    if r["identity"] == identity and int(r["first"] // 60) == int(now // 60)), None)
        if row:
            row.update(last=now, checks=row["checks"] + 1, evidence=evidence or {})
            row["times"].append(now)
        else:
            rows.append(dict(identity=identity, first=now, last=now, checks=1, times=[now], evidence=evidence or {}))
        if len(rows) > MAX_ROWS:
            state["truncated_at"] = now
        state["rows"] = rows[-MAX_ROWS:]
        db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)", (key, json.dumps(state)))
        db.execute("INSERT OR IGNORE INTO pilot_settings VALUES(?,?)", (SETTING, json.dumps({"started":now})))
        db.execute("DELETE FROM pilot_settings WHERE key>=? AND key<?",
                   (PREFIX, bucket_key(now-RETENTION)))


def summary(ledger, seconds, now=None):
    now = time.time() if now is None else now
    state = ledger.setting(SETTING, {})
    with ledger.connect() as db:
        buckets = [json.loads(r[0]) for r in db.execute(
            "SELECT value FROM pilot_settings WHERE key>=? AND key<=? ORDER BY key",
            (bucket_key(now-min(seconds,RETENTION)), bucket_key(now)))]
    rows = [r for bucket in buckets for r in bucket["rows"] if r["last"] >= now-seconds]
    groups = {}
    decisions = repeats = checks = 0
    seen = set()
    for row in rows:
        row = dict(row, checks=sum(now-seconds <= t <= now for t in row["times"]))
        if not row["checks"]:
            continue
        exchange, symbol, tf, bar, category, reason, kind = row["identity"]
        checks += row["checks"]
        if kind == "decision":
            decisions += row["checks"]
        if kind == "repeat":
            repeats += row["checks"]
            continue
        if kind not in ("blocked", "decision") or category == "opened":
            continue
        # Unknown bars are deliberately not called distinct candle decisions.
        identity = (exchange, symbol, tf, bar, category, reason)
        group = groups.setdefault((category, reason), dict(
            category=category, reason=reason, checks=0, distinct_bars=0, unknown_bar_checks=0))
        group["checks"] += row["checks"]
        if bar is None:
            group["unknown_bar_checks"] += row["checks"]
        elif identity not in seen:
            group["distinct_bars"] += 1
            seen.add(identity)
        if row["last"] >= group.get("last", 0):
            group.update(last=row["last"], symbol=symbol, exchange=exchange, timeframe=tf,
                         bar=bar, evidence=row["evidence"])
    return dict(groups=sorted(groups.values(), key=lambda r: r["checks"], reverse=True),
                decisions=decisions, repeats=repeats, checks=checks,
                started=state.get("started"),
                truncated_at=max((b.get("truncated_at",0) for b in buckets),default=0))
