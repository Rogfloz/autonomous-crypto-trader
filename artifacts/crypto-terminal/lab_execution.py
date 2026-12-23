"""Model-controlled paper execution, using the existing independent risk ledger."""
import time
from lab_store import setting,get,put,eligibility
from lab_predict import evaluate_symbol,rationale
from market import executable
from strategy import risk_check

def cycle(engine,id):
    model=get("models",id)
    if not model:raise ValueError("Selected model missing; new entries disabled.")
    eligible,reason=eligibility(model)
    targets=list(dict.fromkeys(setting("pilot_watchlist",[])+[p["symbol"] for p in engine.ledger.positions()]))
    ranked=[]
    for symbol in targets:
        try:
            stamp,p=evaluate_symbol(model,symbol);ranked.append((p["expected_net"],symbol,stamp,p))
        except Exception as exc:
            key=f"paper:{id}:{symbol}:failure:{int(time.time()//300)}"
            put("decisions",key,dict(id=key,model_id=id,symbol=symbol,data_time=None,created_at=time.time(),
                mode="paper",action="NO_TRADE",prediction={},rationale="Model or input unavailable",
                risk_result=str(exc)[:180] if isinstance(exc,ValueError) else type(exc).__name__),False)
    for _,symbol,stamp,p in sorted(ranked,reverse=True):
        # A bar is evaluated only once per version/mode, even after worker restart.
        key=f"paper:{id}:{symbol}:{stamp}"
        if get("decisions",key):continue
        row=dict(id=key,model_id=id,symbol=symbol,data_time=stamp,created_at=time.time(),mode="paper",
                 prediction=p,action="NO_TRADE",rationale=rationale(p),risk_result="Decision claimed; execution not confirmed")
        put("decisions",key,row,False)
        try:
            if setting("lab_active_model")!=id or not engine.ledger.setting("bot_enabled",False):
                raise ValueError("Paused or owner changed model.")
            snap=engine.snapshot("coinbase",symbol,"5m")
            if not executable(snap):raise ValueError("Fresh executable quote unavailable.")
            price=snap["ticker"]["last"]
            position=next((v for v in engine.ledger.positions() if v["symbol"]==symbol and v["exchange"]=="coinbase"),None)
            if position:
                if p["action"]=="SELL":
                    engine.ledger.close(position["id"],price,f"Model {id}: {rationale(p)}",execution_source=id)
                    row.update(action="EXIT",risk_result="Model exit processed; see actual paper ledger.")
                else:row.update(action="HOLD",risk_result="Open position retained; independent stop/target/time monitoring remains active.")
            elif p["action"]=="BUY":
                if not eligible:raise ValueError(reason)
                signal=dict(action="BUY",confidence_score=None,stop_loss=price*(1-p["risk"]),
                            take_profit=price*(1+p["reward"]),reasoning=f"Model {id}: {rationale(p)}",
                            key=key,timeframe="5m",_worker=True,_model=id,bar=stamp-300,
                            symbol=symbol,exchange="coinbase",time=time.time(),
                            confidence_kind="Not a probability: learned-edge and independent-risk eligibility gate")
                blocker=risk_check(snap,signal)
                if not blocker:blocker=engine.ledger.buy("coinbase",symbol,price,signal)
                if blocker:raise ValueError(blocker)
                engine.ledger.save_signal(key,signal)
                row.update(action="ENTRY",risk_result="Independent spread/risk/position/exposure/loss/cooldown checks passed.")
            else:row.update(action="NO_TRADE",risk_result="Predicted edge does not clear cost-adjusted risk requirements.")
        except Exception as exc:
            row["risk_result"]=str(exc)[:200] if isinstance(exc,ValueError) else f"Execution blocked ({type(exc).__name__})"
        put("decisions",key,row)
    engine.status=f"Model {id[:8]} evaluated {len(ranked)} watched/open markets; protective monitoring independent."
