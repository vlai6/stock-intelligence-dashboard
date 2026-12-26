"""Editable transaction ledger for historical portfolio returns."""
from __future__ import annotations

from datetime import date, timedelta
from hashlib import sha256

import plotly.graph_objects as go
import streamlit as st

from dashboard_theme import style_blue_figure
from portfolio_xray_history import adjusted_history, HistoricalCoverageError
from portfolio_xray_purchase_history import (
    EARLIEST, MAX_ROWS, dated_trade, export_transaction_csv, parse_purchase_csv,
    simulate_purchase_history,
)


RESULT_KEY = "portfolio_xray_purchase_csv_result"
DRAFT_KEY = "historical_transaction_draft"
GENERATION_KEY = "historical_transaction_generation"
FEEDBACK_KEY = "historical_transaction_feedback"
ROWS_PER_PAGE = 12
SAMPLE_CSV = (
    "Date,Ticker,Action,Amount\n"
    "2024-01-16,VOO,BUY,100\n"
    "2024-06-10,VOO,SELL,25\n"
    "2024-06-10,AVUV,BUY,25\n"
)


@st.cache_data(ttl=4 * 3600, show_spinner=False)
def _purchases_prices(symbols: tuple[str, ...], start: date, end: date):
    return adjusted_history(symbols, start, end)


def _upload_key() -> str:
    return f"historical_transaction_upload_{st.session_state.get(GENERATION_KEY, 0)}"


def _replace_draft(portfolios: dict[str, list[dict]]) -> None:
    state = st.session_state
    state[DRAFT_KEY] = portfolios
    state[GENERATION_KEY] = state.get(GENERATION_KEY, 0) + 1
    state.pop(RESULT_KEY, None)
    state.pop(FEEDBACK_KEY, None)


def _import_transactions() -> None:
    upload = st.session_state.get(_upload_key())
    if upload is None:
        return
    try:
        portfolios = parse_purchase_csv(upload.getvalue())
    except ValueError as exc:
        st.session_state[FEEDBACK_KEY] = ("error", str(exc))
        return
    _replace_draft(portfolios)
    count = sum(map(len, portfolios.values()))
    st.session_state[FEEDBACK_KEY] = ("success", f"Imported {count} transactions.")


def _clear_transactions() -> None:
    _replace_draft({"Portfolio": []})


def _has_trade_input(row: dict) -> bool:
    return bool(row.get("date") or str(row.get("ticker") or "").strip() or row.get("amount"))


def _capture_trade(name: str, index: int, key: str) -> None:
    state = st.session_state
    rows = state[DRAFT_KEY][name]
    row = {field: state.get(f"{key}_{field}") for field in ("date", "ticker", "action", "amount")}
    if index < len(rows):
        rows[index] = row
    elif _has_trade_input(row):
        rows.append(row)
    while rows and not _has_trade_input(rows[-1]):
        rows.pop()
    state.pop(RESULT_KEY, None)


def _validated_draft(portfolios: dict[str, list[dict]]) -> dict[str, list[dict]]:
    validated = {}
    for name, rows in portfolios.items():
        trades = []
        for index, row in enumerate(rows, start=1):
            if not _has_trade_input(row):
                continue
            try:
                trades.append(dated_trade(
                    row.get("date"), row.get("ticker"), row.get("action", "BUY"), row.get("amount"),
                ))
            except ValueError as exc:
                raise ValueError(f"{name}, row {index} · {exc}") from exc
        if trades:
            validated[name] = trades
    return validated


def _render_trade_editor(portfolios: dict[str, list[dict]]) -> None:
    state = st.session_state
    generation = state.get(GENERATION_KEY, 0)
    prefix = f"historical_transaction_{generation}"
    names = list(portfolios)
    name = names[0]
    if len(names) > 1:
        name = st.selectbox("Portfolio to edit", names, key=f"{prefix}_portfolio")
    rows = portfolios[name]
    total_rows = sum(_has_trade_input(row) for group in portfolios.values() for row in group)
    row_count = len(rows) + (total_rows < MAX_ROWS)
    if not row_count:
        st.caption("The ledger contains 500 rows. Clear a row to add another trade.")
        return
    prefix = f"{prefix}_{names.index(name)}"
    page_count = (row_count + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE
    page = 0
    if page_count > 1:
        page_key = f"{prefix}_page"
        if state.get(page_key, 0) >= page_count:
            state[page_key] = page_count - 1
        page = st.selectbox(
            "Transaction rows", range(page_count), key=page_key,
            format_func=lambda idx: f"{idx * ROWS_PER_PAGE + 1}–{min(row_count, (idx + 1) * ROWS_PER_PAGE)}",
        )
    widths = [1.2, 1, 1, 1.1]
    for column, label in zip(st.columns(widths, gap="small"), ("Date", "Ticker", "Buy/Sell", "Amount ($)")):
        column.caption(label)
    start = page * ROWS_PER_PAGE
    for index in range(start, min(row_count, start + ROWS_PER_PAGE)):
        row = rows[index] if index < len(rows) else {}
        key = f"{prefix}_{index}"
        date_col, ticker_col, action_col, amount_col = st.columns(widths, gap="small")
        callback = {"on_change": _capture_trade, "args": (name, index, key)}
        with date_col:
            st.date_input(
                f"Date {index + 1}", value=row.get("date"), min_value=EARLIEST,
                max_value=date.today(), format="YYYY-MM-DD", key=f"{key}_date",
                label_visibility="collapsed", **callback,
            )
        with ticker_col:
            st.text_input(
                f"Ticker {index + 1}", value=row.get("ticker") or "", placeholder="Ticker",
                key=f"{key}_ticker", label_visibility="collapsed", **callback,
            )
        with action_col:
            st.selectbox(
                f"Buy/Sell {index + 1}", ["BUY", "SELL"],
                index=1 if row.get("action") == "SELL" else 0,
                format_func=str.title, key=f"{key}_action", label_visibility="collapsed", **callback,
            )
        with amount_col:
            st.number_input(
                f"Amount ($) {index + 1}", min_value=0.0, max_value=1e12,
                value=float(row.get("amount") or 0.0), step=1.0, format="%.2f",
                icon=":material/attach_money:", key=f"{key}_amount",
                label_visibility="collapsed", **callback,
            )


def render_purchase_history() -> None:
    """Edit or import trades and compare historical returns against SPY."""
    state = st.session_state
    draft = state.setdefault(DRAFT_KEY, {"Portfolio": []})
    error = None
    try:
        portfolios = _validated_draft(draft)
    except ValueError as exc:
        portfolios = {}
        error = str(exc)
    csv_data = export_transaction_csv(portfolios) if portfolios else b""
    upload_col, export_col, template_col = st.columns(3, gap="small")
    with upload_col:
        with st.popover("Import CSV", use_container_width=True):
            st.file_uploader(
                "Transaction CSV", type=["csv"], key=_upload_key(), on_change=_import_transactions,
                help="Date,Ticker,Action,Amount. Optionally include Portfolio to compare up to five portfolios. "
                     "Files without Action are treated as buys.",
            )
    with export_col:
        st.download_button(
            "Download CSV", csv_data, "portfolio_transactions.csv", mime="text/csv",
            use_container_width=True, disabled=not csv_data, key="historical_transaction_download",
        )
    with template_col:
        st.download_button(
            "CSV template", SAMPLE_CSV, "portfolio_transactions_template.csv",
            mime="text/csv", use_container_width=True, key="historical_transaction_template",
        )
    feedback = state.pop(FEEDBACK_KEY, None)
    if feedback:
        status, message = feedback
        getattr(st, status)(message)

    with st.container(key="historical_transaction_editor", border=True):
        analyze_col, clear_col = st.columns([2, 1], gap="small")
        with analyze_col:
            submitted = st.button(
                "Calculate returns", type="primary", use_container_width=True,
                key="historical_transaction_calculate", disabled=not (portfolios or error),
            )
        with clear_col:
            st.button(
                "Clear All", use_container_width=True, key="historical_transaction_clear",
                on_click=_clear_transactions,
            )
        _render_trade_editor(draft)
        st.caption(
            "Enter positive trade amounts. To keep dollar values private, apply one common scale "
            "to all buys and sells in each portfolio."
        )
    if submitted and error:
        st.error(error)
    if not portfolios:
        return
    st.caption(
        "Trades use adjusted closing prices. Sale proceeds stay in cash, and buys use cash "
        "before adding new contributions. Same-day trades run in row order. "
        "Fees, taxes and withdrawals are excluded."
    )
    fingerprint = sha256(csv_data).hexdigest()
    if submitted:
        state.pop(RESULT_KEY, None)
        start = min(trade["date"] for rows in portfolios.values() for trade in rows)
        symbols = tuple(sorted({"SPY"} | {
            trade["ticker"] for rows in portfolios.values() for trade in rows
        }))
        today = date.today()
        try:
            with st.spinner("Calculating portfolio returns and the SPY benchmark…"):
                prices = _purchases_prices(symbols, start, today + timedelta(days=1))
                result = simulate_purchase_history(portfolios, prices, today)
            state[RESULT_KEY] = (fingerprint, result)
        except (HistoricalCoverageError, ValueError) as exc:
            st.warning(str(exc))
        except Exception:
            st.warning("Historical prices could not be retrieved for all transactions.")

    saved = state.get(RESULT_KEY)
    if not saved or saved[0] != fingerprint:
        return
    result = saved[1]
    st.caption(
        f"Comparable performance window: {result['start']} to "
        f"{result['end']}. All series are rebased to 100 on the same "
        "first session; there is no artificial performance before purchases."
    )
    st.dataframe(
        result["summary"], hide_index=True, use_container_width=True,
        column_config={
            "Common-period return %": st.column_config.NumberColumn(format="%+.2f%%"),
            "SPY return %": st.column_config.NumberColumn(format="%+.2f%%"),
            "Excess return (pp)": st.column_config.NumberColumn(format="%+.2f"),
            "Invested (units)": st.column_config.NumberColumn("Contributed (units)", format="%.2f"),
            "Ending value (units)": st.column_config.NumberColumn(format="%.2f"),
            "Ending cash (units)": st.column_config.NumberColumn(format="%.2f"),
            "Profit (units)": st.column_config.NumberColumn(format="%+.2f"),
            "SPY profit (units)": st.column_config.NumberColumn(format="%+.2f"),
        },
    )
    chart = go.Figure()
    colors = ["#50B9F1", "#BA8EFF", "#55D3B2", "#F099A6", "#81B1F4"]
    for idx, series in enumerate(result["series"]):
        chart.add_trace(go.Scatter(
            x=result["chart"]["Date"], y=result["chart"][series["key"]],
            mode="lines", name=series["name"],
            line=dict(color=colors[idx], width=2.6),
        ))
    chart.add_trace(go.Scatter(
        x=result["chart"]["Date"], y=result["chart"]["SPY"],
        mode="lines", name="SPY (same dates, dividends adjusted)",
        line=dict(color="#F3BD57", width=2, dash="dash"),
    ))
    chart.update_layout(
        height=390,
        xaxis_title="Date",
        yaxis_title="Cash-flow-adjusted growth of 100",
        margin=dict(l=12, r=12, t=16, b=14),
        legend=dict(orientation="h", y=1.15, x=0),
        hovermode="x unified",
    )
    st.plotly_chart(style_blue_figure(chart), use_container_width=True)
    st.caption(
        "Common-period return and SPY excess are time-weighted on identical "
        "dates. Contributions, ending value, cash and profit use the same units "
        "as your transaction amounts."
    )
