"""Offline checks; no exchange credentials, orders, or network calls."""
import unittest
from unittest.mock import Mock
from catalog import supported_symbols, OFFLINE_COINS
from market import Market
from chart import build_charts

class CatalogTests(unittest.TestCase):
    def market(self, symbol, **overrides):
        return dict(symbol=symbol, base=symbol.split("/")[0], quote="USDT",
                    spot=True, active=True, contract=False, **overrides)

    def test_filters_and_no_hardcoded_limit(self):
        markets={f"{i}/USDT":self.market(f"{i}/USDT") for i in range(1200)}
        for key,field,value in [("inactive","active",False),("future","contract",True),
                                ("nonspot","spot",False),("eur","quote","EUR")]:
            markets[key]=self.market(key+"/USDT")
            markets[key][field]=value
        self.assertEqual(len(supported_symbols(markets)),1200)

    def test_live_catalog_and_cache(self):
        m=Market()
        client=Mock()
        client.timeframes={"15m":"15m"}
        client.load_markets.return_value={"NEW/USDT":self.market("NEW/USDT")}
        m.clients["binance"]=client
        self.assertEqual(m.catalog("binance")["symbols"],["NEW/USDT"])
        m.catalog("binance")
        client.load_markets.assert_called_once()
        m.catalogs["binance"]["retry_at"]=0
        client.load_markets.side_effect=RuntimeError("offline")
        self.assertEqual(m.catalog("binance")["source"],"cached")
        snap=m.snapshot("binance","NEW/USDT","15m")
        self.assertEqual(snap["source"],"unavailable")
        self.assertTrue(snap["candles"].empty)
        client.fetch_ohlcv.assert_not_called()

    def test_offline_coins_and_small_price_chart(self):
        m=Market()
        m.clients["binance"]=Mock()
        m.clients["binance"].load_markets.side_effect=RuntimeError("offline")
        cat=m.catalog("binance")
        self.assertEqual(cat["source"],"offline")
        self.assertEqual(len(cat["symbols"]),len(OFFLINE_COINS))
        for pair in ("XRP/USDT","PEPE/USDT","NEWCOIN/USDT"):
            snap=m.demo(pair,"15m")
            charts=build_charts(snap["candles"],[],[],pair)
            self.assertEqual(len(charts),3)
            self.assertTrue((snap["candles"].close>0).all())
        self.assertGreater(charts[0]["series"][0]["options"]["priceFormat"]["precision"],2)

if __name__=="__main__":
    unittest.main()
