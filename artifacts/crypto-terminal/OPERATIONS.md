# Autonomous Crypto Trader by AJS Innovation$

## Scope and safety

Owner-only PAPER trading, no real orders and no performance-fee collection.
The existing commission figures are illustrative shadow accounting only. The
standalone real-money CLI is deliberately disabled in this build.

The application is **not published** merely because development workflows run.
Reserved VM is configured, but no hosting has been activated or purchased.

## Processes

`python service.py` supervises four children:

- Coinbase public-data collector (its local SQLite data is a rebuildable cache).
- Independent `worker.py` paper engine, initialized without a browser.
- Streamlit on loopback only, `/terminal/`.
- Clerk-authenticated HTTP/WebSocket gateway on the artifact's public port.

The worker reloads the saved running flag, scope, watchlist, chart selection and
open positions. Paused means no new entries; protective exits remain monitored.
Ranking, exit monitoring and visible dashboard refreshes target 15 seconds.
The management loop
aims for 15 seconds; provider latency, backoff and AI evaluation mean no exact
per-coin timing guarantee. Stale data blocks simulated fills. Never represent
software stops as exchange-hosted orders or guaranteed fills.

Start/Pause is a persisted owner action, not a heartbeat from the phone.
The dashboard never owns a trading thread. Worker health is persisted and a stale
heartbeat triggers a supervisor restart. PostgreSQL advisory leadership prevents
two workers for this account; transactional locks and durable signal-fill keys
prevent retry/concurrency duplication. Losing leadership rejects fills.

## Durable account storage and import

The trading account uses PostgreSQL via runtime `DATABASE_URL`, tables `ajs_*`.
There is no production SQLite fallback. SQLite originals and consistent migration
backups remain in `data/`; do not delete them before verifying the production copy.
`migrate_paper.py` imported and verified source tables by row count and SHA-256
content checksum in one transaction. A completed import is idempotent.
Never run it as a publishing hook or routinely overwrite existing PostgreSQL data.

`paper_schema.sql` and `lib/db/src/schema/paper.ts` describe the development schema;
keep them aligned so later schema reconciliation cannot mistake these records for
unmanaged tables. Replit Publish applies schema
changes to managed production. There is NO startup-time or production-build DDL.
`REQUIRE_PAPER_IMPORT=sqlite-v1` prevents silent creation of a fresh account when a
deployment is missing the migrated data. New truly uninitialized accounts default
to paused; the migrated predecessor had no persisted running flag, so it also
starts paused. Existing persisted settings are retained.

## Authentication

Clerk verifies the session and the primary email's verified status. The verified
primary email must match server-side `OWNER_EMAIL`; there is no first-visitor
claiming, browser role setting or arbitrary admin signup. This value is configured
through workspace environment settings, never source-controlled personal data.

Account-bearing HTTP terminal routes and WebSocket upgrades are gated. Only the
installed framework's static JavaScript, CSS and fonts are public, avoiding
authentication-service calls per lazy-loaded component. WebSockets require a
same-origin request and their Clerk session is rechecked every 30 seconds.
Streamlit independently requires a gateway HMAC proof using `SESSION_SECRET`.
Do not publish the internal Streamlit port or add an authentication bypass.
The Clerk proxy has a specific routed service path `/api/__clerk`.

## Before first paid deployment — operator action required

1. Sign up/sign in with the preapproved owner email and verify it. Confirm the full
   dashboard and Start/Pause controls through the authenticated gateway.
2. Review Publishing: **single-instance Reserved VM**, not Autoscale. Do not activate
   or purchase until the owner explicitly chooses to do so.
3. Review initial production-database seeding/copy so the migrated account, signals,
   equity, settings and `ajs_migrations` manifest arrive intact. A schema-only empty
   database will intentionally fail closed. Compare counts and balances. On later
   deploys, preserve production data; never casually overwrite it from development.
4. Confirm production Python dependencies from `pyproject.toml` / `uv.lock` and
   Node dependencies from `pnpm-lock.yaml` install, and the Vite build succeeds.
5. Verify production Clerk configuration, approved owner email, `SESSION_SECRET`,
   `DATABASE_URL`, import requirement and AI provider configuration. Development
   and production Clerk accounts are separate, so verify the owner in production.
6. After publishing, test Start with all browsers closed, process restart and a
   redeploy; compare open positions, balances, commands and the saved operating
   state. Confirm live heartbeat and real public-feed scan timestamps.
7. Confirm database backup/restore policy and recovery access. Operational alerts
   beyond the dashboard and actual hosted uptime are not yet verified.

Production readiness is contingent on these checks; local tests are not proof of
paid-host uptime, production persistence or profitable trading.
