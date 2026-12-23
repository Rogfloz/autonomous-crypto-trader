"""Single background paper worker independent of Streamlit refresh sessions."""
import threading
import time
import os
from market import Market, PERIODS, executable
from provider_budget import request_priority,protective_request
from ledger import Ledger
from market_store import MarketStore
from signals import generate, analysis_candles
from scanner import Scanner, momentum
from strategy import CONFIDENCE, EXIT_CONFIDENCE, TIMEFRAME, MAX_HOLD_SECONDS, entry_check, confidence_gate, entry_profile, PROFILES
from cadence import TARGET_SECONDS, WATCHLIST_SECONDS, SCAN_SECONDS, remaining_delay, next_watchlist_time
from entry_diagnostics import record as record_entry, bar_time

class Engine:
    def __init__(self):
        self.market=Market()
        self.ledger=Ledger()
        self.market_store=MarketStore()
        self.enabled=self.ledger.setting("bot_enabled",False)
        self.selection=tuple(self.ledger.setting("chart_selection",["coinbase","BTC/USD","5m"]))
        self.status="Paper bot paused"
        self.marks={}
        self.lock=threading.RLock()
        self.scanner=Scanner(self.ledger)
        self.trading_scope=self.ledger.setting("pilot_scope","watchlist")
        self.watch_status={}
        self.analysis_busy=False
        self.next_analysis_at=0
        self.analysis_started=0
        self.analysis_completed=0
        self.analysis_cursor=0
        self.auto_fill=self.ledger.setting("auto_fill_requested",False)
        if self.enabled: self.scanner.request()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def snapshot(self,exchange,symbol,timeframe):
        store = getattr(self, "market_store", None)
        snap = store.snapshot(symbol, timeframe) if exchange == "coinbase" and store else None
        collector_offline = (snap is not None and store.health()["state"] in ("offline", "stopped"))
        if collector_offline:
            snap = dict(snap, source="stale", trade_ready=False, book={"bids": [], "asks": []},
                        error="Collector offline. Live refresh required; trading blocked.")
        protective_refresh = (protective_request() and snap is not None and
                              (not executable(snap) or time.time()-snap.get("updated_at",0)>=TARGET_SECONDS))
        if snap is None or collector_offline or protective_refresh:
            # Direct Streamlit mode must still fetch real data after a collector
            # shutdown. Protective checks also refresh late collector data even
            # while collection is running. Market/provider backoffs still apply.
            try:
                fresh = self.market.snapshot(exchange,symbol,timeframe)
            except Exception:
                if snap is None:
                    raise
                # Keep the stored real chart, already labelled stale and non-tradable.
            else:
                if snap is None or fresh["source"] == "live":
                    snap = fresh
        if snap["source"]=="live":
            self.marks[(exchange,symbol)]=snap["ticker"]["last"]
        return snap

    def collector_health(self):
        return self.market_store.health()

    def configure(self,enabled,exchange,symbol,timeframe):
        with self.lock:
            starting=enabled and not self.enabled
            self.selection=(exchange,symbol,timeframe)
            self.enabled=bool(enabled)
            self.status="Waiting for closed candle" if enabled else "Paper bot paused; protective exits remain monitored"
            if starting and getattr(self,"trading_scope","chart")=="watchlist":
                self.auto_fill=not self.ledger.setting("pilot_watchlist",[])
                self.scanner.request()

    def scan_view(self):
        view=self.scanner.view()
        opened={p["symbol"] for p in self.ledger.positions() if p["exchange"]=="coinbase"}
        view["watchlist_status"]=[dict(symbol=s,position="Open" if s in opened else "Not open",
                                      **self.watch_status.get(s,{"state":"Waiting for evaluation","last_check":0}))
                                   for s in view["watchlist"]]
        return view

    def request_scan(self):
        return self.scanner.request()

    def set_watchlist(self,symbols):
        result=self.scanner.set_watchlist(symbols)
        self.auto_fill=False
        return result

    def fill_watchlist(self):
        if getattr(self.ledger,"postgres",False) is True:
            import json
            with self.ledger.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                requested=db.execute("SELECT value FROM pilot_settings WHERE key='auto_fill_requested'").fetchone()
                existing=db.execute("SELECT value FROM pilot_settings WHERE key='pilot_watchlist'").fetchone()
                if not requested or json.loads(requested[0]) is not True or (existing and json.loads(existing[0])):
                    self.auto_fill=False
                    return json.loads(existing[0]) if existing else []
                result=[r["symbol"] for r in self.scanner.candidates if time.time()-r["checked_at"]<300][:20]
                if not result: raise ValueError("No fresh momentum candidates")
                for key,value in [("pilot_watchlist",result),("auto_fill_requested",False)]:
                    db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",(key,json.dumps(value)))
                self.auto_fill=False
                return result
        result=self.scanner.fill_watchlist()
        self.auto_fill=False
        self.ledger.set_setting("auto_fill_requested",False)
        return result

    def set_trading_scope(self,scope):
        if scope not in ("watchlist","chart"):
            raise ValueError("Unknown trading scope")
        with self.lock:
            self.trading_scope=scope
            self.ledger.set_setting("pilot_scope",scope)

    def selected_for_entries(self,exchange,symbol,timeframe):
        if not self.enabled:
            return False
        if getattr(self,"trading_scope","chart")=="watchlist":
            return exchange=="coinbase" and timeframe==TIMEFRAME and symbol in self.ledger.setting("pilot_watchlist",[])
        return self.selection==(exchange,symbol,timeframe)

    def analyze(self,exchange,symbol,timeframe):
        # No global lock across AI latency: protective exits keep their own loop.
        target=(exchange,symbol,timeframe)
        eligible=self.selected_for_entries(*target) and not self.ledger.setting("lab_active_model")
        try:
            snap=self.snapshot(exchange,symbol,timeframe)
        except Exception as exc:
            if eligible: record_entry(self.ledger,target,None,"feed","Snapshot unavailable",evidence={"error_type":type(exc).__name__})
            raise
        try:
            closed=analysis_candles(snap,timeframe)
        except ValueError as exc:
            if eligible: record_entry(self.ledger,target,bar_time(snap,timeframe),
                                      "feed" if not executable(snap) else "history",str(exc)[:300])
            raise
        key=f"{exchange}:{symbol}:{timeframe}:{int(closed.iloc[-1].time)}"
        if not self.ledger.claim_signal(key):
            if eligible: record_entry(self.ledger,target,int(closed.iloc[-1].time),"repeat",
                                      "Closed bar already claimed; no new AI decision",kind="repeat")
            return next((s for s in self.signals() if s.get("key")==key),{"action":"HOLD","confidence_score":1,"reasoning":"This closed bar has already been processed or its analysis failed. Waiting for the next bar.","stop_loss":snap["ticker"]["last"]*.98,"take_profit":snap["ticker"]["last"]*1.04})
        try:
            decision_profile=entry_profile(self.ledger)
            signal,bar=generate(snap,timeframe,profile=decision_profile)
        except Exception as exc:
            if eligible: record_entry(self.ledger,target,int(closed.iloc[-1].time),"analysis",
                                      "AI response unavailable or invalid",evidence={"error_type":type(exc).__name__,**getattr(exc,"diagnostics",{})})
            raise
        signal.update(symbol=symbol,exchange=exchange,time=time.time(),bar=bar,key=key,timeframe=timeframe)
        from reasoning_feed import capture_evidence
        signal["market_evidence"]=capture_evidence(snap,closed,exchange)
        if os.getenv("PAPER_WORKER")=="1": signal["_worker"]=True
        self.ledger.save_signal(key,signal)
        threshold=PROFILES[decision_profile]["confidence"] if signal["action"]=="BUY" else EXIT_CONFIDENCE
        category,reason="selection","Entries paused, strategy changed or target not selected"
        evidence={k:signal[k] for k in ("action","confidence_score","stop_loss","take_profit")}
        evidence["required_confidence"]=threshold
        if signal["confidence_score"]<threshold:
            category,reason="confidence",f"Confidence below {threshold}"
        elif signal["action"]!="BUY":
            category,reason="signal",f"AI returned {signal['action']}, not BUY"
        if self.enabled and not self.ledger.setting("lab_active_model") and signal["confidence_score"]>=threshold:
            try:
                fresh=self.snapshot(exchange,symbol,timeframe)
            except Exception as exc:
                signal["execution"]=dict(status="blocked",reason="Post-analysis snapshot unavailable",
                                         checked_at=time.time())
                self.ledger.save_signal(key,signal)
                if eligible: record_entry(self.ledger,target,bar,"feed","Post-analysis snapshot unavailable",
                                          kind="decision",evidence={"error_type":type(exc).__name__,**evidence})
                raise
            if executable(fresh):
                price=fresh["ticker"]["last"]
                if signal["action"]=="BUY" and self.selected_for_entries(exchange,symbol,timeframe):
                    trial=decision_profile!="normal"
                    signal["_relaxed_entry"]=trial
                    signal["_entry_profile"]=decision_profile
                    evidence["entry_profile"]=decision_profile
                    signal["reasoning"]+=f" | Rules PAPER profile: {decision_profile}."
                    blocker=entry_check(fresh,signal,threshold,profile=decision_profile)
                    if entry_profile(self.ledger)!=decision_profile:
                        blocker="Paper profile changed during analysis; waiting for a new signal."
                    category="risk"
                    evidence.update(price=price,bid=fresh.get("book",{}).get("bids",[])[:1],
                                    ask=fresh.get("book",{}).get("asks",[])[:1])
                    if not blocker and getattr(self,"trading_scope","chart")=="watchlist":
                        ticker=self.scanner.entry_ticker(symbol)
                        bars=fresh["candles"][["time","open","high","low","close","volume"]].copy()
                        bars["time"]*=1000
                        reasons={}
                        if ticker is None or momentum(symbol,bars.values.tolist(),ticker,reasons=reasons,profile=decision_profile) is None:
                            blocker="Momentum or liquidity no longer meets entry rules."
                            category="momentum"
                            evidence["momentum"]=reasons.get("reason","Fresh liquidity ticker unavailable")
                    if not blocker:
                        with self.lock:
                            blocker=(self.ledger.buy(exchange,symbol,price,signal)
                                     if self.selected_for_entries(exchange,symbol,timeframe)
                                     else "Entries paused or coin removed while analysis was running.")
                    self.status=blocker or f"Opened paper trade: {symbol}"
                    category,reason=(category,blocker) if blocker else ("opened","Opened paper trade")
                elif signal["action"]=="SELL":
                    for p in self.ledger.positions():
                        if (p["exchange"],p["symbol"])==(exchange,symbol):
                            self.ledger.close(p["id"],price,signal["reasoning"],execution_source="rules")
                            self.status=f"Closed paper trade: {symbol}"
            elif signal["action"]=="BUY":
                category,reason="feed","Post-analysis quote is not executable"
        if eligible:
            record_entry(self.ledger,target,bar,category,reason,kind="decision",evidence=evidence)
        signal["execution"]=dict(
            status="opened" if category=="opened" else "hold" if signal["action"]=="HOLD"
                else "sell_evaluated" if signal["action"]=="SELL" else "blocked",
            reason=reason if signal["action"]=="BUY" else
                "AI chose HOLD; no entry submitted." if signal["action"]=="HOLD" else
                "SELL analysis completed. Confirm actual closures in Trade history; a SELL signal alone is not a fill.",
            checked_at=time.time(),required_confidence=threshold,
            profile=evidence.get("entry_profile",self.ledger.setting("paper_entry_profile","normal")))
        self.ledger.save_signal(key,signal)
        return signal

    def close_position(self,id):
        with self.lock:
            p=next((p for p in self.ledger.positions() if p["id"]==id),None)
            if not p: return dict(status="already_filled",message="Position is already closed or no longer exists; no additional sell.")
            with request_priority("protective"):
                snap=self.snapshot(p["exchange"],p["symbol"],"1m")
            if not executable(snap):
                raise ValueError("Fresh live quote required to close position")
            self.ledger.close(id,snap["ticker"]["last"],"Manual paper close")
            return dict(status="filled",message=f"Manual PAPER SELL completed for {p['symbol']}. See Trade history for realized P/L.")

    def account(self):
        return self.ledger.account(self.marks)

    def signals(self):
        return self.ledger.signals()

    def live_status(self, exchange="coinbase"):
        prefix = exchange.upper()
        configured = bool(os.getenv(prefix+"_API_KEY") and os.getenv(prefix+"_API_SECRET"))
        return {"configured":configured,"message":("Credentials are present but not yet validated. " if configured else "Exchange credentials have not been added. ") + "Live execution is locked in this web dashboard. Run the read-only connection check, then explicitly arm the local runner. No real orders are sent from this page."}

    def run(self):
        while True:
            cycle_started=time.monotonic()
            try:
                if getattr(self.ledger,"postgres",False) is True:
                    previous=self.enabled
                    self.enabled=self.ledger.setting("bot_enabled",False)
                    self.auto_fill=self.ledger.setting("auto_fill_requested",False)
                    self.trading_scope=self.ledger.setting("pilot_scope","watchlist")
                    self.selection=tuple(self.ledger.setting("chart_selection",["coinbase","BTC/USD","5m"]))
                    self.process_commands()
                for p in self.ledger.positions():
                    try:
                        with request_priority("protective"):
                            snap=self.snapshot(p["exchange"],p["symbol"],"1m")
                        if executable(snap):
                            self.watch_status[p["symbol"]]=dict(state="Fresh protective quote checked",last_check=time.time(),last_quote_success=snap.get("updated_at"))
                            price=snap["ticker"]["last"]
                            reason=("Stop loss" if price<=p["stop_loss"] else
                                    "Take profit" if price>=p["take_profit"] else
                                    "60-minute day-trade time exit" if time.time()-p["opened_at"]>=MAX_HOLD_SECONDS else "")
                            if reason: self.ledger.close(p["id"],price,reason)
                        else:
                            self.watch_status[p["symbol"]]=dict(state="STALE FEED: cannot safely simulate a protective fill; retrying",last_check=time.time())
                    except Exception as exc:
                        self.status=f"Protective quote unavailable for {p['symbol']} ({type(exc).__name__}); retrying."
                if self.enabled:
                    if self.trading_scope=="watchlist":
                        if self.ledger.setting("follow_scanner",False):
                            from watch_selection import sync_candidates
                            with self.scanner.lock:
                                sync_candidates(self.ledger,list(self.scanner.candidates),list(self.scanner.universe))
                        if time.time()-self.scanner.last_attempt>=TARGET_SECONDS:
                            self.scanner.request()
                        if self.auto_fill and not self.scanner.busy:
                            try: self.fill_watchlist()
                            except ValueError: self.status="Waiting for momentum candidates to seed the watchlist."
                    with self.lock:
                        if not self.analysis_busy and time.time()>=getattr(self,"next_analysis_at",0):
                            self.analysis_busy=True
                            self.analysis_started=time.time()
                            threading.Thread(target=self._analyze_next,daemon=True,name="paper-ai-evaluation").start()
            except Exception as exc:
                self.status=f"Execution paused for this cycle: {type(exc).__name__}. Check market/provider availability."
            if getattr(self.ledger,"postgres",False) is True:
              try:
                self.ledger.set_setting("worker_health",dict(heartbeat=time.time(),running=self.enabled,pid=os.getpid(),
                    status=self.status if self.enabled else "Paused; protective exits remain monitored",
                    last_scan=self.scanner.updated_at,last_cycle=time.time(),
                    cycle_seconds=time.monotonic()-cycle_started,target_seconds=TARGET_SECONDS,
                    watchlist_target_seconds=WATCHLIST_SECONDS,scan_target_seconds=SCAN_SECONDS,
                    watchlist_started=getattr(self,"analysis_started",0),
                    watchlist_completed=getattr(self,"analysis_completed",0),
                    watchlist_busy=self.analysis_busy,next_watchlist=getattr(self,"next_analysis_at",0)))
                self.ledger.set_setting("scanner_view",self.scan_view())
                self.ledger.set_setting("ranked_candidates",self.scanner.candidates)
                self.ledger.set_setting("paper_marks",{"|".join(k):v for k,v in self.marks.items()})
                self.ledger.account(self.marks)
              except Exception:
                # Losing durable storage must stop this worker, not allow memory-only trades.
                if os.getenv("PAPER_WORKER")=="1": os._exit(1)
                raise
            time.sleep(remaining_delay(time.monotonic()-cycle_started))

    def process_commands(self):
        import json
        with self.ledger.connect() as db:
            commands=[dict(r) for r in db.execute("SELECT * FROM commands WHERE completed_at IS NULL ORDER BY created_at LIMIT 1")]
        for command in commands:
            payload=json.loads(command["payload"])
            result=None;error=None
            try:
                if command["kind"]=="scan": result=self.scanner.request()
                elif command["kind"]=="close": result=self.close_position(payload["id"])
                elif command["kind"]=="manual_buy":
                    from manual_trading import execute_manual_buy
                    result=execute_manual_buy(self,command["id"],payload,command["created_at"])
                elif command["kind"]=="analyze": result=self.analyze(**payload)
                else: error="Unknown command"
            except Exception as exc: error=f"Command deferred or rejected: {type(exc).__name__}"
            with self.ledger.connect() as db:
                db.execute("UPDATE commands SET completed_at=?,result=?,error=? WHERE id=?",
                           (time.time(),json.dumps(result),error,command["id"]))

    def _analyze_next(self):
        try:
            if self.trading_scope=="watchlist":
                try:self.scanner.refresh_liquidity()
                except Exception:self.status="Liquidity refresh deferred; entries still require valid current data."
            model_id=self.ledger.setting("lab_active_model") if getattr(self.ledger,"postgres",False) is True else None
            if model_id:
                from lab_execution import cycle
                try:cycle(self,model_id)
                except Exception as exc:self.status=f"Model evaluation blocked ({type(exc).__name__}); protective monitoring continues."
                return
            if self.trading_scope=="watchlist":
                symbols=self.ledger.setting("pilot_watchlist",[])
                targets=[("coinbase",s,TIMEFRAME) for s in symbols]
                targets += [(p["exchange"],p["symbol"],TIMEFRAME) for p in self.ledger.positions()]
                targets=list(dict.fromkeys(targets))
            else:
                targets=[self.selection]
            if not targets:
                self.status="Watchlist empty. Scan or add coins; no entries will be opened."
                return
            for target in targets:
                if not self.enabled:break
                self._evaluate_target(target)
        finally:
            with self.lock:
                self.analysis_completed=time.time()
                self.next_analysis_at=next_watchlist_time(getattr(self,"analysis_started",0),self.analysis_completed)
                self.analysis_busy=False

    def _evaluate_target(self,target):
            ex,symbol,tf=target
            self.status=f"Evaluating {symbol} · {tf} · up to 15 open trades"
            precheck=False
            try:
                opened=any((p["exchange"],p["symbol"])==(ex,symbol) for p in self.ledger.positions())
                if self.trading_scope=="watchlist" and not opened:
                    precheck=True
                    snap=self.snapshot(ex,symbol,tf)
                    ticker=self.scanner.entry_ticker(symbol)
                    bars=snap["candles"].copy()
                    qualifies=False
                    reasons={}
                    if executable(snap) and ticker is not None and not bars.empty:
                        bars=bars[["time","open","high","low","close","volume"]]
                        bars["time"]*=1000
                        qualifies=momentum(symbol,bars.values.tolist(),ticker,reasons=reasons,
                            profile=entry_profile(self.ledger)) is not None
                    if not qualifies:
                        reason=(snap.get("market_notice") or snap.get("error") or "Stale feed; fresh executable quote required") if not executable(snap) else (
                            "Fresh scan with at least $1m 24h volume required" if ticker is None else reasons.get("reason","Insufficient real candle history"))
                        self.watch_status[symbol]=dict(state=reason+"; no AI request spent",last_check=time.time())
                        category=("feed" if not executable(snap) else "liquidity" if ticker is None
                                  else "history" if bars.empty or "bars" in reason or "candles" in reason
                                  else "momentum")
                        if self.selected_for_entries(*target):
                            record_entry(self.ledger,target,bar_time(snap,tf),category,reason)
                        return
                precheck=False
                result=self.analyze(*target)
                self.watch_status[symbol]=dict(state=f"{result['action']} · confidence {result['confidence_score']} · {self.status}",last_check=time.time())
            except Exception as exc:
                if precheck and self.selected_for_entries(*target):
                    record_entry(self.ledger,target,None,"feed","Entry prerequisite check unavailable",
                                 evidence={"error_type":type(exc).__name__})
                self.watch_status[symbol]=dict(state=f"Waiting for valid history, fresh data or AI response ({type(exc).__name__})",last_check=time.time())
                self.status=f"{symbol}: evaluation deferred; other watchlist coins continue."

_engine=None
_lock=threading.Lock()
def get_engine():
    global _engine
    with _lock:
        if _engine is None:
            from dashboard_client import DashboardClient
            _engine=DashboardClient()
        return _engine
