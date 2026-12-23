"""Separate low-priority process. Never imports the trade executor."""
import os
for key in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS"): os.environ[key]="1"
import sys
import time
import json
from lab_store import get,put,setting,save_setting,bars
from paper_storage import connect_raw

def run(id):
    try: os.nice(10)
    except OSError: pass
    with connect_raw() as lock:
        if not lock.execute("SELECT pg_try_advisory_lock(7302002)").fetchone()[0]:return
        job=get("jobs",id)
        if not job or job["status"]=="completed":return
        job.update(status="running",started_at=time.time(),error="");put("jobs",id,job)
        try:
            if job["kind"]=="collect":
                from lab_data import collect_history
                result=collect_history(job)
            else:
                from lab_learning import train_evaluate
                existing=get("models",id)
                if existing:
                    result=existing["report"]
                else:
                    watch=setting("pilot_watchlist",[])
                    artifact,report,dataset=train_evaluate({s:bars(s) for s in watch},setting("lab_eval_watermark",0))
                    model=dict(id=id,status="trained",created_at=time.time(),artifact=artifact,report=report,dataset=dataset,
                               symbols=sorted({r["symbol"] for r in dataset}),eligible=False)
                    # Version, exact frozen training/evaluation sample snapshot, and
                    # consumed holdout watermark commit atomically.
                    with connect_raw() as db:
                        db.execute("INSERT INTO ajs_lab_models VALUES(%s,%s) ON CONFLICT DO NOTHING",(id,json.dumps(model,allow_nan=False)))
                        db.execute("INSERT INTO ajs_pilot_settings VALUES('lab_eval_watermark',%s) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",
                                   (json.dumps(report["splits"]["test"]["last"]),))
                        db.execute("INSERT INTO ajs_pilot_settings VALUES('lab_shadow_model',%s) ON CONFLICT(key) DO NOTHING",(json.dumps(id),))
                    result=report
            job.update(status="completed",completed_at=time.time(),result=result)
        except Exception as exc:
            from lab_data import CollectionPaused
            # Reload the last committed checkpoint if a page transaction failed.
            saved=get("jobs",id)
            if saved and not isinstance(exc,CollectionPaused):
                job=saved
            # Known validation errors contain only model/data coverage explanations.
            job.update(status="retry_wait" if isinstance(exc,CollectionPaused) else "failed",
                       error=str(exc)[:300] if isinstance(exc,ValueError) else f"Research job failed ({type(exc).__name__}); existing models and account preserved.")
            if job["status"]=="failed":job["completed_at"]=time.time()
        put("jobs",id,job)

if __name__=="__main__":run(sys.argv[1])
