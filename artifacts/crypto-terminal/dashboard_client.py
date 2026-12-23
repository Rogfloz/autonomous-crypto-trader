"""Dashboard reads durable state and queues commands. It never runs the trader."""
import json
import time
import uuid
from ledger import Ledger
from market import Market
from market_store import MarketStore

class DashboardClient:
    def __init__(self):
        self.ledger=Ledger();self.market=Market();self.market_store=MarketStore()
    @property
    def enabled(self): return self.ledger.setting("bot_enabled",False)
    @property
    def status(self): return self.health().get("status","Worker starting")
    @property
    def trading_scope(self): return self.ledger.setting("pilot_scope","watchlist")
    def health(self): return self.ledger.setting("worker_health",{})
    def configure(self,enabled,exchange,symbol,timeframe):
        # Serialize with final entry commits so pause cannot race a fill.
        with self.ledger.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current=db.execute("SELECT value FROM pilot_settings WHERE key='bot_enabled'").fetchone()
            watch=db.execute("SELECT value FROM pilot_settings WHERE key='pilot_watchlist'").fetchone()
            if enabled and (not current or json.loads(current[0]) is not True) and (not watch or not json.loads(watch[0])):
                db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("auto_fill_requested","true"))
            for key,value in [("bot_enabled",bool(enabled)),("chart_selection",[exchange,symbol,timeframe])]:
                db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",(key,json.dumps(value)))
    def snapshot(self,exchange,symbol,timeframe): return self.market.snapshot(exchange,symbol,timeframe)
    def collector_health(self): return self.market_store.health()
    def account(self):
        marks={tuple(k.split("|",1)):v for k,v in self.ledger.setting("paper_marks",{}).items()}
        return self.ledger.account(marks,record_equity=False)
    def signals(self): return self.ledger.signals()
    def scan_view(self):
        view=self.ledger.setting("scanner_view",dict(status="Waiting for worker scan",busy=False,updated_at=0,universe=[],candidates=[],eligible_count=0,error=""))
        view["watchlist"]=self.ledger.setting("pilot_watchlist",[])
        return view
    def set_watchlist(self,symbols):
        symbols=list(dict.fromkeys(symbols))
        if len(symbols)>20 or any(s not in self.scan_view()["universe"] for s in symbols): raise ValueError("Choose up to 20 supported Coinbase pairs after scanning.")
        with self.ledger.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("pilot_watchlist",json.dumps(symbols)))
            db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("auto_fill_requested","false"))
            db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("follow_scanner","false"))
            db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",("manual_watchlist",json.dumps(symbols)))
        return symbols
    def set_follow_candidates(self,enabled):
        from watch_selection import set_follow
        set_follow(self.ledger,enabled)
    def fill_watchlist(self):
        rows=self.ledger.setting("ranked_candidates",[])
        symbols=[r["symbol"] for r in rows if time.time()-r["checked_at"]<300][:20]
        if not symbols: raise ValueError("No fresh candidates; scan first.")
        return self.set_watchlist(symbols)
    def set_trading_scope(self,scope):
        if scope not in ("watchlist","chart"): raise ValueError("Invalid scope")
        self.ledger.set_setting("pilot_scope",scope)
    def command(self,kind,payload,request_id=None):
        id=str(uuid.UUID(str(request_id))) if request_id else str(uuid.uuid4())
        with self.ledger.connect() as db:
            db.execute("INSERT OR IGNORE INTO commands(id,kind,payload,created_at) VALUES(?,?,?,?)",(id,kind,json.dumps(payload),time.time()))
        return id
    def submit_manual_buy(self,symbol,amount_usd,stop_pct,target_pct,request_id):
        return self.command("manual_buy",dict(symbol=symbol,amount_usd=amount_usd,
            stop_pct=stop_pct,target_pct=target_pct),request_id=request_id)
    def command_result(self,id):
        with self.ledger.connect() as db:
            row=db.execute("SELECT * FROM commands WHERE id=?",(id,)).fetchone()
        if not row:return None
        result=dict(row)
        result["result"]=json.loads(result["result"]) if result.get("result") else None
        return result
    def recent_manual_commands(self):
        with self.ledger.connect() as db:
            rows=db.execute("SELECT * FROM commands WHERE kind IN ('manual_buy','close') ORDER BY created_at DESC LIMIT 10").fetchall()
        result=[]
        for row in rows:
            item=dict(row)
            item["result"]=json.loads(item["result"]) if item.get("result") else None
            result.append(item)
        return result
    def request_scan(self): self.command("scan",{});return True
    def close_position(self,id): return self.command("close",{"id":id})
    def analyze(self,exchange,symbol,timeframe):
        self.command("analyze",dict(exchange=exchange,symbol=symbol,timeframe=timeframe))
        return dict(action="HOLD",confidence_score=1,stop_loss=0,take_profit=0,reasoning="Analysis queued for the background worker; see the signal feed for its result.")
    def live_status(self,*args):
        return dict(configured=False,message="Real-money execution is disabled in this paper-only application.")
