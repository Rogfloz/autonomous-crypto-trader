import unittest
from streamlit.testing.v1 import AppTest

class PilotRenderTests(unittest.TestCase):
    def test_profile_slider_persists_selection_without_trading(self):
        app=AppTest.from_string('''
import json
import streamlit as st
from types import SimpleNamespace
from pilot_panel import _profiles
st.session_state.setdefault("saved", {"paper_entry_profile":"relaxed"})
class Store:
    def setting(self,key,default=None): return st.session_state["saved"].get(key,default)
    def connect(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,args=None):
        if args: st.session_state["saved"][args[0]]=json.loads(args[1])
_profiles(SimpleNamespace(ledger=Store()))
''').run()
        app.select_slider(key="pilot_profile_select").set_value("savage").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["saved"]["paper_entry_profile"],"savage")
        self.assertFalse(app.session_state["saved"]["entry_gate_trial"])

    def test_ongoing_relaxed_profile_is_visible(self):
        app=AppTest.from_string('''
from unittest.mock import Mock,patch
from pilot_panel import render_pilot
engine=Mock()
engine.trading_scope="watchlist"
engine.ledger.setting.side_effect=lambda key,default=None: "relaxed" if key=="paper_entry_profile" else default
engine.scan_view.return_value=dict(candidates=[],watchlist=[],developing=[])
with patch("pilot_panel._entry_diagnostics"),patch("pilot_panel._commission"):
    render_pilot(engine)
''').run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.select_slider(key="pilot_profile_select").value,"relaxed")
        self.assertEqual(app.select_slider(key="pilot_profile_select").options,["Normal","Relaxed","Aggressive","Savage"])
        self.assertFalse(any("Temporary paper" in w.value for w in app.warning))

    def test_populated_developing_panel(self):
        app=AppTest.from_string('''
import time
from unittest.mock import Mock,patch
from pilot_panel import render_pilot
engine=Mock()
engine.trading_scope="watchlist"
engine.ledger.setting.side_effect=lambda key,default=None: default
engine.scan_view.return_value=dict(candidates=[],watchlist=[],developing=[
    dict(symbol="UNI/USD",change_15m=.3,rsi=60,volume_ratio=.75,
         checked_at=time.time(),candle_at=time.time()-300,blockers="volume below average")])
with patch("pilot_panel._entry_diagnostics"),patch("pilot_panel._commission"):
    render_pilot(engine)
''').run()
        self.assertEqual(len(app.exception),0)
        self.assertTrue(any("UNI/USD" in frame.value.to_string() for frame in app.dataframe))
