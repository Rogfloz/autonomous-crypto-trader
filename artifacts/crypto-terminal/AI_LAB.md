## Resuming historical collection

New collection jobs freeze their 28-day interval and watched markets when queued.
Each page commits its real candles and checkpoint together. Restarts continue the
same job; transient failures wait for the shared Coinbase cooldown and exponential
backoff. A page has at most five attempts (including interrupted processes) before
the job stops. **Resume collection** explicitly grants another bounded attempt
batch on the same interval, without redownloading completed pages.
If a frozen market becomes unavailable, remove it from the watchlist and choose
**Start fresh collection** instead. This starts a new interval using the current
watchlist; the failed job and all saved candles remain intact.

The Jobs panel shows the frozen interval, checked pages, missing candles, unchecked
bars and earliest retry time. A finished download is not proof of gap-free data.
Empty successful pages stay empty. Existing legacy jobs without frozen page
checkpoints cannot reliably reconstruct completed windows from candle rows; their
already saved candles remain deduplicated when a new checkpointed collection runs.

# AI Lab — research and paper only

The original paper ledger remains in place. Lab data, jobs, models and decisions
live in separate PostgreSQL tables. The existing trading worker still owns every
actual paper fill and every protective exit. Lab collection and training have
separate processes; training is single-threaded and lower process priority.

## Model and research protocol

Deterministic ridge regression learns six continuous outputs: estimated net
returns and downside at 5, 15 and 30 minutes. These are NOT calibrated confidence
probabilities. Causal features describe price returns, real candle volume,
volatility, bar shape, RSI and EMA structure. Book observations are timestamped
prospectively; historical spread/depth is absent and is not imputed into training.

Real closed Coinbase 5-minute candles are collected for the owner's watchlist.
Gaps are retained, and samples need contiguous lookback/outcome bars. Requested
28-day coverage is not guaranteed to be available. The page reports actual dates,
counts and gaps. Prices and volumes are never invented to fill a dataset.

The globally chronological 60/20/20 split is purged by the full 30-minute outcome
window across all coins. Training fits preprocessing. Validation alone selects
one of three predeclared ridge penalties. Final test labels are not used for
selection/refitting. A durable watermark prevents another version from reusing
the consumed final period as a new untouched test. New training must have a
genuinely later final period. Frozen feature/target/path snapshots and weights
are retained with each model and a data hash; no pickles or self-modifying code.

Every comparison uses the same non-overlapping 45-minute decision grid and
0.1% fee plus 0.1% slippage per side. Reports include net return, sampled drawdown,
turnover, trades, RMSE and directional quality. Flat and momentum benchmarks and
a deterministic approximation of the original momentum gates are included.
The historical chatbot's opinions cannot be reconstructed honestly. Its actual
paper ledger is compared prospectively from the start of shadow evaluation.

Limitations: current-watchlist survivorship bias; missing history; no historical
order-book replay; settlement-sampled rather than tick-level drawdown;
conservative stop-first when both stop and target occur in a candle; fixed
research execution grid differs from live paper monitoring. These are research
estimates, not proofs of profitability or executable liquidity.

## Shadow and owner selection

Training completion only defaults an unset shadow selection; it never changes
the actual paper strategy or the bot start/pause switch. Shadow decisions are
unique by model, coin and closed bar. Entry outcomes begin at a genuinely future
bar after prediction creation, never at a retroactive historical fill. Missing
outcome bars remain unresolved. Dynamic exit suggestions are logged separately.

Paper eligibility requires at least 20 unseen-test trades, positive net return,
at most 10% sampled drawdown, and returns not below the declared benchmarks;
also 24 hours of shadow coverage, 20 settled non-overlapping hypothetical
entries and positive aggregate net shadow trade returns. A model expires after
30 days. These are minimum engineering gates, not investment guarantees.

The owner explicitly selects an eligible version for PAPER or restores the
legacy strategy. Retained eligible versions can be selected for rollback.
No online retraining/promotion runs automatically. Selected versions rank watched
coins and use learned evidence for entry/hold/exit/no-trade; final fills retain
independent risk limits, watchlist membership, 15-position cap, exposure,
daily-loss, cooldown and unique-fill enforcement. Model selection is fenced
inside the entry/exit transaction. Protective exits remain independent when
paused or when the model/data fails.

## Operations

Apply lab_schema.sql to development only; mirrored Drizzle declarations preserve
these tables during development reconciliation. Publish owns production schema
changes. Never deploy before checking migration and copied financial records.
No real orders, customer fees or paid hosting are enabled by this feature.
