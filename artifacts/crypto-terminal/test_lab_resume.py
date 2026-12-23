"""Isolated historical-download tests; no network or financial writes."""
import copy
import json
import unittest
from contextlib import ExitStack
from unittest.mock import Mock,patch
import ccxt
import lab_data
import lab_store
import lab_train


class ResumeTests(unittest.TestCase):
    def test_local_contention_preserves_retry_allowance(self):
        self.c.fetch_ohlcv.side_effect=lab_data.RequestBudgetBusy("busy")
        with self.assertRaises(lab_data.CollectionPaused):
            lab_data.collect_history(self.job)
        self.assertEqual(self.saved["collection"]["markets"]["ONE/USD"]["attempts"],0)
        self.assertEqual(self.saved["retry_at"],self.clock+15)
        lab_data.save_setting.assert_not_called()

    def setUp(self):
        self.job=dict(id="test",kind="collect",status="queued",created_at=0,
                      collection=dict(start=0,end=180000,markets={
                          "ONE/USD":dict(cursor=0,pages=[],attempts=0),
                          "TWO/USD":dict(cursor=0,pages=[],attempts=0)}))
        self.saved=copy.deepcopy(self.job)
        self.clock=1000000
        self.cooldown=0
        self.c=Mock()
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch("lab_data.client",return_value=self.c))
        self.stack.enter_context(patch("lab_data.time.time",side_effect=lambda:self.clock))
        self.stack.enter_context(patch("lab_data.retry_deadline",side_effect=lambda:self.cooldown))
        self.stack.enter_context(patch("lab_data.save_setting"))
        self.stack.enter_context(patch("lab_data.put",side_effect=self.put))
        self.stack.enter_context(patch("lab_data.save_history_page",side_effect=self.page))

    def put(self,kind,id,job):
        self.saved=copy.deepcopy(job)

    def page(self,job,symbol,rows,through):
        m=job["collection"]["markets"][symbol]
        m["pages"].append(dict(start=m["cursor"],end=through,bars=len(rows),
                               missing=(through-m["cursor"])//300-len(rows)))
        m.update(cursor=through,attempts=0)
        job.update(retry_at=0,error="")
        self.put("jobs",job["id"],job)

    def test_restart_keeps_frozen_interval_empty_pages_and_market_progress(self):
        self.c.fetch_ohlcv.side_effect=[[],ccxt.NetworkError("offline")]
        with self.assertRaises(lab_data.CollectionPaused):
            lab_data.collect_history(self.job)
        restarted=copy.deepcopy(self.saved)
        self.assertEqual(restarted["collection"]["markets"]["ONE/USD"]["cursor"],90000)
        self.clock+=1000
        self.c.fetch_ohlcv.reset_mock()
        self.c.fetch_ohlcv.side_effect=[[],[],[]]
        result=lab_data.collect_history(restarted)
        calls=self.c.fetch_ohlcv.call_args_list
        self.assertEqual([(c.args[0],c.kwargs["since"]) for c in calls],
                         [("ONE/USD",90000000),("TWO/USD",0),("TWO/USD",90000000)])
        self.assertEqual(result["requested_end"],180000)
        self.assertEqual(result["missing_bars"],1200)

    def test_shared_cooldown_does_not_consume_attempt(self):
        self.cooldown=self.clock+3600
        with self.assertRaises(lab_data.CollectionPaused):
            lab_data.collect_history(self.job)
        self.c.fetch_ohlcv.assert_not_called()
        self.assertEqual(self.job["retry_at"],self.cooldown)
        self.assertEqual(self.job["collection"]["markets"]["ONE/USD"]["attempts"],0)

    def test_repeated_failure_stops_after_five_requests(self):
        self.c.fetch_ohlcv.side_effect=ccxt.NetworkError("offline")
        for i in range(5):
            with self.assertRaises(ValueError):
                lab_data.collect_history(self.job)
            self.clock+=1000
        with self.assertRaisesRegex(ValueError,"retry limit"):
            lab_data.collect_history(self.job)
        self.assertEqual(self.c.fetch_ohlcv.call_count,5)
        self.assertEqual(self.job["collection"]["markets"]["ONE/USD"]["cursor"],0)

    def test_crash_attempt_persists_before_request(self):
        self.c.fetch_ohlcv.side_effect=KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            lab_data.collect_history(self.job)
        self.assertEqual(self.saved["collection"]["markets"]["ONE/USD"]["attempts"],1)
        self.assertGreater(self.saved["retry_at"],self.clock)

    def test_filters_outside_page_and_keeps_explicit_end(self):
        self.c.fetch_ohlcv.side_effect=[
            [[-300000,1,2,1,1,1],[0,1,2,1,1,1],[90000000,1,2,1,1,1]],[],[],[]]
        result=lab_data.collect_history(self.job)
        self.assertEqual(result["records_seen"],1)
        self.assertEqual(self.c.fetch_ohlcv.call_args_list[0].kwargs["params"],{"until":90000000})

    def test_page_write_uses_one_transaction_and_deduplicates(self):
        db=Mock()
        context=Mock()
        context.__enter__=Mock(return_value=db)
        context.__exit__=Mock(return_value=False)
        cur=Mock()
        db.cursor.return_value.__enter__=Mock(return_value=cur)
        db.cursor.return_value.__exit__=Mock(return_value=False)
        rows=[[0,1,2,1,1,1]]*2
        with patch("lab_store.connect_raw",return_value=context) as connect:
            lab_store.save_history_page(self.job,"ONE/USD",rows,90000)
        connect.assert_called_once()
        self.assertEqual(len(cur.executemany.call_args.args[1]),1)
        self.assertIn("ON CONFLICT DO NOTHING",cur.executemany.call_args.args[0])
        self.assertIn("UPDATE ajs_lab_jobs",db.execute.call_args.args[0])
        self.assertEqual(self.job["collection"]["markets"]["ONE/USD"]["pages"][0]["missing"],299)

    def test_worker_reload_on_failed_page_transaction(self):
        db=Mock()
        db.__enter__=Mock(return_value=db);db.__exit__=Mock(return_value=False)
        db.execute.return_value.fetchone.return_value=[True]
        def fail(job):
            job["collection"]["markets"]["ONE/USD"]["cursor"]=90000
            raise RuntimeError("transaction failed")
        with patch("lab_train.connect_raw",return_value=db), \
             patch("lab_train.get",side_effect=lambda *a:copy.deepcopy(self.saved)), \
             patch("lab_train.put") as write,patch("lab_data.collect_history",side_effect=fail):
            lab_train.run("test")
        final=write.call_args.args[2]
        self.assertEqual(final["status"],"failed")
        self.assertEqual(final["collection"]["markets"]["ONE/USD"]["cursor"],0)

    def test_explicit_resume_reuses_failed_job_and_preserves_deadline(self):
        self.job.update(status="failed",retry_at=self.clock+3600)
        self.job["collection"]["markets"]["ONE/USD"].update(cursor=90000,attempts=5)
        db=Mock()
        db.__enter__=Mock(return_value=db);db.__exit__=Mock(return_value=False)
        db.execute.return_value.fetchone.side_effect=[None,[json.dumps(self.job)]]
        with patch("lab_store.connect_raw",return_value=db):
            self.assertEqual(lab_store.queue_job("collect"),"test")
        saved=json.loads(db.execute.call_args.args[1][0])
        self.assertEqual(saved["collection"]["markets"]["ONE/USD"]["cursor"],90000)
        self.assertEqual(saved["collection"]["markets"]["ONE/USD"]["attempts"],0)
        self.assertEqual(saved["retry_at"],self.clock+3600)

    def test_retry_wait_blocks_new_jobs(self):
        db=Mock()
        db.__enter__=Mock(return_value=db);db.__exit__=Mock(return_value=False)
        db.execute.return_value.fetchone.return_value=[1]
        with patch("lab_store.connect_raw",return_value=db):
            with self.assertRaisesRegex(ValueError,"pending"):
                lab_store.queue_job("collect")
        self.assertIn("retry_wait",db.execute.call_args.args[0])

    def test_fresh_collection_after_invalid_market_uses_corrected_watchlist(self):
        self.c.fetch_ohlcv.side_effect=ccxt.BadSymbol("delisted")
        with self.assertRaises(ccxt.BadSymbol):
            lab_data.collect_history(self.job)
        failed=copy.deepcopy(self.saved)
        failed["status"]="failed"
        db=Mock()
        db.__enter__=Mock(return_value=db);db.__exit__=Mock(return_value=False)
        # No active jobs; owner removed the invalid ONE/USD market.
        db.execute.return_value.fetchone.side_effect=[None,[json.dumps(["TWO/USD"])]]
        with patch("lab_store.connect_raw",return_value=db):
            new_id=lab_store.queue_job("collect",resume=False)
        new=json.loads(db.execute.call_args.args[1][1])
        self.assertNotEqual(new_id,failed["id"])
        self.assertEqual(list(new["collection"]["markets"]),["TWO/USD"])
        self.c.fetch_ohlcv.reset_mock()
        self.c.fetch_ohlcv.side_effect=None
        self.c.fetch_ohlcv.return_value=[]
        result=lab_data.collect_history(new)
        self.assertEqual(result["markets"],["TWO/USD"])
        self.assertTrue(all(c.args[0]=="TWO/USD" for c in self.c.fetch_ohlcv.call_args_list))
        self.assertEqual(new["collection"]["markets"]["TWO/USD"]["cursor"],new["collection"]["end"])

    def test_panel_exposes_incomplete_coverage_and_retry_time(self):
        from streamlit.testing.v1 import AppTest
        source = '''
from lab_panel import _render_jobs
from unittest.mock import Mock
_render_jobs([dict(id="x",kind="collect",status="retry_wait",created_at=1,
retry_at=180000,error="Provider cooldown",collection=dict(start=0,end=180000,
markets={"ONE/USD":dict(cursor=90000,pages=[dict(bars=0,missing=300)],attempts=1)}))],Mock())
'''
        at=AppTest.from_string(source).run()
        self.assertFalse(at.exception)
        self.assertTrue(all(b.disabled for b in at.button))
        self.assertEqual(at.dataframe[1].value.iloc[0]["download"],"incomplete")
        self.assertEqual(at.dataframe[1].value.iloc[0]["unchecked bars"],300)
        self.assertIn("retry not before",at.dataframe[0].value.columns)


if __name__=="__main__":
    unittest.main()
