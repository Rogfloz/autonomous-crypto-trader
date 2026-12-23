"""AJS Innovation$ — precision crypto paper-trading workstation."""
import html
import time
from datetime import datetime, timezone

import pandas as pd
import streamlit as st
from streamlit_lightweight_charts import renderLightweightCharts

from chart import build_charts, equity_figure
from engine import get_engine
from market import PERIODS
from trades_panel import render_open_trades
from pilot_panel import render_pilot
from manual_trade_panel import render_manual_trading
from reasoning_panel import render_reasoning_feed
from trade_history_panel import render_trade_history
from catalog import display_name, quote_for
from theme import CSS, BULL, BEAR, EMA20, EMA50, EMA200
from owner_access import require_owner
from cadence import SCAN_SECONDS,SCAN_STALE_SECONDS

st.set_page_config(page_title="Autonomous Crypto Trader by AJS Innovation$", layout="wide", initial_sidebar_state="collapsed")
require_owner()
st.markdown(CSS, unsafe_allow_html=True)

engine = get_engine()
page=st.radio("Workspace",["Trading terminal","AI Lab"],horizontal=True,key="workspace_page")
if page=="AI Lab":
    from lab_panel import render_lab
    render_lab()
    st.stop()
EXCHANGES = {"Coinbase": "coinbase", "Binance": "binance", "Bybit": "bybit"}
MODES = ["Paper Trading Account", "Live Account"]


def esc(x):
    return html.escape(str(x if x is not None else ""))


def safe_err(_exc=None, ctx="Request"):
    # Never surface raw exception text: it may contain keys, URLs or account identifiers.
    return f"{ctx} failed. The engine reported an error; details are withheld for safety."


def money(v):
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return "--"


def px(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "--"
    return f"{v:,.2f}" if v >= 10 else (f"{v:,.4f}" if v >= 0.01 else f"{v:,.10f}".rstrip("0"))


def ts(t):
    try:
        return datetime.fromtimestamp(float(t), tz=timezone.utc).strftime("%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return "--"


# ---------------- Top controls (outside fragment) ----------------
saved=engine.ledger.setting("chart_selection",["coinbase","BTC/USD","5m"])
st.session_state.setdefault("exchange",next((k for k,v in EXCHANGES.items() if v==saved[0]),"Coinbase"))
st.session_state.setdefault("symbol",saved[1])
st.session_state.setdefault("tf",saved[2])
c0, c1, c2, c3, c4 = st.columns([1.5, 1.1, 0.9, 2.2, 1.6])
with c0:
    st.markdown('<div class="brand"><div class="mark"></div><div><b>Autonomous Crypto Trader</b>'
                '<span>BY AJS INNOVATION$</span></div></div>', unsafe_allow_html=True)
with c2:
    ex_label = st.selectbox("Exchange", list(EXCHANGES), key="exchange")
    exchange = EXCHANGES[ex_label]
with c1:
    catalog = engine.market.catalog(exchange)
    pairs = catalog["symbols"]
    if st.session_state.get("symbol") not in pairs:
        st.session_state["symbol"] = pairs[0]
    symbol = st.selectbox("Pair · type to search", pairs, key="symbol", format_func=display_name)
with c3:
    available_tf = engine.market.timeframes(exchange)
    if st.session_state.get("tf") not in available_tf:
        st.session_state["tf"] = "15m"
    tf = st.pills("Timeframe", available_tf, key="tf") or "15m"
with c4:
    mode = st.selectbox("Account", MODES, key="mode")
is_live_mode = mode == "Live Account"
st.caption(f'{len(pairs):,} {"active " + quote_for(exchange) + " spot pairs" if catalog["source"] == "live" else "offline / cached pairs"} · {catalog["message"]}')

# Bot controls
b1, b2, b3, b4 = st.columns([2.2, 1.1, 1.1, 3.1])
with b1:
    def change_running():
        engine.configure(enabled=st.session_state["bot"],exchange=exchange,symbol=symbol,timeframe=tf)
    want = st.toggle("Start paper trading bot", value=bool(getattr(engine, "enabled", False)), key="bot",
                     on_change=change_running,
                     disabled=is_live_mode, help="ON runs the paper strategy in the scope selected below: 20-coin watchlist or chart only. OFF stops new entries; stop-loss, take-profit and timed exits remain monitored. Never places real-money orders.")
if not is_live_mode and st.session_state.get("_cfg") != (exchange,symbol,tf):
    engine.ledger.set_setting("chart_selection",[exchange,symbol,tf])
st.session_state["_cfg"] = (exchange, symbol, tf)
st.caption("Paper pilot: watchlist mode trades eligible Coinbase watchlist coins independently of the chart; chart-only mode follows the selected pair. ON with an empty watchlist seeds up to 20 recent momentum candidates. OFF pauses new entries, not protective exits.")

with b2:
    if st.button("Analyze now", disabled=is_live_mode, use_container_width=True):
        try:
            s = engine.analyze(exchange, symbol, tf)
            st.session_state["_last_analysis"] = s
        except Exception as e:
            st.session_state["_last_analysis"] = {"error": safe_err(e, "Analysis")}
        st.session_state["_analysis_market"] = (exchange, symbol, tf)
with b3:
    on = getattr(engine, "enabled", False)
    st.markdown(f'<div style="padding-top:6px"><span class="badge {"on" if on else "off"}">'
                f'BOT {"RUNNING" if on else "IDLE"}</span></div>', unsafe_allow_html=True)
with b4:
    st.markdown(f'<div class="mut" style="padding-top:8px;font-size:12px;font-family:JetBrains Mono">'
                f'{esc(getattr(engine, "status", ""))}</div>', unsafe_allow_html=True)

la = st.session_state.get("_last_analysis")
if la and st.session_state.get("_analysis_market") == (exchange, symbol, tf):
    if la.get("error"):
        st.markdown(f'<div class="errbox">{esc(la["error"])}</div>', unsafe_allow_html=True)
    else:
        a = str(la.get("action", "HOLD")).upper()
        cls = "up" if a == "BUY" else "dn" if a == "SELL" else "mut"
        st.markdown(f'<div class="tick" style="gap:16px"><span class="k">Manual analysis</span>'
                    f'<span class="v {cls}">{esc(a)}</span><span class="v">conf {esc(la.get("confidence_score"))}</span>'
                    f'<span class="v">SL {px(la.get("stop_loss"))}</span><span class="v">TP {px(la.get("take_profit"))}</span>'
                    f'<span class="mut" style="font-size:12px">{esc(la.get("reasoning"))}</span></div>',
                    unsafe_allow_html=True)


# ---------------- Live account view (honest, no balances) ----------------
def live_panel():
    try:
        ls = engine.live_status(exchange)
    except Exception as e:
        ls = {"configured": False, "message": safe_err(e, "Live status check")}
    configured = bool(ls.get("configured"))
    st.markdown(f'<div class="banner"><b>LIVE ACCOUNT — {"CREDENTIALS DETECTED" if configured else "UNAVAILABLE"}</b><br>'
                f'{esc(ls.get("message", ""))}</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown('<div class="sec">Paper-only build</div>', unsafe_allow_html=True)
        st.info("Real-money trading is disabled, including the standalone live runner. "
                "No exchange credentials are needed for public Coinbase data. "
                "Switch to Paper Trading Account for virtual balances and trades. "
                "No performance commissions are collected.")


# ---------------- Auto-refreshing terminal ----------------
@st.fragment(run_every="15s")
def terminal(exchange, symbol, tf, live_mode):
    health=engine.health()
    heartbeat=health.get("heartbeat",0)
    st.caption("Autonomous Crypto Trader by AJS Innovation$ · PAPER ONLY · No real orders or charges")
    if not live_mode:
        try:
            render_trade_history(acct.get("trades") or [], ts)
        except Exception as e:
            st.error(safe_err(e, "Past trade history"))
    st.caption("Targets: positions and dashboard 15s · watchlist 60s · full-market scans 5 minutes after candle close. Closed 5-minute strategy unchanged. Slow requests skip missed updates; no catch-up trades.")
    scan=engine.scan_view()
    if scan.get("busy") and time.time()-scan.get("last_attempt",time.time())>SCAN_SECONDS:
        st.warning("Full-market scan delayed: the current attempt has exceeded 5 minutes. It resumes without overlapping scans.")
    if health.get("watchlist_busy") and time.time()-health.get("watchlist_started",time.time())>60:
        st.warning("Watchlist checks are taking longer than the 60-second target. No overlapping batch is queued; position monitoring remains separate.")
    if health.get("watchlist_completed"):
        st.caption("Last completed watchlist check: "+time.strftime("%Y-%m-%d %H:%M:%S UTC",time.gmtime(health["watchlist_completed"])))
    if scan.get("error"):
        st.warning(scan["error"]+" Provider retries are backed off.")
    if health.get("cycle_seconds",0)>15:
        st.warning(f"Monitoring delayed: the last worker cycle took {health['cycle_seconds']:.1f}s.")
    if heartbeat and time.time()-heartbeat>30:
        st.warning("Heartbeat delayed: more than 30 seconds since the last completed worker cycle.")
    st.write(f"Saved state: {'RUNNING' if engine.enabled else 'PAUSED'} · "
             f"Worker heartbeat: {time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime(heartbeat)) if heartbeat else 'Not received'} · "
             f"Last successful scan: {time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime(health['last_scan'])) if health.get('last_scan') else 'No successful scan yet'}")
    if time.time()-heartbeat>90: st.warning("Worker heartbeat is stale. Saved settings remain intact; unattended operation is not currently confirmed.")
    if engine.enabled and health.get("last_scan") and time.time()-health["last_scan"]>SCAN_STALE_SECONDS:
        st.warning("Full-market scan overdue: no completed pass for more than 7 minutes (5-minute schedule plus 2-minute completion allowance). Trading still requires fresh quotes and risk checks.")
    with st.expander("Recent command results"):
        with engine.ledger.connect() as db:
            commands=[dict(r) for r in db.execute("SELECT kind,created_at,completed_at,error FROM commands ORDER BY created_at DESC LIMIT 10")]
        st.dataframe(commands,hide_index=True)
    with st.expander("Background Coinbase collector", expanded=False):
        try:
            health = engine.collector_health()
            st.write(f"Collector: {health['state']} · public data only · no real orders")
            st.caption("Runs without an open dashboard while the service is running. "
                       "Local SQLite storage does not survive redeployment.")
            rows = [dict(symbol=s, **values) for s, values in health.get("markets", {}).items()]
            for row in rows:
                for field in ("last_success", "next_attempt"):
                    value = row.get(field)
                    row[field] = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(value)) if value else "Pending"
            if rows:
                st.dataframe(rows, hide_index=True, use_container_width=True)
            else:
                st.warning("Collector has not started. Start the combined service to collect in the background.")
        except Exception:
            st.warning("Collector health unavailable. Check service logs and local storage.")
    # Keep the all-trades monitor visible even if the selected chart feed fails.
    with st.container(border=True):
        render_reasoning_feed(engine)
    if not live_mode:
        try:
            render_manual_trading(engine)
        except Exception as e:
            st.error(safe_err(e,"Manual paper trading"))
        render_pilot(engine)
        try:
            render_open_trades(engine.account(),engine.enabled,engine.status)
        except Exception as e:
            st.error(safe_err(e,"Open trades"))
    try:
        snap = engine.snapshot(exchange, symbol, tf)
    except Exception as e:
        st.markdown(f'<div class="errbox">{esc(safe_err(e, "Market data"))}</div>', unsafe_allow_html=True)
        return
    try:
        acct = engine.account()
    except Exception as e:
        acct = {}
        st.markdown(f'<div class="errbox">{esc(safe_err(e, "Account"))}</div>', unsafe_allow_html=True)

    tk = snap.get("ticker") or {}
    source = snap.get("source", "unavailable")
    if source == "unavailable":
        st.warning("Real market data is temporarily unavailable for this pair. Retrying automatically; no simulated prices are shown.")
        st.caption(snap.get("error", ""))
        return
    if snap.get("stats_note"):
        st.caption(snap["stats_note"])
    pct = tk.get("percentage")
    try:
        pctf = float(pct)
    except (TypeError, ValueError):
        pctf = 0.0
    dcls = "up" if pctf >= 0 else "dn"
    age = max(0, time.time() - float(snap.get("updated_at") or time.time()))
    if age>30:
        st.warning(f"Market quote delayed/stale: last successful fetch {age:.0f}s ago. Dashboard refreshes do not create new provider quotes.")
    st.markdown(
        f'<div class="tick"><div><div class="k">{esc(symbol)} · {esc(exchange.upper())} · {esc(tf)}</div>'
        f'<div class="px {dcls}">{px(tk.get("last"))}</div></div>'
        f'<div><div class="k">24h change</div><div class="v {dcls}">{f"{pctf:+.2f}%" if pct is not None else "—"}</div></div>'
        f'<div><div class="k">24h high</div><div class="v">{px(tk.get("high"))}</div></div>'
        f'<div><div class="k">24h low</div><div class="v">{px(tk.get("low"))}</div></div>'
        f'<div><div class="k">Feed</div><span class="badge {"live" if source == "live" else "demo"}">'
        f'{"LIVE MARKET DATA" if source == "live" else "REAL DATA · DEGRADED"}</span></div>'
        f'<div><div class="k">Updated</div><div class="v mut">{age:.0f}s ago</div></div></div>',
        unsafe_allow_html=True)

    if source != "live":
        st.warning("Real exchange data only. The feed is degraded or stale; displayed data may be from the last successful request. Trading is paused until fresh data returns.")
    if source == "live":
        last_trade = snap.get("last_trade_at")
        if last_trade:
            trade_age = max(0, time.time()-last_trade)
            st.caption(f"Coinbase last trade: {trade_age / 60:.1f} minutes ago. The price above is the last executed trade, not an estimated price." if exchange == "coinbase" else f"Last trade: {trade_age / 60:.1f} minutes ago.")
        if snap.get("market_notice"):
            st.info(snap["market_notice"])
        candles = snap.get("candles")
        if candles is not None:
            closed = candles[candles.time + PERIODS[tf] <= time.time()]
            if len(closed) < 200:
                st.caption(snap.get("history_notice") or f"Insufficient real history: {len(closed)}/200 closed bars for EMA 200 / AI analysis. Quiet markets and new listings may have too few real bars; gaps are never filled with invented candles.")
    if snap.get("error"):
        st.caption(snap["error"])

    if live_mode:
        live_panel()
        positions, trades = [], []
    else:
        positions = acct.get("positions") or []
        trades = acct.get("trades") or []
        wr = acct.get("win_rate")
        pf = acct.get("profit_factor")
        dd = acct.get("max_drawdown")

        def num(v, fmt):
            try:
                return fmt.format(float(v))
            except (TypeError, ValueError):
                return "--"
        st.markdown(
            '<div class="kpis">'
            f'<div class="kpi"><div class="k">Paper balance</div><div class="v">{money(acct.get("balance"))}</div></div>'
            f'<div class="kpi"><div class="k">Win rate</div><div class="v">{num(wr, "{:.1f}%")}</div></div>'
            f'<div class="kpi"><div class="k">Profit factor</div><div class="v">{num(pf, "{:.2f}")}</div></div>'
            f'<div class="kpi"><div class="k">Max drawdown</div><div class="v dn">{num(dd, "{:.2f}%")}</div></div>'
            f'<div class="kpi"><div class="k">Open positions</div><div class="v">{len(positions)}</div></div>'
            '</div>', unsafe_allow_html=True)

    left, right = st.columns([3.2, 1.15], gap="small")
    with left:
        df = snap.get("candles")
        st.markdown(f'<div class="legend"><span><i style="background:{EMA20}"></i>EMA 20</span>'
                    f'<span><i style="background:{EMA50}"></i>EMA 50</span>'
                    f'<span><i style="background:{EMA200}"></i>EMA 200</span>'
                    f'<span><i style="background:{BULL}"></i>TP</span><span><i style="background:{BEAR}"></i>SL</span>'
                    f'<span>BB 20/2 · VOL · RSI 14 (70/30)</span></div>', unsafe_allow_html=True)
        if isinstance(df, pd.DataFrame) and len(df):
            try:
                renderLightweightCharts(build_charts(df, [p for p in positions if p.get("exchange") == exchange], [t for t in trades if t.get("exchange") == exchange], symbol),
                                        key=f"lw_{exchange}_{symbol}_{tf}_{len(df)}_{int(df['time'].iloc[-1])}")
            except Exception as e:
                st.markdown(f'<div class="errbox">{esc(safe_err(e, "Chart render"))}</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty" style="height:420px;padding-top:190px">Waiting for candles…</div>',
                        unsafe_allow_html=True)

        if not live_mode:
            t1, t2 = st.tabs(["Open positions", "Performance"])
            with t1:
                if not positions:
                    st.markdown('<div class="empty">No open paper positions. The bot opens one when a BUY signal '
                                'clears its confidence threshold on live data.</div>', unsafe_allow_html=True)
                for p in positions:
                    pnl = float(p.get("pnl") or 0)
                    cc = st.columns([1.2, 1, 1, 1, 1, 1, 1, 0.9])
                    cc[0].markdown(f"**{esc(p.get('symbol'))}** <span class='mut'>{esc(p.get('exchange'))}</span>",
                                   unsafe_allow_html=True)
                    cc[1].markdown(f"<span class='mut'>Entry</span> {px(p.get('entry'))}", unsafe_allow_html=True)
                    cc[2].markdown(f"<span class='mut'>Last known</span> {px(p.get('mark')) if p.get('mark_available') else '—'}", unsafe_allow_html=True)
                    cc[3].markdown(f"<span class='mut'>Qty</span> {float(p.get('quantity') or 0):.5f}", unsafe_allow_html=True)
                    cc[4].markdown(f"<span class='dn'>SL {px(p.get('stop_loss'))}</span>", unsafe_allow_html=True)
                    cc[5].markdown(f"<span class='up'>TP {px(p.get('take_profit'))}</span>", unsafe_allow_html=True)
                    cc[6].markdown(f"<span class='{'up' if pnl >= 0 else 'dn'}'>{f'{pnl:+,.2f}' if p.get('mark_available') else 'Awaiting price'}</span>", unsafe_allow_html=True)
                    if cc[7].button("Close", key=f"close_{p.get('id')}"):
                        try:
                            engine.close_position(p.get("id"))
                            st.toast("Paper close queued. The worker will check a fresh quote; see Recent command results for confirmation.")
                        except Exception as e:
                            st.toast(safe_err(e, "Close position"))
                        st.rerun(scope="fragment")
                if positions:
                    pdf = pd.DataFrame(positions)
                    st.download_button("Download positions CSV", pdf.to_csv(index=False), "open_positions.csv",
                                       "text/csv", key=f"dlp_{len(pdf)}")
            with t2:
                eq = acct.get("equity") or []
                if len(eq) < 2:
                    st.markdown('<div class="empty">Equity curve appears after the account records activity.</div>',
                                unsafe_allow_html=True)
                else:
                    st.plotly_chart(equity_figure(eq), use_container_width=True, config={"displayModeBar": False})

    with right:
        with st.container(border=True):
            book = snap.get("book") or {}
            asks = (book.get("asks") or [])[:10]
            bids = (book.get("bids") or [])[:10]
            st.markdown(f'<div class="sec"><span>Order book</span><span>{"live" if source == "live" else "degraded"}</span></div>',
                        unsafe_allow_html=True)
            if not asks and not bids:
                st.markdown('<div class="empty">Book unavailable.</div>', unsafe_allow_html=True)
            else:
                mx = max([float(q) for _, q in asks + bids] or [1]) or 1
                rows = ['<div class="book"><div class="row mut"><span>Price</span><span>Size</span></div>']
                for p_, q in reversed(asks):
                    rows.append(f'<div class="row"><div class="bar" style="width:{float(q)/mx*100:.1f}%;background:{BEAR}"></div>'
                                f'<span class="dn">{px(p_)}</span><span>{float(q):.4f}</span></div>')
                rows.append(f'<div class="mid {dcls}">{px(tk.get("last"))}</div>')
                for p_, q in bids:
                    rows.append(f'<div class="row"><div class="bar" style="width:{float(q)/mx*100:.1f}%;background:{BULL}"></div>'
                                f'<span class="up">{px(p_)}</span><span>{float(q):.4f}</span></div>')
                rows.append("</div>")
                st.markdown("".join(rows), unsafe_allow_html=True)

        with st.container(border=True):
            if live_mode:
                st.markdown('<div class="sec"><span>Live summary</span></div><div class="empty">Unavailable pending '
                            'credentials. Paper figures are not shown here.</div>', unsafe_allow_html=True)
            else:
                st.markdown('<div class="sec"><span>Paper summary</span><span>simulated funds</span></div>',
                            unsafe_allow_html=True)
                st.caption("Virtual USD ledger; USD and USDT quotes are treated as 1:1 for paper simulation only. Live orders use the actual quote balance and exchange fees.")
                realized = sum(float(t.get("realized") or 0) for t in trades)
                unreal = sum(float(p.get("pnl") or 0) for p in positions)
                for k, v, c in (("Balance", money(acct.get("balance")), ""),
                                ("Cash", money(acct.get("cash")), ""),
                                ("Realized P&L", f"{realized:+,.2f}", "up" if realized >= 0 else "dn"),
                                ("Unrealized P&L", f"{unreal:+,.2f}", "up" if unreal >= 0 else "dn"),
                                ("Closed trades", str(len(trades)), ""),
                                ("Starting capital", "$10,000.00", "mut")):
                    st.markdown(f'<div class="kv"><span>{k}</span><span class="{c}">{v}</span></div>',
                                unsafe_allow_html=True)


terminal(exchange, symbol, tf, is_live_mode)
