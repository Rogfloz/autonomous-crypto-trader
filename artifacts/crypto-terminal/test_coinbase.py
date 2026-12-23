"""Deterministic execution checks: requests intercepted before any network call."""
import unittest
from unittest.mock import Mock
import ccxt
from catalog import supported_symbols, quote_for
from execution import plan_order, preview_coinbase, validate_account
from market import Market

def client_fixture():
    c=ccxt.coinbase()
    c.set_markets([{
        "id":"BTC-USD","symbol":"BTC/USD","base":"BTC","quote":"USD",
        "baseId":"BTC","quoteId":"USD","type":"spot","spot":True,"active":True,
        "contract":False,"swap":False,"future":False,"option":False,
        "precision":{"amount":0.00000001,"price":0.01},
        "limits":{"amount":{"min":0.00000001,"max":3400},"cost":{"min":1,"max":1000000}},
        "info":{},
    }])
    return c

class CoinbaseTests(unittest.TestCase):
    def test_usd_filter_and_timeframes(self):
        c=client_fixture()
        self.assertEqual(supported_symbols(c.markets,quote_for("coinbase")),["BTC/USD"])
        self.assertEqual(supported_symbols(c.markets),[])
        m=Market()
        self.assertNotIn("4h",m.timeframes("coinbase"))
        self.assertIn("6h",m.timeframes("coinbase"))
        c.markets["BTC/USD"]["info"]["limit_only"]=True
        self.assertEqual(supported_symbols(c.markets,"USD"),[])

    def test_buy_wire_payload_uses_dollars_not_bitcoin(self):
        c=client_fixture()
        c.v3PrivatePostBrokerageOrders=Mock(return_value={
            "success":True,"success_response":{"order_id":"test-only","product_id":"BTC-USD","side":"BUY"}})
        plan=plan_order(c,"BTC/USD","buy",80000,25,{"free":{"USD":100,"USDT":5000}})
        c.create_order(**plan)
        request=c.v3PrivatePostBrokerageOrders.call_args.args[0]
        self.assertEqual(request["order_configuration"],{"market_market_ioc":{"quote_size":"25"}})
        self.assertEqual(request["client_order_id"],plan["params"]["clientOrderId"])

    def test_sell_only_bot_owned_amount(self):
        c=client_fixture()
        p=plan_order(c,"BTC/USD","sell",80000,25,{"free":{"BTC":2}},{"quantity":0.001})
        self.assertEqual(p["amount"],0.001)
        self.assertNotIn("cost",p["params"])
        with self.assertRaises(ValueError):
            plan_order(c,"BTC/USD","sell",80000,25,{"free":{"BTC":2}})

    def test_preview_cannot_submit_order(self):
        c=client_fixture()
        c.v3PrivatePostBrokerageOrders=Mock(side_effect=AssertionError("Real endpoint forbidden"))
        c.v3PrivatePostBrokerageOrdersPreview=Mock(return_value={"preview_id":"preview-only","errs":[]})
        p=plan_order(c,"BTC/USD","buy",80000,25,{"free":{"USD":100}})
        preview_coinbase(c,p)
        c.v3PrivatePostBrokerageOrders.assert_not_called()
        request=c.v3PrivatePostBrokerageOrdersPreview.call_args.args[0]
        self.assertEqual(request["order_configuration"]["market_market_ioc"]["quote_size"],"25")
        c.v3PrivatePostBrokerageOrdersPreview.return_value={"errs":["INSUFFICIENT_FUND"]}
        with self.assertRaises(ValueError): preview_coinbase(c,p)

    def test_balance_minimum_and_invalid_price(self):
        c=client_fixture()
        for balance in ({}, {"USDT":10000}, {"USD":0.5}):
            with self.assertRaises(ValueError):
                plan_order(c,"BTC/USD","buy",80000,25,{"free":balance})
        for price in (0, float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                plan_order(c,"BTC/USD","buy",price,25,{"free":{"USD":100}})
        p=plan_order(c,"BTC/USD","buy",80000,25,{"free":{"USD":20}})
        self.assertEqual(p["params"]["cost"],19)

    def test_permission_gates(self):
        c=client_fixture()
        c.fetch_balance=Mock(return_value={"free":{"USD":100}})
        c.v3PrivateGetBrokerageKeyPermissions=Mock(return_value={"can_view":True,"can_trade":True,"can_transfer":False})
        validate_account(c)
        for fields in ({"can_transfer":True},{"can_trade":False},{"can_view":False}):
            c.v3PrivateGetBrokerageKeyPermissions.return_value={"can_view":True,"can_trade":True,"can_transfer":False,**fields}
            with self.assertRaises(ValueError): validate_account(c)

if __name__=="__main__":
    unittest.main()
