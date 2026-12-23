"""Atomic owner selection and scanner-following; never places or closes trades."""
import json
import time

def put(db,key,value):
    db.execute("INSERT OR REPLACE INTO pilot_settings VALUES(?,?)",(key,json.dumps(value)))

def get(db,key,default):
    row=db.execute("SELECT value FROM pilot_settings WHERE key=?",(key,)).fetchone()
    return json.loads(row[0]) if row else default

def set_follow(ledger,enabled):
    with ledger.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        previous=get(db,"follow_scanner",False)
        if enabled and not previous:
            put(db,"manual_watchlist",get(db,"pilot_watchlist",[]))
        if not enabled and previous:
            put(db,"pilot_watchlist",get(db,"manual_watchlist",[]))
        put(db,"follow_scanner",bool(enabled))
        put(db,"auto_fill_requested",False)
        if enabled:put(db,"pilot_scope","watchlist")

def sync_candidates(ledger,rows,universe,now=None):
    now=time.time() if now is None else now
    symbols=list(dict.fromkeys(r["symbol"] for r in rows
        if r["symbol"] in universe and 0<=now-r["checked_at"]<300))[:20]
    with ledger.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not get(db,"follow_scanner",False):return
        put(db,"pilot_watchlist",symbols)
    return symbols
