"""Conservative paper day-trading rules, shared by entry checks and the ledger."""
import math
import time

MAX_POSITIONS = 15
MAX_WATCHLIST = 20
CONFIDENCE = 80
EXIT_CONFIDENCE = 80  # Do not change discretionary SELL behavior with the entry experiment.
TIMEFRAME = "5m"
MAX_HOLD_SECONDS = 60 * 60
COOLDOWN_SECONDS = 15 * 60
MAX_SPREAD_PCT = 0.30
MIN_VOLUME_USD = 1_000_000
MAX_RISK_FRACTION = 0.005
MAX_ALLOCATION_FRACTION = 0.05
MAX_EXPOSURE_FRACTION = 0.75
DAILY_LOSS_FRACTION = 0.02
ROUND_TRIP_COST = 0.004  # paper entry+exit: fee 0.1% and slippage 0.1% each

PROFILES = {
    "normal": dict(confidence=80,min_gain=.2,rsi_min=45,rsi_max=72,min_volume_ratio=1.,min_reward_risk=1.5),
    "relaxed": dict(confidence=60,min_gain=.05,rsi_min=40,rsi_max=85,min_volume_ratio=.1,min_reward_risk=.5),
    "aggressive": dict(confidence=55,min_gain=0.,rsi_min=35,rsi_max=90,min_volume_ratio=.05,min_reward_risk=.25),
    "savage": dict(confidence=50,min_gain=0.,rsi_min=30,rsi_max=95,min_volume_ratio=0.,min_reward_risk=0.),
}

def entry_profile(ledger):
    name=ledger.setting("paper_entry_profile","normal")
    if name not in PROFILES: name="normal"
    if name=="normal" and ledger.setting("entry_gate_trial",False) is True:
        return "relaxed"
    return name

def set_profile(ledger,name):
    if name not in PROFILES: raise ValueError("Unknown paper entry profile")
    from watch_selection import put
    with ledger.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        put(db,"paper_entry_profile",name)
        put(db,"entry_gate_trial",False)

def confidence_gate(ledger):
    return PROFILES[entry_profile(ledger)]["confidence"]

def relaxed_entries(ledger):
    return entry_profile(ledger)!="normal"

def entry_check(snapshot, signal, threshold=CONFIDENCE, trial=False, profile=None):
    """Return an explicit blocker, not an implicit heuristic BUY decision."""
    if signal.get("action") != "BUY" or signal.get("confidence_score",0) < threshold:
        return f"Waiting for an AI BUY with confidence at least {threshold}."
    return risk_check(snapshot,signal,trial=trial,profile=profile)

def risk_check(snapshot,signal,trial=False,profile=None):
    """Independent price/spread/risk gates, with no invented model confidence."""
    try:
        price=float(snapshot["ticker"]["last"])
        stop=float(signal["stop_loss"])
        target=float(signal["take_profit"])
        bid=float(snapshot["book"]["bids"][0][0])
        ask=float(snapshot["book"]["asks"][0][0])
        if not all(math.isfinite(v) and v>0 for v in (price,stop,target,bid,ask)):
            return "Invalid quote or risk levels."
        if ask < bid or (ask-bid)/((ask+bid)/2)*100 > MAX_SPREAD_PCT:
            return "Spread exceeds the 0.30% entry limit."
        if not stop < price < target:
            return "Stop and target must surround the current price."
        risk=(price-stop)/price
        reward=(target-price)/price
        if not 0.003-1e-12 <= risk <= 0.025+1e-12:
            return "Stop distance must be between 0.3% and 2.5% for this day-trading pilot."
        if reward > 0.06+1e-12:
            return "Target exceeds the 6% day-trading limit."
        required=PROFILES[profile or ("relaxed" if trial else "normal")]["min_reward_risk"]
        if (reward-ROUND_TRIP_COST)/(risk+ROUND_TRIP_COST) < required:
            return f"Reward after estimated costs must be at least {required} times risk plus costs."
    except (KeyError,IndexError,ValueError,TypeError,ZeroDivisionError):
        return "A complete live order book and valid risk levels are required."
    return ""

def commission_step(high_water, cumulative_profit, rate=0.30):
    """Gross of platform fees, net of all exchange costs; no deposits in pilot."""
    new_profit=max(0.0,cumulative_profit-high_water)
    return max(high_water,cumulative_profit),new_profit,new_profit*rate
