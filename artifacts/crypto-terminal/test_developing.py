import time
import unittest
from unittest.mock import Mock,patch
import pandas as pd
from scanner import momentum,Scanner

class DevelopingTests(unittest.TestCase):
    def bars(self):
        end=int(time.time()//300)*300-300
        return [[(end-(64-i)*300)*1000,100+i*.1,101+i*.1,99+i*.1,100+i*.1,100 if i<64 else 20] for i in range(65)]

    def test_low_volume_is_observation_not_entry(self):
        reasons={}
        with patch("scanner.ta.rsi",return_value=pd.Series([60]*65)):
            row=momentum("UNI/USD",self.bars(),{},reasons=reasons)
        self.assertIsNone(row)
        self.assertEqual(reasons["developing"]["volume_ratio"],.2)
        self.assertIn("volume",reasons["developing"]["blockers"])

    def test_temporary_momentum_filter_accepts_developing_but_not_stale(self):
        bars=self.bars()
        with patch("scanner.ta.rsi",return_value=pd.Series([78]*65)):
            self.assertIsNone(momentum("UNI/USD",bars,{}))
            self.assertIsNotNone(momentum("UNI/USD",bars,{},trial=True))
            self.assertIsNone(momentum("UNI/USD",bars,{},trial=True,now=time.time()+900))
            bars[-1][-1]=0
            self.assertIsNone(momentum("UNI/USD",bars,{},trial=True))

    def test_qualified_and_invalid_history_not_developing(self):
        bars=self.bars();bars[-1][-1]=200
        with patch("scanner.ta.rsi",return_value=pd.Series([60]*65)):
            reasons={}
            self.assertIsNotNone(momentum("UNI/USD",bars,{},reasons=reasons))
            self.assertNotIn("developing",reasons)
            reasons={}
            self.assertIsNone(momentum("UNI/USD",bars[:10],{},reasons=reasons))
            self.assertNotIn("developing",reasons)

    def test_scan_persists_separate_lists_and_expires_observations(self):
        ledger=Mock();ledger.setting.side_effect=lambda k,d=None:d
        s=Scanner(ledger);s.client=Mock()
        s.client.fetch_tickers.return_value={"UNI/USD":{"quoteVolume":2e6}}
        s.client.fetch_ohlcv.return_value=self.bars()
        with patch("scanner.supported_symbols",return_value=["UNI/USD"]),patch("scanner.ta.rsi",return_value=pd.Series([60]*65)):
            s._scan()
        self.assertEqual(s.candidates,[])
        self.assertEqual(s.view()["developing"][0]["symbol"],"UNI/USD")
        with self.assertRaises(ValueError):s.fill_watchlist()
        with patch("scanner.time.time",return_value=time.time()+301):
            self.assertEqual(s.view()["developing"],[])
