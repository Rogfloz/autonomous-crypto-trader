import unittest
from strategy import CONFIDENCE,EXIT_CONFIDENCE,entry_check

class EntryGateTests(unittest.TestCase):
    def test_lowered_paper_gate_keeps_action_and_risk_checks(self):
        snap=dict(ticker=dict(last=100),book=dict(bids=[[99.99,100]],asks=[[100.01,100]]))
        signal=dict(action="BUY",confidence_score=60,stop_loss=99,take_profit=104)
        self.assertEqual(CONFIDENCE,80)
        self.assertEqual(EXIT_CONFIDENCE,80)
        self.assertFalse(entry_check(snap,signal,60))
        self.assertTrue(entry_check(snap,signal))
        self.assertTrue(entry_check(snap,dict(signal,confidence_score=59)))
        self.assertTrue(entry_check(snap,dict(signal,action="HOLD")))
        self.assertTrue(entry_check(snap,dict(signal,stop_loss=101)))
        snap["book"]["asks"]=[[102,100]]
        self.assertTrue(entry_check(snap,signal))
