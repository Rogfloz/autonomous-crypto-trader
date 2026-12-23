import time
import unittest
from unittest.mock import Mock
from market import Market, executable

class RealFeedTests(unittest.TestCase):
    def test_catalog_contention_recovers_without_false_unsupported_error(self):
        from provider_budget import RequestBudgetBusy
        m,c=self.fixture()
        markets=c.load_markets.return_value
        c.load_markets.side_effect=RequestBudgetBusy("test")
        blocked=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertFalse(executable(blocked))
        self.assertIn("RequestBudgetBusy",blocked["error"])
        self.assertTrue(blocked["catalog_unavailable"])
        c.load_markets.side_effect=None;c.load_markets.return_value=markets
        m.catalogs["coinbase"]["retry_at"]=0
        recovered=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(recovered["source"],"live")

    def fixture(self):
        m=Market()
        c=Mock()
        c.timeframes={"15m":"15m"}
        c.load_markets.return_value={"TOSHI/USD":dict(symbol="TOSHI/USD",base="TOSHI",quote="USD",spot=True,active=True)}
        now=int(time.time())//900*900
        bars=[[(now-(299-i)*900)*1000,.0001,.00012,.00009,.00011,100] for i in range(300)]
        c.fetch_ohlcv.return_value=bars
        c.fetch_ticker.return_value=dict(last=.00011,timestamp=time.time()*1000)
        c.fetch_order_book.return_value={"bids":[[.0001,50]],"asks":[[.00012,50]]}
        m.clients["coinbase"]=c
        m.demo=Mock(side_effect=AssertionError("Synthetic fallback forbidden"))
        return m,c

    def test_cold_failure_has_no_prices(self):
        m,c=self.fixture()
        c.fetch_ohlcv.side_effect=TimeoutError()
        snap=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(snap["source"],"unavailable")
        self.assertEqual(snap["ticker"],{})
        m.demo.assert_not_called()

    def test_warm_failure_preserves_real_prices_and_original_age(self):
        m,c=self.fixture()
        first=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(first["source"],"live")
        first["checked_at"]=0
        c.fetch_ohlcv.side_effect=TimeoutError()
        stale=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(stale["source"],"stale")
        self.assertEqual(stale["ticker"]["last"],.00011)
        self.assertEqual(stale["updated_at"],first["updated_at"])
        self.assertEqual(stale["book"]["bids"],[])
        m.demo.assert_not_called()
        # A separate coin cannot inherit this coin's chart.
        c.load_markets.return_value["OTHER/USD"]=dict(symbol="OTHER/USD",base="OTHER",quote="USD",spot=True,active=True)
        m.catalogs["coinbase"]["retry_at"]=0
        self.assertEqual(m.snapshot("coinbase","OTHER/USD","15m")["source"],"unavailable")

    def test_old_trade_is_real_but_not_tradable(self):
        m,c=self.fixture()
        c.fetch_ticker.return_value["timestamp"]=(time.time()-120)*1000
        snap=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(snap["source"],"live")
        self.assertFalse(executable(snap))
        self.assertEqual(snap["ticker"]["last"],.00011)
        self.assertFalse(snap["candles"].empty)

    def test_connected_without_book_cannot_trade(self):
        m,c=self.fixture()
        c.fetch_order_book.side_effect=TimeoutError()
        snap=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(snap["source"],"live")
        self.assertFalse(executable(snap))
        self.assertIn("Order book",snap["market_notice"])

    def test_executable_requires_explicit_readiness_and_freshness(self):
        now=time.time()
        self.assertFalse(executable(dict(source="live",updated_at=now)))
        self.assertFalse(executable(dict(source="stale",trade_ready=True,updated_at=now)))
        self.assertFalse(executable(dict(source="live",trade_ready=True,updated_at=now-60)))
        self.assertTrue(executable(dict(source="live",trade_ready=True,updated_at=now)))

    def test_optional_stats_failure_does_not_replace_candles(self):
        m,c=self.fixture()
        bars=c.fetch_ohlcv.return_value
        c.fetch_ohlcv.side_effect=lambda symbol,tf,**kwargs: bars if tf=="15m" else []
        snap=m.snapshot("coinbase","TOSHI/USD","15m")
        self.assertEqual(snap["source"],"live")
        self.assertIsNone(snap["ticker"]["high"])

if __name__=="__main__":
    unittest.main()
