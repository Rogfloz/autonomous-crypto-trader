# Autonomous Crypto Trader by AJS Innovation$

**Current operation:** the owner-only dashboard uses a durable PostgreSQL paper
account and a supervised browserless worker. See [OPERATIONS.md](OPERATIONS.md)
for authentication, verified migration, restart behavior and deployment gates.
Some historical setup notes below describe the earlier SQLite pilot. SQLite now
holds only rebuildable market caches and preserved migration backups; the live
runner is disabled. No real orders or performance commissions are collected.

Python 3.12 / Streamlit / CCXT / pandas-ta / TradingView Lightweight Charts / SQLite.

Run from the repository root:

    python artifacts/crypto-terminal/service.py

This starts the dashboard on PORT (default 5000) and the independent public
Coinbase collector immediately, **even before any browser connects**.
The managed development and production commands both use this supervisor.
Running Streamlit directly still works, but does not start the collector.

## Continuous public market collection

Edit `collector.json`, then restart the service. No Coinbase keys are required.
Defaults: BTC/USD, ETH/USD, SOL/USD, 1m candles, 15 seconds between completed
polls of each pair, and 4,000 retained candles per pair. These are operator
settings, not public dashboard controls. The full exchange-discovered dashboard
catalog remains available; the watchlist is deliberately smaller.

- `symbols`: 1–10 unique uppercase Coinbase `/USD` spot pairs. Pairs are verified
  against Coinbase's active market catalog at runtime; invalid/unavailable pairs
  report failures rather than fabricate data.
- `timeframe`: one of `1m`, `5m`, `15m`, `1h`, `6h`, `1d`.
- `interval_seconds`: 10–300. Polling is sequential, rate-limited, and completion-
  based, so a slow exchange or large watchlist increases the effective interval.
- `retention_bars`: integer 400–10,000 per pair. Gaps are not filled. This is a
  bounded rolling cache, not an unlimited historical archive. Retired watchlist
  markets are removed from the market cache on restart; ledgers are untouched.

The collector persists genuine OHLCV candles and latest snapshots to
`data/market.sqlite3` using transactional upserts and WAL for concurrent readers.
No invented data or failed-response timestamps overwrite the last good snapshot.
The dashboard reads this cache for collected Coinbase pairs/timeframes; other
selections still fetch public data on demand and do not change the watchlist.
Cached snapshots older than 30 seconds or belonging to a failed/offline collector
are marked stale and cannot authorize trades or AI analysis. If the collector is
stopped/offline (including directly started Streamlit), the dashboard requests a
new public snapshot on demand. Only an actually successful fresh response can
restore trading readiness; failed requests retain the stale persisted chart.
While the collector is running, dashboard reads respect its retry/backoff schedule.
Persisted history is
reloaded after process restart; current real candles are requested again.

Failures retry with exponential backoff and jitter (base interval doubled, capped
at 300 seconds plus up to 10% jitter); the public CCXT connection is recreated.
Each market reports last success, consecutive failures, and next retry independently.
The supervisor restarts exited collector/dashboard processes with bounded backoff,
and replaces a collector with no heartbeat for 180 seconds. SIGTERM/SIGINT stop
both children; process locks prevent duplicate supervisors or collectors on the
same local data directory. These are local locks, not distributed election.

Open **Background Coinbase collector** in the dashboard for live health, or run:

    python artifacts/crypto-terminal/collector.py --health

Health is JSON; exit code 0 means collecting, 1 means starting/degraded/offline.
The collector can also run alone (do not start it alongside the combined service):

    python artifacts/crypto-terminal/collector.py

Closing all browser tabs does not stop collection. Stopping the service, sleeping
the development workspace, or losing its host does. Automatic recovery cannot
recover candles that Coinbase no longer exposes; coverage is not guaranteed.
The collector imports no signal generator or order-execution code and never
starts paper entries or the explicitly armed live runner.

## Paper mode

### Momentum day-trading pilot

The default execution scope is now **Watchlist scan**, independent of the displayed
chart. The scanner ranks Coinbase USD spot pairs with at least $1m observed 24h
quote volume, 0.2% closed-bar 15-minute growth, rising EMA20, RSI 45–72 and volume
at least its prior 20-bar average. It displays ten candidate slots without padding
them with invented coins. A watchlist can hold twenty coins; setting a new list
does not abandon existing positions. An empty watchlist is auto-seeded from up to
twenty fresh ranked candidates when the bot is switched ON; otherwise edit/save
or fill it explicitly. The scanner also runs once on initialization, without trades.

Scan results are rankings, not AI confidence or promises of profit. While enabled,
ranking refresh is requested about every two minutes; exchange response times can
delay a scan. One AI evaluation runs at a time and at most once per closed bar.
Watchlist entries use 5m candles and require AI BUY confidence >=80, fresh quotes,
spread <=0.30%, stop distance 0.3–2.5%, target <=6%, and reward/risk >=1.5 after
estimated round-trip costs. Quiet or unavailable markets remain blocked. Chart-only
mode is optional and retains the selected timeframe; it still applies AI/risk gates.

SQLite transactions enforce 15 simultaneous positions across both scopes, 5% maximum
allocation per entry, 75% total cost exposure, 0.5% stop-risk sizing, and a 15-minute
re-entry cooldown. A 2% daily realized-loss breaker stops new entries until the next
UTC day. These limits do not guarantee maximum actual losses during price gaps.
Stops/targets and a 60-minute holding-time exit are polled independently of AI calls.
They continue with entries OFF, but require fresh executable quotes and a running
process. This is not instantaneous execution or an exchange-hosted stop.

The commission panel is a **shadow customer simulation**, not real roles or billing.
The owner account is never debited. Only when every position is closed does it
compare cumulative realized P/L (after exchange costs, before platform fees) with
the previous high-water mark. It records 30% of the excess, never charges again
while recovering prior losses, and shows a 0% owner comparison. Old profits from
before installation are not retroactively charged. Deposits/withdrawals are not
supported; cash-flow adjustment, authentication, customer isolation, real invoices
and commercial/legal approval remain prerequisites for a customer launch.

The searchable pair selector discovers active USD spot markets on Coinbase Advanced
Trade and USDT spot markets on Binance/Bybit. Markets restricted to limit/post-only,
auction, or view-only operation are excluded from market-order trading. Exchange lists
refresh hourly; failures retry after one minute. During an outage, the last verified
list (or a labelled offline example list) remains available as pair names only.
Offline examples are not claims of exchange availability. Derivatives, inactive
markets and other quote currencies are excluded. The live runner validates symbols
against the same active-spot filter. Low-priced coins use increased chart precision.

Paper balance starts at 10,000 virtual USD. USD and USDT quotes are treated as 1:1
in this simulator only; it does not model stablecoin depegs or currency conversion.
The bot is paused initially. Start it in the dashboard. It evaluates its selected
scope once per closed candle per market. All existing paper positions remain
monitored for protective exits while the process runs, even when entries are paused.
One position per exchange/pair; allocation, exposure, risk and position caps are enforced as described above.
Each side uses 0.1% adverse slippage and 0.1% fees. No leverage or shorts.
Data refresh uses REST polling, not exchange WebSockets. Data is cached for eight
seconds. Only real exchange prices are displayed. Failures retain the selected market's
last successful real chart with a degraded/stale warning and original retrieval time,
or show an unavailable state if no real data has been retrieved. Retries are automatic.
Stale feeds cannot generate AI signals or execute trades. Optional 24h statistics can
be unavailable without discarding genuine candles. Manual analysis is scoped to the
selected exchange, pair and timeframe.
Connected quiet markets remain labelled as real live feeds, with a separate last-trade
age and trading-readiness notice. A successful response is not proof of a recent trade.
All order/AI paths still require explicitly fresh, tradable snapshots. Sparse real
history is displayed without fabricated gap candles, and fewer than 200 closed bars
is explained as insufficient history for EMA 200 / AI analysis.

AI requires provisioned Replit AI environment variables or OPENAI_API_KEY.
AI_MODEL can override the default gpt-5.4-mini. AI scores are not calibrated
probabilities; neither the model nor this software guarantees profitable trades.
Signals that fail validation are not executed or retried on the same candle.

## Live execution

Real-money execution is intentionally isolated from the unauthenticated dashboard.
The web mode selector does not authorize trades or expose exchange account data.
Coinbase is the default exchange. Add COINBASE_API_KEY (the CDP key name, typically
organizations/.../apiKeys/...) and COINBASE_API_SECRET (the complete ECDSA PEM private
key, including BEGIN/END lines) to Replit Secrets. Literal escaped newlines are accepted.
Use View and Trade permissions with Transfer disabled. The runner checks these
permissions server-side and refuses to arm if they are wrong or unknown.
See https://docs.cdp.coinbase.com/coinbase-app/authentication-authorization/api-key-authentication .

No credentials are displayed or requested in the public dashboard. Coinbase API keys
are not Coinbase Exchange keys with a passphrase, and not wallet seed phrases.
Account eligibility and product availability still depend on Coinbase and jurisdiction.
Binance/Bybit retain their existing *_API_KEY and *_API_SECRET environment names.

First check credentials without placing an order:

    python artifacts/crypto-terminal/live_runner.py --exchange coinbase --check-connection

Then preview a 25 USD buy (Coinbase validates it but does NOT execute it):

    python artifacts/crypto-terminal/live_runner.py --exchange coinbase --symbol BTC/USD --budget 25 --preview

Start only after reviewing risk and exchange restrictions:

    python artifacts/crypto-terminal/live_runner.py --exchange coinbase --symbol BTC/USD --timeframe 15m --budget 25 --max-orders 10 --arm-real-orders

This command is intentionally NOT a configured workflow and has not been run by the
agent. The budget caps quote notional per entry (fees extra); 5% of available quote
balance is reserved for fees. After max-orders, new entries stop, protective exits
remain allowed, and the runner exits once flat. Restarting resets that session cap.
Coinbase market buys use explicit USD quote size, sells use only bot-owned base units.
Coinbase orders are previewed before submission. Exchange amount/cost minimums and
precision are checked; no leverage, withdrawals or third-party transfers are implemented.
Real fees come from the exchange, not the paper simulator's 0.1% assumption.
Coinbase provides 6h instead of 4h candles. Approximate 24h stats are derived from
hourly candles and labelled in the dashboard; live data uses REST polling.

The separate live runner uses the shared signal generator/validation and its original confidence >75 threshold,
but real market fills rather than paper fills. It is not started automatically.
Stops are software-monitored; they do not protect against downtime or gaps.
Ambiguous, partial, or unreconciled orders halt execution and require manual
reconciliation against the exchange. Do not erase a pending record without checking
the exchange. Run only one live runner per SQLite file. Do not use it on a publicly
shared environment or an autoscaling service.
An exclusive process lock prevents simultaneous runners. Pending intent and client
order IDs are recorded before submission; fill/position/journal updates commit together.
Exceptions and partial or uncertain fills halt the runner; protective software stops
will then NOT run. Check Coinbase directly immediately and reconcile manually.

## Persistence and operation

### Storage decision — SQLite retained, migration requires approval

Existing `data/paper.sqlite3` stores the transactional paper account, trades,
closed-bar signals and equity. Live execution has its own SQLite state. Neither
database is replaced or migrated by the collector. Market data uses a separate
bounded cache so market retention never deletes trading records.

SQLite survives process/browser restarts on the **same filesystem**, not replacement
of the host or deployment. Back up SQLite with its online backup API while running
(do not copy only the main file while WAL writes are active), and keep backups off
the ephemeral host. Backups of live-runner state must be coordinated with stopping
the runner and exchange reconciliation; a stale restore must never auto-arm orders.

**Proposed durable production approach:** use managed PostgreSQL for market history,
collector health, paper records and signal claims, with transactional idempotent
imports, verification against existing SQLite, and a rollback plan. Preserve the
separate live-order authorization boundary; migrate live state only with an
explicitly reviewed reconciliation plan. This is a proposal, **not an approved
database replacement**. Obtain operator approval before provisioning or migrating.

### Always-on deployment (not published automatically)

The service startup command is prepared for a **single Reserved VM instance**.
In Replit Publishing, select **Reserved VM**, not Autoscale, Static or Scheduled,
before publishing. Deployment type is selected in the Publishing UI, not this
artifact's run command. Autoscale can sleep or start multiple instances; local
SQLite and file locks do not make it safe for this collector. The development
preview is not an always-on deployment.

Replit's published local filesystem is **not durable across redeployments**,
including Reserved VM. Choose and approve durable storage before relying on it
for unattended historical retention or trading records. Alternatively, run this
single service on a host with an explicitly persistent local volume and tested
off-host backups. A Reserved VM provides continuous compute, not SQLite durability.
No deployment or real-order runner is started by these changes.

Restarting pauses paper entries; paper protections resume when the app initializes.
Unlike collection, the existing paper engine is still initialized by the dashboard.
The dashboard is a shared, single-operator paper account, not a multi-user broker.
Live account KPIs and live order overlays are not connected to the dashboard yet.
The live runner and paper bot share the persisted closed-bar signal stream; their
fill timing differs. A bar in progress in another process is safely treated as HOLD.
