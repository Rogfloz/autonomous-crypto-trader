"""Explicit owner-requested virtual trades, never AI signals or exchange orders."""
import math
import time
from market import executable
from strategy import risk_check

MAX_COMMAND_AGE=90


def execute_manual_buy(engine,request_id,payload,created_at):
    key="manual:"+request_id
    with engine.ledger.connect() as db:
        if db.execute("SELECT 1 FROM fills WHERE key=?",(key,)).fetchone():
            return dict(status="already_filled",message="This manual paper request already filled; no duplicate order.")
    def reject(message):
        return dict(status="rejected",message=message)
    if not 0<=time.time()-created_at<=MAX_COMMAND_AGE:
        return reject("Manual request expired after 90 seconds; review and submit a new order.")
    if set(payload)!={"symbol","amount_usd","stop_pct","target_pct"}:
        return reject("Invalid manual order fields.")
    symbol=payload["symbol"]
    if not isinstance(symbol,str) or symbol not in engine.scanner.universe or not symbol.endswith("/USD"):
        return reject("Choose a supported Coinbase USD spot market from the current catalog.")
    try:
        amount,stop_pct,target_pct=(float(payload[k]) for k in ("amount_usd","stop_pct","target_pct"))
    except (ValueError,TypeError):
        return reject("Spend, stop and target must be valid numbers.")
    if (not all(math.isfinite(x) for x in (amount,stop_pct,target_pct))
        or amount<10 or not .3<=stop_pct<=2.5 or not .5<=target_pct<=6):
        return reject("Require spend ≥$10, stop 0.3–2.5% and target 0.5–6%.")
    try:
        snapshot=engine.snapshot("coinbase",symbol,"1m")
    except Exception:
        return reject("Fresh Coinbase quote unavailable; no order placed.")
    if not executable(snapshot):
        return reject("Fresh executable Coinbase data required; no order placed.")
    if time.time()-created_at>MAX_COMMAND_AGE:
        return reject("Request expired while awaiting a quote; no order placed.")
    price=float(snapshot["ticker"]["last"])
    signal=dict(action="BUY",stop_loss=price*(1-stop_pct/100),
        take_profit=price*(1+target_pct/100),key=key,
        reasoning=f"MANUAL PAPER BUY — owner requested ${amount:.2f}; stop {stop_pct:g}%, target {target_pct:g}%. No AI recommendation.",
        timeframe="1m")
    # Manual choice bypasses AI confidence/momentum but still needs genuine,
    # tight quotes, bounded stop/target distances and a target covering costs.
    blocker=risk_check(snapshot,signal,profile="savage")
    if blocker:return reject(blocker)
    blocker=engine.ledger.buy("coinbase",symbol,price,signal,manual=True,amount_usd=amount)
    if blocker=="Signal already filled":
        return dict(status="already_filled",message="This request already filled; no duplicate order.")
    if blocker:return reject(blocker)
    return dict(status="filled",message=f"Manual PAPER BUY filled for {symbol}; ${amount:.2f} virtual spend including entry fee. Protective exits are active.")
