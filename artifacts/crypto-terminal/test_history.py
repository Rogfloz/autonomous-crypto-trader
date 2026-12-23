"""Deterministic history tests: no exchange requests, credentials or AI calls."""
import unittest
import tempfile
import threading
from pathlib import Path
from unittest.mock import Mock, patch

import ccxt
import pandas as pd

from market import Market, HISTORY_BATCH, HISTORY_PAGE, indicators, executable
from signals import generate
from engine import Engine
from ledger import Ledger


NOW = 1_780_000_200  # Aligned to one minute.
STEP = 60_000
END = NOW * 1000


def bar(timestamp, close=10):
    return [timestamp, 10, 12, 9, close, 100]


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.clock = patch("time.time", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.market = Market()
        self.client = Mock()
        self.client.markets = {"QUIET/USD": {"info": {}}}
        self.market.clients["coinbase"] = self.client
        self.rows = []
        self.calls = []

        def fetch(symbol, timeframe, since, limit, params):
            self.calls.append((since, params["until"]))
            self.assertEqual(limit, HISTORY_PAGE)
            self.assertLessEqual(params["until"] - since, HISTORY_PAGE * STEP)
            return [r for r in self.rows if since <= r[0] <= params["until"]]
        self.client.fetch_ohlcv.side_effect = fetch

    def load(self):
        return self.market.coinbase_history("QUIET/USD", "1m")

    def test_sparse_history_gets_ema_without_inventing_gaps(self):
        self.rows = [bar(END - i * 3 * STEP) for i in range(500)]
        rows, notice = self.load()
        self.assertEqual(notice, "")
        self.assertGreater(len(self.calls), 1)
        self.assertLessEqual(len(self.calls), HISTORY_BATCH + 1)
        self.assertEqual(len(rows), len({r[0] for r in rows}))
        self.assertTrue(all(r in self.rows for r in rows))
        df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
        self.assertFalse(pd.isna(indicators(df).iloc[-2].ema200))
        count = len(self.calls)
        self.load()
        self.assertEqual(len(self.calls), count + 1)  # Only refresh latest window.

    def test_listing_date_stops_search(self):
        listed = END - 45 * STEP
        self.client.markets["QUIET/USD"]["info"]["new_at"] = pd.Timestamp(listed, unit="ms", tz="UTC").isoformat()
        self.rows = [bar(END - i * STEP) for i in range(46)]
        rows, notice = self.load()
        self.assertEqual(len(rows), 46)
        self.assertIn("45/200", notice)  # Current bar doesn't count.
        self.assertIn("listing date", notice)
        self.assertTrue(all(start >= listed for start, _ in self.calls))
        self.assertEqual(len(self.calls), 1)

    def test_empty_window_does_not_imply_listing_date(self):
        self.rows = [bar(END - i * STEP) for i in range(610, 850)]
        rows, notice = self.load()
        self.assertGreaterEqual(len(rows), 200)
        self.assertEqual(notice, "")
        self.assertGreaterEqual(len(self.calls), 3)

    def test_empty_history_is_bounded_and_cooldown_cached(self):
        rows, notice = self.load()
        self.assertEqual(rows, [])
        self.assertIn("loading", notice)
        self.assertEqual(len(self.calls), HISTORY_BATCH + 1)
        self.load()
        self.assertEqual(len(self.calls), HISTORY_BATCH + 2)
        for i in range(1, 8):
            with patch("time.time", return_value=NOW + i * 61):
                rows, notice = self.load()
        self.assertIn("search limit", notice)
        # Search covers no more than 20 windows regardless of repeated refresh.
        self.assertTrue(all(start >= END - 20 * 300 * STEP for start, _ in self.calls))
        previous = len(self.calls)
        with patch("time.time", return_value=NOW + 1000):
            self.load()
        self.assertEqual(len(self.calls), previous + 1)

    def test_backfill_error_preserves_rows_and_retries_same_window(self):
        self.client.fetch_ohlcv.side_effect = [[bar(END - STEP)], TimeoutError()]
        rows, notice = self.load()
        self.assertEqual(len(rows), 1)
        self.assertIn("temporarily unavailable", notice)
        state = self.market.history[("QUIET/USD", "1m")]
        cursor = state["cursor"]
        self.assertEqual(cursor, END - 299 * STEP)
        self.client.fetch_ohlcv.side_effect = [[bar(END - STEP)], []]
        with patch("time.time", return_value=NOW + 61):
            self.load()
        second_call = self.client.fetch_ohlcv.call_args_list[3]
        self.assertEqual(second_call.kwargs["params"]["until"], cursor - 1)

    def test_rate_limit_has_exchange_wide_cooldown(self):
        self.client.fetch_ohlcv.side_effect = [[bar(END - STEP)], ccxt.RateLimitExceeded()]
        rows, notice = self.load()
        self.assertEqual(len(rows), 1)
        self.assertIn("RateLimitExceeded", notice)
        count = self.client.fetch_ohlcv.call_count
        with self.assertRaises(ccxt.RateLimitExceeded):
            self.market.coinbase_history("OTHER/USD", "1m")
        self.assertEqual(count, self.client.fetch_ohlcv.call_count)

    def test_duplicate_timestamp_refreshes_value_and_sorts(self):
        self.rows = [bar(END - i * STEP) for i in range(230)]
        self.rows += [bar(END, 11)]
        rows, _ = self.load()
        self.assertEqual(len(rows), 230)
        self.assertEqual(rows[-1][4], 11)
        self.assertEqual([r[0] for r in rows], sorted({r[0] for r in rows}))

    def test_signals_count_only_closed_bars_before_ai(self):
        df = pd.DataFrame([bar(END - i * STEP) for i in reversed(range(200))],
                          columns=["time", "open", "high", "low", "close", "volume"])
        df["time"] /= 1000
        snap = dict(candles=indicators(df), source="live", trade_ready=True, updated_at=NOW)
        with patch("signals.OpenAI") as ai:
            with self.assertRaisesRegex(ValueError, "199/200"):
                generate(snap, "1m")
            ai.assert_not_called()
        snap["trade_ready"] = False
        self.assertFalse(executable(snap))

    def test_sufficient_history_does_not_override_trade_gate(self):
        self.rows = [bar(END - i * STEP) for i in range(240)]
        rows, _ = self.load()
        df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
        df["time"] /= 1000
        snap = dict(candles=indicators(df), source="live", trade_ready=False, updated_at=NOW)
        with patch("signals.OpenAI") as ai:
            with self.assertRaisesRegex(ValueError, "fresh live"):
                generate(snap, "1m")
            ai.assert_not_called()

    def test_empty_indicator_frame_and_signal_error(self):
        df = indicators(pd.DataFrame(columns=["time", "open", "high", "low", "close", "volume"]))
        with self.assertRaisesRegex(ValueError, "0/200"):
            generate(dict(candles=df), "1m")

    def make_engine(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        database = patch("ledger.DB", Path(temporary.name) / "test.sqlite3")
        database.start()
        self.addCleanup(database.stop)
        engine = Engine.__new__(Engine)  # No background worker or live orders.
        engine.lock = threading.RLock()
        engine.ledger = Ledger()
        engine.enabled = False
        return engine

    def test_engine_can_analyze_same_bar_after_backfill(self):
        engine = self.make_engine()
        self.rows = [bar(END - i * 10 * STEP, 10 + i / 1000) for i in range(1, 501)]
        latest_bar = self.rows[0][0] // 1000

        def snapshot(*args):
            rows, notice = self.load()
            df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
            df["time"] /= 1000
            return dict(candles=indicators(df), history_notice=notice, source="live",
                        trade_ready=True, updated_at=NOW, ticker={"last":10})
        engine.snapshot = snapshot
        decision = dict(action="HOLD", confidence_score=50, stop_loss=9, take_profit=11,
                        reasoning="Test only; no provider or orders.")
        with patch("engine.generate", return_value=(decision, latest_bar)) as ai:
            with self.assertRaisesRegex(ValueError, "Insufficient real history"):
                engine.analyze("coinbase", "QUIET/USD", "1m")
            with engine.ledger.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM signals").fetchone()[0], 0)
            ai.assert_not_called()
            # Permit the next backfill batch without advancing the closed bar.
            self.market.history[("QUIET/USD", "1m")]["retry_at"] = 0
            result = engine.analyze("coinbase", "QUIET/USD", "1m")
            self.assertEqual(result["bar"], latest_bar)
            ai.assert_called_once()
            engine.analyze("coinbase", "QUIET/USD", "1m")
            ai.assert_called_once()  # Successful claims still deduplicate.

    def test_engine_empty_or_unready_indicators_do_not_claim(self):
        engine = self.make_engine()
        for length in (0, 220):
            rows = [bar(END - i * STEP) for i in reversed(range(1, length + 1))]
            df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
            df["time"] /= 1000
            df = indicators(df)
            if length:
                df.loc[df.index[-1], "ema200"] = float("nan")
            engine.snapshot = Mock(return_value=dict(candles=df, source="live",
                                                    trade_ready=True, updated_at=NOW))
            with self.assertRaisesRegex(ValueError, "history|indicators"):
                engine.analyze("coinbase", "QUIET/USD", "1m")
            with engine.ledger.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM signals").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
