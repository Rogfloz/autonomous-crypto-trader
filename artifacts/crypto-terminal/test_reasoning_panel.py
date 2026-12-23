import unittest
from streamlit.testing.v1 import AppTest

SCRIPT = '''
import types
from unittest.mock import patch
from reasoning_panel import render_reasoning_feed
def fake(ledger):
    if ledger == "boom": raise RuntimeError("secret")
    return FEED
with patch("reasoning_feed.load_feed", side_effect=fake):
    render_reasoning_feed(types.SimpleNamespace(ledger=LEDGER))
'''

def sig(i, action="HOLD"):
    return {"action": action, "symbol": f"C{i}/USD", "time": i, "reasoning": f"r{i}"}

FEED = {"signals": [
    {"action": "BUY", "symbol": "BTC/USD", "time": 300, "confidence_score": 80, "reasoning": "breakout",
     "execution": {"status": "opened", "reason": "ok"},
     "market_evidence": {"reference_price": 1, "provider": "coinbase", "model": "m1", "indicators": {"rsi": 55}}},
    {"action": "BUY", "symbol": "ETH/USD", "time": 200, "confidence_score": 62, "reasoning": "weak",
     "execution": {"status": "blocked", "reason": "below threshold"}},
    {"action": "SELL", "symbol": "XRP/USD", "time": 150, "reasoning": "exit", "execution": {"status": "sell_evaluated"}},
    {"action": "HOLD", "symbol": "SOL/USD", "time": 100, "reasoning": "old"},
], "blockers": [{"symbol": "ADA/USD", "category": "history", "reason": "too few bars", "checks": 7}]}


def run(ledger="ok", feed=FEED, coins=None, actions=None, show=None):
    at = AppTest.from_string(SCRIPT.replace("FEED", repr(feed)).replace("LEDGER", repr(ledger)))
    at.run()
    if coins is not None:
        at.multiselect(key="rf_coins").set_value(coins).run()
    if actions is not None or show is not None:
        if actions is not None: at.session_state["rf_actions"] = actions
        if show is not None: at.session_state["rf_show"] = show
        at.run()
    return at, " ".join(m.value for m in at.markdown)


def body(md):
    return md.split("System blockers")[0]


class ReasoningPanelTest(unittest.TestCase):
    def test_newest_first_and_executed_vs_blocked(self):
        _, md = run()
        self.assertTrue(md.index("BTC/USD") < md.index("ETH/USD") < md.index("SOL/USD"))
        self.assertIn("EXECUTED · paper position opened", md)
        self.assertIn("NOT EXECUTED · blocked", md)
        self.assertIn("not a win probability", md)

    def test_sell_wording_honest(self):
        _, md = run()
        self.assertIn("confirm actual closure in trade history", md)
        self.assertNotIn("exit rules checked", md)

    def test_old_missing_metadata(self):
        at, md = run()
        self.assertIn("OUTCOME UNAVAILABLE", md)
        caps = " ".join(c.value for c in at.caption)
        self.assertIn("Market evidence not recorded", caps)
        self.assertNotIn("before evidence recording", caps)

    def test_provider_and_model_separate(self):
        _, md = run()
        self.assertIn("**Market provider:** coinbase", md)
        self.assertIn("**AI model:** m1", md)

    def test_filters(self):
        _, md = run(coins=["ETH/USD"])
        self.assertIn("ETH/USD", md); self.assertNotIn("BTC/USD ·", md)
        _, md = run(actions=["HOLD"])
        self.assertIn("SOL/USD", body(md)); self.assertNotIn("ETH/USD", body(md))

    def test_wide_panel_default_six_and_choice(self):
        feed = {"signals": [sig(i) for i in range(1, 41)], "blockers": []}
        at, md = run(feed=feed)
        self.assertIn("rfeed-title", md); self.assertIn("font-size:16px", md)
        self.assertEqual(body(md).count('class="rfeed"'), 6)
        self.assertIn("C40/USD", md); self.assertNotIn("C34/USD", md)
        _, md = run(feed=feed, show=30)
        self.assertEqual(body(md).count('class="rfeed"'), 30)

    def test_load_failure(self):
        at, md = run(ledger="boom")
        self.assertIn("Reasoning feed unavailable", md)
        self.assertNotIn("secret", md); self.assertFalse(at.exception)


if __name__ == "__main__":
    unittest.main()
