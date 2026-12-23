# Autonomous Crypto Trader by AJS Innovation$

An owner-only crypto trading terminal and research lab that runs on **paper money**. It collects real public market data from Coinbase, charts it, scans for momentum candidates, asks an AI model for trade signals, and simulates trades with strict risk controls. No real orders are placed and no fees are collected.

> **Simulation only. Not financial advice.** Past or simulated performance does not guarantee future results.

## Features

- **Live public market data:** a background Coinbase collector polls real OHLCV candles and order-book snapshots for a configurable watchlist (BTC/USD, ETH/USD, SOL/USD by default), with retry/backoff, stale-data detection and health reporting. No exchange keys are needed for market data.
- **TradingView-style charts:** candlesticks with EMA 20/50/200, Bollinger Bands, volume, RSI, take-profit/stop-loss levels and a live order book.
- **Momentum scanner:** ranks liquid Coinbase USD spot pairs by closed-bar momentum, trend, RSI and volume, and can keep a 20-coin watchlist filled with fresh candidates.
- **AI signals with reasoning feed:** an OpenAI-compatible model scores setups and explains its reasoning; signals must pass validation and risk gates before any paper trade.
- **Paper trading engine:** starts at 10,000 virtual USD and enforces position caps, per-trade allocation, total exposure, stop-risk sizing, cooldowns, a daily loss breaker, slippage and fees. Protective exits keep running while entries are paused.
- **Manual paper trading and trade history:** open positions, trade history and performance panels.
- **AI Lab:** collects real historical candles, trains models on causal features, evaluates them on a purged chronological train/validation/test split against rules, momentum and flat baselines, and runs eligible models in shadow mode. Model promotion is paper-only.
- **Owner-only access:** Clerk sign-in; only the verified owner email can open account data, and the Streamlit dashboard requires a signed gateway proof.
- **Durable storage:** PostgreSQL paper account and lab tables, with a supervised worker that restarts collector and dashboard processes and resumes saved state.
- **Isolated live runner:** a separate command-line runner for real Coinbase orders exists but is disabled in this build and never starts automatically.

## Tech stack

- **Python 3.12:** Streamlit dashboard, CCXT exchange access, pandas / NumPy / pandas-ta indicators, Plotly, TradingView Lightweight Charts for Streamlit, psycopg, Pydantic, OpenAI SDK
- **TypeScript / Node.js 24:** Vite + React shell, Clerk authentication gateway with HMAC-signed owner headers
- **Database:** PostgreSQL (paper account, lab jobs, models, decisions); SQLite for rebuildable market caches
- **Tooling:** pnpm workspaces, uv, Drizzle ORM schema definitions

## Project layout

```
artifacts/crypto-terminal/   the terminal: Streamlit app, collector, worker, engine, scanner, AI lab, auth gateway
  README.md                  detailed feature and operating notes
  OPERATIONS.md              processes, storage, authentication, deployment gates
  AI_LAB.md                  research protocol and lab operations
artifacts/api-server/        Express health/API scaffold
lib/db/                      Drizzle schema for paper and lab tables
```

## Run locally

```bash
pnpm install
uv sync
# set DATABASE_URL (PostgreSQL), SESSION_SECRET, OWNER_EMAIL, Clerk keys,
# and optionally OPENAI_API_KEY / AI_MODEL for AI analysis
python artifacts/crypto-terminal/service.py
```

## Tests

```bash
cd artifacts/crypto-terminal && python -m unittest discover -p "test_*.py"
```

---

Built by **Ali Sadehvandi**
