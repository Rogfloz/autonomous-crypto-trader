import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import ledger
from ledger import Ledger
from watch_selection import set_follow,sync_candidates

class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patch=patch.object(ledger,"DB",Path(self.temp.name)/"test.sqlite")
        self.patch.start();self.db=Ledger()
        self.db.set_setting("pilot_watchlist",["OLD/USD"])
        self.db.set_setting("bot_enabled",False)
    def tearDown(self):
        self.patch.stop();self.temp.cleanup()
    def test_follow_filters_caps_and_preserves_manual_and_pause(self):
        set_follow(self.db,True)
        rows=[dict(symbol=f"C{i}/USD",checked_at=995) for i in range(25)]
        universe=[r["symbol"] for r in rows]
        rows.insert(0,dict(symbol="STALE/USD",checked_at=500))
        rows.insert(0,dict(symbol="UNSUPPORTED/USD",checked_at=995))
        result=sync_candidates(self.db,rows,universe+["STALE/USD"],1000)
        self.assertEqual(result,universe[:20])
        self.assertFalse(self.db.setting("bot_enabled"))
        self.assertEqual(self.db.setting("manual_watchlist"),["OLD/USD"])
        set_follow(self.db,True) # repeated enable must not overwrite backup
        set_follow(self.db,False)
        self.assertEqual(self.db.setting("pilot_watchlist"),["OLD/USD"])
        sync_candidates(self.db,rows,universe,1000)
        self.assertEqual(self.db.setting("pilot_watchlist"),["OLD/USD"])
    def test_stale_candidates_stop_new_selection_without_ledger_changes(self):
        set_follow(self.db,True)
        rows=[dict(symbol="A/USD",checked_at=995)]*2
        self.assertEqual(sync_candidates(self.db,rows,["A/USD"],1000),["A/USD"])
        self.assertEqual(sync_candidates(self.db,rows,["A/USD"],1400),[])
        self.assertEqual(self.db.positions(),[])

if __name__=="__main__":unittest.main()
