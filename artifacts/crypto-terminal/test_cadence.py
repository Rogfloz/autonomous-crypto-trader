import unittest
from unittest.mock import Mock, patch
import ccxt
from cadence import remaining_delay,error_backoff,TARGET_SECONDS,WATCHLIST_SECONDS,SCAN_SECONDS,SCAN_STALE_SECONDS,next_scan_time,next_watchlist_time
from scanner import Scanner

class CadenceTests(unittest.TestCase):
    def test_separate_schedules_skip_missed_batches(self):
        self.assertEqual((TARGET_SECONDS,WATCHLIST_SECONDS,SCAN_SECONDS),(15,60,300))
        self.assertEqual(next_scan_time(1000),1205)
        self.assertEqual(next_scan_time(1205),1505)
        self.assertEqual(next_watchlist_time(1000,1025),1060)
        self.assertEqual(next_watchlist_time(1000,1080),1140)
        self.assertEqual(SCAN_STALE_SECONDS,420)

    def test_completed_scan_waits_for_next_candle(self):
        s=self.scanner();s.client=Mock();s.client.fetch_tickers.return_value={}
        with patch("scanner.supported_symbols",return_value=[]),patch("scanner.time.time",return_value=1000):
            s._scan()
        self.assertEqual(s.next_attempt,1205)
        self.assertEqual(s.view()["target_seconds"],300)
        with patch("scanner.time.time",return_value=1060),patch("scanner.threading.Thread") as thread:
            self.assertFalse(s.request());thread.assert_not_called()

    def test_target_and_no_catchup(self):
        self.assertEqual(TARGET_SECONDS,15)
        self.assertEqual(remaining_delay(4),11)
        self.assertEqual(remaining_delay(15),15)
        self.assertEqual(remaining_delay(80),15)
        self.assertEqual([error_backoff(n) for n in (1,2,3,9)],[30,60,120,300])

    def scanner(self):
        ledger=Mock()
        ledger.setting.side_effect=lambda key,default=None:default
        return Scanner(ledger)

    def test_requests_never_overlap_or_ignore_backoff(self):
        s=self.scanner()
        with patch("scanner.time.time",return_value=100),patch("scanner.threading.Thread") as thread:
            self.assertTrue(s.request())
            self.assertFalse(s.request())
            thread.assert_called_once()
            s.busy=False;s.next_attempt=150
            self.assertFalse(s.request())

    def test_provider_failure_keeps_actual_success_timestamp(self):
        s=self.scanner();s.updated_at=50;s.busy=True
        s.client=Mock()
        s.client.load_markets.side_effect=ccxt.RateLimitExceeded("rate limit")
        with patch("scanner.time.time",return_value=100):
            s._scan()
        self.assertEqual(s.updated_at,50)
        self.assertEqual(s.next_attempt,130)
        self.assertFalse(s.busy)
        self.assertTrue(s.error)

if __name__=="__main__":unittest.main()
