import unittest

from streamlit.testing.v1 import AppTest


SCRIPT = '''
from trade_history_panel import render_trade_history
render_trade_history(trades, lambda value: f"UTC {value:.0f}")
'''

TRADES = [
    {
        "id": 2, "symbol": "ETH/USD", "exchange": "coinbase",
        "entry": 2000.0, "exit": 2050.0, "quantity": 0.1,
        "realized": 4.5, "opened_at": 1000.0, "closed_at": 1200.0,
        "reasoning": "EMA momentum buy",
    },
    {
        "id": 1, "symbol": "BTC/USD", "exchange": "coinbase",
        "entry": 65000.0, "exit": 64900.0, "quantity": 0.01,
        "realized": -1.5, "opened_at": 700.0, "closed_at": 900.0,
        "reasoning": "MANUAL PAPER BUY — owner requested entry.",
    },
]


class TradeHistoryPanelTest(unittest.TestCase):
    def run_app(self, trades):
        app = AppTest.from_string(
            f"trades = {trades!r}\n" + SCRIPT,
            default_timeout=10,
        )
        app.run()
        self.assertFalse(app.exception)
        return app

    def test_past_trades_are_visible_and_include_manual_bot_and_pnl(self):
        app = self.run_app(TRADES)
        self.assertEqual(app.expander[0].label, "Past trades · 2 closed")
        self.assertEqual(len(app.metric), 3)
        self.assertEqual(app.metric[0].value, "2")
        self.assertEqual(app.metric[1].value, "50.0%")
        self.assertEqual(app.metric[2].value, "$+3.00")
        frame = app.dataframe[0].value
        self.assertEqual(list(frame["trade_type"]), ["Bot", "Manual"])
        self.assertEqual(list(frame["symbol"]), ["ETH/USD", "BTC/USD"])
        self.assertEqual(list(frame["realized"]), [4.5, -1.5])
        self.assertEqual(len(app.get("download_button")), 1)

    def test_profit_and_loss_filter(self):
        app = self.run_app(TRADES)
        app.selectbox(key="past_trade_result_filter").set_value("Loss").run()
        self.assertEqual(list(app.dataframe[0].value["symbol"]), ["BTC/USD"])
        app.selectbox(key="past_trade_result_filter").set_value("Profit").run()
        self.assertEqual(list(app.dataframe[0].value["symbol"]), ["ETH/USD"])

    def test_search_filters_coin_and_reason_without_losing_full_csv(self):
        app = self.run_app(TRADES)
        app.text_input(key="past_trade_search").set_value("momentum").run()
        self.assertEqual(list(app.dataframe[0].value["symbol"]), ["ETH/USD"])
        self.assertIn("Download all past trades", app.get("download_button")[0].label)

    def test_empty_history_is_explained(self):
        app = self.run_app([])
        self.assertEqual(app.expander[0].label, "Past trades · 0 closed")
        self.assertTrue(any("No completed paper trades yet" in item.value for item in app.info))
        self.assertEqual(len(app.dataframe), 0)


if __name__ == "__main__":
    unittest.main()
