"""One public Coinbase request budget across scanner, dashboard, lab and worker.

This local SQLite file coordinates traffic, not financial records. No API keys.
Waits for a slot are short; provider cooldown fails fast instead of blocking
protective monitoring for minutes. No queued catch-up requests.
"""
import sqlite3
import time
from pathlib import Path
from email.utils import parsedate_to_datetime
import ccxt
from contextlib import contextmanager
import logging
import uuid
from contextvars import ContextVar
from urllib.parse import urlsplit

PATH=Path(__file__).parent/"data"/"public_request_budget.sqlite"
SPACING=.5  # Aggregate maximum two public HTTP requests per second.
MAX_WAIT=3.
PROTECTIVE_BURST=3  # At least one background turn per four contested slots.
_priority=ContextVar("public_request_priority",default=None)

def protective_request():
    return _priority.get()=="protective"

@contextmanager
def request_priority(priority):
    """Call-scoped priority; never mutate a client shared with another thread."""
    if priority not in ("protective","background"):
        raise ValueError("Unknown public request priority")
    token=_priority.set(priority)
    try:yield
    finally:_priority.reset(token)

class RequestBudgetBusy(ccxt.NetworkError):
    """Local contention, NOT an exchange rejection or provider cooldown."""
    pass

def retry_seconds(headers,now=None):
    now=time.time() if now is None else now
    value=next((v for k,v in (headers or {}).items() if k.lower()=="retry-after"),None)
    if value is None:return 60.
    try:return max(1.,float(value))
    except (ValueError,TypeError):
        try:return max(1.,parsedate_to_datetime(value).timestamp()-now)
        except (ValueError,TypeError,OverflowError):return 60.

@contextmanager
def database(timeout=2):
    PATH.parent.mkdir(exist_ok=True)
    db=sqlite3.connect(PATH,timeout=timeout)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS budget(id INTEGER PRIMARY KEY,next_at REAL,blocked REAL)")
        db.execute("INSERT OR IGNORE INTO budget VALUES(1,0,0)")
        db.execute("CREATE TABLE IF NOT EXISTS waiters(seq INTEGER PRIMARY KEY AUTOINCREMENT,token TEXT UNIQUE,priority TEXT,expires REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS scheduling(id INTEGER PRIMARY KEY,streak INTEGER)")
        db.execute("INSERT OR IGNORE INTO scheduling VALUES(1,0)")
        db.commit()
        with db:yield db
    finally:db.close()

def acquire(priority="background"):
    if priority not in ("protective","background"):
        raise ValueError("Unknown public request priority")
    deadline=time.monotonic()+MAX_WAIT
    token=uuid.uuid4().hex
    granted=False
    try:
        while time.monotonic()<deadline:
            try:
                with database(timeout=.05) as db:
                    db.execute("BEGIN IMMEDIATE")
                    now=time.time()
                    next_at,blocked=db.execute("SELECT next_at,blocked FROM budget WHERE id=1").fetchone()
                    if blocked>now:
                        raise ccxt.RateLimitExceeded("Public Coinbase cooldown active; cached data is not a fresh quote.")
                    db.execute("DELETE FROM waiters WHERE expires<=?",(now,))
                    db.execute("INSERT OR IGNORE INTO waiters(token,priority,expires) VALUES(?,?,?)",
                               (token,priority,now+max(0,deadline-time.monotonic())))
                    streak=db.execute("SELECT streak FROM scheduling WHERE id=1").fetchone()[0]
                    preferred="background" if streak>=PROTECTIVE_BURST else "protective"
                    winner=db.execute("SELECT token,priority FROM waiters ORDER BY (priority=?) DESC,seq LIMIT 1",
                                      (preferred,)).fetchone()
                    if next_at<=now and winner[0]==token and time.monotonic()<deadline:
                        db.execute("UPDATE budget SET next_at=? WHERE id=1",(now+SPACING,))
                        db.execute("UPDATE scheduling SET streak=? WHERE id=1",
                                   (min(PROTECTIVE_BURST,streak+1) if priority=="protective" else 0,))
                        db.execute("DELETE FROM waiters WHERE token=?",(token,))
                        granted=True
                        return now
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
            time.sleep(min(.025,max(0,deadline-time.monotonic())))
        raise RequestBudgetBusy("Public request budget busy; retry later.")
    finally:
        # Expiry also recovers abandoned waiters after a killed process.
        if not granted:
            try:
                with database(timeout=.05) as db:db.execute("DELETE FROM waiters WHERE token=?",(token,))
            except sqlite3.OperationalError:
                pass

def defer(seconds):
    with database() as db:
        db.execute("UPDATE budget SET blocked=max(blocked,?) WHERE id=1",(time.time()+seconds,))

def cooldown_until():
    """Read the shared provider deadline without reserving a request slot."""
    with database() as db:
        return db.execute("SELECT blocked FROM budget WHERE id=1").fetchone()[0]

def public_coinbase(options=None, *, priority="background"):
    client=ccxt.coinbase({"enableRateLimit":True,"timeout":10000,**(options or {})})
    fetch=client.fetch
    def guarded(*args,**kwargs):
        acquire(_priority.get() or priority)
        try:return fetch(*args,**kwargs)
        except ccxt.RateLimitExceeded:
            delay=retry_seconds(client.last_response_headers)
            logging.getLogger("coinbase.public").warning("Provider rate limit on %s; shared cooldown %.0fs",urlsplit(args[0]).path,delay)
            defer(delay)
            raise
    client.fetch=guarded
    return client
