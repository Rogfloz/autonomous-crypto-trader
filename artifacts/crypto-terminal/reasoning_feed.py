"""Read-only, bounded reasoning-feed data and recorded decision evidence."""
import json
import math
import os
import time
from entry_diagnostics import bucket_key


def capture_evidence(snapshot, closed, exchange):
    """Snapshot only numbers actually available to the existing analysis."""
    def number(value):
        try:
            result=float(value)
            return result if math.isfinite(result) else None
        except (TypeError,ValueError):
            return None
    row=closed.iloc[-1]
    return dict(
        reference_price=number(snapshot.get("ticker",{}).get("last")),
        closed_bar_at=number(row.get("time")),
        provider=exchange,
        model=os.getenv("AI_MODEL","gpt-5.4-mini"),
        indicators={k:number(row.get(k)) for k in (
            "close","rsi","ema20","ema50","ema200","macd","macd_signal",
            "bb_lower","bb_upper","volume")},
    )


def load_feed(ledger, now=None):
    """Do not infer outcomes for old signals or make external requests."""
    now=time.time() if now is None else now
    signals=sorted(ledger.signals(),key=lambda s:s.get("time",0),reverse=True)[:30]
    # Recent diagnostics are separate checks, not additional AI decisions.
    with ledger.connect() as db:
        buckets=db.execute(
            "SELECT value FROM pilot_settings WHERE key>=? AND key<=? ORDER BY key DESC LIMIT 60",
            (bucket_key(now-3600),bucket_key(now))).fetchall()
    rows=[]
    for bucket in buckets:
        for row in json.loads(bucket[0]).get("rows",[]):
            exchange,symbol,tf,bar,category,reason,kind=row["identity"]
            if kind=="repeat" or category in ("opened","signal","confidence","risk","selection"):
                continue
            rows.append(dict(exchange=exchange,symbol=symbol,timeframe=tf,bar=bar,
                category=category,reason=reason,kind=kind,last=row["last"],
                checks=row["checks"],evidence=row.get("evidence",{})))
    rows.sort(key=lambda r:r["last"],reverse=True)
    # Repeated observations across minute buckets become one most-recent item.
    recent={}
    for row in rows:
        key=(row["exchange"],row["symbol"],row["timeframe"],row["category"],row["reason"])
        if key not in recent:recent[key]=row
        else:recent[key]["checks"]+=row["checks"]
    return dict(signals=signals,blockers=list(recent.values())[:12])
