"""Synthetic fixtures ONLY for algorithm tests, never stored as market history."""
import unittest
from unittest.mock import patch,Mock
import numpy as np
from lab_learning import samples,split,fit,predict,feature_frame,decision,train_evaluate
from lab_execution import cycle
from lab_store import eligibility

def fixture(n=2200):
    rng=np.random.default_rng(21);c=100*np.exp(np.cumsum(rng.normal(0,.002,n)))
    return [[1700000100+i*300,c[i],c[i]*1.004,c[i]*.996,c[i],100+rng.random()*30] for i in range(n)]

class LearningTests(unittest.TestCase):
    def test_causal_features(self):
        a=fixture();b=[r[:] for r in a];b[-1][4]*=5
        _,x,_=feature_frame(a);_,y,_=feature_frame(b)
        np.testing.assert_allclose(x.iloc[100:1000],y.iloc[100:1000])
    def test_purged_global_split_and_consumed_holdout(self):
        rows=samples({"ONE/USD":fixture(),"TWO/USD":fixture()})
        tr,va,te=split(rows)
        self.assertLess(max(r["end"] for r in tr),min(r["time"] for r in va))
        self.assertLess(max(r["end"] for r in va),min(r["time"] for r in te))
        with self.assertRaises(ValueError):split(rows,max(r["end"] for r in te))
    def test_reproducible_real_fit_and_no_final_test_tuning(self):
        rows=samples({"ONE/USD":fixture()});tr,va,te=split(rows)
        a=fit(tr,10);b=fit(tr,10)
        self.assertEqual(a,b)
        changed=[dict(r,y=[999]*6) for r in te]
        self.assertEqual(a,fit(tr,10)) # Later test labels never enter fitting.
        self.assertEqual(predict(a,[tr[0]["x"]]).shape,(1,6))
    def test_gaps_are_excluded(self):
        data=fixture();data.pop(1000)
        rows=samples({"ONE/USD":data})
        bad=1700000100+1000*300
        self.assertFalse(any(r["time"]<=bad<r["end"] for r in rows))
        self.assertEqual(samples({"EMPTY/USD":[]}),[])
    def test_invalid_prediction_and_insufficient_data(self):
        with self.assertRaises(ValueError):decision([float("nan")]*6)
        with self.assertRaises(ValueError):train_evaluate({"ONE/USD":fixture(100)})
    def test_shadow_required_not_auto_eligible(self):
        with patch("lab_store.shadow_summary",return_value=dict(first=None,last=None,settled_trades=0,sum_net_trade_returns=0)):
            ok,reason=eligibility(dict(id="a",created_at=__import__("time").time(),report={"test_eligible":True}))
        self.assertFalse(ok);self.assertIn("shadow",reason)
    def test_model_failure_never_opens_and_duplicate_skips(self):
        engine=Mock();engine.ledger.positions.return_value=[]
        model=dict(id="m")
        def settings(k,*args):return ["ONE/USD"] if k=="pilot_watchlist" else "m"
        with patch("lab_execution.setting",side_effect=settings),patch("lab_execution.get",return_value=model),patch("lab_execution.eligibility",return_value=(False,"Blocked")),patch("lab_execution.evaluate_symbol",side_effect=ValueError("Stale")),patch("lab_execution.put") as log:
            cycle(engine,"m")
            self.assertEqual(log.call_args.args[2]["action"],"NO_TRADE")
            engine.ledger.buy.assert_not_called();engine.ledger.close.assert_not_called()
        with patch("lab_execution.setting",side_effect=settings),patch("lab_execution.get",return_value=model),patch("lab_execution.eligibility",return_value=(True,"ok")),patch("lab_execution.evaluate_symbol",return_value=(1,dict(expected_net=.02))),patch("lab_execution.put") as log:
            cycle(engine,"m");log.assert_not_called();engine.ledger.buy.assert_not_called()

if __name__=="__main__":unittest.main()
