"""Real isolated processes, temporary budgets/ledgers, no HTTP or owner data."""
import multiprocessing as mp
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import ccxt
import provider_budget as budget


def contender(path, priority, count, output, start, paper=None):
    budget.PATH=Path(path)
    start.wait()
    for _ in range(count):
        began=time.monotonic()
        try:
            granted_at=budget.acquire(priority)
            output.put((priority,"ok",granted_at,time.monotonic()-began))
            if paper:
                import ledger
                ledger.DB=Path(paper)
                ledger.Ledger().close(1,110,"Protective paper exit")
        except (budget.RequestBudgetBusy,ccxt.RateLimitExceeded) as exc:
            output.put((priority,type(exc).__name__,time.time(),time.monotonic()-began))


def cooldown(path):
    budget.PATH=Path(path)
    budget.defer(60)


class ProcessBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"budget.sqlite"
        self.patch=patch.object(budget,"PATH",self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.ctx=mp.get_context("spawn")
        self.output=self.ctx.Queue()
        self.start=self.ctx.Event()
        self.children=[]
        self.addCleanup(self.stop)
        with budget.database():pass

    def stop(self):
        for p in self.children:
            if p.is_alive():p.terminate()
            p.join(5)

    def launch(self,priority,count=1,paper=None):
        p=self.ctx.Process(target=contender,args=(str(self.path),priority,count,self.output,self.start,paper))
        p.start()
        self.children.append(p)
        return p

    def wait_queued(self,n):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            with budget.database() as db:
                if db.execute("SELECT count(*) FROM waiters").fetchone()[0]>=n:return
            time.sleep(.02)
        self.fail("Contenders did not join shared queue")

    def test_priority_fairness_spacing_and_bounded_waits(self):
        # Hold the first slot until both classes have queued, then release it.
        with budget.database() as db:
            db.execute("UPDATE budget SET next_at=?",(time.time()+20,))
        for _ in range(3):self.launch("protective",3)
        self.launch("background",3)
        self.start.set()
        self.wait_queued(4)
        with budget.database() as db:db.execute("UPDATE budget SET next_at=0")
        rows=[self.output.get(timeout=12) for _ in range(12)]
        successes=sorted((r for r in rows if r[1]=="ok"),key=lambda r:r[2])
        self.assertEqual(len(successes),12,rows)
        self.assertEqual([r[0] for r in successes[:4]],["protective"]*3+["background"])
        self.assertTrue(all(b[2]-a[2]>=budget.SPACING-.015 for a,b in zip(successes,successes[1:])))
        self.assertTrue(all(r[3]<budget.MAX_WAIT+.3 for r in rows))

    def test_timeout_and_dead_waiter_recovery(self):
        with budget.database() as db:db.execute("UPDATE budget SET next_at=?",(time.time()+60,))
        p=self.launch("protective")
        self.start.set()
        self.wait_queued(1)
        p.terminate();p.join(5)
        self.launch("background")
        row=self.output.get(timeout=10)
        self.assertEqual(row[1],"RequestBudgetBusy")
        self.assertLess(row[3],budget.MAX_WAIT+.3)
        with budget.database() as db:db.execute("UPDATE budget SET next_at=0")
        budget.acquire()
        with budget.database() as db:self.assertEqual(db.execute("SELECT count(*) FROM waiters").fetchone()[0],0)

    def test_cross_process_cooldown_blocks_both_priorities(self):
        p=self.ctx.Process(target=cooldown,args=(str(self.path),))
        p.start();p.join(10)
        self.assertEqual(p.exitcode,0)
        for priority in ("background","protective"):self.launch(priority)
        self.start.set()
        rows=[self.output.get(timeout=10) for _ in range(2)]
        self.assertTrue(all(r[1]=="RateLimitExceeded" and r[3]<1 for r in rows),rows)

    def test_competing_protective_quotes_do_not_duplicate_paper_fills(self):
        import ledger
        paper=Path(self.tmp.name)/"paper.sqlite"
        with patch.object(ledger,"DB",paper):
            book=ledger.Ledger()
            book.buy("coinbase","BTC/USD",100,dict(action="BUY",confidence_score=90,
                     stop_loss=99,take_profit=103,reasoning="Isolated test"))
            for _ in range(3):self.launch("protective",paper=str(paper))
            self.start.set()
            rows=[self.output.get(timeout=12) for _ in range(3)]
            for p in self.children:
                p.join(10)
                self.assertEqual(p.exitcode,0)
            self.assertTrue(all(r[1]=="ok" for r in rows))
            account=book.account({})
            self.assertEqual(len(account["trades"]),1)
            self.assertEqual(account["positions"],[])
            cash=account["cash"]
            book.close(1,110,"Repeated exit")
            self.assertEqual(book.account({})["cash"],cash)

    def test_transport_priority_is_scoped_and_429_is_shared(self):
        fake=Mock()
        fake.last_response_headers={"Retry-After":"30"}
        with patch.object(budget.ccxt,"coinbase",return_value=fake),patch.object(budget,"acquire") as acquire:
            client=budget.public_coinbase(priority="background")
            client.fetch("https://example.test")
            with budget.request_priority("protective"):client.fetch("https://example.test")
            client.fetch("https://example.test")
            self.assertEqual([c.args[0] for c in acquire.call_args_list],["background","protective","background"])
            # The saved transport mock raises; the wrapper must publish Retry-After.
            fake_fetch=Mock(side_effect=ccxt.RateLimitExceeded("429"))
        fake=Mock(fetch=fake_fetch,last_response_headers={"Retry-After":"30"})
        with patch.object(budget.ccxt,"coinbase",return_value=fake):
            client=budget.public_coinbase()
            with self.assertRaises(ccxt.RateLimitExceeded):client.fetch("https://example.test")
        self.assertGreater(budget.cooldown_until(),time.time()+29)

    def test_running_delayed_collector_schedules_protective_refresh(self):
        from engine import Engine
        from market import executable
        engine=Engine.__new__(Engine)
        engine.marks={}
        engine.market_store=Mock()
        engine.market_store.health.return_value={"state":"collecting"}
        stale=dict(source="stale",trade_ready=False,updated_at=time.time()-45,
                   ticker={"last":100},book={"bids":[],"asks":[]})
        engine.market_store.snapshot.return_value=stale
        engine.market=Mock()
        transport=Mock()
        with patch.object(budget.ccxt,"coinbase",return_value=transport):
            client=budget.public_coinbase()
        fresh=dict(stale,source="live",trade_ready=True,updated_at=time.time(),
                   book={"bids":[[100,1]],"asks":[[101,1]]})
        def refresh(*args):
            client.fetch("https://example.test/quote")
            return fresh
        engine.market.snapshot.side_effect=refresh
        with patch.object(budget,"acquire") as acquire:
            # Chart consumers keep using collection; only protective calls refresh.
            self.assertIs(engine.snapshot("coinbase","BTC/USD","1m"),stale)
            acquire.assert_not_called()
            with budget.request_priority("protective"):
                result=engine.snapshot("coinbase","BTC/USD","1m")
            acquire.assert_called_once_with("protective")
            self.assertTrue(executable(result))
            # A failed refresh cannot turn the stored stale quote into a fill.
            engine.market.snapshot.side_effect=budget.RequestBudgetBusy("busy")
            with budget.request_priority("protective"):
                self.assertFalse(executable(engine.snapshot("coinbase","BTC/USD","1m")))


if __name__=="__main__":unittest.main()
