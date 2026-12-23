import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import ccxt
import provider_budget as budget
from scanner import Scanner

class ProviderBudgetTests(unittest.TestCase):
    def test_local_contention_does_not_claim_exchange_rejection(self):
        self.assertTrue(issubclass(budget.RequestBudgetBusy,ccxt.NetworkError))
        self.assertFalse(issubclass(budget.RequestBudgetBusy,ccxt.RateLimitExceeded))

    def test_busy_scan_resumes_without_exponential_provider_backoff(self):
        ledger=Mock();ledger.setting.side_effect=lambda k,d=None:d
        s=Scanner(ledger);s.client=Mock()
        s.client.fetch_tickers.return_value={name:{"quoteVolume":2e6} for name in ["ONE/USD","TWO/USD"]}
        s.client.fetch_ohlcv.side_effect=[[],budget.RequestBudgetBusy("busy"),[]]
        with patch("scanner.supported_symbols",return_value=["ONE/USD","TWO/USD"]),patch("scanner.momentum",return_value=None):
            with patch("scanner.time.time",return_value=1000):s._scan()
            self.assertEqual(s.scan_progress["index"],1)
            self.assertEqual(s.failures,0)
            self.assertEqual(s.next_attempt,1015)
            self.assertEqual(s.updated_at,0)
            self.assertEqual(s.error,"")
            self.assertIn("resume",s.status)
            with patch("scanner.time.time",return_value=1015):s._scan()
            self.assertEqual(s.updated_at,1015)
            self.assertIsNone(s.scan_progress)
            self.assertEqual([call.args[0] for call in s.client.fetch_ohlcv.call_args_list],
                             ["ONE/USD","TWO/USD","TWO/USD"])

    def test_real_provider_error_keeps_backoff_and_scan_progress(self):
        ledger=Mock();ledger.setting.side_effect=lambda k,d=None:d
        s=Scanner(ledger);s.client=Mock()
        s.client.fetch_tickers.return_value={name:{"quoteVolume":2e6} for name in ["ONE/USD","TWO/USD"]}
        s.client.fetch_ohlcv.side_effect=[[],ccxt.RateLimitExceeded("exchange 429")]
        with patch("scanner.supported_symbols",return_value=["ONE/USD","TWO/USD"]),patch("scanner.momentum",return_value=None),patch("scanner.time.time",return_value=1000):
            s._scan()
        self.assertEqual(s.scan_progress["index"],1)
        self.assertEqual(s.next_attempt,1030)
        self.assertEqual(s.failures,1)
        self.assertIn("RateLimitExceeded",s.error)

    def test_retry_after_seconds_and_http_date(self):
        self.assertEqual(budget.retry_seconds({"Retry-After":"120"}),120)
        self.assertEqual(budget.retry_seconds({"retry-after":"Thu, 01 Jan 1970 00:02:00 GMT"},now=100),20)
        self.assertEqual(budget.retry_seconds({}),60)

    def test_shared_cooldown_and_spacing(self):
        with tempfile.TemporaryDirectory() as root,patch.object(budget,"PATH",Path(root)/"budget.sqlite"):
            budget.acquire()
            start=time.monotonic();budget.acquire()
            self.assertGreaterEqual(time.monotonic()-start,.20)
            budget.defer(60)
            with self.assertRaises(ccxt.RateLimitExceeded):budget.acquire()

    def test_scans_reuse_closed_bars_and_real_liquidity_timestamp(self):
        ledger=Mock();ledger.setting.side_effect=lambda k,d=None:d
        s=Scanner(ledger);s.client=Mock()
        s.client.fetch_tickers.return_value={"BTC/USD":{"quoteVolume":2e6}}
        s.client.fetch_ohlcv.return_value=[]
        with patch("scanner.supported_symbols",return_value=["BTC/USD"]),patch("scanner.momentum",return_value=None):
            with patch("scanner.time.time",return_value=1000):s._scan()
            with patch("scanner.time.time",return_value=1015):s._scan()
            self.assertEqual(s.client.fetch_tickers.call_count,1)
            self.assertEqual(s.client.fetch_ohlcv.call_count,1)
            self.assertEqual(s.liquidity_at,1000)
            with patch("scanner.time.time",return_value=1200):s._scan()
            self.assertEqual(s.client.fetch_ohlcv.call_count,2)
            self.assertEqual(s.client.fetch_tickers.call_count,2)

if __name__=="__main__":unittest.main()
