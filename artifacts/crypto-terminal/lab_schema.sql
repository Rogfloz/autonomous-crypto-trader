-- Development schema only; publication owns production schema migration.
CREATE TABLE IF NOT EXISTS ajs_lab_bars (symbol text NOT NULL,time bigint NOT NULL,payload text NOT NULL,PRIMARY KEY(symbol,time));
CREATE TABLE IF NOT EXISTS ajs_lab_observations (symbol text NOT NULL,time double precision NOT NULL,payload text NOT NULL,PRIMARY KEY(symbol,time));
CREATE TABLE IF NOT EXISTS ajs_lab_models (id text PRIMARY KEY,payload text NOT NULL);
CREATE TABLE IF NOT EXISTS ajs_lab_jobs (id text PRIMARY KEY,payload text NOT NULL);
CREATE TABLE IF NOT EXISTS ajs_lab_decisions (id text PRIMARY KEY,payload text NOT NULL);
