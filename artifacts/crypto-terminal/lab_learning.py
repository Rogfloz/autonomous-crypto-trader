"""Deterministic ridge regression on real, contiguous, CLOSED 5-minute bars.
No LLM is used. Fit preprocessing on training rows only. Execution begins next bar.
"""
import hashlib
import json
import numpy as np
import pandas as pd

HORIZONS=(1,3,6)
COST=.004
FEATURES=["return_5m","return_15m","return_30m","return_60m","return_120m",
          "range_fraction","body_fraction","volume_vs_20","volatility_20",
          "distance_ema20","ema20_slope_15m","rsi14_scaled"]
DESCRIPTIONS="Lagged close returns; bar range/body; volume relative to trailing mean; trailing return volatility; causal EMA20 distance/slope; causal RSI14. No symbol identity, future values or fabricated historical spread features."

def feature_frame(rows):
    df=pd.DataFrame(rows,columns=["time","open","high","low","close","volume"],dtype=float)
    df=df.sort_values("time").drop_duplicates("time")
    c=df.close; r=c.pct_change();ema=c.ewm(span=20,adjust=False).mean()
    up=c.diff().clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    down=(-c.diff().clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rsi=(100-100/(1+up/down.replace(0,np.nan))).fillna(50)
    x=pd.DataFrame(index=df.index)
    for lag in (1,3,6,12,24): x[f"return_{lag*5}m"]=c.pct_change(lag)
    x["range_fraction"]=(df.high-df.low)/c
    x["body_fraction"]=(c-df.open)/df.open
    x["volume_vs_20"]=df.volume/df.volume.rolling(20).mean().replace(0,np.nan)-1
    x["volatility_20"]=r.rolling(20).std()
    x["distance_ema20"]=c/ema-1;x["ema20_slope_15m"]=ema/ema.shift(3)-1
    x["rsi14_scaled"]=rsi/100
    # Skip gaps, never forward-fill exchange bars. Require 50 contiguous bars.
    valid=df.time.diff().eq(300).rolling(50).sum().eq(50) & np.isfinite(x).all(axis=1)
    return df,x,valid

def samples(by_symbol):
    out=[]
    for symbol,rows in by_symbol.items():
        df,x,valid=feature_frame(rows)
        for i in range(50,len(df)-6):
            if not valid.iloc[i] or not np.all(np.diff(df.time.iloc[i:i+7])==300): continue
            start=float(df.open.iloc[i+1]);targets=[];paths=[]
            for h in HORIZONS:
                targets.append(float(df.close.iloc[i+h]/start-1-COST))
            for h in HORIZONS:
                targets.append(float(df.low.iloc[i+1:i+h+1].min()/start-1))
            for j in range(1,7):
                paths.append([float(df.high.iloc[i+j]/start-1),float(df.low.iloc[i+j]/start-1),float(df.close.iloc[i+j]/start-1)])
            out.append(dict(symbol=symbol,time=int(df.time.iloc[i]+300),
                            end=int(df.time.iloc[i+6]+300),x=x.iloc[i].tolist(),y=targets,path=paths))
    return sorted(out,key=lambda r:(r["time"],r["symbol"]))

def split(rows,watermark=0):
    times=sorted(set(r["time"] for r in rows))
    if len(times)<1200: raise ValueError("Need at least 1,200 distinct usable 5-minute timestamps; collect more real history.")
    b1=times[int(len(times)*.6)];b2=times[int(len(times)*.8)]
    if b2<=watermark: raise ValueError("Final holdout was already consumed. Collect a genuinely later unseen evaluation period.")
    train=[r for r in rows if r["end"]<b1]
    validation=[r for r in rows if b1<=r["time"] and r["end"]<b2]
    test=[r for r in rows if r["time"]>=b2]
    if min(map(len,(train,validation,test)))<200: raise ValueError("Insufficient purged chronological split coverage.")
    return train,validation,test

def fit(rows,alpha):
    x=np.array([r["x"] for r in rows]);y=np.array([r["y"] for r in rows])
    mean=x.mean(axis=0);scale=np.maximum(x.std(axis=0),1e-8)
    z=np.c_[np.ones(len(x)),np.clip((x-mean)/scale,-10,10)]
    penalty=np.eye(z.shape[1])*alpha;penalty[0,0]=0
    w=np.linalg.solve(z.T@z+penalty,z.T@y)
    return dict(mean=mean.tolist(),scale=scale.tolist(),weights=w.tolist(),alpha=alpha,features=FEATURES)

def predict(artifact,x):
    a=np.asarray(x,dtype=float)
    if not np.isfinite(a).all() or a.shape[-1]!=len(FEATURES): raise ValueError("Invalid model features")
    z=np.clip((a-np.array(artifact["mean"]))/np.array(artifact["scale"]),-10,10)
    return np.c_[np.ones(len(np.atleast_2d(z))),np.atleast_2d(z)]@np.array(artifact["weights"])

def decision(pred):
    p=np.asarray(pred)
    if p.shape!=(6,) or not np.isfinite(p).all(): raise ValueError("Invalid prediction")
    h=int(np.argmax(p[:3]+.5*np.minimum(p[3:],0)))
    risk=float(np.clip(-p[h+3],.003,.025))
    reward=float(p[h]+COST)
    action="BUY" if p[h]>.002 and reward<=.06 and (reward-COST)/(risk+COST)>=1.5 else ("SELL" if max(p[:3])<0 else "HOLD")
    return dict(action=action,horizon_minutes=HORIZONS[h]*5,expected_net=float(p[h]),downside=float(p[h+3]),
                risk=risk,reward=reward,all_horizons=p.tolist())

def simulate(rows,predictions,kind="model"):
    # Same fixed 30-minute non-overlapping decision grid for every benchmark.
    # Up to 15 equal 5% allocations; conservative stop-first on ambiguous bars.
    cash=10000.;peak=cash;maxdd=0.;trades=0;turnover=0.;daily={};profit=0
    bytime={}
    for row,p in zip(rows,predictions): bytime.setdefault(row["time"],[]).append((row,p))
    next_time=0;cooldowns={};returns=[]
    for t,group in sorted(bytime.items()):
        if t<next_time: continue
        next_time=t+2700 # 30-minute max outcome plus existing 15-minute cooldown
        candidates=[]
        for r,p in group:
            d=decision(p)
            if kind=="flat": continue
            if kind=="momentum":
                if r["x"][1]<=0: continue
                d=dict(action="BUY",risk=.005,reward=.02,horizon_minutes=30,expected_net=r["x"][1])
            if kind=="rule":
                x=r["x"]
                if not (x[1]>=.002 and x[9]>0 and x[10]>0 and .45<=x[11]<=.72 and x[7]>=0): continue
                d=dict(action="BUY",risk=.005,reward=.02,horizon_minutes=30,expected_net=x[1])
            if d["action"]=="BUY" and t>=cooldowns.get(r["symbol"],0): candidates.append((r,d))
        day=int(t//86400);daily.setdefault(day,cash)
        if daily[day]-cash>=daily[day]*.02: continue
        budget=cash*.05;change=0
        for r,d in sorted(candidates,key=lambda q:q[1]["expected_net"],reverse=True)[:15]:
            horizon=d["horizon_minutes"]//5
            ret=r["path"][horizon-1][2]
            for high,low,close in r["path"][:horizon]:
                if low<=-d["risk"]:ret=-d["risk"];break
                if high>=d["reward"]:ret=d["reward"];break
            net=ret-COST
            change+=budget*net;turnover+=budget*2;trades+=1;returns.append(net)
            cooldowns[r["symbol"]]=t+horizon*300+900
        cash+=change;peak=max(peak,cash);maxdd=max(maxdd,(peak-cash)/peak)
    return dict(net_return=(cash/10000-1),max_drawdown=maxdd,turnover=turnover/10000,
                trade_count=trades,mean_trade_net=float(np.mean(returns)) if returns else 0)

def train_evaluate(by_symbol,watermark=0):
    rows=samples(by_symbol);tr,va,te=split(rows,watermark)
    # Only validation selects the regularization strength; final test is not consulted.
    trials=[]
    for alpha in (1.,10.,100.):
        artifact=fit(tr,alpha);p=predict(artifact,[r["x"] for r in va])
        trials.append((simulate(va,p)["net_return"],alpha,artifact))
    _,alpha,artifact=max(trials,key=lambda q:(q[0],q[1]))
    p=predict(artifact,[r["x"] for r in te]);truth=np.array([r["y"] for r in te])
    metrics={kind:simulate(te,p,kind) for kind in ("model","rule","momentum","flat")}
    metrics["model"].update(rmse=np.sqrt(np.mean((p-truth)**2,axis=0)).tolist(),
                            directional_quality=float(np.mean((p[:,:3]>0)==(truth[:,:3]>0))))
    eligible=(metrics["model"]["trade_count"]>=20 and metrics["model"]["net_return"]>0
              and metrics["model"]["max_drawdown"]<=.1
              and metrics["model"]["net_return"]>=max(metrics[k]["net_return"] for k in ("rule","momentum","flat")))
    report=dict(samples=len(rows),splits={name:dict(samples=len(group),first=group[0]["time"],last=max(r["end"] for r in group))
                 for name,group in (("train",tr),("validation",va),("test",te))},
                features=FEATURES,feature_descriptions=DESCRIPTIONS,horizons_minutes=[5,15,30],
                costs=dict(fee_per_side=.001,slippage_per_side=.001,round_trip=COST,historical_spread="Not available; never fabricated"),
                test=metrics,validation_trials=[dict(alpha=a,net_return=s) for s,a,_ in trials],
                test_eligible=eligible,seed="Deterministic linear algebra, no random split",
                data_hash=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest(),
                limitations=["Research simulation, not guaranteed profit; OHLCV fills lack historical depth/spread and queue priority.",
                  "Current-watchlist survivorship bias; no delisted-universe reconstruction.",
                  "Rule benchmark replicates deterministic momentum gates with fixed risk levels, NOT historical chatbot opinions, which cannot be reconstructed.",
                  "Existing chatbot paper ledger remains separate and can be compared prospectively.",
                  "Evaluation uses a non-overlapping 45-minute grid; actual paper monitoring and dynamic model exits differ.",
                  "Drawdown is sampled at evaluation settlements, not tick-level intratrade drawdown.",
                  "Prices used for labels start at the next bar open. Purge uses maximum 30-minute label end across all coins."])
    return artifact,report,rows
