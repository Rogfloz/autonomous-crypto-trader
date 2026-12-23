"""Paper-strategy pilot panel: momentum scan, watchlist, scope and simulated commission.

Pure UI. Never starts the engine or a scan on import; never arms the bot.
"""
import asyncio
import html
import re
import threading
import time
from datetime import datetime, timezone

import streamlit as st
from strategy import confidence_gate, PROFILES, set_profile

from theme import BULL, BEAR, MUTED, AMBER

MAX_WATCH = 20
MAX_POSITIONS = 15
CANDIDATE_ROWS = 10
_SYM = re.compile(r"^[A-Z0-9]{1,15}/[A-Z0-9]{2,10}$")


def _esc(x):
    return html.escape(str(x if x is not None else ""))


def _err(ctx):
    return f'<div class="errbox">{_esc(ctx)} failed. Details are withheld for safety.</div>'


def _f(v, fmt, dash="--"):
    try:
        return fmt.format(float(v))
    except (TypeError, ValueError):
        return dash


def _ts(t):
    try:
        return datetime.fromtimestamp(float(t), tz=timezone.utc).strftime("%H:%M:%S UTC")
    except (TypeError, ValueError, OSError):
        return "--"


def _vol(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "--"
    for d, s in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= d:
            return f"${v / d:,.2f}{s}"
    return f"${v:,.0f}"


def _run_async(coro_fn):
    """Run an engine coroutine from Streamlit's sync context without a raw dump."""
    res = coro_fn()
    if not asyncio.iscoroutine(res):
        return bool(res)
    box = {}

    def runner():
        try:
            box["v"] = asyncio.run(res)
        except Exception as e:  # noqa: BLE001
            box["e"] = e
    t = threading.Thread(target=runner, daemon=True)
    t.start()
    t.join(timeout=60)
    if "e" in box:
        raise box["e"]
    return bool(box.get("v"))


def _parse_watch(text):
    raw = [s.strip().upper() for s in re.split(r"[,\n\s]+", text or "") if s.strip()]
    seen, out, bad = set(), [], []
    for s in raw:
        if not _SYM.match(s):
            bad.append(s)
        elif s not in seen:
            seen.add(s)
            out.append(s)
    return out, bad


def _candidate_table(cands):
    head = ('<div class="book" style="font-size:11.5px"><div class="row mut" style="border-bottom:1px solid #2A2E39">'
            '<span style="width:22px">#</span><span style="flex:1.4">Symbol</span><span style="flex:1;text-align:right">Score</span>'
            '<span style="flex:1;text-align:right">15m</span><span style="flex:1;text-align:right">24h</span>'
            '<span style="flex:1.2;text-align:right">Vol 24h</span><span style="flex:.8;text-align:right">RSI</span>'
            '<span style="flex:.9;text-align:right">Vol×</span><span style="flex:1.2;text-align:right">Checked</span></div>')
    rows = [head]
    for i in range(CANDIDATE_ROWS):
        if i < len(cands):
            c = cands[i] or {}
            c15, c24 = c.get("change_15m"), c.get("change_24h")

            def col(v):
                try:
                    return BULL if float(v) >= 0 else BEAR
                except (TypeError, ValueError):
                    return MUTED
            rows.append(
                f'<div class="row" style="padding:4px 6px;border-bottom:1px solid #1E222D">'
                f'<span class="mut" style="width:22px">{i + 1:02d}</span>'
                f'<span style="flex:1.4;font-weight:700">{_esc(c.get("symbol"))}</span>'
                f'<span style="flex:1;text-align:right;color:{AMBER}">{_f(c.get("score"), "{:.1f}")}</span>'
                f'<span style="flex:1;text-align:right;color:{col(c15)}">{_f(c15, "{:+.2f}%")}</span>'
                f'<span style="flex:1;text-align:right;color:{col(c24)}">{_f(c24, "{:+.2f}%")}</span>'
                f'<span style="flex:1.2;text-align:right">{_vol(c.get("volume_usd"))}</span>'
                f'<span style="flex:.8;text-align:right">{_f(c.get("rsi"), "{:.0f}")}</span>'
                f'<span style="flex:.9;text-align:right">{_f(c.get("volume_ratio"), "{:.2f}")}</span>'
                f'<span class="mut" style="flex:1.2;text-align:right">{_ts(c.get("checked_at"))}</span></div>')
        else:
            rows.append(f'<div class="row mut" style="padding:4px 6px;border-bottom:1px dashed #2A2E39;opacity:.55">'
                        f'<span style="width:22px">{i + 1:02d}</span><span style="flex:1">— open slot · no qualifying candidate —</span></div>')
    rows.append("</div>")
    return "".join(rows)


def _commission(engine):
    with st.expander("Commission model · hypothetical simulation only", expanded=False):
        st.markdown(
            '<div class="banner"><b>ILLUSTRATION — NOT A CHARGE.</b> This owner-only paper pilot has no '
            'customer accounts or billing. Figures compare a hypothetical customer (30% of new net profit above the high-water mark) '
            'with a hypothetical owner/admin (0%). No real fee is ever taken here.</div>', unsafe_allow_html=True)
        try:
            cs = engine.ledger.commission_summary() or {}
        except Exception:
            st.markdown(_err("Commission summary"), unsafe_allow_html=True)
            return
        gross = cs.get("gross_profit")
        fees = cs.get("fees")
        st.markdown(
            '<div class="kpis">'
            f'<div class="kpi"><div class="k">Cumulative net profit</div><div class="v">{_f(gross, "${:+,.2f}")}</div></div>'
            f'<div class="kpi"><div class="k">High-water mark</div><div class="v">{_f(cs.get("high_water_mark"), "${:,.2f}")}</div></div>'
            f'<div class="kpi"><div class="k">Customer · 30% sim fee</div><div class="v dn">{_f(fees, "${:,.2f}")}</div></div>'
            f'<div class="kpi"><div class="k">Customer keeps (sim)</div><div class="v up">{_f(cs.get("customer_net_profit"), "${:+,.2f}")}</div></div>'
            f'<div class="kpi"><div class="k">Owner/admin · 0% fee</div><div class="v">{_f(cs.get("owner_fee", 0), "${:,.2f}")}</div></div>'
            '</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="kv"><span>Unsettled profit (positions still open or awaiting settlement)</span>'
                    f'<span>{_f(cs.get("unsettled_profit"), "${:+,.2f}")}</span></div>', unsafe_allow_html=True)
        st.caption("Settlement occurs only when every paper position is closed. Only net profit after fees and slippage "
                   "counts, and prior losses must be recovered before any new fee accrues (high-water mark). "
                   "No deposits or withdrawals exist in the pilot. These are cumulative profit figures, not account balances.")
        events = list(cs.get("events") or [])
        if not events:
            st.markdown('<div class="empty">No settlement events yet.</div>', unsafe_allow_html=True)
        else:
            rows = [{"Settled (UTC)": _ts(e.get("settled_at")),
                     "Cumulative profit": e.get("cumulative_profit"),
                     "HWM before": e.get("high_water_before"),
                     "HWM after": e.get("high_water_after"),
                     "New profit": e.get("new_profit"),
                     "Sim fee (30%)": e.get("fee")} for e in events[:50]]
            money = st.column_config.NumberColumn(format="$%.2f")
            st.dataframe(rows, hide_index=True, use_container_width=True, height=min(260, 40 + 35 * len(rows)),
                         column_config={k: money for k in rows[0] if k != "Settled (UTC)"})

def _entry_diagnostics(engine):
    from entry_diagnostics import summary
    from owner_access import require_owner
    require_owner()
    with st.expander("Why paper entries are blocked", expanded=False):
        window = st.selectbox("Entry diagnostic window", [900, 3600, 21600, 86400],
                              format_func=lambda n: {900:"15 minutes",3600:"1 hour",21600:"6 hours",86400:"24 hours"}[n],
                              key="entry_diagnostic_window")
        st.caption("Rule-based paper entries only; learned-model decisions remain in the model lab. "
                   "Records start when this feature is installed, not from historical trades. "
                   "Each check records the first gate that stopped it, not untested later gates. "
                   "Paused bots, unselected coins and scanner rankings are not entry rejections.")
        try:
            result = summary(engine.ledger, window)
        except Exception:
            st.warning("Entry diagnostics are unavailable. Account records are unchanged.")
            return
        if not result["checks"]:
            st.info("No recorded entry checks in this window. The bot may be paused, waiting for a watchlist, "
                    "or using a learned model. This does not mean all rules passed.")
            return
        cols = st.columns(3)
        cols[0].metric("New AI decisions", result["decisions"])
        cols[1].metric("Already-claimed bar checks", result["repeats"])
        cols[2].metric("Recorded entry checks", result["checks"])
        st.caption("Repeated claimed bars never trigger another AI request. Gate checks can repeat before AI analysis; "
                   "distinct bars below deduplicate each market/timeframe/bar/reason within the window. "
                   "A bar can appear under multiple reasons as conditions change. Missing-bar checks are separate.")
        if result["truncated_at"]:
            st.warning("High diagnostic volume reached the storage cap; this window may be incomplete.")
        st.caption(f"Collection began {_ts(result['started'])}. Retention: 24 hours, capped at 200 distinct records per minute.")
        groups = result["groups"]
        if not groups:
            st.info("No blockers recorded in this window; checks may have opened a trade or revisited a claimed bar.")
            return
        st.dataframe([{"Gate": r["category"], "Actual reason": r["reason"], "Checks":r["checks"],
                       "Distinct bars":r["distinct_bars"], "Missing-bar checks":r["unknown_bar_checks"],
                       "Latest example":f"{r['exchange']} · {r['symbol']} · {r['timeframe']}",
                       "Last seen (UTC)":_ts(r["last"])} for r in groups],
                     hide_index=True, use_container_width=True)
        with st.expander("Representative evidence"):
            for row in groups:
                st.write(f"{row['category']} · {row['symbol']} · {_ts(row['last'])}: {row['reason']}")
                st.json(dict(exchange=row["exchange"],timeframe=row["timeframe"],
                             closed_bar_utc=datetime.fromtimestamp(row["bar"],tz=timezone.utc).isoformat() if row["bar"] else None,
                             **row["evidence"]))
PROFILE_NAMES=["normal","relaxed","aggressive","savage"]


def _profiles(engine):
    current=engine.ledger.setting("paper_entry_profile","normal")
    if current not in PROFILE_NAMES: current="normal"
    st.session_state["pilot_profile_select"]=current
    def change_profile():
        set_profile(engine.ledger,st.session_state["pilot_profile_select"])
    selected=st.select_slider("Rules-based PAPER entry profile",PROFILE_NAMES,
                              format_func=str.title,key="pilot_profile_select",on_change=change_profile)
    c=PROFILES[selected]
    st.markdown(f'<div class="kv"><span>{_esc(selected.title())} thresholds</span><span>AI BUY ≥{_esc(c["confidence"])} · '
                f'15m gain ≥{_esc(c["min_gain"])}% · RSI {_esc(c["rsi_min"])}–{_esc(c["rsi_max"])} · '
                f'volume ≥{_esc(c["min_volume_ratio"])}× avg · reward/risk ≥{_esc(c["min_reward_risk"])}</span></div>',
                unsafe_allow_html=True)
    st.caption("Profiles change only rules-bot entry filters and never place an order by themselves. Price above rising EMA20, 15-position cap, "
               "cash/exposure/daily-loss/stop-risk/spread limits, the 60-minute protective time exit and cooldown are identical in all profiles. "
               "AI confidence is a subjective score, not a win probability. Looser profiles never force a BUY or bypass the AI, "
               "and more aggression may lose more virtual money. Profiles do not affect learned-model control or manual orders. All profiles are paper only.")
    if selected!="normal":
        st.warning(f"{selected.title()} PAPER profile active. Unproven; may lose virtual funds.")


def render_pilot(engine):
    """Render the pilot panel. Safe inside a run_every fragment."""
    gate=confidence_gate(engine.ledger)
    try:
        view = engine.scan_view() or {}
    except Exception:
        view = {}
        st.markdown(_err("Scanner status"), unsafe_allow_html=True)

    cands = [c for c in (view.get("candidates") or []) if isinstance(c, dict) and c.get("symbol")]
    server_watch = list(view.get("watchlist") or [])
    busy = bool(view.get("busy"))
    universe = view.get("universe") or []

    with st.container(border=True):
        st.markdown('<div class="sec"><span>Strategy pilot · owner-only paper account</span>'
                    '<span>simulated funds · no real orders</span></div>', unsafe_allow_html=True)

        # Risk summary
        st.markdown(
            '<div class="kpis">'
            f'<div class="kpi"><div class="k">Position cap</div><div class="v">{MAX_POSITIONS} max</div></div>'
            '<div class="kpi"><div class="k">Default timeframe</div><div class="v">5m · day</div></div>'
            f'<div class="kpi"><div class="k">Entry gate</div><div class="v up">AI BUY ≥ {gate}</div></div>'
            f'<div class="kpi"><div class="k">Watchlist</div><div class="v">{len(server_watch)}/{MAX_WATCH}</div></div>'
            f'<div class="kpi"><div class="k">Liquidity eligible</div><div class="v">{_esc(view.get("eligible_count", 0))}</div></div>'
            '</div>', unsafe_allow_html=True)
        st.caption("Day-trading defaults: 5-minute bars, at most 15 concurrent paper positions. Each entry also needs fresh "
                   "quotes and must pass spread, fee/slippage cost and per-trade risk gates; stop-loss/take-profit exits stay monitored.")
        _entry_diagnostics(engine)

        # Scope selector
        scope_now = getattr(engine, "trading_scope", "watchlist")
        opts = ["watchlist", "chart"]
        labels = {"watchlist": "Watchlist scan — bot evaluates every watchlist coin",
                  "chart": "Chart only — bot evaluates just the coin on screen"}
        if "pilot_scope" not in st.session_state:
            st.session_state["pilot_scope"] = scope_now if scope_now in opts else "watchlist"
        scope = st.radio("Paper execution scope", opts, key="pilot_scope", format_func=labels.get, horizontal=True)
        if scope != scope_now:
            try:
                engine.set_trading_scope(scope)
                st.toast(f"Execution scope set to {scope}.")
            except Exception:
                st.markdown(_err("Scope change"), unsafe_allow_html=True)
        _profiles(engine)
        if engine.ledger.setting("paper_entry_profile","normal")=="normal" and gate==60:
            st.warning("Temporary relaxed PAPER test: AI BUY ≥60; 15m gain ≥0.05%; RSI 40–85; volume ≥0.1× average; net reward/risk ≥0.5. Rising EMA20 and price above EMA20 still required. Normal filters restore after one new rules-based paper buy. This is an execution experiment, not a profitability test.")
            if st.button("End test — restore 80 now"):
                engine.ledger.set_setting("entry_gate_trial",False)
                st.rerun()
        elif engine.ledger.setting("paper_entry_profile","normal")=="normal" and engine.ledger.setting("entry_gate_trial_result"):
            result=engine.ledger.setting("entry_gate_trial_result")
            st.success(f"Paper buy verified for {result['symbol']}. Normal entry filters restored (AI BUY ≥80). Closed trades appear in Trade history, not Open positions.")
        st.caption(f"Entry gate: AI BUY ≥ {gate}. Scanning only ranks candidates. Entries require fresh "
                   "quotes that clears the spread, cost and risk gates. In watchlist mode, changing the chart coin above does "
                   "not alter the watchlist or what the bot trades.")

        left, right = st.columns([1.6, 1], gap="small")
        following=engine.ledger.setting("follow_scanner",False)
        chosen=st.toggle("Automatically follow fresh scanner candidates",value=following,disabled=scope=="chart")
        if chosen!=following:
            engine.set_follow_candidates(chosen)
            st.rerun()
        st.caption("In Watchlist scan mode, automatic selection replaces the trading watchlist with up to 20 fresh ranked candidates. "
                   "Stale candidates are removed; open positions remain monitored even after removal. "
                   "Turn this off to restore your saved manual list. Saving a manual list also turns this off. "
                   "Candidates still need AI and risk approval—selection does not place a trade.")
        with left:
            st.markdown(f'<div class="sec"><span>Entry-ready momentum · top {CANDIDATE_ROWS}</span>'
                        f'<span>{_esc(view.get("status") or "idle")} · {_esc(len(universe))} scanned · '
                        f'{_ts(view.get("updated_at")) if view.get("updated_at") else "never"}</span></div>',
                        unsafe_allow_html=True)
            if view.get("error"):
                st.markdown('<div class="errbox">Last scan reported a problem; results may be partial. Try again shortly.</div>',
                            unsafe_allow_html=True)
            st.markdown(_candidate_table(cands[:CANDIDATE_ROWS]), unsafe_allow_html=True)
            st.caption("Passed momentum screening only—not approved BUYs. Fresh quotes, AI confidence and all risk gates still apply.")
            st.subheader("Building momentum · observation only")
            st.caption("Up to 20 liquid markets with a positive 15-minute move, price above EMA20 and rising EMA20. "
                       "These still fail entry-momentum conditions. Ranked by 15-minute gain, not AI confidence. "
                       "They are never automatically added to the trading watchlist from this list.")
            developing=[r for r in view.get("developing",[]) if 0<=time.time()-r.get("checked_at",0)<300]
            if developing:
                st.dataframe([{"Coin":r["symbol"],"15m gain %":round(r["change_15m"],2),
                    "RSI":round(r["rsi"],1),"Volume / average":round(r["volume_ratio"],2),
                    "Not entry-ready because":r["blockers"],
                    "Candle start UTC":time.strftime("%H:%M:%S",time.gmtime(r["candle_at"])),
                    "Checked UTC":time.strftime("%H:%M:%S",time.gmtime(r["checked_at"]))}
                    for r in developing],hide_index=True,use_container_width=True)
            else:
                st.info("No fresh developing setups from the latest scan. Missing or stale market data is not treated as momentum.")
            b1, b2 = st.columns(2)
            if b1.button("Scanning…" if busy else "Scan market now", key="pilot_scan", disabled=busy,
                         use_container_width=True, type="primary"):
                try:
                    ok = _run_async(engine.request_scan)
                    st.toast("Scan started." if ok else "A scan is already running or was rate-limited.")
                except Exception:
                    st.toast("Scan request failed. Details withheld for safety.")
            def _fill():
                try:
                    filled = list(engine.fill_watchlist() or [])
                    st.session_state["pilot_watch_text"] = "\n".join(filled)
                    st.session_state["pilot_watch_sync"] = filled
                    st.toast(f"Watchlist now {len(filled)} coins from eligible ranked results.")
                except Exception:
                    st.toast("Watchlist fill failed. Details withheld for safety.")
            b2.button("Add top candidates to watchlist", key="pilot_fill", disabled=busy or not cands,
                      use_container_width=True, on_click=_fill)

        with right:
            st.markdown(f'<div class="sec"><span>Watchlist editor</span><span>max {MAX_WATCH}</span></div>',
                        unsafe_allow_html=True)
            # Only sync from server when it changed AND the user has no pending edit.
            text_key, sync_key = "pilot_watch_text", "pilot_watch_sync"
            last_sync = st.session_state.get(sync_key)
            pending = text_key in st.session_state and _parse_watch(st.session_state[text_key])[0] != (last_sync or [])
            if last_sync != server_watch and not pending:
                st.session_state[text_key] = "\n".join(server_watch)
                st.session_state[sync_key] = server_watch
            st.text_area("Symbols (one per line, e.g. BTC/USD)", key=text_key, height=230)
            parsed, bad = _parse_watch(st.session_state.get(text_key, ""))
            over = len(parsed) > MAX_WATCH
            st.markdown(f'<div class="kv"><span>Entered</span><span class="{"dn" if over else ""}">'
                        f'{len(parsed)}/{MAX_WATCH}</span></div>', unsafe_allow_html=True)
            if over:
                st.markdown(f'<div class="errbox">Watchlist holds at most {MAX_WATCH} coins — remove {len(parsed) - MAX_WATCH}.</div>',
                            unsafe_allow_html=True)
            if bad:
                st.markdown(f'<div class="errbox">Unrecognised format: {_esc(", ".join(bad[:5]))}. Use BASE/QUOTE.</div>',
                            unsafe_allow_html=True)
            s1, s2 = st.columns(2)
            if s1.button("Save watchlist", key="pilot_save", disabled=over or bool(bad), use_container_width=True):
                try:
                    engine.set_watchlist(parsed)
                    st.session_state[sync_key] = parsed
                    st.toast(f"Watchlist saved · {len(parsed)} coins.")
                except ValueError:
                    st.toast("Watchlist rejected: check the count and symbols are supported.")
                except Exception:
                    st.toast("Watchlist save failed. Details withheld for safety.")
            def _discard():
                st.session_state[text_key] = "\n".join(server_watch)
                st.session_state[sync_key] = server_watch
            s2.button("Discard edits", key="pilot_discard", use_container_width=True, on_click=_discard)
            st.caption("Only coins genuinely returned by the exchange are tradable; nothing is invented. "
                       "Edits stay pending across auto-refresh until saved or discarded.")

    if view.get("watchlist_status"):
        st.dataframe(view["watchlist_status"],hide_index=True,use_container_width=True,
                     column_config={"last_check":st.column_config.NumberColumn("Last check (Unix UTC)",format="%.0f")})
    st.caption("Normal profile (relaxed mode overrides only the entry filters listed in its warning): "
               "60-minute time exit when a fresh quote is available; 15-minute re-entry cooldown; "
               "5% maximum allocation per trade, 75% total exposure, 0.5% stop-risk budget; "
               "2% daily realized-loss limit blocks new entries. Entry spread ≤0.30%; net reward/risk ≥1.5. "
               "Scanning considers Coinbase USD spot coins with ≥$1m 24h volume, ≥0.2% 15m gain, rising EMA20, RSI 45–72 and above-average volume. "
               "Momentum scores are rankings, not AI confidence. Scans and entries are polled, not instantaneous; software exits require the process and fresh quotes.")
    _commission(engine)
