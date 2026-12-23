import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import ledger
from ledger import Ledger
from entry_diagnostics import record
from reasoning_feed import capture_evidence,load_feed


class ReasoningFeedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patch=patch.object(ledger,"DB",Path(self.temp.name)/"feed.sqlite")
        self.patch.start()
        self.db=Ledger()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_real_evidence_missing_values_not_invented(self):
        e=capture_evidence({"ticker":{"last":123.4}},
            pd.DataFrame([{"time":300,"close":123,"rsi":float("nan"),"ema20":122}]),"coinbase")
        self.assertEqual(e["reference_price"],123.4)
        self.assertEqual(e["indicators"]["ema20"],122)
        self.assertIsNone(e["indicators"]["rsi"])
        self.assertIsNone(e["indicators"]["ema200"])
        self.assertNotIn("quote_at",e)

    def test_old_buy_is_not_called_an_execution(self):
        self.db.claim_signal("old")
        self.db.save_signal("old",{"key":"old","action":"BUY","symbol":"BTC/USD","time":900})
        self.db.claim_signal("new")
        self.db.save_signal("new",{"key":"new","action":"BUY","time":950,
            "execution":{"status":"blocked","reason":"Spread exceeds limit"}})
        rows=load_feed(self.db,now=1000)["signals"]
        self.assertEqual(rows[0]["execution"]["status"],"blocked")
        self.assertNotIn("execution",rows[1])
        self.assertEqual(len(self.db.positions()),0)

    def test_prerequisites_compacted_separate_from_ai_repeats(self):
        target=("coinbase","BTC/USD","5m")
        for now in (900,901,965):
            record(self.db,target,600,"momentum","Volume too low",now=now)
        record(self.db,target,600,"repeat","Already analyzed",kind="repeat",now=970)
        record(self.db,target,600,"opened","Opened paper trade",kind="decision",now=971)
        rows=load_feed(self.db,now=1000)["blockers"]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["checks"],3)
        self.assertEqual(rows[0]["last"],965)
        self.assertEqual(load_feed(self.db,now=5000)["blockers"],[])
