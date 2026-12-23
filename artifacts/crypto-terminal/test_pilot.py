import tempfile
import time
import threading
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from unittest.mock import Mock
import pandas as pd
import ledger
from ledger import Ledger
from scanner import Scanner, momentum
from strategy import commission_step, entry_check, CONFIDENCE
from engine import Engine

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patch=patch.object(ledger,"DB",Path(self.temp.name)/"test.sqlite")
        self.patch.start()
        self.db=Ledger()
        self.signal=dict(action="BUY",confidence_score=80,stop_loss=99,take_profit=103,reasoning="test signal")
    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_atomic_fifteen_position_limit(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda i:self.db.buy("coinbase",f"C{i}/USD",100,self.signal),range(25)))
        self.assertEqual(len(self.db.positions()),15)
        self.assertGreaterEqual(self.db.account({})["cash"],2499.99)

    def test_trial_allows_only_one_lower_confidence_fill(self):
        self.db.set_setting("entry_gate_trial",True)
        signal=dict(self.signal,confidence_score=63)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i:self.db.buy("coinbase",f"T{i}/USD",100,signal),range(4)))
        self.assertEqual(len(self.db.positions()),1)
        self.assertFalse(self.db.setting("entry_gate_trial"))
        self.assertEqual(self.db.setting("entry_gate_trial_result")["restored_gate"],80)
        self.assertTrue(self.db.buy("coinbase","OTHER/USD",100,signal))

    def test_relaxed_high_confidence_entries_cannot_outlive_trial(self):
        self.db.set_setting("entry_gate_trial",True)
        signal=dict(self.signal,confidence_score=90,_relaxed_entry=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i:self.db.buy("coinbase",f"R{i}/USD",100,signal),range(4)))
        self.assertEqual(len(self.db.positions()),1)
        self.assertFalse(self.db.setting("entry_gate_trial"))

    def test_ongoing_relaxed_profile_survives_fills_and_restart(self):
        from strategy import confidence_gate
        self.db.set_setting("paper_entry_profile","relaxed")
        signal=dict(self.signal,confidence_score=65,_relaxed_entry=True)
        self.assertEqual(self.db.buy("coinbase","A/USD",100,signal),"")
        restored=Ledger()
        self.assertEqual(confidence_gate(restored),60)
        self.assertEqual(restored.buy("coinbase","B/USD",100,signal),"")
        self.assertEqual(len(restored.positions()),2)
        self.assertTrue(restored.buy("coinbase","A/USD",100,signal))
        restored.set_setting("paper_entry_profile","normal")
        self.assertTrue(restored.buy("coinbase","C/USD",100,dict(signal,confidence_score=95)))
        self.assertEqual(confidence_gate(restored),80)

    def test_relaxed_reward_still_requires_valid_market_and_levels(self):
        snap={"ticker":{"last":100},"book":{"bids":[[99.99,10]],"asks":[[100.01,10]]}}
        signal=dict(self.signal,confidence_score=65,take_profit=101.5)
        self.assertTrue(entry_check(snap,signal,60))
        self.assertEqual(entry_check(snap,signal,60,trial=True),"")
        for bad in [dict(signal,action="HOLD"),dict(signal,stop_loss=101),
                    dict(signal,take_profit=100.2)]:
            self.assertTrue(entry_check(snap,bad,60,trial=True))
        snap["book"]["asks"]=[[101,10]]
        self.assertTrue(entry_check(snap,signal,60,trial=True))

    def test_watchlist_limit_and_chart_independence(self):
        s=Scanner(self.db)
        s.universe=[f"C{i}/USD" for i in range(25)]
        s.set_watchlist(s.universe[:20])
        with self.assertRaises(ValueError): s.set_watchlist(s.universe[:21])
        e=Engine.__new__(Engine)
        e.enabled=True;e.ledger=self.db;e.trading_scope="watchlist"
        e.selection=("coinbase","BTC/USD","15m")
        self.assertTrue(e.selected_for_entries("coinbase","C0/USD","5m"))
        self.assertFalse(e.selected_for_entries("coinbase","BTC/USD","15m"))
        self.assertFalse(e.selected_for_entries("coinbase","C0/USD","15m"))
        e.enabled=False
        self.assertFalse(e.selected_for_entries("coinbase","C0/USD","5m"))

    def test_actual_watchlist_entry_and_exit_ignore_chart_selection(self):
        e=Engine.__new__(Engine)
        e.enabled=True;e.ledger=self.db;e.trading_scope="watchlist"
        e.lock=threading.RLock();e.selection=("coinbase","BTC/USD","15m")
        e.scanner=Mock();e.scanner.entry_ticker.return_value={"quoteVolume":2000000}
        self.db.set_setting("pilot_watchlist",["ETH/USD"])
        bar=int(time.time())-600
        candles=pd.DataFrame({"time":[bar-i*300 for i in reversed(range(200))],
                             **{c:[100.0]*200 for c in ["open","high","low","close","volume",
                                "ema200","rsi","macd","macd_signal","bb_lower","bb_upper"]}})
        snap=dict(source="live",trade_ready=True,updated_at=time.time(),candles=candles,
                  ticker={"last":100},book={"bids":[[99.99,1]],"asks":[[100.01,1]]})
        e.snapshot=Mock(return_value=snap)
        with patch("engine.generate",return_value=(self.signal.copy(),bar)),patch("engine.momentum",return_value={"score":70}):
            e.analyze("coinbase","ETH/USD","5m")
        self.assertEqual([p["symbol"] for p in self.db.positions()],["ETH/USD"])
        saved=self.db.signals()[0]
        self.assertEqual(saved["execution"]["status"],"opened")
        self.assertEqual(saved["market_evidence"]["reference_price"],100)
        self.assertEqual(saved["market_evidence"]["closed_bar_at"],bar)
        # Removing an open coin must not disable its qualifying exit.
        self.db.set_setting("pilot_watchlist",[])
        snap["candles"]["time"]+=300
        with patch("engine.generate",return_value=(dict(self.signal,action="SELL"),bar+300)):
            e.analyze("coinbase","ETH/USD","5m")
        self.assertEqual(self.db.positions(),[])

    def test_missing_momentum_skips_ai_and_releases_worker(self):
        e=Engine.__new__(Engine)
        e.trading_scope="watchlist";e.ledger=self.db;e.analysis_cursor=0;e.enabled=True
        e.lock=threading.RLock();e.analysis_busy=True;e.watch_status={}
        e.scanner=Mock();e.scanner.entry_ticker.return_value=None
        self.db.set_setting("pilot_watchlist",["ETH/USD"])
        e.snapshot=Mock(return_value=dict(source="unavailable",candles=pd.DataFrame()))
        e.analyze=Mock()
        e._analyze_next()
        e.analyze.assert_not_called()
        self.assertFalse(e.analysis_busy)

    def test_watchlist_batch_checks_all_coins_and_respects_pause(self):
        e=Engine.__new__(Engine)
        e.trading_scope="watchlist";e.ledger=self.db;e.enabled=True
        e.lock=threading.RLock();e.analysis_busy=True;e.scanner=Mock()
        self.db.set_setting("pilot_watchlist",["ETH/USD","BTC/USD","SOL/USD"])
        e._evaluate_target=Mock()
        e._analyze_next()
        self.assertEqual(e._evaluate_target.call_count,3)
        self.assertFalse(e.analysis_busy)
        self.assertGreater(e.next_analysis_at,e.analysis_completed)
        e._evaluate_target.reset_mock();e.enabled=False
        e._analyze_next()
        e._evaluate_target.assert_not_called()

    def test_high_water_loss_recovery(self):
        high=0;total=0
        for gross,expected in [(500,150),(200,0),(500,0),(600,30)]:
            high,_,fee=commission_step(high,gross)
            self.assertAlmostEqual(fee,expected)
            total+=fee
        self.assertEqual(total,180)
        self.assertEqual(high,600)

    def test_fees_only_when_flat_and_idempotent(self):
        for coin in ("BTC/USD","ETH/USD"): self.db.buy("coinbase",coin,100,self.signal)
        positions=self.db.positions()
        self.db.close(positions[0]["id"],110,"profit")
        self.assertEqual(self.db.commission_summary()["fees"],0)
        self.db.close(positions[1]["id"],90,"loss")
        summary=self.db.commission_summary()
        self.assertAlmostEqual(summary["fees"],max(0,summary["gross_profit"])*.3)
        self.assertEqual(len(summary["events"]),1)
        self.db.close(positions[1]["id"],120,"duplicate")
        self.assertEqual(self.db.commission_summary(),summary)
        self.assertEqual(summary["owner_fee"],0)
        self.assertIn("cooldown",self.db.buy("coinbase","BTC/USD",100,self.signal))

    def test_risk_gates(self):
        snap={"ticker":{"last":100},"book":{"bids":[[99.99,1]],"asks":[[100.01,1]]}}
        self.assertEqual(entry_check(snap,self.signal),"")
        self.assertTrue(entry_check(snap,dict(self.signal,confidence_score=CONFIDENCE-1)))
        self.assertTrue(entry_check(snap,dict(self.signal,take_profit=100.5)))
        snap["book"]["asks"]=[[101,1]]
        self.assertIn("Spread",entry_check(snap,self.signal))

    def test_daily_loss_breaker(self):
        with self.db.connect() as db:
            db.execute("INSERT INTO trades(symbol,exchange,entry,quantity,opened_at,closed_at,realized) VALUES('LOSS/USD','coinbase',100,1,?,?,?)",(time.time()-600,time.time(),-201))
        self.assertIn("daily",self.db.buy("coinbase","BTC/USD",100,self.signal))

    def test_no_manufactured_momentum(self):
        now=time.time()
        bars=[[(now-(65-i)*300)*1000,100,101,99,100,10] for i in range(65)]
        self.assertIsNone(momentum("BTC/USD",bars,{"quoteVolume":2000000},now))

if __name__=="__main__": unittest.main()
