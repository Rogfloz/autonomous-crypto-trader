"""Independent collection/shadow service; expensive jobs have a separate process."""
import os
import sys
import time
import subprocess
from pathlib import Path
from paper_storage import connect_raw
from lab_store import setting,save_setting,records,save_bars
from lab_data import client,observed,retry_deadline
from lab_predict import shadow_cycle
from cadence import error_backoff

def main():
    with connect_raw() as leader:
        if not leader.execute("SELECT pg_try_advisory_lock(7302001)").fetchone()[0]:return
        c=client();child=None;cursor=0;failures=0;next_fetch=0;next_shadow=0
        while True:
            leader.execute("SELECT 1")
            if child is None or child.poll() is not None:
                jobs=[j for j in records("jobs") if j["status"] in ("queued","running","retry_wait")
                      and time.time()>=max(j.get("retry_at",0),retry_deadline() if j["kind"]=="collect" else 0)]
                training_busy=leader.execute("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=0 AND objid=7302002 AND granted)").fetchone()[0]
                if jobs and not training_busy:
                    env=os.environ.copy()
                    child=subprocess.Popen([sys.executable,"lab_train.py",min(jobs,key=lambda j:j["created_at"])["id"]],
                                            cwd=Path(__file__).parent,env=env)
            watch=setting("pilot_watchlist",[])
            health=dict(heartbeat=time.time(),status="Waiting for watched markets",provider="Coinbase public",historical_spread="Not available")
            if watch and time.time()>=max(next_fetch,retry_deadline()):
                symbol=watch[cursor%len(watch)];cursor+=1
                try:
                    save_bars(symbol,c.fetch_ohlcv(symbol,"5m",limit=65))
                    time.sleep(1)
                    observed(symbol,c.fetch_order_book(symbol,limit=20))
                    failures=0;health.update(status="Collecting real watched-market bars and observed books",last_success=time.time(),symbol=symbol)
                    next_fetch=time.time()+1
                except Exception as exc:
                    failures+=1;next_fetch=time.time()+error_backoff(failures)
                    next_fetch=max(next_fetch,retry_deadline())
                    health.update(status=f"Provider failure ({type(exc).__name__}); backing off",retry_at=next_fetch)
            else:
                old=setting("lab_health",{})
                health.update(status="Provider cooldown / waiting for next collection slot",last_success=old.get("last_success"),retry_at=max(next_fetch,retry_deadline()))
            try:
                if time.time()>=next_shadow:
                    shadow_cycle()
                    next_shadow=time.time()+15
            except Exception as exc:health["shadow_error"]=f"Shadow paused ({type(exc).__name__}); paper strategy unaffected"
            save_setting("lab_health",health)
            time.sleep(15) # Research collection yields bandwidth to trading/exit monitoring.

if __name__=="__main__":main()
