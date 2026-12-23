import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import pandas as pd
import ledger
from engine import Engine
from entry_diagnostics import record, summary


class EntryDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(ledger, "DB", Path(self.temp.name)/"paper.sqlite")
        self.db_patch.start()
        self.db = ledger.Ledger()
        self.target = ("coinbase", "ETH/USD", "5m")
        self.bar = int(time.time())-600
        self.snap = dict(source="live", trade_ready=True, updated_at=time.time(),
                         ticker={"last":100}, book={"bids":[[99.99,1]],"asks":[[100.01,1]]},
                         candles=pd.DataFrame({"time":[self.bar-i*300 for i in reversed(range(200))],
                           **{c:[100.]*200 for c in ["open","high","low","close","volume","ema200",
                                                     "rsi","macd","macd_signal","bb_lower","bb_upper"]}}))
        self.engine = Engine.__new__(Engine)
        self.engine.ledger = self.db
        self.engine.enabled = True
        self.engine.trading_scope = "chart"
        self.engine.selection = self.target
        self.engine.lock = threading.RLock()
        self.engine.snapshot = Mock(return_value=self.snap)
        self.engine.watch_status = {}
        self.signal = dict(action="BUY", confidence_score=80, stop_loss=99, take_profit=103,
                           reasoning="A valid test signal")

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_repeat_windows_restart_and_account_preserved(self):
        before=self.db.account({},record_equity=False)
        for t in [1000,1010,1070]:
            record(self.db,self.target,700,"momentum","RSI outside range",now=t)
        record(self.db,self.target,None,"feed","Unavailable",now=1071)
        view=summary(ledger.Ledger(),100,now=1080)
        self.assertEqual(view["groups"][0]["checks"],3)
        self.assertEqual(view["groups"][0]["distinct_bars"],1)
        self.assertEqual(summary(self.db,15,now=1080)["checks"],2)
        self.assertEqual(self.db.account({},record_equity=False),before)
        record(self.db,self.target,90000,"momentum","Low gain",now=90000)
        self.assertEqual(summary(self.db,86400,now=90000)["checks"],1)

    def test_confidence_once_per_bar_and_no_added_ai_calls(self):
        with patch("engine.generate",return_value=({**self.signal,"confidence_score":79},self.bar)) as ai:
            self.engine.analyze(*self.target)
            self.engine.analyze(*self.target)
        ai.assert_called_once()
        view=summary(self.db,900)
        self.assertEqual((view["decisions"],view["repeats"]),(1,1))
        self.assertEqual(view["groups"][0]["category"],"confidence")
        self.assertEqual(self.db.positions(),[])

    def test_spread_and_ledger_rejections_are_actual_results(self):
        self.snap["book"]["asks"]=[[101,1]]
        with patch("engine.generate",return_value=(self.signal.copy(),self.bar)):
            self.engine.analyze(*self.target)
        self.assertIn("Spread exceeds",summary(self.db,900)["groups"][0]["reason"])
        self.snap["book"]["asks"]=[[100.01,1]]
        self.snap["candles"]["time"]+=300
        self.db.buy(*self.target[:2],100,self.signal)
        with patch("engine.generate",return_value=(self.signal.copy(),self.bar+300)):
            self.engine.analyze(*self.target)
        reasons=[g["reason"] for g in summary(self.db,900)["groups"]]
        self.assertIn("This coin already has an open position.",reasons)

    def test_history_and_momentum_prechecks_spend_no_ai(self):
        self.snap["candles"]=self.snap["candles"].tail(20)
        with patch("engine.generate") as ai:
            with self.assertRaises(ValueError): self.engine.analyze(*self.target)
        ai.assert_not_called()
        self.assertEqual(summary(self.db,900)["groups"][0]["category"],"history")
        self.engine.trading_scope="watchlist"
        self.db.set_setting("pilot_watchlist",["ETH/USD"])
        self.engine.scanner=Mock()
        self.engine.scanner.entry_ticker.return_value={"quoteVolume":2000000}
        with patch("engine.generate") as ai:
            self.engine._evaluate_target(self.target)
            self.engine._evaluate_target(self.target)
        ai.assert_not_called()
        self.assertEqual(summary(self.db,900)["decisions"],0)

    def test_paused_manual_analysis_not_counted(self):
        self.engine.enabled=False
        with patch("engine.generate",return_value=(self.signal.copy(),self.bar)):
            self.engine.analyze(*self.target)
        self.assertEqual(summary(self.db,900)["checks"],0)

    def test_success_not_reported_as_rejection(self):
        with patch("engine.generate",return_value=(self.signal.copy(),self.bar)):
            self.engine.analyze(*self.target)
        view=summary(self.db,900)
        self.assertEqual(view["decisions"],1)
        self.assertEqual(view["groups"],[])
        self.assertEqual(len(self.db.positions()),1)

    def test_diagnostics_preserve_configured_entry_trial_threshold(self):
        self.db.set_setting("entry_gate_trial",True)
        with patch("engine.generate",return_value=({**self.signal,"confidence_score":59},self.bar)):
            self.engine.analyze(*self.target)
        view=summary(self.db,900)
        self.assertEqual(view["groups"][0]["reason"],"Confidence below 60")
        self.assertEqual(view["groups"][0]["evidence"]["required_confidence"],60)
        self.snap["candles"]["time"]+=300
        with patch("engine.generate",return_value=({**self.signal,"confidence_score":60},self.bar+300)):
            self.engine.analyze(*self.target)
        self.assertEqual(len(self.db.positions()),1)


if __name__ == "__main__":
    unittest.main()
