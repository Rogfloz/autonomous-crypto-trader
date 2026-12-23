"""Public Coinbase momentum ranking. This module never generates orders."""
import math
import threading
import time
import ccxt
from provider_budget import public_coinbase,RequestBudgetBusy
from cadence import SCAN_SECONDS,next_scan_time
import pandas as pd
import pandas_ta as ta
from catalog import supported_symbols
from strategy import MIN_VOLUME_USD, MAX_WATCHLIST, entry_profile, PROFILES

def ticker_volume(ticker):
    value=ticker.get("quoteVolume")
    if value is None:
        value=float(ticker.get("baseVolume") or 0)*float(ticker.get("last") or 0)
    value=float(value or 0)
    return value if math.isfinite(value) else 0

def momentum(symbol, bars, ticker, now=None, reasons=None, trial=False, profile=None):
    """Only observed, closed 5-minute bars; never manufacture missing bars."""
    now=time.time() if now is None else now
    def reject(message):
        if reasons is not None: reasons["reason"]=message
        return None
    df=pd.DataFrame(bars,columns=["time","open","high","low","close","volume"])
    df=df[df.time/1000+300<=now].sort_values("time").drop_duplicates("time")
    if len(df)<25 or now-df.time.iloc[-1]/1000>600:
        return reject("Insufficient recent closed 5-minute bars (need at least 25).")
    last=float(df.close.iloc[-1])
    before=df[df.time<=df.time.iloc[-1]-900000]
    if before.empty or df.time.iloc[-1]-before.time.iloc[-1]>1200000 or last<=0:
        return reject("Missing recent 15-minute comparison; sparse or invalid real candles.")
    change=(last/float(before.close.iloc[-1])-1)*100
    ema=df.close.ewm(span=20,adjust=False).mean()
    rsi=float(ta.rsi(df.close,length=14).iloc[-1])
    average_volume=float(df.volume.iloc[-21:-1].mean())
    ratio=float(df.volume.iloc[-1])/average_volume if average_volume>0 else 0
    if not all(math.isfinite(v) for v in (change,rsi,ratio)):
        return reject("Momentum indicators are unavailable.")
    config=PROFILES[profile or ("relaxed" if trial else "normal")]
    min_gain,min_rsi,max_rsi,min_ratio=(config[k] for k in ("min_gain","rsi_min","rsi_max","min_volume_ratio"))
    if not (change>=min_gain and last>ema.iloc[-1] and ema.iloc[-1]>ema.iloc[-4]
            and min_rsi<=rsi<=max_rsi and ratio>=min_ratio):
        failed=[]
        if change<min_gain: failed.append(f"15m gain {change:.2f}% < {min_gain:.2f}%")
        if last<=ema.iloc[-1]: failed.append("price not above EMA20")
        if ema.iloc[-1]<=ema.iloc[-4]: failed.append("EMA20 not rising")
        if not min_rsi<=rsi<=max_rsi: failed.append(f"RSI {rsi:.1f} outside {min_rsi}–{max_rsi}")
        if ratio<min_ratio: failed.append(f"volume {ratio:.2f}× < {min_ratio:g}× average")
        # Informational only: genuine positive, above-EMA, rising setups that
        # still fail one or more existing entry-momentum gates.
        if reasons is not None and change>0 and last>ema.iloc[-1] and ema.iloc[-1]>ema.iloc[-4]:
            reasons["developing"]=dict(symbol=symbol,change_15m=change,
                rsi=rsi,volume_ratio=ratio,checked_at=now,
                candle_at=float(df.time.iloc[-1])/1000,blockers="; ".join(failed))
        return reject("; ".join(failed))
    score=min(100,40+min(change,3)*10+min(ratio,3)*8+(rsi-45)*0.3)
    return dict(symbol=symbol,score=round(score,1),change_15m=change,
                change_24h=float(ticker.get("percentage") or 0),
                volume_usd=ticker_volume(ticker),rsi=rsi,volume_ratio=ratio,checked_at=now)

class Scanner:
    def __init__(self,ledger):
        self.ledger=ledger
        self.lock=threading.RLock()
        self.client=public_coinbase({"timeout":8000},priority="background")
        self.tickers={}
        self.tickers_at=0
        self.bar_cache={}
        self.fetch_lock=threading.Lock()
        self.scan_progress=None
        self.busy=False
        saved=ledger.setting("scanner_view",{})
        self.updated_at=saved.get("updated_at",0)
        self.status="Ready to scan Coinbase USD spot markets."
        self.error=""
        self.universe=saved.get("universe",[])
        self.candidates=ledger.setting("ranked_candidates",[])
        self.developing=saved.get("developing",[])
        self.eligible_count=saved.get("eligible_count",0)
        self.last_attempt=0
        self.next_attempt=0
        self.failures=0
        self.duration=0
        self.liquidity={}
        self.liquidity_at=0

    def view(self):
        with self.lock:
            return dict(status=self.status,busy=self.busy,updated_at=self.updated_at,
                        next_attempt=self.next_attempt,duration=self.duration,target_seconds=SCAN_SECONDS,
                        last_attempt=self.last_attempt,
                        universe=list(self.universe),candidates=[dict(r) for r in self.candidates[:10]],
                        developing=[dict(r) for r in self.developing[:20] if 0<=time.time()-r["checked_at"]<300],
                        watchlist=self.ledger.setting("pilot_watchlist",[]),
                        eligible_count=self.eligible_count,error=self.error)

    def request(self):
        with self.lock:
            if self.busy or time.time()<self.next_attempt or time.time()-self.last_attempt<15:
                return False
            self.busy=True
            self.last_attempt=time.time()
            self.error=""
        threading.Thread(target=self._scan,daemon=True,name="paper-momentum-scan").start()
        return True

    def _scan(self):
        from cadence import remaining_delay,error_backoff
        started=time.monotonic()
        failed=False
        waiting=False
        try:
            universe,tickers=self.refresh_liquidity()
            eligible=[s for s in universe if s in tickers and ticker_volume(tickers[s])>=MIN_VOLUME_USD]
            # Scan every liquidity-eligible market, rather than only chart coins.
            eligible.sort(key=lambda s:float(tickers[s].get("percentage") or 0),reverse=True)
            if self.scan_progress is None:
                self.scan_progress=dict(eligible=eligible,index=0,found=[],developing=[],failures=0)
            progress=self.scan_progress
            eligible=progress["eligible"]
            with self.lock:
                self.universe=universe
                self.eligible_count=len(eligible)
                self.liquidity={s:tickers[s] for s in universe if s in tickers and ticker_volume(tickers[s])>=MIN_VOLUME_USD}
                self.liquidity_at=self.tickers_at
            found=progress["found"]
            failures=progress["failures"]
            for i in range(progress["index"],len(eligible)):
                symbol=eligible[i]
                if symbol not in self.liquidity:
                    progress["index"]=i+1
                    continue
                with self.lock:
                    self.status=f"Scanning {i+1}/{len(eligible)} liquid Coinbase markets · {len(found)} momentum matches"
                try:
                    closed_bucket=int(time.time()//300)
                    cached=self.bar_cache.get(symbol)
                    if not cached or cached[0]!=closed_bucket:
                        with self.fetch_lock:
                            bars=self.client.fetch_ohlcv(symbol,"5m",limit=65)
                        # Retain successful work if a later coin is rate-limited.
                        self.bar_cache[symbol]=(closed_bucket,bars)
                    else:bars=cached[1]
                    reasons={}
                    row=momentum(symbol,bars,tickers.get(symbol,{}),reasons=reasons,
                                 profile=entry_profile(self.ledger))
                    if row: found.append(row)
                    elif reasons.get("developing"):
                        progress["developing"].append(reasons["developing"])
                except RequestBudgetBusy:
                    # Resume this coin, not the beginning of the market universe.
                    raise
                except (ccxt.RateLimitExceeded,ccxt.NetworkError):
                    # Do not continue hammering other symbols after provider failure.
                    raise
                except Exception:
                    failures+=1
                progress["index"]=i+1
                progress["failures"]=failures
            # Never make an old candidate fresh just because a long pass completed.
            found=[r for r in found if time.time()-r["checked_at"]<300 and r["symbol"] in self.liquidity]
            found.sort(key=lambda r:r["score"],reverse=True)
            developing=[r for r in progress["developing"] if time.time()-r["checked_at"]<300 and r["symbol"] in self.liquidity]
            developing.sort(key=lambda r:r["change_15m"],reverse=True)
            with self.lock:
                self.bar_cache={s:v for s,v in self.bar_cache.items() if s in universe}
                self.candidates=found
                self.developing=developing[:20]
                if failures==0:
                    self.updated_at=time.time()
                failed=failures>0
                self.status=f"{len(found)} momentum matches · {len(eligible)} liquid markets checked · {failures} unavailable"
                self.error=f"{failures} markets could not be checked; results are partial." if failures else ""
                self.scan_progress=None
        except RequestBudgetBusy:
            waiting=True
            with self.lock:
                progress=self.scan_progress
                detail=f" · {progress['index']}/{len(progress['eligible'])} markets checked" if progress else ""
                self.status="Waiting for shared request allowance; scan will resume"+detail
                self.error=""
        except Exception as exc:
            failed=True
            with self.lock:
                self.error=f"Public scan failed ({type(exc).__name__}); previous results are not new signals."
                self.status="Scan unavailable; retry later."
        finally:
            with self.lock:
                self.duration=time.monotonic()-started
                if not waiting:self.failures=self.failures+1 if failed else 0
                now=time.time()
                self.next_attempt=now+15 if waiting else now+error_backoff(self.failures) if failed else next_scan_time(now)
                self.busy=False

    def refresh_liquidity(self):
        """Watchlist checks refresh this independently of the broad five-minute scan."""
        with self.fetch_lock:
            markets=self.client.load_markets()
            universe=supported_symbols(markets,"USD")
            if time.time()-self.tickers_at>=60 or not self.tickers:
                self.tickers=self.client.fetch_tickers()
                self.tickers_at=time.time()
            tickers=self.tickers
            with self.lock:
                self.universe=universe
                self.liquidity={s:tickers[s] for s in universe if s in tickers and ticker_volume(tickers[s])>=MIN_VOLUME_USD}
                self.liquidity_at=self.tickers_at
            return universe,tickers

    def set_watchlist(self,symbols):
        symbols=list(dict.fromkeys(symbols))
        with self.lock:
            if len(symbols)>MAX_WATCHLIST:
                raise ValueError("The watchlist allows at most 20 coins.")
            if any(s not in self.universe for s in symbols):
                raise ValueError("Scan first, then select supported Coinbase USD spot pairs.")
            self.ledger.set_setting("pilot_watchlist",symbols)
        return symbols

    def fill_watchlist(self):
        with self.lock:
            fresh=[r["symbol"] for r in self.candidates if time.time()-r["checked_at"]<300]
            if not fresh:
                raise ValueError("Run a scan first; no recent momentum candidates are available.")
            return self.set_watchlist(fresh[:MAX_WATCHLIST])

    def entry_ticker(self,symbol):
        with self.lock:
            if time.time()-self.liquidity_at>300:
                return None
            return self.liquidity.get(symbol)
