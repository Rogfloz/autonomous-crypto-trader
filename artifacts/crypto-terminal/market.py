"""Public CCXT market data. Runtime snapshots never substitute synthetic prices."""
import time
import threading
import hashlib
import ccxt
from provider_budget import public_coinbase,RequestBudgetBusy
import numpy as np
import pandas as pd
import pandas_ta as ta
from catalog import OFFLINE_COINS, sort_symbols, supported_symbols, quote_for

PERIODS = {"1m":60,"5m":300,"15m":900,"1h":3600,"4h":14400,"6h":21600,"1d":86400}
HISTORY_TARGET = 200
HISTORY_PAGE = 300
HISTORY_BATCH = 4
HISTORY_WINDOWS = 20
HISTORY_RETRY = 60


def history_notice(count, reason=""):
    if count >= HISTORY_TARGET:
        return ""
    return (f"Insufficient real history: {count}/{HISTORY_TARGET} closed bars for EMA 200 / AI analysis. "
            f"{reason} Quiet markets can have gaps; missing candles are never invented.").strip()

def executable(snapshot):
    """A connected feed alone is never permission to trade an old price."""
    return (snapshot.get("source") == "live" and snapshot.get("trade_ready") is True
            and time.time()-snapshot.get("updated_at",0) < 30)

def indicators(df):
    df = df.copy()
    if df.empty:
        for column in ("ema20", "ema50", "ema200", "rsi", "macd", "macd_signal", "bb_lower", "bb_upper"):
            df[column] = pd.Series(dtype=float)
        return df
    for n in (20,50,200):
        df[f"ema{n}"] = ta.ema(df.close, length=n)
    df["rsi"] = ta.rsi(df.close, length=14)
    macd = ta.macd(df.close, fast=12, slow=26, signal=9)
    df["macd"] = macd.iloc[:,0] if macd is not None else np.nan
    df["macd_signal"] = macd.iloc[:,2] if macd is not None else np.nan
    bands = ta.bbands(df.close, length=20, std=2)
    df["bb_lower"] = bands.iloc[:,0] if bands is not None else np.nan
    df["bb_upper"] = bands.iloc[:,2] if bands is not None else np.nan
    return df

class Market:
    def __init__(self):
        self.cache = {}
        self.last_real = {}
        self.catalogs = {}
        self.verified_catalogs = {}
        self.day_stats = {}
        self.history = {}
        self.history_backoff = {}
        self.lock = threading.RLock()
        self.clients = {name:getattr(ccxt,name)({"enableRateLimit":True,"timeout":10000,"options":{"defaultType":"spot"}}) for name in ("coinbase","binance","bybit")}
        self.clients["coinbase"]=public_coinbase({"options":{"defaultType":"spot"}},priority="background")

    def timeframes(self, exchange):
        return [tf for tf in PERIODS if tf in self.clients[exchange].timeframes]

    def reconnect(self, exchange):
        """Recreate only public transport, retaining bounded real candle history."""
        with self.lock:
            self.clients[exchange] = getattr(ccxt, exchange)(
                {"enableRateLimit": True, "timeout": 10000, "options": {"defaultType": "spot"}})
            if exchange=="coinbase":
                self.clients[exchange]=public_coinbase({"options":{"defaultType":"spot"}},priority="background")
            self.catalogs.pop(exchange, None)
            self.cache = {k: v for k, v in self.cache.items() if k[0] != exchange}

    def seed_history(self, symbol, timeframe, rows):
        if not rows:
            return
        step = PERIODS[timeframe] * 1000
        end = int(time.time() * 1000) // step * step
        converted = {int(row[0] * 1000): [int(row[0] * 1000), *row[1:]] for row in rows[-400:]}
        self.history[(symbol, timeframe)] = dict(
            rows=converted, cursor=min(converted), retry_at=0, reason="",
            floor=max(0, end - min(HISTORY_WINDOWS * HISTORY_PAGE * step, 5 * 366 * 86400 * 1000)))

    def coinbase_history(self, symbol, timeframe):
        """Bounded real-candle backfill; caller holds lock and CCXT throttles requests.

        Empty windows are not proof of listing age. Only explicit exchange listing
        metadata stops the search early; otherwise report the finite search bound.
        """
        client = self.clients["coinbase"]
        now = time.time()
        if now < self.history_backoff.get("coinbase", 0):
            raise ccxt.RateLimitExceeded("Coinbase history requests cooling down")
        step = PERIODS[timeframe] * 1000
        end = int(now * 1000) // step * step
        latest_start = end - (HISTORY_PAGE - 1) * step
        key = (symbol, timeframe)
        state = self.history.setdefault(key, dict(rows={}, cursor=latest_start, retry_at=0,
                                                 reason="", floor=max(0, end - min(
                                                     HISTORY_WINDOWS * HISTORY_PAGE * step,
                                                     5 * 366 * 86400 * 1000))))
        market = getattr(client, "markets", {})
        info = market.get(symbol, {}).get("info", {}) if isinstance(market, dict) else {}
        listed = None
        for field in ("new_at", "listed_at", "listing_time"):
            value = info.get(field)
            if isinstance(value, str) and value:
                try:
                    listed = int(pd.Timestamp(value).timestamp() * 1000)
                    if listed > end:
                        listed = None
                        continue
                    break
                except (ValueError, TypeError, OverflowError):
                    pass
        floor = max(state["floor"], listed or 0)

        def fetch(start, until):
            try:
                rows = client.fetch_ohlcv(symbol, timeframe, since=int(start),
                                          limit=HISTORY_PAGE, params={"until": int(until)})
            except ccxt.RateLimitExceeded:
                self.history_backoff["coinbase"] = time.time() + HISTORY_RETRY
                raise
            for row in rows:
                if start <= row[0] <= until and row[0] >= floor:
                    state["rows"][int(row[0])] = row

        # Refresh the live window even when historical backfill is complete.
        fetch(max(latest_start, floor), end + step - 1)

        def closed_count():
            return sum(t + step <= now * 1000 for t in state["rows"])

        if closed_count() < HISTORY_TARGET and now >= state["retry_at"]:
            state["reason"] = ""
            for _ in range(HISTORY_BATCH):
                cursor = state["cursor"]
                if cursor <= floor or closed_count() >= HISTORY_TARGET:
                    break
                start = max(floor, cursor - HISTORY_PAGE * step)
                try:
                    fetch(start, cursor - 1)
                except Exception as exc:
                    state["reason"] = f"Older history temporarily unavailable ({type(exc).__name__}); retrying after a cooldown."
                    break  # Keep the cursor so a failed window is retried, not skipped.
                state["cursor"] = start
            state["retry_at"] = now + HISTORY_RETRY
        if closed_count() < HISTORY_TARGET and not state["reason"]:
            if state["cursor"] <= floor:
                state["reason"] = ("Reached the exchange-reported listing date; this listing has too few real bars."
                                   if listed is not None and listed >= state["floor"] else
                                   "Reached the bounded historical search limit; older history may exist.")
            else:
                state["reason"] = "Older history is loading in bounded batches, at most once per minute."
        # Bound memory per market, deduplicate by timestamp, never forward-fill gaps.
        state["rows"] = dict(sorted(state["rows"].items())[-400:])
        return list(state["rows"].values()), history_notice(closed_count(), state["reason"])

    def catalog(self, exchange):
        if exchange not in self.clients:
            raise ValueError("Unsupported exchange")
        with self.lock:
            old = self.catalogs.get(exchange)
            if old and time.time() < old["retry_at"]:
                return old
            now = time.time()
            try:
                markets = self.clients[exchange].load_markets(reload=True)
                quote = quote_for(exchange)
                symbols = supported_symbols(markets, quote)
                if not symbols:
                    raise ValueError("No active spot markets")
                self.verified_catalogs[exchange] = symbols
                result = dict(symbols=symbols,source="live",retry_at=now+3600,
                              message=f"Active {quote} spot pairs eligible for market orders. Type a ticker or coin name to search.")
            except Exception as exc:
                cached = self.verified_catalogs.get(exchange)
                result = dict(symbols=cached or sort_symbols(f"{coin}/{quote_for(exchange)}" for coin in OFFLINE_COINS if coin != quote_for(exchange)),
                              source="cached" if cached else "offline",retry_at=now+(15 if isinstance(exc,RequestBudgetBusy) else 60),
                              error_type=type(exc).__name__,
                              message=("Exchange unavailable. Showing the last verified pair list; trading is blocked."
                                       if cached else "Exchange unavailable. Offline pair names only—not verified listings. No synthetic prices are displayed; trading is blocked."))
            self.catalogs[exchange] = result
            return result

    def snapshot(self, exchange, symbol, timeframe):
        if exchange not in self.clients or timeframe not in self.timeframes(exchange):
            raise ValueError("Unsupported market")
        catalog = self.catalog(exchange)
        if catalog["source"]=="live" and symbol not in catalog["symbols"]:
            raise ValueError("Pair is not an active supported spot market on the selected exchange")
        key = (exchange,symbol,timeframe)
        with self.lock:
            old = self.cache.get(key)
            if old and not (old.get("catalog_unavailable") and catalog["source"]=="live") and (time.time()<old.get("retry_at",0) or time.time()-old.get("checked_at",old["updated_at"]) < 15):
                return old
            stage = "market discovery"
            try:
                if catalog["source"] != "live":
                    raise ValueError("Exchange market list could not be verified")
                client = self.clients[exchange]
                stage = "candles"
                history_message = ""
                if exchange == "coinbase":
                    bars, history_message = self.coinbase_history(symbol, timeframe)
                else:
                    bars = client.fetch_ohlcv(symbol,timeframe,limit=320)
                stage = "ticker"
                ticker = client.fetch_ticker(symbol)
                warnings = []
                try:
                    book = client.fetch_order_book(symbol,limit=20)
                    if not book.get("bids") or not book.get("asks"):
                        warnings.append("Order book has no executable depth; trading paused.")
                except Exception:
                    book = {"bids":[],"asks":[]}
                    warnings.append("Order book unavailable; trading paused.")
                if exchange == "coinbase":
                    if ticker.get("timestamp") is None or time.time()-ticker["timestamp"]/1000 > 60:
                        warnings.append("Quiet market: last trade is over 60 seconds old or has no timestamp. Real prices are displayed; trading waits for a fresh trade.")
                    # Coinbase Advanced ticker omits 24h highs/lows. Use completed
                    # hourly bars, clearly labelled as approximate rolling stats.
                    stat_key = (exchange, symbol)
                    stat = self.day_stats.get(stat_key)
                    try:
                        if stat is None or time.time()-stat["at"] > 60:
                            hourly = client.fetch_ohlcv(symbol, "1h", limit=25)
                            hourly = [r for r in hourly if r[0]/1000 >= time.time()-86400]
                            stat = dict(at=time.time(), high=max(r[2] for r in hourly),
                                        low=min(r[3] for r in hourly), opening=hourly[0][1])
                            self.day_stats[stat_key] = stat
                        ticker.update(high=stat["high"], low=stat["low"],
                                      percentage=(ticker["last"]/stat["opening"]-1)*100)
                    except Exception:
                        # Optional summary statistics must not discard valid candles.
                        ticker.update(high=None,low=None,percentage=None)
                stage = "candle validation"
                df = pd.DataFrame(bars,columns=["time","open","high","low","close","volume"])
                df["time"] = (df.time/1000).astype(int)
                if df.empty or time.time()-int(df.time.iloc[-1]) > PERIODS[timeframe]*2:
                    warnings.append("Latest candle is old; trading paused.")
                result = dict(candles=indicators(df),history_notice=history_message,ticker={k:float(ticker[k]) if ticker.get(k) is not None else None for k in ("last","percentage","high","low")},book=book,source="live",trade_ready=not warnings,market_notice=" ".join(warnings),error="",last_trade_at=(ticker.get("timestamp") or 0)/1000 or None,updated_at=time.time(),stats_note="24h stats approximate (hourly candles); unavailable statistics shown as —" if exchange == "coinbase" else "")
                if result["ticker"]["last"] <= 0:
                    raise ValueError("Invalid quote")
                self.last_real[key] = result
            except Exception as exc:
                previous = self.last_real.get(key)
                result = (dict(previous, source="stale",trade_ready=False,book={"bids":[],"asks":[]}) if previous else
                          dict(candles=pd.DataFrame(),ticker={},book={"bids":[],"asks":[]},
                               source="unavailable",trade_ready=False,updated_at=time.time()))
                result["error"] = f"{exchange.title()} {stage} unavailable ({type(exc).__name__}). Retrying automatically. Trading blocked."
                if stage=="market discovery" and catalog["source"]!="live":
                    result["catalog_unavailable"]=True
                    result["error"]=(f"{exchange.title()} market-list verification pending "
                                     f"({catalog.get('error_type','provider unavailable')}); this does not mean the coin is unsupported. Entries blocked until verified.")
            result["checked_at"] = time.time()
            from cadence import error_backoff
            # Preserve last quote timestamp when stale; backoff is not a fresh quote.
            failures=(old or {}).get("failures",0)+1 if result.get("source")!="live" or not result.get("trade_ready") else 0
            result["failures"]=failures
            result["retry_at"]=time.time()+error_backoff(failures) if failures else 0
            if result.get("catalog_unavailable"):
                result["retry_at"]=catalog["retry_at"]
            self.cache[key] = result
            return result

    def demo(self,symbol,timeframe):
        seed = int.from_bytes(hashlib.sha256(symbol.encode()).digest()[:4], "big")
        rng = np.random.default_rng(seed)
        # Illustrative scale only, never current price information.
        scale_symbol = symbol.split("/")[0] + "/USDT"
        base = {"BTC/USDT":67500,"ETH/USDT":3450,"SOL/USDT":148,
                "SHIB/USDT":0.00002,"PEPE/USDT":0.00001,"BONK/USDT":0.00002,
                "BTT/USDT":0.000001,"XEC/USDT":0.00003}.get(scale_symbol, 10**((seed % 7)-3))
        close = base*np.exp(np.cumsum(rng.normal(0.00005,0.002,320)))
        opening = np.r_[close[0],close[:-1]]
        step = PERIODS[timeframe]
        end = int(time.time())//step*step
        df = pd.DataFrame({"time":np.arange(end-step*319,end+1,step),"open":opening,"high":np.maximum(opening,close)*(1+rng.uniform(0,0.002,320)),"low":np.minimum(opening,close)*(1-rng.uniform(0,0.002,320)),"close":close,"volume":rng.uniform(5,150,320)})
        return dict(candles=indicators(df),ticker=dict(last=float(close[-1]),percentage=float((close[-1]/close[-25]-1)*100),high=float(df.high.tail(24).max()),low=float(df.low.tail(24).min())),book={"bids":[],"asks":[]},source="demo",error="",updated_at=time.time())
