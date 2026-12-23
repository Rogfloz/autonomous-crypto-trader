"""Supervised, browserless paper worker, with a PostgreSQL single-leader lock."""
import os
import time
import hashlib
from paper_storage import connect_raw,WORKER_LOCK
from engine import Engine

def main():
    os.environ["PAPER_WORKER"]="1"
    with connect_raw() as leader:
        # Test workers get their own advisory-lock namespace, never the real account.
        lock=WORKER_LOCK if not os.getenv("PAPER_TEST_SCHEMA") else int(hashlib.sha256(os.environ["PAPER_TEST_SCHEMA"].encode()).hexdigest()[:7],16)
        os.environ["PAPER_LEADER_LOCK"]=str(lock)
        if not leader.execute("SELECT pg_try_advisory_lock(%s)",(lock,)).fetchone()[0]:
            raise RuntimeError("Another paper worker owns the leader lock")
        leader.commit()
        os.environ["PAPER_LEADER_PID"]=str(leader.execute("SELECT pg_backend_pid()").fetchone()[0])
        leader.commit()
        engine=Engine()
        # Loss of the leader connection kills all threads, not just this loop.
        try:
            while True:
                leader.execute("SELECT 1");leader.commit()
                if not engine.thread.is_alive(): raise RuntimeError("Worker loop stopped")
                time.sleep(5)
        finally: os._exit(1)

if __name__=="__main__": main()
