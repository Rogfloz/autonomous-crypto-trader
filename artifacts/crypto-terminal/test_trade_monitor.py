"""Paper-only regression tests; temporary DB, no network or real orders."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import pandas as pd
import ledger as ledger_module
from ledger import Ledger
from engine import Engine
from chart import build_charts
from trades_panel import position_rows
from theme import BULL, BEAR

class TradeMonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db_patch=patch.object(ledger_module,"DB",Path(self.tmp.name)/"paper.sqlite3")
        self.db_patch.start()
        self.ledger=Ledger()
        self.signal=dict(action="BUY",confidence_score=90,stop_loss=80,take_profit=120,reasoning="Test only")

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def test_monitor_estimate_matches_realized_paper_exit(self):
        self.ledger.buy("coinbase","BTC/USD",100,self.signal)
        unknown=self.ledger.account({})
        self.assertIsNone(position_rows(unknown["positions"])[0]["Profit / loss ($)"])
        marked=self.ledger.account({("coinbase","BTC/USD"):110})
        expected=marked["positions"][0]["pnl"]
        self.assertGreater(expected,0)
        self.assertEqual(position_rows(marked["positions"])[0]["Profit / loss ($)"],expected)
        self.ledger.close(marked["positions"][0]["id"],110,"Test exit")
        closed=self.ledger.account({})
        self.assertEqual(closed["positions"],[])
        self.assertAlmostEqual(closed["trades"][0]["realized"],expected)

    def test_markers_have_colors_precision_and_realized_amount(self):
        df=pd.DataFrame({"time":[100,200,300],"open":[.0001]*3,"high":[.0002]*3,
                         "low":[.00009]*3,"close":[.00011]*3,"volume":[1]*3,
                         **{c:[1]*3 for c in ["ema20","ema50","ema200","rsi","bb_lower","bb_upper"]}})
        closed=[dict(symbol="TOSHI/USD",opened_at=150,closed_at=250,entry=.00011,exit=.00010,realized=-12.34)]
        charts=build_charts(df,[],closed,"TOSHI/USD")
        markers=charts[0]["series"][0]["markers"]
        self.assertEqual([m["color"] for m in markers],[BULL,BEAR])
        self.assertIn("ENTRY @ 0.00011000",markers[0]["text"])
        self.assertIn("EXIT",markers[1]["text"])
        self.assertIn("-$12.34",markers[1]["text"])
        self.assertEqual(build_charts(df,[],closed,"OTHER/USD")[0]["series"][0]["markers"],[])

    def test_bot_switch_and_no_duplicate_entry(self):
        self.signal.update(stop_loss=99,take_profit=103)
        e=Engine.__new__(Engine)
        e.lock=threading.RLock()
        e.enabled=False
        e.ledger=self.ledger
        e.marks={}
        e.market=Mock()
        bar=int(time.time())-1800
        snap=dict(source="live",trade_ready=True,updated_at=time.time(),
                  ticker={"last":100},book={"bids":[[99.99,1]],"asks":[[100.01,1]]},candles=pd.DataFrame({
                      "time":[bar - 900 * i for i in reversed(range(200))],
                      **{c:[1.0]*200 for c in
                         ("ema200","rsi","macd","macd_signal","bb_lower","bb_upper")}}))
        e.market.snapshot.return_value=snap
        with patch("engine.generate",return_value=(self.signal.copy(),bar)):
            e.configure(True,"coinbase","BTC/USD","15m")
            e.analyze("coinbase","BTC/USD","15m")
            e.analyze("coinbase","BTC/USD","15m")
            self.assertEqual(len(self.ledger.positions()),1)
            e.close_position(self.ledger.positions()[0]["id"])
            e.configure(False,"coinbase","BTC/USD","15m")
            snap["candles"]["time"] += 900
            e.analyze("coinbase","BTC/USD","15m")
            self.assertEqual(self.ledger.positions(),[])
            self.assertFalse(e.enabled)

if __name__=="__main__":
    unittest.main()
