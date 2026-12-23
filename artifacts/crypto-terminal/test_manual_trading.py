import json
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock,patch
import pandas as pd
import ledger
from ledger import Ledger
from engine import Engine
from dashboard_client import DashboardClient
from manual_trading import execute_manual_buy
from strategy import PROFILES,entry_profile,confidence_gate,set_profile,risk_check
from scanner import momentum


class ManualTradingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.p=patch.object(ledger,"DB",Path(self.tmp.name)/"paper.sqlite")
        self.p.start();self.db=Ledger()
        self.engine=Engine.__new__(Engine)
        self.engine.ledger=self.db;self.engine.lock=threading.RLock()
        self.engine.scanner=Mock(universe=["BTC/USD","ETH/USD"])
        self.engine.enabled=False
        self.snap=dict(source="live",trade_ready=True,updated_at=time.time(),
            ticker={"last":100},book={"bids":[[99.99,20]],"asks":[[100.01,20]]})
        self.engine.snapshot=Mock(return_value=self.snap)
        self.payload=dict(symbol="BTC/USD",amount_usd=100,stop_pct=1,target_pct=2)
        self.db.set_setting("bot_enabled",False)
        with self.db.connect() as db:
            db.execute("CREATE TABLE commands(id TEXT PRIMARY KEY,kind TEXT,payload TEXT,created_at REAL,completed_at REAL,result TEXT,error TEXT)")

    def tearDown(self):
        self.p.stop();self.tmp.cleanup()

    def test_manual_while_paused_then_close_and_replay_after_restart(self):
        with patch("engine.generate",side_effect=AssertionError("Manual trades must not call AI")):
            r=execute_manual_buy(self.engine,"one",self.payload,time.time())
            self.assertEqual(r["status"],"filled")
            self.assertFalse(self.db.setting("bot_enabled"))
            self.assertAlmostEqual(self.db.account({})["cash"],9900)
            p=self.db.positions()[0]
            self.assertIn("MANUAL PAPER BUY",p["reasoning"])
            self.engine.close_position(p["id"])
        self.assertEqual(self.db.positions(),[])
        self.engine.ledger=Ledger()
        r=execute_manual_buy(self.engine,"one",self.payload,time.time()-500)
        self.assertEqual(r["status"],"already_filled")
        self.assertEqual(self.db.positions(),[])
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM trades").fetchone()[0],1)

    def test_concurrent_same_request_has_one_fill(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:execute_manual_buy(self.engine,"same",self.payload,time.time()),range(4)))
        self.assertEqual(sum(r["status"]=="filled" for r in results),1)
        self.assertEqual(len(self.db.positions()),1)
        self.assertAlmostEqual(self.db.account({})["cash"],9900)

    def test_reject_bad_stale_expired_and_oversized_requests(self):
        for payload in [dict(self.payload,amount_usd=600),dict(self.payload,amount_usd=float("nan")),
                        dict(self.payload,stop_pct=0),dict(self.payload,target_pct=50),
                        dict(self.payload,symbol="FAKE/USD")]:
            self.assertEqual(execute_manual_buy(self.engine,"bad",payload,time.time())["status"],"rejected")
        self.assertEqual(execute_manual_buy(self.engine,"old",self.payload,time.time()-100)["status"],"rejected")
        self.snap["source"]="stale"
        self.assertEqual(execute_manual_buy(self.engine,"stale",self.payload,time.time())["status"],"rejected")
        self.snap["source"]="live";self.snap["book"]["asks"]=[[101,20]]
        self.assertEqual(execute_manual_buy(self.engine,"spread",self.payload,time.time())["status"],"rejected")
        self.assertEqual(len(self.db.positions()),0)
        self.assertEqual(self.db.account({})["cash"],10000)

    def test_manual_retains_cap_and_daily_loss(self):
        sig=dict(action="BUY",confidence_score=90,stop_loss=99,take_profit=103,reasoning="Isolated test")
        for i in range(15):self.assertEqual(self.db.buy("coinbase",f"C{i}/USD",100,sig),"")
        r=execute_manual_buy(self.engine,"cap",self.payload,time.time())
        self.assertIn("15-position",r["message"])
        with self.db.connect() as db:
            db.execute("UPDATE trades SET closed_at=?,realized=-20",(time.time(),))
        r=execute_manual_buy(self.engine,"loss",self.payload,time.time())
        self.assertIn("daily realized-loss",r["message"])

    def test_durable_command_submission_is_idempotent(self):
        client=DashboardClient.__new__(DashboardClient);client.ledger=self.db
        request=str(uuid.uuid4())
        for _ in range(3):client.submit_manual_buy("BTC/USD",100,1,2,request)
        self.engine.process_commands()
        result=client.command_result(request)
        self.assertEqual(result["result"]["status"],"filled")
        self.assertEqual(len(client.recent_manual_commands()),1)
        self.engine.process_commands()
        self.assertEqual(len(self.db.positions()),1)

    def test_profiles_persist_and_inflight_profile_changes_rejected(self):
        for name in PROFILES:
            set_profile(self.db,name)
            self.assertEqual(entry_profile(Ledger()),name)
            self.assertEqual(confidence_gate(self.db),PROFILES[name]["confidence"])
            self.assertFalse(self.db.setting("entry_gate_trial"))
        sig=dict(action="BUY",confidence_score=99,stop_loss=99,take_profit=103,_entry_profile="aggressive")
        self.assertIn("changed",self.db.buy("coinbase","BTC/USD",100,sig))
        with self.assertRaises(ValueError):set_profile(self.db,"unknown")

    def test_profile_momentum_and_cost_thresholds_are_real(self):
        end=int(time.time()//300)*300-300
        bars=[[(end-(64-i)*300)*1000,100+i*.1,101+i*.1,99+i*.1,100+i*.1,
               100 if i<64 else 6] for i in range(65)]
        with patch("scanner.ta.rsi",return_value=pd.Series([88]*65)):
            self.assertIsNone(momentum("BTC/USD",bars,{},profile="relaxed"))
            self.assertIsNotNone(momentum("BTC/USD",bars,{},profile="aggressive"))
            self.assertIsNotNone(momentum("BTC/USD",bars,{},profile="savage"))
        signal=dict(stop_loss=99,take_profit=101)
        self.assertTrue(risk_check(self.snap,signal,profile="normal"))
        self.assertTrue(risk_check(self.snap,signal,profile="relaxed"))
        self.assertFalse(risk_check(self.snap,signal,profile="aggressive"))
        self.assertFalse(risk_check(self.snap,signal,profile="savage"))
        self.assertTrue(risk_check(self.snap,dict(signal,take_profit=100.1),profile="savage"))

    def test_prompt_uses_selected_profile_without_forcing_a_buy(self):
        from signals import generate
        from types import SimpleNamespace as NS
        response=NS(choices=[NS(finish_reason="stop",message=NS(refusal=None,content=json.dumps(
            dict(action="HOLD",confidence_score=60,stop_loss=99,take_profit=102,reasoning="Conflicting evidence; waiting."))))])
        client=Mock()
        client.chat.completions.create.return_value=response
        closed=pd.DataFrame([{"time":300,"close":100}])
        with patch("signals.analysis_candles",return_value=closed),patch("signals.OpenAI",return_value=client),patch(
            "signals.os.getenv",side_effect=lambda k,d=None:"test-placeholder" if k=="AI_INTEGRATIONS_OPENAI_API_KEY" else d):
            signal,_=generate(self.snap,"5m",profile="savage")
        system=client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn(">= 0.0.",system)
        self.assertIn("Do not force a BUY",system)
        self.assertNotIn(">= 1.5.",system)
        self.assertEqual(signal["action"],"HOLD")
