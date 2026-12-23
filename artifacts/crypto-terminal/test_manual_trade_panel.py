import unittest
from streamlit.testing.v1 import AppTest

SCRIPT = '''
import streamlit as st
from unittest.mock import MagicMock
from manual_trade_panel import render_manual_trading
if "eng" not in st.session_state:
    e = MagicMock()
    e.scan_view.return_value = {"universe": ["BTC/USD", "ETH/USD", "SOL/EUR"]}
    e.account.return_value = {"positions": [{"id": 7, "symbol": "BTC/USD", "quantity": 0.01}]}
    e.submit_manual_buy.return_value = "cmd-1"
    e.close_position.return_value = "cmd-2"
    e.command_result.return_value = None
    e.recent_manual_commands.return_value = [{"id": "x", "kind": "manual_buy", "created_at": 1, "completed_at": 2,
        "result": {"status": "rejected", "message": "Exceeds cash limit"}, "error": None}]
    st.session_state["eng"] = e
render_manual_trading(st.session_state["eng"])
'''


class ManualPanelTest(unittest.TestCase):
    def run_app(self):
        at = AppTest.from_string(SCRIPT, default_timeout=10)
        at.run()
        return at

    def test_buy_requires_confirmation_and_is_stable(self):
        at = self.run_app()
        btn = at.button(key="manual_buy")
        self.assertTrue(btn.disabled)
        self.assertEqual(at.selectbox(key="manual_symbol").options, ["BTC/USD", "ETH/USD"])
        at.checkbox(key="manual_confirm").check().run()
        at.button(key="manual_buy").click().run()
        e = at.session_state["eng"]
        e.submit_manual_buy.assert_called_once()
        args = e.submit_manual_buy.call_args[0]
        self.assertEqual(args[:4], ("BTC/USD", 100.0, 1.0, 2.0))
        self.assertTrue(at.button(key="manual_buy").disabled)  # pending blocks duplicates
        req = at.session_state["manual_buy_req"]
        at.run()
        self.assertEqual(at.session_state["manual_buy_req"], req)

    def test_terminal_result_allows_new_request(self):
        at = self.run_app()
        e = at.session_state["eng"]
        at.checkbox(key="manual_confirm").check().run()
        at.button(key="manual_buy").click().run()
        req = at.session_state["manual_buy_req"]
        e.command_result.return_value = {"id": "cmd-1", "completed_at": 5, "result": {"status": "filled", "message": "ok"}, "error": None}
        at.run()
        self.assertFalse(at.button(key="manual_buy").disabled)
        self.assertEqual(len(at.success), 1)
        at.button(key="manual_new").click().run()
        self.assertNotEqual(at.session_state["manual_buy_req"], req)
        self.assertFalse(at.checkbox(key="manual_confirm").value)
        self.assertTrue(at.button(key="manual_buy").disabled)
        at.run()
        self.assertEqual(e.submit_manual_buy.call_count, 1)

    def test_close_requires_confirmation(self):
        at = self.run_app()
        self.assertTrue(at.button(key="manual_close").disabled)
        at.checkbox(key="manual_close_confirm").check().run()
        at.button(key="manual_close").click().run()
        e = at.session_state["eng"]
        e.close_position.assert_called_once_with(7)
        self.assertTrue(at.button(key="manual_close").disabled)
        at.run()
        self.assertEqual(e.close_position.call_count, 1)
        self.assertEqual(len(at.dataframe), 1)

    def test_failed_submit_keeps_error(self):
        at = self.run_app()
        e = at.session_state["eng"]
        e.submit_manual_buy.side_effect = ValueError("Exceeds cash limit")
        at.checkbox(key="manual_confirm").check().run()
        at.button(key="manual_buy").click().run()
        self.assertIn("Exceeds cash limit", at.error[0].value)
        self.assertNotIn("manual_buy_cmd", at.session_state)

    def test_status_lookup_failure_is_unavailable(self):
        at = self.run_app()
        e = at.session_state["eng"]
        at.checkbox(key="manual_confirm").check().run()
        at.button(key="manual_buy").click().run()
        e.command_result.side_effect = RuntimeError("db")
        at.run()
        self.assertTrue(any("Status unavailable" in i.value for i in at.info))
        self.assertEqual(len(at.success), 0)
        self.assertEqual(len(at.error), 0)


if __name__ == "__main__":
    unittest.main()
