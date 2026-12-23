"""AI reasoning feed panel: saved AI explanations, execution outcomes and non-AI blockers."""
import html
from datetime import datetime, timezone

import streamlit as st

MAX_SIGNALS = 30
MAX_BLOCKERS = 12
SHOW_CHOICES = [6, 12, 30]
STYLE = ("<style>.rfeed .sig p{font-size:16px;line-height:1.6;margin-top:8px}"
         ".rfeed .sig{padding:12px 14px;margin-bottom:10px}.rfeed-title{font-size:20px;font-weight:600;margin:2px 0 4px}</style>")
ACTIONS = ["BUY", "SELL", "HOLD"]
OUTCOME = {
    "opened": ("EXECUTED · paper position opened", "up"),
    "blocked": ("NOT EXECUTED · blocked by checks", "dn"),
    "hold": ("NOT EXECUTED · hold, no order", "mut"),
    "sell_evaluated": ("SELL RECORDED · confirm actual closure in trade history", "mut"),
}


def _e(x):
    return html.escape(str(x if x is not None else ""))


def _px(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "--"
    return f"{v:,.2f}" if v >= 10 else (f"{v:,.4f}" if v >= 0.01 else f"{v:,.10f}".rstrip("0"))


def _ts(t):
    try:
        return datetime.fromtimestamp(float(t), tz=timezone.utc).strftime("%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OSError):
        return "--"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def confidence_label(score):
    """Model's self-reported confidence, labelled as subjective, never a probability."""
    s = _num(score)
    if s is None:
        return "Self-rated confidence: not recorded"
    band = "high" if s >= 75 else "moderate" if s >= 50 else "low"
    return f"Self-rated confidence {s:g}/100 ({band}) · model opinion, not a win probability"


def outcome_label(sig):
    ex = sig.get("execution")
    if not isinstance(ex, dict) or not ex.get("status"):
        return ("OUTCOME UNAVAILABLE · explanation only", "mut")
    return OUTCOME.get(str(ex.get("status")), (f"OUTCOME · {str(ex.get('status')).upper()}", "mut"))


def filter_signals(signals, coins, actions):
    rows = [s for s in signals if isinstance(s, dict)]
    rows.sort(key=lambda s: _num(s.get("time")) or 0, reverse=True)
    rows = rows[:MAX_SIGNALS]
    if coins:
        rows = [s for s in rows if s.get("symbol") in coins]
    if actions:
        rows = [s for s in rows if str(s.get("action", "HOLD")).upper() in actions]
    return rows


def _details(sig):
    ex = sig.get("execution") if isinstance(sig.get("execution"), dict) else None
    st.markdown(f"**Exchange / timeframe:** {_e(sig.get('exchange') or '--')} · {_e(sig.get('timeframe') or '--')}  \n"
                f"**Bar:** {_e(_ts(sig.get('bar')))} · **Saved:** {_e(_ts(sig.get('time')))}  \n"
                f"**Stop loss / take profit (proposed):** {_px(sig.get('stop_loss'))} / {_px(sig.get('take_profit'))}")
    if ex:
        req = ex.get("required_confidence")
        st.markdown(f"**Execution check:** {_e(ex.get('status'))} · {_e(ex.get('reason') or 'no reason recorded')}  \n"
                    f"**Checked:** {_e(_ts(ex.get('checked_at')))} · **Profile:** {_e(ex.get('profile') or '--')}"
                    + (f" · **Required confidence:** {_e(req)}" if req is not None else ""))
    else:
        st.caption("Execution outcome unavailable for this signal. A BUY explanation alone does not mean a trade was placed.")
    ev = sig.get("market_evidence")
    if not isinstance(ev, dict) or not ev:
        st.caption("Market evidence not recorded for this signal.")
        return
    st.markdown(f"**Reference price:** {_px(ev.get('reference_price'))} · **Closed bar:** {_e(_ts(ev.get('closed_bar_at')))} · "
                f"**Quote:** {_e(_ts(ev.get('quote_at')))}  \n**Market provider:** {_e(ev.get('provider') or '--')} · **AI model:** {_e(ev.get('model') or '--')}")
    ind = ev.get("indicators") if isinstance(ev.get("indicators"), dict) else {}
    if ind:
        keys = ["close", "rsi", "ema20", "ema50", "ema200", "macd", "macd_signal", "bb_lower", "bb_upper", "volume"]
        st.dataframe([{"indicator": k, "value": "--" if _num(ind.get(k)) is None else f"{_num(ind[k]):,.6g}"}
                      for k in keys if k in ind], hide_index=True, use_container_width=True)
    else:
        st.caption("Indicator snapshot not recorded.")


def render_reasoning_feed(engine):
    st.markdown(STYLE + '<div class="rfeed-title">AI reasoning feed</div>', unsafe_allow_html=True)
    try:
        from reasoning_feed import load_feed
        feed = load_feed(engine.ledger) or {}
        signals = list(feed.get("signals") or [])
        blockers = list(feed.get("blockers") or [])[:MAX_BLOCKERS]
    except Exception:
        st.markdown('<div class="errbox">Reasoning feed unavailable. Saved explanations could not be loaded; '
                    'this is not an empty history. Details are withheld for safety.</div>', unsafe_allow_html=True)
        return
    recent = filter_signals(signals, None, None)
    coins = sorted({str(s.get("symbol")) for s in recent if s.get("symbol")})
    f1, f2, f3 = st.columns([1.4, 1.2, 0.8])
    with f1:
        sel_coins = st.multiselect("Coin", coins, key="rf_coins", placeholder="All coins")
    with f2:
        sel_actions = st.pills("Action", ACTIONS, selection_mode="multi", key="rf_actions") or []
    with f3:
        show = st.segmented_control("Show", SHOW_CHOICES, default=6, key="rf_show") or 6
    matched = filter_signals(signals, sel_coins, sel_actions)
    rows = matched[:show]
    st.caption("PAPER strategy • Explanations are the AI's written view. Execution status shows the recorded paper-engine outcome, not a real-money order.")
    if not recent:
        st.markdown('<div class="empty">No saved AI explanations yet. Enable the paper bot or run Analyze now.</div>', unsafe_allow_html=True)
    elif not rows:
        st.markdown('<div class="empty">No explanations match these filters.</div>', unsafe_allow_html=True)
    if matched:
        st.caption(f"Showing {len(rows)} of {len(matched)} matching (latest {MAX_SIGNALS} saved).")
    for s in rows:
        a = str(s.get("action", "HOLD")).upper()
        cls = "up" if a == "BUY" else "dn" if a == "SELL" else "mut"
        olabel, ocls = outcome_label(s)
        st.markdown(f'<div class="rfeed"><div class="sig {_e(a)}"><div class="h"><span class="{cls}">{_e(a)} · {_e(s.get("symbol") or "--")}</span>'
                    f'<span class="mut">{_e(_ts(s.get("time")))}</span></div>'
                    f'<div class="h" style="margin-top:2px"><span class="{ocls}">{_e(olabel)}</span></div>'
                    f'<div class="mut" style="font-size:11px;margin-top:2px">{_e(confidence_label(s.get("confidence_score")))}</div>'
                    f'<p>{_e(s.get("reasoning") or "No explanation text saved.")}</p></div></div>', unsafe_allow_html=True)
        with st.expander("Details", expanded=False):
            _details(s)
    st.markdown('<div class="sec" style="margin-top:8px"><span>System blockers</span><span>not AI decisions</span></div>', unsafe_allow_html=True)
    st.caption("Non-AI prerequisites and sanitized failures. Check counts are rule checks, not trades or AI decisions.")
    if not blockers:
        st.markdown('<div class="empty">No recent blockers recorded.</div>', unsafe_allow_html=True)
    for b in blockers:
        if not isinstance(b, dict):
            continue
        with st.expander(f"{b.get('symbol') or '--'} · {b.get('category') or 'blocker'} · {_ts(b.get('last'))}"):
            st.markdown(f"**Reason:** {_e(b.get('reason') or 'not recorded')}  \n"
                        f"**Kind:** {_e(b.get('kind') or '--')} · **Exchange / timeframe:** {_e(b.get('exchange') or '--')} · {_e(b.get('timeframe') or '--')}  \n"
                        f"**Bar:** {_e(_ts(b.get('bar')))} · **Rule checks run:** {_e(b.get('checks') if b.get('checks') is not None else '--')}")
            if b.get("evidence"):
                st.json(b["evidence"], expanded=False)
