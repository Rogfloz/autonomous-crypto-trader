"""Public Coinbase data only. Book observations start now, never backdated."""
import json
import time
import ccxt
from provider_budget import public_coinbase,cooldown_until,RequestBudgetBusy
from lab_store import setting,save_setting,new_collection,save_history_page,put
from paper_storage import connect_raw

def client():
    return public_coinbase(priority="background")

def observed(symbol,book):
    bids=book.get("bids") or [];asks=book.get("asks") or []
    now=time.time()
    payload=dict(observed_at=now,source="coinbase_public_order_book",
                 bid=bids[0][0] if bids else None,ask=asks[0][0] if asks else None,
                 bid_depth_usd=sum(p*q for p,q,*_ in bids[:20]),
                 ask_depth_usd=sum(p*q for p,q,*_ in asks[:20]),
                 missing=not bool(bids and asks))
    if bids and asks: payload["spread_fraction"]=(asks[0][0]-bids[0][0])/((asks[0][0]+bids[0][0])/2)
    with connect_raw() as db:
        db.execute("INSERT INTO ajs_lab_observations VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(symbol,now,json.dumps(payload)))

MAX_PAGE_ATTEMPTS=5

class CollectionPaused(ValueError):
    pass

def retry_deadline():
    return max(cooldown_until(),setting("lab_provider_backoff_until",0))

def collect_history(job):
    if "collection" not in job:
        # Legacy jobs have no reliable frozen page boundaries. Never infer
        # completed windows from candle presence (empty pages are meaningful).
        job["collection"]=new_collection(setting("pilot_watchlist",[]))
        put("jobs",job["id"],job)
    state=job["collection"];end=state["end"]
    c=client()
    for symbol,progress in state["markets"].items():
        while progress["cursor"]<end:
            deadline=max(job.get("retry_at",0),retry_deadline())
            if time.time()<deadline:
                job["retry_at"]=deadline
                raise CollectionPaused("Shared provider cooldown; completed pages retained.")
            if progress["attempts"]>=MAX_PAGE_ATTEMPTS:
                raise ValueError("Page retry limit reached. Queue collection to explicitly resume this interval.")
            cursor=progress["cursor"];through=min(end,cursor+300*300)
            progress["attempts"]+=1
            # Count attempts BEFORE I/O, including interrupted worker processes.
            job["retry_at"]=time.time()+min(900,30*2**(progress["attempts"]-1))
            put("jobs",job["id"],job)
            try:
                rows=c.fetch_ohlcv(symbol,"5m",since=cursor*1000,limit=300,
                                   params={"until":through*1000})
                # Respect bounded window even if exchange ignores since.
                rows=[r for r in rows if cursor<=r[0]/1000<through]
            except RequestBudgetBusy as exc:
                progress["attempts"]-=1
                job["retry_at"]=time.time()+15
                put("jobs",job["id"],job)
                raise CollectionPaused("Waiting for shared request allowance; completed pages retained.") from exc
            except (ccxt.RateLimitExceeded,ccxt.NetworkError) as exc:
                deadline=max(job["retry_at"],retry_deadline())
                save_setting("lab_provider_backoff_until",deadline)
                job["retry_at"]=deadline
                if progress["attempts"]>=MAX_PAGE_ATTEMPTS:
                    raise ValueError("Page retry limit reached; history is incomplete. Queue collection to resume.") from exc
                raise CollectionPaused("Provider interrupted collection; completed pages retained for bounded retry.") from exc
            save_history_page(job,symbol,rows,through)
    return dict(records_seen=sum(p["bars"] for m in state["markets"].values() for p in m["pages"]),
                missing_bars=sum(p["missing"] for m in state["markets"].values() for p in m["pages"]),
                requested_start=state["start"],requested_end=end,markets=list(state["markets"]),
                historical_spread="Unavailable; only timestamped observed books are stored.")
