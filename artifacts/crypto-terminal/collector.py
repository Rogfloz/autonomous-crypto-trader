"""Public Coinbase REST collector. No signals, credentials, or execution imports."""
import argparse
import fcntl
import json
import logging
import math
import random
import re
import signal
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from market import Market
from market_store import DATA, MarketStore

CONFIG = Path(__file__).with_name("collector.json")
LOG = logging.getLogger("collector")


def load_config(path=CONFIG):
    config = json.loads(Path(path).read_text())
    symbols = config.get("symbols")
    if (not isinstance(symbols, list) or not 1 <= len(symbols) <= 10
            or any(not isinstance(s, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*/USD", s)
                   for s in symbols) or len(set(symbols)) != len(symbols)):
        raise ValueError("Watchlist must contain 1–10 unique Coinbase USD spot symbols")
    if config.get("timeframe") not in ("1m", "5m", "15m", "1h", "6h", "1d"):
        raise ValueError("Unsupported Coinbase collector timeframe")
    for field, low, high in (("interval_seconds", 10, 300), ("retention_bars", 400, 10000)):
        value = config.get(field)
        if (type(value) not in (int, float) or not math.isfinite(value)
                or not low <= value <= high or (field == "retention_bars" and type(value) is not int)):
            raise ValueError(f"{field} must be between {low} and {high}")
    return config


@contextmanager
def single_instance(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another instance is already running") from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class Collector:
    def __init__(self, config, store=None, market=None):
        self.config = config
        self.store = store or MarketStore()
        self.market = market or Market()
        self.stop = threading.Event()
        self.states = {s: {"failures": 0, "next_attempt": 0, "last_success": None, "error": ""}
                       for s in config["symbols"]}
        self.store.configure(config["symbols"], config["timeframe"])
        # Restore real candles so quiet-market backfill survives process restarts.
        for symbol in config["symbols"]:
            rows = self.store.candles(symbol, config["timeframe"])
            self.market.seed_history(symbol, config["timeframe"], rows)

    def report(self, state=None):
        status = state or ("degraded" if any(s["error"] for s in self.states.values())
                           else "collecting" if all(s["last_success"] for s in self.states.values())
                           else "starting")
        self.store.write_health(dict(state=status, heartbeat=time.time(), markets=self.states,
                                     timeframe=self.config["timeframe"],
                                     interval_seconds=self.config["interval_seconds"]))

    def poll(self, symbol):
        state = self.states[symbol]
        self.report()
        try:
            snap = self.market.snapshot("coinbase", symbol, self.config["timeframe"])
            if snap["source"] != "live":
                raise ConnectionError(snap.get("error", "Public feed unavailable"))
            self.store.save(symbol, self.config["timeframe"], snap, self.config["retention_bars"])
        except Exception as exc:
            state["failures"] += 1
            delay = min(300, self.config["interval_seconds"] * 2 ** min(state["failures"], 5))
            state.update(error=f"{type(exc).__name__}: public collection failed; retry scheduled",
                         next_attempt=time.time() + delay + random.uniform(0, delay * .1))
            self.market.reconnect("coinbase")
            LOG.warning("%s %s", symbol, state["error"])
        else:
            state.update(failures=0, error="", last_success=snap["updated_at"],
                         next_attempt=time.time() + self.config["interval_seconds"])
            LOG.info("%s persisted real data", symbol)
        self.report()

    def run(self):
        self.report()
        try:
            while not self.stop.is_set():
                for symbol, state in self.states.items():
                    if self.stop.is_set():
                        break
                    if time.time() >= state["next_attempt"]:
                        self.poll(symbol)
                self.report()
                self.stop.wait(1)
        finally:
            self.report("stopped")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--health", action="store_true", help="Report health and exit nonzero if degraded/offline")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if args.health:
        status = MarketStore().health()
        print(json.dumps(status, indent=2))
        return 0 if status["state"] == "collecting" else 1
    config = load_config(args.config)
    with single_instance(DATA / "collector.lock"):
        collector = Collector(config)
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: collector.stop.set())
        collector.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
