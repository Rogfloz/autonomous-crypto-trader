"""Offline collector/storage/supervisor regressions; never calls trading APIs."""
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from collector import Collector, CONFIG, load_config, single_instance
from engine import Engine
from market import Market, executable
from market_store import MarketStore, HEARTBEAT_TIMEOUT
from service import terminate


def snapshot(at=None):
    return dict(source="live", trade_ready=True, updated_at=at or time.time(),
                candles=pd.DataFrame([[100, 10, 12, 9, 11, 5], [160, 11, 13, 10, 12, 8]],
                                     columns=["time", "open", "high", "low", "close", "volume"]),
                ticker={"last": 12}, book={"bids": [[11, 1]], "asks": [[12, 1]]}, error="")


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.store = MarketStore(self.path / "market.sqlite3")
        self.config = dict(symbols=["BTC/USD", "ETH/USD"], timeframe="1m",
                           interval_seconds=15, retention_bars=400)
        self.market = Mock()
        self.market.snapshot.return_value = snapshot()

    def test_configuration_is_bounded(self):
        self.assertEqual(load_config(CONFIG)["timeframe"], "1m")
        for field, value in (("symbols", []), ("symbols", ["BTC/USD"] * 11),
                             ("symbols", ["BTC/USDT"]), ("symbols", ["BTC/USD"] * 2),
                             ("interval_seconds", 0), ("interval_seconds", float("nan")),
                             ("retention_bars", 50000), ("retention_bars", 400.5),
                             ("timeframe", "4h")):
            config = dict(self.config, **{field: value})
            file = self.path / "config.json"
            file.write_text(json.dumps(config))
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                load_config(file)

    def test_persistence_retention_upsert_and_restart(self):
        snap = snapshot()
        self.store.save("BTC/USD", "1m", snap, 1)
        self.store.save("BTC/USD", "1m", snap, 1)
        reopened = MarketStore(self.store.path)
        self.assertEqual(reopened.candles("BTC/USD", "1m"), [[160, 11, 13, 10, 12, 8]])
        collector = Collector(self.config, reopened, self.market)
        self.market.seed_history.assert_any_call("BTC/USD", "1m", [[160, 11, 13, 10, 12, 8]])
        collector.poll("BTC/USD")
        self.assertEqual(reopened.health()["markets"]["BTC/USD"]["failures"], 0)
        reopened.configure(["ETH/USD"], "1m")
        self.assertIsNone(reopened.snapshot("BTC/USD", "1m"))
        self.assertEqual(reopened.candles("BTC/USD", "1m"), [])

    def test_failure_backoff_recovers_without_overwriting_last_good(self):
        collector = Collector(self.config, self.store, self.market)
        collector.poll("BTC/USD")
        before = self.store.snapshot("BTC/USD", "1m")["updated_at"]
        self.market.snapshot.return_value = dict(source="stale", error="network")
        with patch("collector.random.uniform", return_value=0):
            collector.poll("BTC/USD")
        status = self.store.health()["markets"]["BTC/USD"]
        self.assertEqual(status["failures"], 1)
        self.assertGreater(status["next_attempt"], time.time() + 29)
        self.assertEqual(self.store.snapshot("BTC/USD", "1m")["updated_at"], before)
        self.assertFalse(executable(self.store.snapshot("BTC/USD", "1m")))
        self.market.reconnect.assert_called_once_with("coinbase")
        self.market.snapshot.return_value = snapshot()
        collector.poll("ETH/USD")  # One failed symbol does not stop another.
        collector.poll("BTC/USD")
        self.assertEqual(self.store.health()["state"], "collecting")
        self.assertTrue(executable(self.store.snapshot("BTC/USD", "1m")))

    def test_stale_on_heartbeat_expiry_or_old_quote(self):
        collector = Collector(self.config, self.store, self.market)
        collector.poll("BTC/USD")
        with patch("time.time", return_value=time.time() + HEARTBEAT_TIMEOUT + 1):
            self.assertEqual(self.store.health()["state"], "offline")
            self.assertFalse(executable(self.store.snapshot("BTC/USD", "1m")))
        self.store.save("BTC/USD", "1m", snapshot(time.time() - 31), 400)
        self.assertEqual(self.store.snapshot("BTC/USD", "1m")["source"], "stale")

    def test_engine_uses_persisted_watchlist_without_request(self):
        collector = Collector(self.config, self.store, self.market)
        collector.poll("BTC/USD")
        engine = Engine.__new__(Engine)
        engine.market_store, engine.market, engine.marks = self.store, Mock(), {}
        engine.market.snapshot.return_value = snapshot()
        self.assertEqual(engine.snapshot("coinbase", "BTC/USD", "1m")["ticker"]["last"], 12)
        engine.market.snapshot.assert_not_called()
        engine.snapshot("coinbase", "SOL/USD", "15m")
        engine.market.snapshot.assert_called_once_with("coinbase", "SOL/USD", "15m")

    def test_seed_history_converts_seconds_to_milliseconds(self):
        market = Market()
        market.seed_history("BTC/USD", "1m", [[160, 11, 13, 10, 12, 8]])
        self.assertIn(160000, market.history[("BTC/USD", "1m")]["rows"])

    def direct_engine(self):
        engine = Engine.__new__(Engine)
        engine.market_store, engine.market, engine.marks = self.store, Mock(), {}
        engine.lock, engine.enabled = threading.RLock(), False
        engine.watch_status = {}
        engine.ledger = Mock()
        engine.ledger.positions.return_value = [
            dict(id=1, exchange="coinbase", symbol="BTC/USD", stop_loss=13, take_profit=15)]
        return engine

    def test_direct_dashboard_and_protective_exit_recover_after_collector_stops(self):
        collector = Collector(self.config, self.store, self.market)
        collector.poll("BTC/USD")
        for state, heartbeat in (("stopped", time.time()), ("collecting", time.time() - 181)):
            with self.subTest(state=state):
                self.store.write_health(dict(state=state, heartbeat=heartbeat, markets={}))
                self.assertFalse(executable(self.store.snapshot("BTC/USD", "1m")))
                engine = self.direct_engine()
                engine.market.snapshot.return_value = snapshot()
                self.assertTrue(executable(engine.snapshot("coinbase", "BTC/USD", "1m")))
                engine.market.snapshot.assert_called_once_with("coinbase", "BTC/USD", "1m")
                # One protective-exit cycle, without starting a browser or background thread.
                with patch("engine.time.sleep", side_effect=StopIteration), self.assertRaises(StopIteration):
                    engine.run()
                engine.ledger.close.assert_called_once_with(1, 12, "Stop loss")

    def test_offline_collector_with_failed_live_request_keeps_stale_gate(self):
        collector = Collector(self.config, self.store, self.market)
        collector.poll("BTC/USD")
        collector.report("stopped")
        for failure in ("unavailable", "exception"):
            with self.subTest(failure=failure):
                engine = self.direct_engine()
                if failure == "exception":
                    engine.market.snapshot.side_effect = ConnectionError("Exchange unavailable")
                else:
                    engine.market.snapshot.return_value = dict(source="unavailable", trade_ready=False)
                snap = engine.snapshot("coinbase", "BTC/USD", "1m")
                self.assertEqual(snap["ticker"]["last"], 12)
                self.assertEqual(snap["source"], "stale")
                self.assertFalse(executable(snap))
                with patch("engine.time.sleep", side_effect=StopIteration), self.assertRaises(StopIteration):
                    engine.run()
                engine.ledger.close.assert_not_called()

    def test_duplicate_process_lock_and_release(self):
        lock = self.path / "collector.lock"
        with single_instance(lock):
            result = subprocess.run(
                [sys.executable, "-c", "from collector import single_instance; import sys\n"
                 "with single_instance(sys.argv[1]): pass", str(lock)],
                cwd=Path(__file__).parent, capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Another instance", result.stderr)
        with single_instance(lock):
            pass

    def test_supervisor_terminates_children(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(100)"])
        terminate(child)
        self.assertIsNotNone(child.poll())


if __name__ == "__main__":
    unittest.main()
