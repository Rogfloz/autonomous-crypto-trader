"""AI Lab panel: historical collection, learned-model training, unseen-data comparison,
shadow status and explicit model-only PAPER selection / rollback.

Pure UI. Importing this module performs no I/O; the backend (lab_store) is only
called from inside render_lab(). No automatic promotion happens anywhere here.
"""
import html
import json
from datetime import datetime, timezone

import streamlit as st

from theme import BULL, BEAR, MUTED, AMBER

MAX_ROWS = 50
MAX_ERR = 160


def _esc(x):
    return html.escape(str(x if x is not None else ""))


def _safe_err(ctx, exc=None):
    """Bounded, non-secret error message. Only the exception type is shown."""
    kind = type(exc).__name__ if exc is not None else "Error"
    st.markdown(
        f'<div class="errbox">{_esc(ctx)} failed ({_esc(kind[:40])}). '
        "Details are withheld for safety.</div>",
        unsafe_allow_html=True,
    )


def _clip(s, n=MAX_ERR):
    s = str(s or "")
    for marker in ("key", "secret", "token", "password", "Bearer"):
        if marker.lower() in s.lower():
            return "error withheld (may contain credentials)"
    return s if len(s) <= n else s[: n - 3] + "..."


def _ts(t):
    if t is None or t == "":
        return "--"
    try:
        return datetime.fromtimestamp(float(t), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, OSError):
        return _esc(str(t)[:25])


def _num(v, fmt="{:,.4f}"):
    try:
        return fmt.format(float(v))
    except (TypeError, ValueError):
        return "--"


def _lab():
    import lab_store  # lazy: keeps AppTest/imports side-effect free
    return lab_store


def _section(title, sub=""):
    st.markdown(
        f'<div style="margin:18px 0 6px;border-left:3px solid {AMBER};padding-left:10px">'
        f'<b>{_esc(title)}</b> <span style="color:{MUTED};font-size:.85em">{_esc(sub)}</span></div>',
        unsafe_allow_html=True,
    )


EXPLAINER = """
- **No automatic promotion.** A trained model never trades by itself. It only influences PAPER
  decisions after you explicitly select it below and tick the confirmation box.
- **Real data only.** Collection pulls closed 5-minute candles for your existing watched coins.
  Missing history and spreads are recorded as gaps; they are never interpolated or invented.
- **Targets.** Models predict forward returns on closed 5m bars at horizons of 5, 15 and 30 minutes.
- **Training is independent of execution.** Jobs run in the background queue; the paper engine keeps
  running its current mode while you collect or train.
- **No profitability claim.** Test metrics are out-of-sample history comparisons, not a forecast.
  Eligibility is decided by the backend, not by this page.
"""


def _metrics_table(report):
    """Flatten report['test'] (or similar) into a strategy x metric comparison."""
    test = report.get("test") or report.get("test_metrics") or report.get("comparison") or {}
    rows = []
    if isinstance(test, dict):
        for name, m in test.items():
            if isinstance(m, dict):
                row = {"strategy": str(name)}
                for k, v in m.items():
                    if isinstance(v, (int, float, str)) or v is None:
                        row[str(k)] = v
                rows.append(row)
    elif isinstance(test, list):
        rows = [r for r in test if isinstance(r, dict)]
    return rows


def _render_coverage(cov):
    _section("Historical coverage", "closed 5m bars per watched coin; gaps are reported, not filled")
    if not cov:
        st.info("No history collected yet. Queue a collection job to pull real candles for your watched coins.")
        return
    rows = [{
        "symbol": c.get("symbol"), "first": _ts(c.get("first")), "last": _ts(c.get("last")),
        "bars": c.get("bars"), "observations": c.get("observations"), "gaps": c.get("gaps"),
    } for c in cov[:MAX_ROWS]]
    st.dataframe(rows, hide_index=True, use_container_width=True)


def _render_jobs(jobs, lab):
    _section("Jobs", "collect uses existing watched coins; watchlist is never edited here")
    c1, c2, c3 = st.columns([1, 1, 2])
    pending = any(str(j.get("status")).lower() in ("queued", "running", "retry_wait") for j in jobs or [])
    resumable=any(j.get("kind")=="collect" and j.get("status")=="failed" and j.get("collection") for j in jobs or [])
    for col, kind, label in ((c1, "collect", "Resume collection" if resumable else "Queue collection"), (c2, "train", "Queue training")):
        if col.button(label, key=f"lab_q_{kind}", disabled=pending,
                      help="Disabled while another job is queued, running, or waiting to retry." if pending else None):
            try:
                lab.queue_job(kind)
                st.success(f"{kind.capitalize()} job queued.")
            except Exception as e:  # noqa: BLE001
                _safe_err(f"Queue {kind}", e)
    if resumable:
        if c3.button("Start fresh collection",key="lab_q_fresh",disabled=pending,
                     help="Use the current watchlist and a new 28-day interval instead of resuming the failed job. Saved candles are kept."):
            try:
                lab.queue_job("collect",resume=False)
                st.success("New collection queued for the current watchlist. Existing candles are preserved.")
            except Exception as e:
                _safe_err("Queue fresh collection",e)
    if not jobs:
        st.caption("No jobs yet.")
        return
    rows = [{
        "id": j.get("id"), "kind": j.get("kind"), "status": j.get("status"),
        "created": _ts(j.get("created_at")), "error": _clip(j.get("error")) if j.get("error") else "",
        "retry not before": _ts(j.get("retry_at") or None),
    } for j in jobs[:MAX_ROWS]]
    st.dataframe(rows, hide_index=True, use_container_width=True)
    latest=next((j for j in jobs if j.get("collection")),None)
    if latest:
        state=latest["collection"]
        st.caption(f"Frozen request: {_ts(state['start'])} to {_ts(state['end'])}. "
                   "At most 5 attempts per page before explicit resume is required. "
                   "Finished pages can still contain genuine gaps; no candles are invented.")
        coverage=[]
        for symbol,m in state["markets"].items():
            pages=m["pages"]
            coverage.append({"symbol":symbol,"download":"finished" if m["cursor"]>=state["end"] else "incomplete",
                             "checked through":_ts(m["cursor"]),"completed pages":len(pages),
                             "real bars":sum(p["bars"] for p in pages),
                             "missing in checked pages":sum(p["missing"] for p in pages),
                             "unchecked bars":(state["end"]-m["cursor"])//300,
                             "current page attempts":m["attempts"]})
        st.dataframe(coverage,hide_index=True,use_container_width=True)


def _render_models(models, active, shadow):
    _section("Models", "unseen test-period comparison against rules, flat and momentum baselines")
    if not models:
        st.info("No trained models yet. Collect history, then queue training.")
        return
    summary = []
    for m in models[:MAX_ROWS]:
        tags = []
        if m.get("id") == active:
            tags.append("PAPER")
        if m.get("id") == shadow:
            tags.append("SHADOW")
        summary.append({
            "id": m.get("id"), "created": _ts(m.get("created_at")), "status": m.get("status"),
            "eligible": "yes" if m.get("eligible") else "no", "in use": " ".join(tags),
        })
    st.dataframe(summary, hide_index=True, use_container_width=True)

    ids = [str(m.get("id")) for m in models[:MAX_ROWS]]
    pick = st.selectbox("Inspect model report", ids, key="lab_inspect")
    m = next((x for x in models if str(x.get("id")) == pick), None)
    if not m:
        return
    report = m.get("report") if isinstance(m.get("report"), dict) else {}
    elig = m.get("eligible")
    color = BULL if elig else BEAR
    st.markdown(
        f'<span style="color:{color}">Backend eligibility: {"eligible" if elig else "not eligible"}</span>'
        f'<span style="color:{MUTED}"> -- {_esc(_clip(m.get("eligibility_reason", ""), 200))}</span>',
        unsafe_allow_html=True,
    )
    rows = _metrics_table(report)
    if report.get("splits"):
        st.dataframe([{"period":name,"samples":v["samples"],"from UTC":_ts(v["first"]),"through UTC":_ts(v["last"])}
                      for name,v in report["splits"].items()],hide_index=True)
    if rows:
        st.caption("Test (unseen) metrics: returns, drawdown, turnover, trades, RMSE and more as reported.")
        st.dataframe(rows, hide_index=True, use_container_width=True)
    else:
        st.caption("Report has no tabular test section; see raw report below.")
    meta_keys = ("features", "feature_descriptions", "splits", "sample_splits", "train_range",
                 "test_range", "horizons", "trained_at", "samples")
    meta = {k: report[k] for k in meta_keys if k in report}
    if meta:
        with st.expander("Training metadata (features, dates, sample splits)"):
            st.json(meta)
    with st.expander("Raw model report JSON"):
        try:
            st.code(json.dumps(report, indent=2, default=str)[:20000], language="json")
        except Exception as e:  # noqa: BLE001
            _safe_err("Render report", e)


def _render_selection(models, active, shadow, lab):
    _section("Selection & rollback", "explicit only; model-only PAPER, never live")
    eligible = [str(m.get("id")) for m in models if m.get("eligible")]
    st.markdown(
        f'Paper decision source: <b>{_esc(active or "rules (default)")}</b> &nbsp; '
        f'<span style="color:{MUTED}">Shadow: {_esc(shadow or "none")}</span>',
        unsafe_allow_html=True,
    )
    left, right = st.columns(2)
    with left:
        st.markdown("**PAPER model / rollback**")
        if not eligible:
            st.caption("No eligible versions available. Existing paper selection is not changed automatically; stale/failed selected models block new entries.")
        else:
            pid = st.selectbox("Eligible retained model (pick any to roll back)", eligible, key="lab_paper_pick")
            ok = st.checkbox("I confirm switching PAPER decisions to this model", key="lab_paper_ok")
            if st.button("Select for PAPER", key="lab_paper_btn", disabled=not ok):
                try:
                    lab.select_model(pid, "paper")
                    st.success(f"PAPER now uses model {pid}.")
                except Exception as e:  # noqa: BLE001
                    _safe_err("Select paper model", e)
        ok_r = st.checkbox("I confirm restoring rules-based PAPER decisions", key="lab_rules_ok")
        if st.button("Restore rules", key="lab_rules_btn", disabled=not ok_r or not active):
            try:
                lab.select_model(None, "rules")
                st.success("PAPER restored to rules.")
            except Exception as e:  # noqa: BLE001
                _safe_err("Restore rules", e)
    with right:
        st.markdown("**Shadow model** (predicts, never trades)")
        trained = [str(m.get("id")) for m in models if m.get("status")=="trained"]
        if not trained:
            st.caption("No trained model to shadow.")
        else:
            sid = st.selectbox("Shadow model", trained, key="lab_shadow_pick")
            if st.button("Set shadow", key="lab_shadow_btn"):
                try:
                    lab.select_model(sid, "shadow")
                    st.success(f"Shadow set to {sid}.")
                except Exception as e:  # noqa: BLE001
                    _safe_err("Set shadow", e)


def _render_decisions(decisions):
    _section("Recent model decisions", "shadow and paper predictions with risk outcome")
    if not decisions:
        st.caption("No model decisions recorded yet.")
        return
    rows = []
    for d in decisions[:MAX_ROWS]:
        pred = d.get("prediction") if isinstance(d.get("prediction"), dict) else {}
        rows.append({
            "model": d.get("model_id"), "symbol": d.get("symbol"), "mode": d.get("mode"),
            "action": d.get("action"), "data time": _ts(d.get("data_time")),
            "logged": _ts(d.get("created_at")),
            "prediction": ", ".join(f"{k}={_num(v)}" for k, v in list(pred.items())[:6]),
            "risk": _clip(d.get("risk_result"), 80), "rationale": _clip(d.get("rationale"), 120),
        })
    st.dataframe(rows, hide_index=True, use_container_width=True)


def _body():
    try:
        lab = _lab()
        status = lab.lab_status() or {}
    except Exception as e:  # noqa: BLE001
        _safe_err("Load AI Lab status", e)
        return
    models = status.get("models") or []
    active, shadow = status.get("active_model"), status.get("shadow_model")
    health = status.get("health") or {}
    st.caption("Shadow fills use the next genuine 5-minute bar open after the prediction is logged, then a fixed horizon with stop/target checks. Dynamic exit suggestions are logged separately, not treated as executed fills.")
    if status.get("prospective_rule_ledger"):
        with st.expander("Actual legacy paper ledger since shadow began (not a reconstructed backtest)"):
            st.dataframe(status["prospective_rule_ledger"],hide_index=True)
    if status.get("shadow_summary"):
        with st.expander("Shadow observation totals — separate from the paper account"):
            st.caption("Sum of individual net hypothetical trade returns is not a portfolio return. Unresolved outcomes are not counted as profit.")
            st.json(status["shadow_summary"])
    if health:
        with st.expander("Lab health"):
            st.json({str(k): (_clip(v, 200) if isinstance(v, str) else v) for k, v in health.items()})
    for fn, args in (
        (_render_coverage, (status.get("coverage") or [],)),
        (_render_jobs, (status.get("jobs") or [], lab)),
        (_render_models, (models, active, shadow)),
        (_render_selection, (models, active, shadow, lab)),
        (_render_decisions, (status.get("decisions") or [],)),
    ):
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001
            _safe_err(fn.__name__.replace("_render_", "Render "), e)


def render_lab():
    st.markdown("### AI Lab")
    st.markdown(EXPLAINER)
    frag = getattr(st, "fragment", None)
    if frag is None:
        _body()
        return
    try:
        frag(run_every="15s")(_body)()
    except Exception as e:  # noqa: BLE001
        _safe_err("AI Lab refresh", e)
