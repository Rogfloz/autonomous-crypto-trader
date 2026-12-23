"""Lightweight-charts builders (TradingView style) and Plotly equity curve."""
import math

import pandas as pd
import plotly.graph_objects as go

from theme import BG, GRID, LINE, TEXT, MUTED, BULL, BEAR, EMA20, EMA50, EMA200


def _base(height):
    return {
        "height": height,
        "layout": {"background": {"type": "solid", "color": BG}, "textColor": MUTED, "fontSize": 11,
                   "fontFamily": "JetBrains Mono, monospace"},
        "grid": {"vertLines": {"color": GRID}, "horzLines": {"color": GRID}},
        "crosshair": {"mode": 0, "vertLine": {"color": "#758696"}, "horzLine": {"color": "#758696"}},
        "rightPriceScale": {"borderColor": LINE},
        "timeScale": {"borderColor": LINE, "timeVisible": True, "secondsVisible": False},
    }


def _ok(v):
    try:
        return v is not None and not math.isnan(float(v))
    except (TypeError, ValueError):
        return False


def _line(df, col):
    return [{"time": int(t), "value": float(v)} for t, v in zip(df["time"], df[col]) if _ok(v)]


def _const(df, value):
    return [{"time": int(df["time"].iloc[0]), "value": float(value)},
            {"time": int(df["time"].iloc[-1]), "value": float(value)}]


def _snap(df, ts):
    """Snap an arbitrary timestamp to the nearest candle open at or before it."""
    times = df["time"].astype(int).values
    ts = int(ts)
    prior = times[times <= ts]
    return int(prior[-1]) if len(prior) else None


def build_charts(df: pd.DataFrame, positions, trades, symbol):
    df = df.dropna(subset=["open", "high", "low", "close"]).sort_values("time")
    last = float(df["close"].iloc[-1]) if len(df) else 1
    precision = max(2, min(12, 4 - math.floor(math.log10(last)))) if last > 0 else 2
    price_format = {"type": "price", "precision": precision, "minMove": 10 ** -precision}
    def price(value):
        return f"{float(value):,.{precision}f}"
    def profit(value):
        amount=float(value)
        return f"{'+' if amount>=0 else '-'}${abs(amount):,.2f}"
    candles = [{"time": int(r.time), "open": float(r.open), "high": float(r.high),
                "low": float(r.low), "close": float(r.close)} for r in df.itertuples()]
    vols = [{"time": int(r.time), "value": float(r.volume),
             "color": (BULL if r.close >= r.open else BEAR) + "80"} for r in df.itertuples()]

    markers = []
    for p in positions:
        if p.get("symbol") != symbol:
            continue
        t = _snap(df, p.get("opened_at", 0))
        if t:
            markers.append({"time": t, "position": "belowBar", "color": BULL, "shape": "arrowUp",
                            "text": f"ENTRY @ {price(p.get('entry', 0))}" +
                                    (f" · Open P/L {profit(p.get('pnl',0))}" if p.get("mark_available") else "")})
    for tr in trades:
        if tr.get("symbol") != symbol:
            continue
        t0 = _snap(df, tr.get("opened_at", 0))
        t1 = _snap(df, tr.get("closed_at", 0))
        if t0:
            markers.append({"time": t0, "position": "belowBar", "color": BULL, "shape": "arrowUp", "text": f"ENTRY @ {price(tr.get('entry', 0))}"})
        if t1:
            markers.append({"time": t1, "position": "aboveBar", "color": BEAR, "shape": "arrowDown",
                            "text": f"EXIT @ {price(tr.get('exit', 0))} · P/L {profit(tr.get('realized',0))}"})
    markers.sort(key=lambda m: m["time"])

    series = [{"type": "Candlestick", "data": candles, "markers": markers,
               "options": {"priceFormat": price_format, "upColor": BULL, "downColor": BEAR, "borderVisible": False,
                           "wickUpColor": BULL, "wickDownColor": BEAR}}]
    for col, color in (("ema20", EMA20), ("ema50", EMA50), ("ema200", EMA200)):
        if col in df:
            series.append({"type": "Line", "data": _line(df, col),
                           "options": {"priceFormat": price_format, "color": color, "lineWidth": 1.5, "priceLineVisible": False,
                                       "lastValueVisible": False, "crosshairMarkerVisible": False}})
    for col in ("bb_upper", "bb_lower"):
        if col in df:
            series.append({"type": "Line", "data": _line(df, col),
                           "options": {"color": "#787B8655", "lineWidth": 1, "priceLineVisible": False,
                                       "lastValueVisible": False, "crosshairMarkerVisible": False}})
    if len(df):
        for p in positions:
            if p.get("symbol") != symbol:
                continue
            for key, color in (("stop_loss", BEAR), ("take_profit", BULL)):
                if _ok(p.get(key)):
                    series.append({"type": "Line", "data": _const(df, p[key]),
                                   "options": {"color": color, "lineWidth": 1, "lineStyle": 2,
                                               "priceLineVisible": False, "lastValueVisible": True,
                                               "crosshairMarkerVisible": False,
                                               "title": "SL" if key == "stop_loss" else "TP"}})

    main = _base(400)
    vol = _base(90)
    vol["rightPriceScale"]["scaleMargins"] = {"top": 0.1, "bottom": 0}
    rsi = _base(120)
    rsi_series = [{"type": "Line", "data": _line(df, "rsi") if "rsi" in df else [],
                   "options": {"color": EMA200, "lineWidth": 1.5, "priceLineVisible": False}}]
    if len(df):
        for lvl, c in ((70, BEAR), (30, BULL)):
            rsi_series.append({"type": "Line", "data": _const(df, lvl),
                               "options": {"color": c + "AA", "lineWidth": 1, "lineStyle": 2,
                                           "priceLineVisible": False, "lastValueVisible": True,
                                           "crosshairMarkerVisible": False}})
    return [
        {"chart": main, "series": series},
        {"chart": vol, "series": [{"type": "Histogram", "data": vols,
                                   "options": {"priceFormat": {"type": "volume"}, "priceLineVisible": False}}]},
        {"chart": rsi, "series": rsi_series},
    ]


def equity_figure(equity):
    fig = go.Figure()
    if equity:
        e = pd.DataFrame(equity)
        e["dt"] = pd.to_datetime(e["time"], unit="s")
        fig.add_trace(go.Scatter(x=e["dt"], y=e["value"], mode="lines", line=dict(color=EMA20, width=1.8),
                                 fill="tozeroy", fillcolor="rgba(41,98,255,0.08)", name="Equity"))
        lo, hi = e["value"].min(), e["value"].max()
        pad = max((hi - lo) * 0.15, 5)
        fig.update_yaxes(range=[lo - pad, hi + pad])
    fig.update_layout(height=280, margin=dict(l=8, r=8, t=10, b=8), paper_bgcolor=BG, plot_bgcolor=BG,
                      font=dict(family="JetBrains Mono, monospace", color=MUTED, size=11), showlegend=False)
    fig.update_xaxes(gridcolor=GRID, linecolor=LINE)
    fig.update_yaxes(gridcolor=GRID, linecolor=LINE, tickprefix="$", color=TEXT)
    return fig
