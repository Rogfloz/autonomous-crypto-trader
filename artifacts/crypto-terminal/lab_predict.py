"""Evidence-based shadow decisions; no access to actual order creation here."""
import time
import numpy as np
from lab_learning import feature_frame,predict,decision,COST
from lab_store import bars,get,put,records,setting,save_setting

def evaluate_symbol(model,symbol):
    if time.time()-model["created_at"]>30*86400:raise ValueError("Model is stale (older than 30 days).")
    rows=bars(symbol)
    represented={r["symbol"] for r in model.get("dataset",[])}
    if symbol not in represented:raise ValueError("Market not represented in this model's training dataset.")
    df,x,valid=feature_frame(rows)
    if df.empty or not valid.iloc[-1]:raise ValueError("Missing contiguous real feature history.")
    stamp=int(df.time.iloc[-1]+300)
    if time.time()-stamp>600:raise ValueError("Latest closed training-input bar is stale.")
    if time.time()-model["created_at"]>30*86400:raise ValueError("Model is stale (older than 30 days).")
    p=predict(model["artifact"],[x.iloc[-1].tolist()])[0]
    return stamp,decision(p)

def rationale(p):
    return (f"Learned ridge estimate: {p['expected_net']:.4%} after 0.4% estimated round-trip costs "
            f"over {p['horizon_minutes']} minutes; predicted downside {p['downside']:.4%}. "
            f"Stop distance {p['risk']:.4%}, gross target {p['reward']:.4%}. Not a calibrated probability.")

def shadow_cycle():
    id=setting("lab_shadow_model")
    if not id:return
    m=get("models",id)
    if not m:return
    previous=records("decisions",10000)
    for symbol in setting("pilot_watchlist",[]):
        try:
            stamp,p=evaluate_symbol(m,symbol)
            key=f"shadow:{id}:{symbol}:{stamp}"
            if get("decisions",key):continue
            # One hypothetical position per coin, with non-overlapping outcome windows.
            active=[d for d in previous if d["model_id"]==id and d["symbol"]==symbol and d["mode"]=="shadow"
                    and d.get("shadow_trade_net") is None and d.get("shadow_entry")]
            action=("HOLD" if active else "ENTRY") if p["action"]=="BUY" else (
                    "EXIT" if active and p["action"]=="SELL" else "HOLD" if active else "NO_TRADE")
            row=dict(id=key,model_id=id,symbol=symbol,data_time=stamp,created_at=time.time(),mode="shadow",
                     prediction=p,action=action,rationale=rationale(p),
                     risk_result="Hypothetical only; no paper ledger mutation. Entries settle on real future bars; missing outcomes remain unresolved.",
                     entry_time=(int(time.time())//300+1)*300,
                     shadow_entry=action=="ENTRY")
            put("decisions",key,row,False)
        except Exception as exc:
            key=f"shadow:{id}:{symbol}:failure:{int(time.time()//300)}"
            put("decisions",key,dict(id=key,model_id=id,symbol=symbol,data_time=None,created_at=time.time(),
                mode="shadow",action="NO_TRADE",prediction={},rationale="Model/data unavailable",
                risk_result=str(exc)[:180] if isinstance(exc,ValueError) else type(exc).__name__),False)
    # Mature hypothetical entries only using genuine, contiguous future market bars.
    for d in previous:
        if d["mode"]!="shadow" or not d.get("shadow_entry") or d.get("shadow_trade_net") is not None:continue
        p=d["prediction"];entry_time=d["entry_time"]
        future=[r for r in bars(d["symbol"]) if r[0]>=entry_time][:p["horizon_minutes"]//5]
        n=p["horizon_minutes"]//5
        if len(future)!=n or future[0][0]!=entry_time or any(future[i][0]!=entry_time+i*300 for i in range(n)):continue
        price=future[0][1];ret=future[-1][4]/price-1
        for r in future:
            if r[3]/price-1<=-p["risk"]:ret=-p["risk"];break
            if r[2]/price-1>=p["reward"]:ret=p["reward"];break
        d["shadow_trade_net"]=ret-COST;d["settled_at"]=time.time()
        d["shadow_outcome_method"]="Non-overlapping fixed-horizon with stop/target; stop-first if same bar. Dynamic EXIT suggestions are separately logged, not assumed fills."
        put("decisions",d["id"],d)
