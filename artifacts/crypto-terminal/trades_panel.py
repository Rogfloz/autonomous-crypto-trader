"""Read-only, account-wide open paper trades monitor."""
import pandas as pd
import streamlit as st
from strategy import CONFIDENCE

def position_rows(positions):
    rows=[]
    for p in positions:
        known=p.get("mark_available",False)
        cost=float(p["entry"])*float(p["quantity"])*1.001
        pnl=float(p["pnl"]) if known else None
        rows.append({
            "Trade":p["id"],"Coin":p["symbol"],"Exchange":p["exchange"].title(),
            "Opened (UTC)":pd.to_datetime(p["opened_at"],unit="s",utc=True).strftime("%m-%d %H:%M:%S"),
            "Entry price":p["entry"],"Last known price":p["mark"] if known else None,
            "Quantity":p["quantity"],"Profit / loss ($)":pnl,
            "Profit / loss (%)":pnl/cost*100 if pnl is not None and cost else None,
            "Stop loss":p["stop_loss"],"Take profit":p["take_profit"],
            "Price status":"Last known real quote" if known else "Waiting for a real quote",
        })
    return rows

def render_open_trades(account, enabled, status):
    positions=account.get("positions") or []
    with st.container(border=True):
        st.subheader(f"Open paper trades · {len(positions)}")
        st.caption(f'Bot {"ON" if enabled else "OFF"} · {status}')
        st.caption("All coins and exchanges in the paper account. Updates every 5 seconds. "
                   "P/L estimates include entry/exit fees and simulated exit slippage; "
                   "last-known prices can be old during outages. Real-money positions are not shown.")
        rows=position_rows(positions)
        if not rows:
            st.info("No open trades. Turn on Start paper trading bot to monitor the chosen trading scope. "
                    "An entry requires fresh data, all momentum/risk checks and an AI BUY meeting the current entry gate shown in Strategy pilot.")
            return
        known=[r["Profit / loss ($)"] for r in rows if r["Profit / loss ($)"] is not None]
        st.metric("Estimated open profit / loss",f"${sum(known):+,.2f}" if known else "Awaiting prices")
        if len(known)!=len(rows):
            st.caption("Total excludes trades still waiting for a market quote.")
        df=pd.DataFrame(rows)
        def color(v):
            if pd.isna(v): return ""
            return f"color: {'#089981' if v>=0 else '#F23645'}"
        styled=df.style.map(color,subset=["Profit / loss ($)","Profit / loss (%)"])
        st.dataframe(styled,hide_index=True,use_container_width=True,height=min(300,70+35*len(rows)),
                     column_config={
                         "Profit / loss ($)":st.column_config.NumberColumn(format="$%.2f"),
                         "Profit / loss (%)":st.column_config.NumberColumn(format="%.2f%%"),
                         **{c:st.column_config.NumberColumn(format="%.10f") for c in
                            ("Entry price","Last known price","Stop loss","Take profit")},
                     })
        st.caption("Select a trade's coin and exchange above to see its chart markers. "
                   "Individual Close controls remain in Open positions below the chart.")
