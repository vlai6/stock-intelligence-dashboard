"""Editable transaction ledger for historical portfolio returns."""
from __future__ import annotations

from datetime import date, timedelta
from hashlib import sha256

import plotly.graph_objects as go
import streamlit as st

from dashboard_theme import style_blue_figure
from portfolio_xray_history import adjusted_history, HistoricalCoverageError
from portfolio_xray_purchase_history import (
    EARLIEST, MAX_PORTFOLIOS, MAX_ROWS, dated_trade, export_transaction_csv,
    parse_purchase_csv, simulate_purchase_history,
)
from portfolio_xray_purchase_saved import (
    NS as SAVED_NS, delete_transaction_portfolios, save_transaction_portfolio,
    save_transaction_portfolios,
    saved_transaction_portfolios,
)


RESULT_KEY = "portfolio_xray_purchase_csv_result"
DRAFT_KEY = "historical_transaction_draft"
ACTIVE_KEY = "historical_transaction_active_portfolio"
GENERATION_KEY = "historical_transaction_generation"
FEEDBACK_KEY = "historical_transaction_feedback"
SELECTION_VERSION_KEY = "historical_transaction_selection_v2"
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


def _replace_draft(portfolios: dict[str, list[dict]], active: str | None = None) -> None:
    state = st.session_state
    state[DRAFT_KEY] = portfolios
    state[ACTIVE_KEY] = active if active in portfolios else next(iter(portfolios))
    state[GENERATION_KEY] = state.get(GENERATION_KEY, 0) + 1
    state.pop(RESULT_KEY, None)
    state.pop(FEEDBACK_KEY, None)


def _import_transactions() -> None:
    state = st.session_state
    upload = state.get(_upload_key())
    if upload is None:
        return
    if SAVED_NS + "portfolios" not in state:
        state[FEEDBACK_KEY] = ("info", "Wait for saved portfolios to finish loading, then import again.")
        return
    try:
        portfolios = parse_purchase_csv(upload.getvalue())
        if list(portfolios) == ["Uploaded Portfolio"]:
            name = str(getattr(upload, "name", "")).rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()[:40]
            portfolios = {name or "Imported portfolio": next(iter(portfolios.values()))}
        save_transaction_portfolios(portfolios)
    except ValueError as exc:
        state[FEEDBACK_KEY] = ("error", str(exc))
        return
    name = next(iter(portfolios))
    _replace_draft({name: portfolios[name]})
    state[SELECTION_VERSION_KEY] = True
    state[FEEDBACK_KEY] = (
        "success", f"Saved {len(portfolios)} portfolio(s). Showing {name}. "
        "Use Saved portfolios to add comparisons."
    )


def _initialize_portfolio_selection(saved) -> None:
    """Save legacy multi-portfolio drafts and display only their first portfolio."""
    state = st.session_state
    if saved is None or state.get(SELECTION_VERSION_KEY):
        return
    draft = state[DRAFT_KEY]
    try:
        valid = _validated_draft(draft)
        if valid:
            save_transaction_portfolios(valid)
            name = next(iter(valid))
            _replace_draft({name: valid[name]})
    except ValueError as exc:
        state[FEEDBACK_KEY] = ("error", str(exc))
    state[SELECTION_VERSION_KEY] = True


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


def _active_portfolio(portfolios: dict[str, list[dict]]) -> str:
    active = st.session_state.get(ACTIVE_KEY)
    return active if active in portfolios else next(iter(portfolios))


def _save_active_portfolio() -> None:
    state = st.session_state
    draft = state[DRAFT_KEY]
    active = _active_portfolio(draft)
    name = str(state.get(SAVED_NS + "name_input") or "").strip()
    try:
        if name != active and name in draft:
            raise ValueError("That name is already in this comparison. Edit that portfolio to save it.")
        trades = _validated_draft({active: draft[active]}).get(active, [])
        save_transaction_portfolio(name, trades)
    except ValueError as exc:
        state[FEEDBACK_KEY] = ("error", str(exc))
        return
    if name != active:
        renamed = {name if key == active else key: rows for key, rows in draft.items()}
        _replace_draft(renamed, active=name)
    state[FEEDBACK_KEY] = ("success", f"Saved {name}.")


def _add_saved_portfolios() -> None:
    state = st.session_state
    saved = state.get(SAVED_NS + "portfolios", {})
    draft = state[DRAFT_KEY]
    active = _active_portfolio(draft)
    populated = {name: rows for name, rows in draft.items() if any(map(_has_trade_input, rows))}
    names = [name for name in state.get(SAVED_NS + "selection", []) if name in saved and name not in populated]
    if not names:
        state[FEEDBACK_KEY] = ("info", "The selected portfolios are already in this comparison.")
        return
    if len(populated) + len(names) > MAX_PORTFOLIOS:
        state[FEEDBACK_KEY] = ("error", f"Compare up to {MAX_PORTFOLIOS} portfolios at a time.")
        return
    try:
        additions = {name: parse_purchase_csv(saved[name].encode("utf-8"))[name] for name in names}
    except (KeyError, ValueError):
        state[FEEDBACK_KEY] = ("error", "A saved portfolio could not be read.")
        return
    merged = {**populated, **additions}
    if sum(_has_trade_input(row) for rows in merged.values() for row in rows) > MAX_ROWS:
        state[FEEDBACK_KEY] = ("error", f"Compare up to {MAX_ROWS} transactions at a time.")
        return
    recalculate = RESULT_KEY in state
    _replace_draft(merged, active=active)
    state["historical_recalculate"] = recalculate
    state[SAVED_NS + "selection"] = []
    state[FEEDBACK_KEY] = ("success", f"Added {len(additions)} saved portfolio(s) to the comparison.")


def _remove_portfolio(name: str) -> None:
    state = st.session_state
    draft = state[DRAFT_KEY]
    remaining = {key: rows for key, rows in draft.items() if key != name}
    recalculate = RESULT_KEY in state
    _replace_draft(remaining or {"Portfolio": []}, active=_active_portfolio(draft))
    state["historical_recalculate"] = recalculate


def _render_portfolio_chips(draft: dict[str, list[dict]]) -> None:
    with st.container(horizontal=True, gap="small"):
        for name in draft:
            if any(map(_has_trade_input, draft[name])):
                st.button(
                    f"{name} ×", key=f"historical_remove_{name}",
                    on_click=_remove_portfolio, args=(name,), width="content",
                    help=f"Remove {name} from this comparison",
                )


def _delete_saved_portfolios() -> None:
    state = st.session_state
    if state.get(SAVED_NS + "confirm_delete"):
        delete_transaction_portfolios(state.get(SAVED_NS + "selection", []))
        state[SAVED_NS + "selection"] = []
        state[SAVED_NS + "confirm_delete"] = False
        state[FEEDBACK_KEY] = ("success", "Deleted the selected saved copies.")


def _render_saved_transaction_controls(saved: dict[str, str] | None) -> None:
    if saved is None:
        st.caption("Restoring saved portfolios…")
        return

    with st.popover("Saved portfolios", width="content"):
        if not saved:
            st.caption("Save a transaction portfolio to add it to a future comparison.")
        else:
            selected = st.multiselect(
                "Saved portfolios", list(saved), key=SAVED_NS + "selection",
                max_selections=MAX_PORTFOLIOS,
            )
            st.button(
                "Add to comparison", on_click=_add_saved_portfolios, disabled=not selected,
                key=SAVED_NS + "add", type="primary",
            )
            with st.expander("Delete saved copies"):
                approved = st.checkbox("Confirm deletion", key=SAVED_NS + "confirm_delete")
                st.button(
                    "Delete selected copies", on_click=_delete_saved_portfolios,
                    disabled=not (selected and approved), key=SAVED_NS + "delete",
                )
        if st.session_state.get(SAVED_NS + "unavailable"):
            st.caption("Browser storage is unavailable. Portfolios are saved for this session.")
        elif st.session_state.get(SAVED_NS + "pending") is not None:
            st.caption("Saving to this browser…")
        elif st.session_state.get(SAVED_NS + "conflict"):
            st.caption("Changes made after a save conflict are available in this session.")
        else:
            st.caption("Saved on this browser and device.")


def _render_trade_editor(portfolios: dict[str, list[dict]]) -> None:
    state = st.session_state
    generation = state.get(GENERATION_KEY, 0)
    prefix = f"historical_transaction_{generation}"
    names = list(portfolios)
    name = _active_portfolio(portfolios)
    if len(names) > 1:
        name = st.selectbox(
            "Portfolio to edit", names, index=names.index(name),
            key=f"{prefix}_portfolio", width=260,
        )
    state[ACTIVE_KEY] = name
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
            "Transaction rows", range(page_count), key=page_key, width=180,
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
    initialized = state.get(SELECTION_VERSION_KEY, False)
    saved_portfolios = saved_transaction_portfolios()
    _initialize_portfolio_selection(saved_portfolios)
    draft = state[DRAFT_KEY]
    if not initialized and state.get(SAVED_NS + "pending") is not None:
        saved_portfolios = saved_transaction_portfolios()
    error = None
    try:
        portfolios = _validated_draft(draft)
    except ValueError as exc:
        portfolios = {}
        error = str(exc)
    csv_data = export_transaction_csv(portfolios) if portfolios else b""
    with st.container(horizontal=True, gap="small"):
        with st.popover("Import CSV", width="content"):
            st.file_uploader(
                "Transaction CSV", type=["csv"], key=_upload_key(), on_change=_import_transactions,
                disabled=saved_portfolios is None,
                help="Date,Ticker,Action,Amount. Optionally include Portfolio to compare up to five portfolios. "
                     "Files without Action are treated as buys.",
            )
        st.download_button(
            "Download CSV", csv_data, "portfolio_transactions.csv", mime="text/csv",
            width="content", disabled=not csv_data, key="historical_transaction_download",
        )
        st.download_button(
            "CSV template", SAMPLE_CSV, "portfolio_transactions_template.csv",
            mime="text/csv", width="content", key="historical_transaction_template",
        )
        _render_saved_transaction_controls(saved_portfolios)
    warning = state.pop(SAVED_NS + "warning", None)
    if warning:
        st.warning(warning)
    feedback = state.pop(FEEDBACK_KEY, None)
    if feedback:
        status, message = feedback
        getattr(st, status)(message)

    _render_portfolio_chips(draft)
    with st.container(key="historical_transaction_editor", border=True, width=640):
        with st.container(horizontal=True, gap="small"):
            submitted = st.button(
                "Calculate returns", type="primary", width="content",
                key="historical_transaction_calculate", disabled=not (portfolios or error),
            )
            st.button(
                "Clear All", width="content", key="historical_transaction_clear",
                on_click=_clear_transactions,
            )
            with st.popover("Save portfolio as", width="content", disabled=saved_portfolios is None):
                name = st.text_input(
                    "Portfolio name", value=_active_portfolio(draft),
                    key=SAVED_NS + "name_input", max_chars=40,
                )
                if saved_portfolios is not None and name.strip() in saved_portfolios:
                    st.caption("Saving this name updates its saved transaction history.")
                st.button(
                    "Save portfolio", key=SAVED_NS + "save", on_click=_save_active_portfolio,
                    disabled=not name.strip() or saved_portfolios is None, type="primary",
                )
        _render_trade_editor(draft)
        st.caption(
            "Enter positive trade amounts. To keep dollar values private, apply one common scale "
            "to all buys and sells in each portfolio."
        )
    submitted = submitted or state.pop("historical_recalculate", False)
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
            "SPY return %": st.column_config.NumberColumn("S&P 500 return %", format="%+.2f%%"),
            "Excess return (pp)": st.column_config.NumberColumn(format="%+.2f"),
            "Invested (units)": st.column_config.NumberColumn("Cost Basis ($)", format="%.2f",
                help="Total external funding added to the modeled portfolio, including amounts funding sold positions."),
            "Ending value (units)": st.column_config.NumberColumn("Ending value ($)", format="%.2f"),
            "Ending cash (units)": st.column_config.NumberColumn("Ending cash ($)", format="%.2f"),
            "Profit (units)": st.column_config.NumberColumn("Profit ($)", format="%+.2f"),
            "SPY profit (units)": st.column_config.NumberColumn("S&P 500 profit ($)", format="%+.2f"),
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
    matching_spy_control = any(
        series["name"].strip().casefold() == "spy control"
        and all(
            abs(portfolio_value - spy_value) <= 1e-7
            for portfolio_value, spy_value in zip(
                result["chart"][series["key"]], result["chart"]["SPY"],
            )
        )
        for series in result["series"]
    )
    if not matching_spy_control:
        chart.add_trace(go.Scatter(
            x=result["chart"]["Date"], y=result["chart"]["SPY"],
            mode="lines", name="S&P 500",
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
