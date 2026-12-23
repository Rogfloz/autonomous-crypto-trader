"""Owner manual PAPER trading panel. Queues commands only; the worker checks fresh quotes and all risk limits."""
import html
import time
import uuid

import streamlit as st

PENDING_TIMEOUT = 180


def _esc(x):
    return html.escape(str(x if x is not None else ""))


def _ts(t):
    try:
        return time.strftime("%m-%d %H:%M:%S UTC", time.gmtime(float(t)))
    except (TypeError, ValueError, OSError):
        return "--"


def _state(engine, key):
    """Return (pending, result) for the command id stored at key."""
    cid = st.session_state.get(key)
    if not cid:
        return False, None
    try:
        res = engine.command_result(cid)
    except Exception:
        return False, {"unavailable": True}
    if res and res.get("completed_at"):
        return False, res
    started = st.session_state.get(key + "_at", 0)
    if time.time() - started > PENDING_TIMEOUT:
        return False, {"error": "No worker confirmation yet. Check recent results before retrying."}
    return True, res


def _outcome(res):
    if not res:
        return
    if res.get("unavailable"):
        st.info("Status unavailable right now. The command may still be queued; check recent results before retrying.")
        return
    if res.get("error"):
        st.error("Command failed: " + str(res.get("error"))[:200] if isinstance(res.get("error"), str) and "No worker" in res["error"]
                 else "Command failed. Details are withheld for safety.")
        return
    r = res.get("result") or {}
    status, msg = r.get("status", "unknown"), r.get("message", "")
    if status in ("filled", "already_filled", "closed"):
        st.success(f"{status.replace('_', ' ').upper()} · {msg}")
    else:
        st.warning(f"{str(status).upper()} · {msg}")


def _new_request():
    st.session_state["manual_buy_req"] = str(uuid.uuid4())
    for k in ("manual_buy_cmd", "manual_buy_cmd_at"):
        st.session_state.pop(k, None)
    st.session_state["manual_confirm"] = False


def render_manual_trading(engine):
    with st.container(border=True):
        st.markdown('<div class="sec"><span>Manual paper trading · owner orders</span>'
                    '<span>virtual funds · no real orders</span></div>', unsafe_allow_html=True)
        st.caption("Manual buys bypass AI and momentum filters only. Cash, exposure, daily-loss, stop-risk, quote-freshness "
                   "and spread limits still apply. Works while the bot is paused; protective exits keep running. "
                   "The worker checks a fresh quote at execution. Queued is not filled. Orders above limits are rejected, never resized.")
        try:
            universe = sorted(s for s in (engine.scan_view() or {}).get("universe") or [] if str(s).endswith("/USD"))
        except Exception:
            universe = []
        buy_col, sell_col = st.columns([1.4, 1], gap="medium")
        with buy_col:
            st.markdown("**Buy paper position**")
            st.session_state.setdefault("manual_buy_req", str(uuid.uuid4()))
            pending, res = _state(engine, "manual_buy_cmd")
            if not universe:
                st.info("No supported Coinbase USD pairs yet. Wait for the worker scan to populate the universe.")
            sym = st.selectbox("Pair", universe or ["--"], key="manual_symbol", disabled=not universe)
            amount = st.number_input("Dollar spend (includes fees)", min_value=10.0, value=100.0, step=10.0, key="manual_amount")
            a, b = st.columns(2)
            stop = a.number_input("Stop distance %", 0.3, 2.5, 1.0, 0.1, key="manual_stop")
            target = b.number_input("Target distance %", 0.5, 6.0, 2.0, 0.1, key="manual_target")
            ok = st.checkbox("I confirm this is a PAPER order using virtual funds only", key="manual_confirm")
            if st.button("Submitting…" if pending else "Buy paper", key="manual_buy", type="primary",
                         disabled=pending or not ok or not universe):
                try:
                    cid = engine.submit_manual_buy(sym, float(amount), float(stop), float(target),
                                                   st.session_state["manual_buy_req"])
                    st.session_state["manual_buy_cmd"] = cid
                    st.session_state["manual_buy_cmd_at"] = time.time()
                    st.toast("Paper buy queued. Awaiting worker confirmation.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e)[:200] or "Request rejected.")
                except Exception:
                    st.error("Manual buy failed. Details are withheld for safety.")
            if pending:
                st.info("Queued. Awaiting worker execution; not filled yet.")
            elif res:
                _outcome(res)
                st.button("New request", key="manual_new", on_click=_new_request)
        with sell_col:
            st.markdown("**Close paper position**")
            try:
                positions = (engine.account() or {}).get("positions") or []
            except Exception:
                positions = []
            pending_c, res_c = _state(engine, "manual_close_cmd")
            if not positions:
                st.info("No open paper positions to close.")
            else:
                ids = {str(p.get("id")): p for p in positions}
                pid = st.selectbox("Open position", list(ids), key="manual_close_id",
                                   format_func=lambda i: f"{ids[i].get('symbol')} · qty {float(ids[i].get('quantity') or 0):.5f}")
                ok_c = st.checkbox("Confirm full close of this PAPER position", key="manual_close_confirm")
                if st.button("Closing…" if pending_c else "Close paper position", key="manual_close",
                             disabled=pending_c or not ok_c):
                    try:
                        st.session_state["manual_close_cmd"] = engine.close_position(ids[pid].get("id"))
                        st.session_state["manual_close_cmd_at"] = time.time()
                        st.toast("Paper close queued.")
                        st.rerun()
                    except Exception:
                        st.error("Close request failed. Details are withheld for safety.")
            st.caption("Full closes only. No shorts or partial sells.")
            if pending_c:
                st.info("Close queued. Awaiting worker; not closed yet.")
            elif res_c:
                _outcome(res_c)
        st.markdown("**Recent manual command results**")
        try:
            recent = list(engine.recent_manual_commands() or [])[:10]
        except Exception:
            recent = None
            st.warning("Recent manual results unavailable.")
        if recent == []:
            st.caption("No manual commands yet.")
        elif recent:
            rows = []
            for c in recent:
                r = c.get("result") or {}
                rows.append({"Kind": c.get("kind"), "Queued": _ts(c.get("created_at")),
                             "Completed": _ts(c.get("completed_at")) if c.get("completed_at") else "Pending",
                             "Status": "error" if c.get("error") else r.get("status", "pending" if not c.get("completed_at") else "done"),
                             "Message": "Failed; details withheld" if c.get("error") else r.get("message", "")})
            st.dataframe(rows, hide_index=True, use_container_width=True)
