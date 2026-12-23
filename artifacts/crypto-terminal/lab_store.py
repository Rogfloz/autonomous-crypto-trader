"""Durable research records, separate from balances and actual fills."""
import json
import time
import uuid
from paper_storage import connect_raw,LEDGER_LOCK

KINDS={"models","jobs","decisions"}
def records(kind,limit=100):
    assert kind in KINDS
    with connect_raw() as db:
        return [json.loads(r[0]) for r in db.execute(
            f"SELECT payload FROM ajs_lab_{kind} ORDER BY (payload::jsonb->>'created_at')::double precision DESC LIMIT %s",(limit,))]

def get(kind,id):
    assert kind in KINDS
    with connect_raw() as db:
        row=db.execute(f"SELECT payload FROM ajs_lab_{kind} WHERE id=%s",(id,)).fetchone()
        return json.loads(row[0]) if row else None

def put(kind,id,payload,replace=True):
    assert kind in KINDS
    with connect_raw() as db:
        db.execute(f"INSERT INTO ajs_lab_{kind} VALUES(%s,%s) ON CONFLICT(id) "+
                   ("DO UPDATE SET payload=EXCLUDED.payload" if replace else "DO NOTHING"),
                   (id,json.dumps(payload,allow_nan=False)))

def setting(key,default=None):
    with connect_raw() as db:
        row=db.execute("SELECT value FROM ajs_pilot_settings WHERE key=%s",(key,)).fetchone()
    return json.loads(row[0]) if row else default

def save_setting(key,value):
    with connect_raw() as db:
        db.execute("INSERT INTO ajs_pilot_settings VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",(key,json.dumps(value,allow_nan=False)))

def queue_job(kind,resume=True):
    if kind not in ("collect","train"): raise ValueError("Unknown research job")
    with connect_raw() as db:
        db.execute("SELECT pg_advisory_xact_lock(7302010)")
        if db.execute("SELECT 1 FROM ajs_lab_jobs WHERE payload::jsonb->>'status' IN ('queued','running','retry_wait')").fetchone():
            raise ValueError("A collection or training job is already pending.")
        if kind=="collect" and resume:
            row=db.execute("""SELECT payload FROM ajs_lab_jobs
                WHERE payload::jsonb->>'kind'='collect' AND payload::jsonb->>'status'='failed'
                AND payload::jsonb->'collection' IS NOT NULL
                ORDER BY (payload::jsonb->>'created_at')::double precision DESC LIMIT 1""").fetchone()
            if row:
                job=json.loads(row[0])
                job.update(status="queued",error="")
                job.pop("completed_at",None)
                for progress in job["collection"]["markets"].values():
                    progress["attempts"]=0
                db.execute("UPDATE ajs_lab_jobs SET payload=%s WHERE id=%s",(json.dumps(job),job["id"]))
                return job["id"]
        id=uuid.uuid4().hex
        job=dict(id=id,kind=kind,status="queued",created_at=time.time(),error="")
        if kind=="collect":
            row=db.execute("SELECT value FROM ajs_pilot_settings WHERE key='pilot_watchlist'").fetchone()
            job["collection"]=new_collection(json.loads(row[0]) if row else [])
        db.execute("INSERT INTO ajs_lab_jobs VALUES(%s,%s)",(id,json.dumps(job)))
    return id

def new_collection(watch):
    if not watch: raise ValueError("Watchlist is empty; add real markets before collecting.")
    end=int(time.time()//300*300);start=end-28*86400
    return dict(start=start,end=end,markets={s:dict(cursor=start,pages=[],attempts=0) for s in watch})

def save_history_page(job,symbol,rows,through):
    """Candles and checkpoint commit together: a crash cannot skip unsaved data."""
    valid=valid_bars(symbol,rows)
    progress=job["collection"]["markets"][symbol]
    page=dict(start=progress["cursor"],end=through,bars=len(valid),
              missing=(through-progress["cursor"])//300-len(valid))
    progress["pages"].append(page)
    progress.update(cursor=through,attempts=0)
    job.update(retry_at=0,error="")
    with connect_raw() as db:
        with db.cursor() as cur:
            cur.executemany("INSERT INTO ajs_lab_bars VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",valid)
        db.execute("UPDATE ajs_lab_jobs SET payload=%s WHERE id=%s",(json.dumps(job,allow_nan=False),job["id"]))

def bars(symbol):
    with connect_raw() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT payload FROM ajs_lab_bars WHERE symbol=%s ORDER BY time",(symbol,))]

def valid_bars(symbol,rows):
    now=time.time()
    valid={int(r[0]/1000):(symbol,int(r[0]/1000),json.dumps([int(r[0]/1000),*map(float,r[1:6])],allow_nan=False))
           for r in rows if len(r)>=6 and r[0]/1000+300<=now and 0<float(r[3])<=float(r[2]) and float(r[5])>=0}
    return list(valid.values())

def save_bars(symbol,rows):
    valid=valid_bars(symbol,rows)
    with connect_raw() as db:
        with db.cursor() as cur:
            cur.executemany("INSERT INTO ajs_lab_bars VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",valid)
    return len(valid)

def shadow_summary(model_id):
    # Aggregate the full retained history for THIS version. A UI row limit must
    # never silently revoke eligibility or make an older version unselectable.
    with connect_raw() as db:
        row=db.execute("""SELECT min((payload::jsonb->>'created_at')::double precision),
        max((payload::jsonb->>'created_at')::double precision),
        count(*) FILTER(WHERE payload::jsonb->>'shadow_trade_net' IS NOT NULL),
        COALESCE(sum((payload::jsonb->>'shadow_trade_net')::double precision),0)
        FROM ajs_lab_decisions WHERE payload::jsonb->>'model_id'=%s
        AND payload::jsonb->>'mode'='shadow'""",(model_id,)).fetchone()
    return dict(first=row[0],last=row[1],settled_trades=row[2],sum_net_trade_returns=row[3])

def eligibility(model):
    if not model or not model.get("report",{}).get("test_eligible"):
        return False,"Unseen-period research gates did not pass."
    if time.time()-model["created_at"]>30*86400:
        return False,"Model is older than 30 days."
    summary=shadow_summary(model["id"])
    span=(summary["last"]-summary["first"]) if summary["first"] is not None else 0
    if summary["settled_trades"]<20 or span<86400:
        return False,"Requires 24 hours of shadow observation and 20 settled, non-overlapping shadow entries."
    if summary["sum_net_trade_returns"]<=0:
        return False,"Observed shadow entries are not net positive after estimated costs."
    return True,"Unseen tests and shadow gates passed; owner selection still required."

def select_model(model_id,mode):
    if mode not in ("paper","shadow","rules"): raise ValueError("Invalid mode")
    model=get("models",model_id) if model_id else None
    if mode!="rules" and (not model or model.get("status")!="trained"):
        raise ValueError("Select a completed trained version.")
    if mode=="paper":
        ok,reason=eligibility(model)
        if not ok: raise ValueError(reason)
    with connect_raw() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)",(LEDGER_LOCK,))
        key="lab_shadow_model" if mode=="shadow" else "lab_active_model"
        db.execute("INSERT INTO ajs_pilot_settings VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",
                   (key,json.dumps(model_id if mode!="rules" else None)))
    # Deliberately never touches bot_enabled, positions, balance or watchlist.

def lab_status():
    with connect_raw() as db:
        summary=[dict(r) for r in db.execute("""SELECT symbol,min(time) AS first,max(time)+300 AS last,
        count(*) AS bars, greatest(0,(max(time)-min(time))/300+1-count(*)) AS gaps
        FROM ajs_lab_bars GROUP BY symbol ORDER BY symbol""")]
        counts={r[0]:r[1] for r in db.execute("SELECT symbol,count(*) FROM ajs_lab_observations GROUP BY symbol")}
    for row in summary: row["observations"]=counts.get(row["symbol"],0)
    covered={r["symbol"] for r in summary}
    for symbol in setting("pilot_watchlist",[]):
        if symbol not in covered:
            summary.append(dict(symbol=symbol,first=None,last=None,bars=0,gaps=None,observations=counts.get(symbol,0)))
    models=records("models")
    for m in models:
        m.pop("artifact",None);m.pop("dataset",None)
        m["eligible"],m["eligibility_reason"]=eligibility(m)
    with connect_raw() as db:
        prospective=[dict(r) for r in db.execute("""SELECT count(*) AS closed_trades,
        COALESCE(sum(realized),0) AS realized_net_usd FROM ajs_trades
        WHERE closed_at IS NOT NULL AND reasoning NOT LIKE 'Model %%'
        AND opened_at >= COALESCE((SELECT min((payload::jsonb->>'created_at')::double precision)
        FROM ajs_lab_decisions WHERE payload::jsonb->>'mode'='shadow'),1e20)""")]
    from lab_data import retry_deadline
    jobs=records("jobs",30)
    deadline=retry_deadline()
    for job in jobs:
        if job["kind"]=="collect" and job["status"]!="completed":
            job["retry_at"]=max(job.get("retry_at",0),deadline)
    return dict(coverage=summary,jobs=jobs,models=models,prospective_rule_ledger=prospective,
                shadow_summary=shadow_summary(setting("lab_shadow_model")),
                decisions=records("decisions",150),active_model=setting("lab_active_model"),
                shadow_model=setting("lab_shadow_model"),health=setting("lab_health",{}))
