"""Explicit, one-time SQLite -> development PostgreSQL import. No production DDL.

Stop the old paper writer first. Original SQLite and a consistent backup are kept.
Run manually in the workspace, never as a deploy build/startup hook.
"""
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from paper_storage import Database, TABLES

SOURCE=Path(__file__).parent/"data"/"paper.sqlite3"
IMPORT_TABLES=TABLES[:7]

def digest(rows):
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def migrate(source=SOURCE):
    if not source.exists(): raise RuntimeError("Source ledger is missing; import aborted.")
    backup=source.with_name("paper.before-postgres.final.sqlite3")
    if not backup.exists():
        with sqlite3.connect(f"file:{source}?mode=ro",uri=True) as src,sqlite3.connect(backup) as dst:
            src.backup(dst)
    with sqlite3.connect(f"file:{backup}?mode=ro",uri=True) as src,Database() as dst:
        src.row_factory=sqlite3.Row
        dst.execute("BEGIN IMMEDIATE")
        existing=dst.execute("SELECT manifest FROM migrations WHERE name=?",("sqlite-v1",)).fetchone()
        if existing: return json.loads(existing[0])
        manifest={}
        for table in IMPORT_TABLES:
            if dst.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]:
                raise RuntimeError("Destination is not empty; refusing to overwrite existing records.")
            columns=[r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            rows=[dict(r) for r in src.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            if rows:
                dst.executemany(f"INSERT INTO {table}({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                                [tuple(row[c] for c in columns) for row in rows])
            copied=[dict(r) for r in dst.execute(f"SELECT {','.join(columns)} FROM {table}")]
            ordered=lambda rs: sorted(rs,key=lambda r:json.dumps(r,sort_keys=True))
            if digest(ordered(rows))!=digest(ordered(copied)):
                raise RuntimeError("Import verification failed; transaction rolled back.")
            manifest[table]={"count":len(rows),"sha256":digest(ordered(rows))}
        dst.raw.execute("SELECT setval(pg_get_serial_sequence('ajs_trades','id'),COALESCE((SELECT MAX(id) FROM ajs_trades),0)+1,false)")
        dst.execute("INSERT INTO migrations VALUES(?,?,?)",("sqlite-v1",time.time(),json.dumps(manifest)))
    return manifest

if __name__=="__main__":
    print(json.dumps(migrate(),indent=2))
