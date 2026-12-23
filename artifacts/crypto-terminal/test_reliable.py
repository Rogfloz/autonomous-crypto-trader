"""Real development PostgreSQL tests in a unique disposable namespace.
Never writes to the owner's ledger; never submits exchange orders or uses AI.
"""
import os
import time
import uuid
import subprocess
import sys
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import psycopg
from ledger import Ledger
from owner_access import allowed

ROOT=Path(__file__).parent

@unittest.skipIf(os.getenv("REPLIT_DEPLOYMENT")=="1","Development verification only")
class DurableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema="paper_test_"+uuid.uuid4().hex[:12]
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            db.execute(f"CREATE SCHEMA {cls.schema}")
            db.execute(f"SET search_path TO {cls.schema}")
            db.execute((ROOT/"paper_schema.sql").read_text())
            db.execute((ROOT/"lab_schema.sql").read_text())
        cls.env=patch.dict(os.environ,{"PAPER_TEST_SCHEMA":cls.schema})
        cls.env.start()
    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            db.execute(f"DROP SCHEMA {cls.schema} CASCADE")
    def test_entry_diagnostics_durable_concurrent_and_nonfinancial(self):
        from entry_diagnostics import record,summary
        ledger=Ledger()
        before=ledger.account({},False)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda i:record(ledger,("coinbase","DIAGNOSTIC/USD","5m"),123,
                                         "risk","Test blocker",now=2000+i),range(12)))
        view=summary(Ledger(),900,now=2020)
        self.assertEqual(view["checks"],12)
        self.assertEqual(view["groups"][0]["distinct_bars"],1)
        self.assertEqual(ledger.account({},False),before)
    def test_1_postgres_atomic_fills_and_cooldown(self):
        ledger=Ledger()
        self.assertFalse(ledger.setting("bot_enabled"))
        sig=dict(stop_loss=99,take_profit=103,reasoning="Isolated verification",key="same-retried-signal")
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _:ledger.buy("coinbase","VERIFY/USD",100,sig),range(16)))
        self.assertEqual(len(ledger.positions()),1)
        pos=ledger.positions()[0]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _:ledger.close(pos["id"],101,"Concurrent retry"),range(16)))
        self.assertEqual(len(ledger.account({},False)["trades"]),1)
        self.assertEqual(ledger.positions(),[])
        self.assertIn("already filled",ledger.buy("coinbase","DIFFERENT/USD",100,sig))
    def test_2_browserless_running_and_paused_restart(self):
        ledger=Ledger()
        ledger.set_setting("bot_enabled",True)
        ledger.set_setting("pilot_watchlist",[])
        ledger.buy("coinbase","RECOVERYTEST/USD",100,dict(stop_loss=99,take_profit=103,reasoning="Recovery verification",key="recovery"))
        before=ledger.positions()
        balance=ledger.account({},False)["cash"]
        def launch():
            # External outages must not invalidate persistence/leadership tests.
            # Only this isolated subprocess uses a deterministic public-data fixture.
            script = """import time
import scanner,engine,worker
def scan(self):
    with self.lock:
        self.updated_at=time.time()
        self.eligible_count=1
        self.next_attempt=time.time()+15
        self.busy=False
scanner.Scanner._scan=scan
engine.Engine.snapshot=lambda *args: {'source':'unavailable','trade_ready':False}
worker.main()
"""
            return subprocess.Popen([sys.executable,"-c",script],cwd=ROOT,env=os.environ.copy(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def wait_for(predicate,timeout=100):
            until=time.time()+timeout
            while time.time()<until:
                if predicate(): return
                time.sleep(2)
            self.fail("Worker verification timed out")
        p=launch()
        try:
            wait_for(lambda:ledger.setting("worker_health",{}).get("pid")==p.pid)
            self.assertTrue(ledger.setting("worker_health")["running"])
            wait_for(lambda:ledger.setting("worker_health",{}).get("last_scan",0)>0)
            self.assertGreater(ledger.setting("scanner_view")["eligible_count"],0)
            duplicate=launch()
            duplicate.wait(timeout=20)
            self.assertNotEqual(duplicate.returncode,0)
            self.assertEqual(ledger.positions(),before)
            p.terminate();p.wait(timeout=10)
            p=launch()
            wait_for(lambda:ledger.setting("worker_health",{}).get("pid")==p.pid)
            self.assertTrue(ledger.setting("worker_health")["running"])
            self.assertEqual(ledger.positions(),before)
            ledger.set_setting("bot_enabled",False)
            wait_for(lambda:not ledger.setting("worker_health")["running"])
        finally:
            p.terminate();p.wait(timeout=10)
        p=launch()
        try:
            wait_for(lambda:ledger.setting("worker_health",{}).get("pid")==p.pid)
            self.assertFalse(ledger.setting("worker_health")["running"])
            self.assertEqual(ledger.positions(),before)
            self.assertEqual(ledger.account({},False)["cash"],balance)
        finally:
            p.terminate();p.wait(timeout=10)
    def test_3_forged_gateway_proof_denied(self):
        self.assertFalse(allowed({}))
        self.assertFalse(allowed({"x-ajs-owner":"attacker","x-ajs-session":"fake","x-ajs-proof":"forged"}))

    def test_4_saved_controls_and_final_entry_gate(self):
        from dashboard_client import DashboardClient
        c=DashboardClient()
        c.configure(False,"coinbase","ETH/USD","5m")
        c.configure(True,"coinbase","ETH/USD","5m")
        self.assertTrue(c.ledger.setting("bot_enabled"))
        self.assertTrue(c.ledger.setting("auto_fill_requested"))
        c.set_watchlist([])
        self.assertFalse(c.ledger.setting("auto_fill_requested"))
        signal=dict(stop_loss=99,take_profit=103,reasoning="Rejected entry test",
                    key="removed",timeframe="5m",_worker=True)
        self.assertIn("removed",c.ledger.buy("coinbase","REMOVED/USD",100,signal))
        c.configure(False,"coinbase","ETH/USD","5m")
        self.assertFalse(DashboardClient().enabled)
        self.assertIn("paused",c.ledger.buy("coinbase","REMOVED/USD",100,signal))

    def test_5_model_promotion_and_version_fences(self):
        from lab_store import put,select_model,setting
        ledger=Ledger()
        old_state=ledger.setting("bot_enabled")
        put("models","unreviewed",dict(id="unreviewed",status="trained",created_at=time.time(),report={"test_eligible":False}))
        with self.assertRaises(ValueError):select_model("unreviewed","paper")
        select_model("unreviewed","shadow")
        self.assertEqual(setting("lab_shadow_model"),"unreviewed")
        self.assertFalse(setting("lab_active_model"))
        self.assertEqual(ledger.setting("bot_enabled"),old_state)
        ledger.set_setting("bot_enabled",True)
        ledger.set_setting("lab_active_model","new-version")
        signal=dict(stop_loss=99,take_profit=103,reasoning="test",key="stale-version",
                    timeframe="5m",_worker=True,_model="old-version")
        self.assertIn("changed",ledger.buy("coinbase","ONE/USD",100,signal))
        select_model(None,"rules")
        self.assertIsNone(setting("lab_active_model"))

    def test_6_training_does_not_promote_and_stale_model_cannot_fill(self):
        from unittest.mock import patch,Mock
        from lab_store import put,get,setting,records
        from lab_train import run
        from lab_execution import cycle
        ledger=Ledger()
        saved=ledger.setting("bot_enabled")
        job=dict(id="test-training",kind="train",status="queued",created_at=time.time())
        put("jobs",job["id"],job)
        report=dict(test_eligible=False,splits={"test":{"last":123}})
        with patch("lab_learning.train_evaluate",return_value=({},report,[{"symbol":"VERIFY/USD"}])):
            run(job["id"])
        self.assertEqual(get("jobs",job["id"])["status"],"completed")
        self.assertIsNone(setting("lab_active_model"))
        self.assertEqual(ledger.setting("bot_enabled"),saved)
        m=get("models",job["id"]);m["created_at"]=time.time()-31*86400;put("models",m["id"],m)
        ledger.set_setting("lab_active_model",m["id"])
        ledger.set_setting("pilot_watchlist",["VERIFY/USD"])
        before=ledger.positions()
        engine=Mock();engine.ledger=ledger
        cycle(engine,m["id"])
        self.assertEqual(ledger.positions(),before);engine.snapshot.assert_not_called()
        logs=[d for d in records("decisions") if d["model_id"]==m["id"]]
        self.assertTrue(logs);self.assertIn("stale",logs[0]["risk_result"])

if __name__=="__main__": unittest.main()
