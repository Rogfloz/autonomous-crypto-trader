"""Transactional SQLite paper ledger. Fee 0.1% plus 0.1% adverse slippage per side."""
import sqlite3
import time
import json
import math
import os
from pathlib import Path
from strategy import (MAX_POSITIONS, COOLDOWN_SECONDS, MAX_RISK_FRACTION,
                      MAX_ALLOCATION_FRACTION, MAX_EXPOSURE_FRACTION,
                      DAILY_LOSS_FRACTION, commission_step)

DB = Path(__file__).parent/"data"/"paper.sqlite3"
ORIGINAL_DB = DB
FEE = SLIPPAGE = 0.001

class Ledger:
    def __init__(self):
        self.postgres = DB == ORIGINAL_DB
        if self.postgres:
            # DML only. Schema must already exist through the development/Publish flow.
            with self.connect() as db:
                required=os.getenv("REQUIRE_PAPER_IMPORT")
                if required and not os.getenv("PAPER_TEST_SCHEMA") and not db.execute("SELECT 1 FROM migrations WHERE name=?",(required,)).fetchone():
                    raise RuntimeError("Migrated account data is missing. Restore the approved import before starting; refusing to reset balances.")
                db.execute("INSERT OR IGNORE INTO account VALUES(1,10000)")
                db.execute("INSERT OR IGNORE INTO commission_state VALUES(1,0,0)")
                db.execute("INSERT OR IGNORE INTO pilot_settings VALUES(?,?)",("bot_enabled","false"))
            return
        DB.parent.mkdir(exist_ok=True)
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY CHECK(id=1),cash REAL NOT NULL);
            INSERT OR IGNORE INTO account VALUES(1,10000);
            CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, symbol TEXT, exchange TEXT, entry REAL,quantity REAL,stop_loss REAL,take_profit REAL,opened_at REAL,reasoning TEXT,exit REAL,closed_at REAL,realized REAL);
            CREATE UNIQUE INDEX IF NOT EXISTS one_position ON trades(symbol,exchange) WHERE closed_at IS NULL;
            CREATE TABLE IF NOT EXISTS signals(key TEXT PRIMARY KEY,payload TEXT);
            CREATE TABLE IF NOT EXISTS fills(key TEXT PRIMARY KEY, time REAL);
            CREATE TABLE IF NOT EXISTS equity(time REAL,value REAL);
            CREATE TABLE IF NOT EXISTS pilot_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS commission_state(id INTEGER PRIMARY KEY CHECK(id=1),high_water REAL NOT NULL,fees REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS commission_events(last_trade_id INTEGER PRIMARY KEY,settled_at REAL,
                cumulative_profit REAL,high_water_before REAL,high_water_after REAL,new_profit REAL,fee REAL);
            """)
            gross=db.execute("SELECT COALESCE(SUM(realized),0) FROM trades WHERE closed_at IS NOT NULL").fetchone()[0]
            # Do not retroactively fee historical results when installing the pilot.
            db.execute("INSERT OR IGNORE INTO commission_state VALUES(1,?,0)",(max(0,gross),))

    def setting(self,key,default=None):
        with self.connect() as db:
            row=db.execute("SELECT value FROM pilot_settings WHERE key=?",(key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self,key,value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",(key,json.dumps(value)))

    def connect(self):
        if getattr(self,"postgres",False):
            from paper_storage import Database
            return Database()
        db=sqlite3.connect(DB,timeout=20)
        db.row_factory=sqlite3.Row
        return db

    def positions(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM trades WHERE closed_at IS NULL")]

    def buy(self,exchange,symbol,price,signal,*,manual=False,amount_usd=None):
        if manual and (exchange!="coinbase" or not signal.get("key")
                       or not str(signal["key"]).startswith("manual:")):
            return "Invalid manual paper request."
        if not all(math.isfinite(float(v)) and float(v)>0 for v in (price,signal["stop_loss"],signal["take_profit"])):
            return "Invalid risk levels."
        fill=price*(1+SLIPPAGE)
        if not signal["stop_loss"] < fill < signal["take_profit"]:
            return "Risk levels no longer surround the fill price."
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            trial_row=db.execute("SELECT value FROM pilot_settings WHERE key='entry_gate_trial'").fetchone()
            trial=bool(trial_row and json.loads(trial_row[0]) is True)
            profile_row=db.execute("SELECT value FROM pilot_settings WHERE key='paper_entry_profile'").fetchone()
            from strategy import PROFILES
            current_profile=json.loads(profile_row[0]) if profile_row else "normal"
            if current_profile not in PROFILES: current_profile="normal"
            persistent_relaxed=current_profile!="normal"
            effective_profile="relaxed" if trial and current_profile=="normal" else current_profile
            if signal.get("_entry_profile") and signal["_entry_profile"]!=effective_profile and not manual:
                return "Owner changed the paper entry profile; entry rejected."
            if signal.get("_relaxed_entry") and not (trial or persistent_relaxed) and not manual:
                return "Relaxed paper profile ended; entry rejected."
            if not signal.get("_model") and not manual:
                if signal.get("action")!="BUY" or signal.get("confidence_score",0)<PROFILES[effective_profile]["confidence"]:
                    return "Paper entry confidence gate not met."
            if signal.get("key") and db.execute("SELECT 1 FROM fills WHERE key=?",(signal["key"],)).fetchone():
                return "Signal already filled."
            if self.postgres:
                self.check_leader(db)
                if signal.get("key") and db.execute("SELECT 1 FROM fills WHERE key=?",(signal["key"],)).fetchone():
                    return "Signal already filled."
                if signal.get("_worker") and not manual:
                    row=db.execute("SELECT value FROM pilot_settings WHERE key='bot_enabled'").fetchone()
                    if not row or json.loads(row[0]) is not True: return "Paper bot paused."
                    selected=db.execute("SELECT value FROM pilot_settings WHERE key='lab_active_model'").fetchone()
                    active=json.loads(selected[0]) if selected else None
                    if signal.get("_model")!=active:return "Owner changed the active strategy; entry rejected."
                    row=db.execute("SELECT value FROM pilot_settings WHERE key='pilot_scope'").fetchone()
                    scope="watchlist" if active else (json.loads(row[0]) if row else "watchlist")
                    if scope=="watchlist":
                        row=db.execute("SELECT value FROM pilot_settings WHERE key='pilot_watchlist'").fetchone()
                        if exchange!="coinbase" or signal.get("timeframe")!="5m" or not row or symbol not in json.loads(row[0]):
                            return "Coin removed from eligible watchlist."
                    else:
                        row=db.execute("SELECT value FROM pilot_settings WHERE key='chart_selection'").fetchone()
                        if not row or json.loads(row[0])!=[exchange,symbol,signal.get("timeframe")]:
                            return "Chart trading selection changed."
            if db.execute("SELECT 1 FROM trades WHERE exchange=? AND symbol=? AND closed_at IS NULL",(exchange,symbol)).fetchone():
                return "This coin already has an open position."
            count,exposure=db.execute("SELECT COUNT(*),COALESCE(SUM(entry*quantity*(1+?)),0) FROM trades WHERE closed_at IS NULL",(FEE,)).fetchone()
            if count>=MAX_POSITIONS:
                return "15-position cap reached."
            recent=db.execute("SELECT MAX(closed_at) FROM trades WHERE exchange=? AND symbol=?",(exchange,symbol)).fetchone()[0]
            if recent and time.time()-recent<COOLDOWN_SECONDS:
                return "15-minute re-entry cooldown."
            gross=db.execute("SELECT COALESCE(SUM(realized),0) FROM trades WHERE closed_at IS NOT NULL").fetchone()[0]
            day_start=int(time.time())//86400*86400
            before=db.execute("SELECT COALESCE(SUM(realized),0) FROM trades WHERE closed_at<?",(day_start,)).fetchone()[0]
            if gross-before<=-max(0,10000+before)*DAILY_LOSS_FRACTION:
                return "2% daily realized-loss circuit breaker; entries paused until next UTC day."
            cash=db.execute("SELECT cash FROM account").fetchone()[0]
            equity=max(0,10000+gross)
            risk_per_unit=fill*(1+FEE)-signal["stop_loss"]*(1-SLIPPAGE)*(1-FEE)
            risk_budget=equity*MAX_RISK_FRACTION/max(risk_per_unit,1e-12)*fill*(1+FEE)
            budget=min(cash,equity*MAX_ALLOCATION_FRACTION,
                       equity*MAX_EXPOSURE_FRACTION-exposure,risk_budget)
            if manual:
                if amount_usd is None or not math.isfinite(float(amount_usd)) or float(amount_usd)<10:
                    return "Manual spend must be at least $10."
                if float(amount_usd)>budget+1e-8:
                    return f"Requested spend exceeds current cash/allocation/risk capacity (${max(0,budget):.2f})."
                budget=float(amount_usd)
            if budget < 10:
                return "Insufficient cash or allocation/risk capacity."
            quantity=budget/(fill*(1+FEE))
            if trial and not persistent_relaxed and not signal.get("_model") and not manual:
                db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("entry_gate_trial","false"))
                db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("entry_gate_trial_result",json.dumps(dict(symbol=symbol,time=time.time(),confidence=signal.get("confidence_score"),restored_gate=80))))
            db.execute("UPDATE account SET cash=cash-?",(budget,))
            db.execute("INSERT INTO trades(symbol,exchange,entry,quantity,stop_loss,take_profit,opened_at,reasoning) VALUES(?,?,?,?,?,?,?,?)",(symbol,exchange,fill,quantity,signal["stop_loss"],signal["take_profit"],time.time(),signal["reasoning"]))
            if signal.get("key"):
                db.execute("INSERT INTO fills VALUES(?,?)",(signal["key"],time.time()))
                if self.postgres and signal.get("_model"):
                    audit=json.dumps(dict(action="ENTRY",risk_result="Independent ledger risk gates passed; fill committed atomically."))
                    db.execute("UPDATE ajs_lab_decisions SET payload=(payload::jsonb || ?::jsonb)::text WHERE id=?",(audit,signal["key"]))
            return ""

    def close(self,id,price,reason,execution_source=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.postgres: self.check_leader(db)
            row=db.execute("SELECT * FROM trades WHERE id=? AND closed_at IS NULL",(id,)).fetchone()
            if not row: return
            fill=price*(1-SLIPPAGE)
            proceeds=fill*row["quantity"]*(1-FEE)
            realized=proceeds-row["entry"]*row["quantity"]*(1+FEE)
            db.execute("UPDATE account SET cash=cash+?",(proceeds,))
            if self.postgres and execution_source:
                selected=db.execute("SELECT value FROM pilot_settings WHERE key='lab_active_model'").fetchone()
                active=json.loads(selected[0]) if selected else None
                if (execution_source=="rules" and active) or (execution_source!="rules" and active!=execution_source):
                    raise ValueError("Owner changed strategy; model/rule exit rejected.")
                enabled=db.execute("SELECT value FROM pilot_settings WHERE key='bot_enabled'").fetchone()
                if not enabled or not json.loads(enabled[0]):raise ValueError("Paper bot paused.")
            db.execute("UPDATE trades SET exit=?,closed_at=?,realized=?,reasoning=reasoning || ? WHERE id=?",(fill,time.time(),realized," | Exit: "+reason,id))
            if db.execute("SELECT COUNT(*) FROM trades WHERE closed_at IS NULL").fetchone()[0]==0:
                gross=db.execute("SELECT COALESCE(SUM(realized),0) FROM trades WHERE closed_at IS NOT NULL").fetchone()[0]
                high,fees=db.execute("SELECT high_water,fees FROM commission_state WHERE id=1").fetchone()
                after,new_profit,fee=commission_step(high,gross)
                db.execute("INSERT INTO commission_events VALUES(?,?,?,?,?,?,?)",
                           (id,time.time(),gross,high,after,new_profit,fee))
                db.execute("UPDATE commission_state SET high_water=?,fees=? WHERE id=1",(after,fees+fee))

    def check_leader(self,db):
        if os.getenv("PAPER_WORKER")=="1":
            from paper_storage import WORKER_LOCK
            if not db.raw.execute("SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=%s AND pid=%s AND granted",
                                  (int(os.environ.get("PAPER_LEADER_LOCK",str(WORKER_LOCK))),int(os.environ.get("PAPER_LEADER_PID","0")))).fetchone():
                raise RuntimeError("Worker lost leadership; fill rejected")

    def commission_summary(self):
        with self.connect() as db:
            high,fees=db.execute("SELECT high_water,fees FROM commission_state WHERE id=1").fetchone()
            gross=db.execute("SELECT COALESCE(SUM(realized),0) FROM trades WHERE closed_at IS NOT NULL").fetchone()[0]
            events=[dict(r) for r in db.execute("SELECT * FROM commission_events ORDER BY settled_at DESC LIMIT 100")]
        return dict(gross_profit=gross,high_water_mark=high,fees=fees,
                    customer_net_profit=gross-fees,owner_fee=0,
                    unsettled_profit=max(0,gross-high),events=events)

    def claim_signal(self,key):
        with self.connect() as db:
            return db.execute("INSERT OR IGNORE INTO signals VALUES(?,?)",(key,"{}")).rowcount==1

    def save_signal(self,key,signal):
        import json
        with self.connect() as db:
            db.execute("UPDATE signals SET payload=? WHERE key=?",(json.dumps(signal),key))

    def signals(self):
        import json
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT payload FROM signals WHERE payload!='{}' ORDER BY rowid DESC LIMIT 30")]

    def account(self,marks,record_equity=True):
        with self.connect() as db:
            cash=db.execute("SELECT cash FROM account").fetchone()[0]
            trades=[dict(r) for r in db.execute("SELECT * FROM trades ORDER BY id DESC")]
            positions=[dict(r,mark=marks.get((r["exchange"],r["symbol"]),r["entry"])) for r in trades if r["closed_at"] is None]
            for p in positions:
                p["mark_available"]=(p["exchange"],p["symbol"]) in marks
                p["pnl"]=p["quantity"]*(p["mark"]*(1-SLIPPAGE)*(1-FEE)-p["entry"]*(1+FEE))
            balance=cash+sum(p["quantity"]*p["mark"] for p in positions)
            if record_equity:
                db.execute("INSERT INTO equity VALUES(?,?)",(time.time(),balance))
            equity=[dict(r) for r in db.execute("SELECT * FROM equity ORDER BY time")]
        closed=[r for r in trades if r["closed_at"] is not None]
        profit=sum(max(r["realized"],0) for r in closed)
        loss=-sum(min(r["realized"],0) for r in closed)
        peak=10000
        drawdown=0
        for e in equity:
            peak=max(peak,e["value"])
            drawdown=max(drawdown,(peak-e["value"])/peak*100)
        return dict(balance=balance,cash=cash,win_rate=sum(r["realized"]>0 for r in closed)/len(closed)*100 if closed else 0,profit_factor=profit/loss if loss else (float("inf") if profit else 0),max_drawdown=drawdown,positions=positions,trades=closed,equity=equity)
