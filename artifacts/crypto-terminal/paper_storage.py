"""PostgreSQL adapter for the existing paper-ledger SQL; never a runtime SQLite fallback."""
import os
import re
import psycopg

TABLES=("commission_events","commission_state","pilot_settings","account","trades","signals","equity","migrations","commands","fills")
LEDGER_LOCK=7301001
WORKER_LOCK=7301002

class Row:
    def __init__(self,data): self.data=data
    def keys(self): return self.data.keys()
    def __getitem__(self,key):
        return list(self.data.values())[key] if isinstance(key,int) else self.data[key]
    def __iter__(self): return iter(self.data.values())

def row_factory(cursor):
    names=[c.name for c in (cursor.description or [])]
    return lambda values:Row(dict(zip(names,values)))

def connect_raw():
    # Credentials stay in the driver; never log or expose connection strings.
    options="-c statement_timeout=20000"
    schema=os.getenv("PAPER_TEST_SCHEMA")
    if schema:
        if os.getenv("REPLIT_DEPLOYMENT")=="1" or not re.fullmatch(r"paper_test_[a-f0-9]{12}",schema):
            raise RuntimeError("Invalid test namespace")
        options+=f" -c search_path={schema}"
    return psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10,
                            options=options,row_factory=row_factory)

def translate(sql):
    if sql.strip()=="BEGIN IMMEDIATE":
        return f"SELECT pg_advisory_xact_lock({LEDGER_LOCK})"
    sql=sql.replace("?","%s").replace("ORDER BY rowid","ORDER BY created_seq")
    if sql.startswith("INSERT OR REPLACE INTO pilot_settings"):
        sql=sql.replace("INSERT OR REPLACE","INSERT")+" ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value"
    elif sql.startswith("INSERT OR IGNORE"):
        sql=sql.replace("INSERT OR IGNORE","INSERT")+" ON CONFLICT DO NOTHING"
    sql=sql.replace("INTO signals VALUES","INTO signals(key,payload) VALUES")
    for name in TABLES:
        sql=re.sub(r"\b"+name+r"\b","ajs_"+name,sql)
    return sql

class Database:
    def __init__(self): self.raw=connect_raw()
    def __enter__(self): return self
    def __exit__(self,*args): return self.raw.__exit__(*args)
    def execute(self,sql,params=()):
        return self.raw.execute(translate(sql),params)
    def executemany(self,sql,params):
        with self.raw.cursor() as cur: cur.executemany(translate(sql),params)
