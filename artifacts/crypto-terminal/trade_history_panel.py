import pandas as pd
import streamlit as st


def render_trade_history(trades, format_timestamp):
    """Show every closed paper trade in a searchable, filterable account history."""
    trades = trades or []
    with st.expander(f"Past trades · {len(trades)} closed", expanded=bool(trades)):
        if not trades:
            st.info("No completed paper trades yet. Closed trades will appear here with their exit price and realized P/L.")
            return

        all_trades = pd.DataFrame(trades)
        view = all_trades.copy()
        for column in ("opened_at", "closed_at"):
            if column in view:
                view[column] = view[column].map(format_timestamp)
        if "realized" in view:
            view["trade_type"] = view.get("reasoning", pd.Series("", index=view.index)).fillna("").map(
                lambda reason: "Manual" if str(reason).startswith("MANUAL PAPER BUY") else "Bot"
            )

        pnl = pd.to_numeric(all_trades.get("realized", pd.Series(dtype=float)), errors="coerce").fillna(0)
        wins = int((pnl > 0).sum())
        net_pnl = float(pnl.sum())
        k1, k2, k3 = st.columns(3)
        k1.metric("Closed trades", len(all_trades))
        k2.metric("Win rate", f"{wins / len(all_trades) * 100:.1f}%")
        k3.metric("Net realized P/L", f"${net_pnl:+,.2f}")

        controls = st.columns([2, 1])
        search = controls[0].text_input(
            "Search past trades",
            key="past_trade_search",
            placeholder="Coin, exchange, or reason",
        ).strip().lower()
        result_filter = controls[1].selectbox(
            "Result",
            ["All", "Profit", "Loss"],
            key="past_trade_result_filter",
        )

        filtered = view.copy()
        if result_filter != "All":
            amounts = pd.to_numeric(filtered["realized"], errors="coerce").fillna(0)
            filtered = filtered.loc[amounts.gt(0) if result_filter == "Profit" else amounts.lt(0)]
        if search:
            searchable = filtered.astype(str).apply(lambda column: column.str.lower())
            filtered = filtered.loc[searchable.apply(lambda column: column.str.contains(search, regex=False)).any(axis=1)]

        st.caption(f"Showing {len(filtered)} of {len(all_trades)} completed trades · newest first · timestamps in UTC.")
        columns = [
            column for column in (
                "trade_type", "symbol", "exchange", "entry", "exit", "quantity",
                "realized", "opened_at", "closed_at", "reasoning",
            ) if column in filtered
        ]
        number_format = st.column_config.NumberColumn
        st.dataframe(
            filtered[columns],
            hide_index=True,
            use_container_width=True,
            height=min(560, max(240, 42 * len(filtered) + 40)),
            column_config={
                "trade_type": st.column_config.TextColumn("Type"),
                "realized": number_format("Realized P/L", format="$%.2f"),
                "entry": number_format("Entry", format="%.8f"),
                "exit": number_format("Exit", format="%.8f"),
                "quantity": number_format("Quantity", format="%.8f"),
            },
        )

        export = all_trades.copy()
        for column in ("opened_at", "closed_at"):
            if column in export:
                export[column] = export[column].map(format_timestamp)
        st.download_button(
            "Download all past trades (CSV)",
            export.to_csv(index=False),
            "paper_trade_history.csv",
            "text/csv",
            key="past_trades_download",
        )
