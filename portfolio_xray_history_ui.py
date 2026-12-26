"""Historical Returns panel for the existing Portfolio X-Ray allocation."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard_theme import style_blue_figure
from portfolio_xray_dates import position_signature
from portfolio_xray_saved import (
    NS as SAVED_NS, _load_selected, loaded_portfolio_chart_name,
)
from portfolio_xray_history import (
    adjusted_history, portfolio_weights, simulate_returns, simulate_multiple_returns,
    unsupported_assets, HistoricalCoverageError,
)


HISTORY_PORTFOLIO_KEY = "portfolio_xray_history_selected_portfolio"
HISTORY_RESULT_KEY = "portfolio_xray_historical_result"
HISTORY_MODE_KEY = "portfolio_xray_history_mode"
HISTORY_MULTI_KEY = "portfolio_xray_history_compare_portfolios"


def _reset_historical_results() -> None:
    """Mode or comparison selection changed; never display the old analysis."""
    st.session_state.pop(HISTORY_RESULT_KEY, None)


def _comparison_snapshot(names: list[str]) -> tuple:
    """Snapshot saved holdings so edits/overwrites invalidate old results."""
    saved = st.session_state.get(SAVED_NS + "portfolios", {})
    units = st.session_state.get(SAVED_NS + "units", {})
    if not isinstance(saved, dict) or len(names) != len(set(names)):
        raise ValueError("Select distinct saved portfolios.")
    if not 1 <= len(names) <= 5:
        raise ValueError("Select 1–5 saved portfolios.")
    return tuple(
        (
            name,
            units.get(name, "usd") if isinstance(units, dict) else "usd",
            position_signature(saved[name]),
        )
        for name in names
    )


def _change_history_portfolio() -> None:
    """Change the *main* X-Ray portfolio before Streamlit creates its widgets.

    This callback is shared with the main X-Ray session state, not a separate
    historical-only allocation. The existing saved-portfolio loader restores
    the editor, percent/dollar units, active name and auto-analysis request.
    """
    state = st.session_state
    name = state.get(HISTORY_PORTFOLIO_KEY)
    saved = state.get(SAVED_NS + "portfolios", {})
    if not isinstance(name, str) or name not in saved:
        return
    state[SAVED_NS + "selected"] = name
    _load_selected()
    # The previous time series belongs to another portfolio and must not be
    # visible while the newly loaded X-Ray allocation is being analyzed.
    state.pop(HISTORY_RESULT_KEY, None)


def _sync_history_portfolio_selection() -> list[str]:
    """Reflect whichever portfolio is actually loaded in the main X-Ray.

    Called before this selector is instantiated, after the main X-Ray controls
    have loaded/analyzed the current portfolio. Merely highlighting a different
    name in the top dropdown does not count as loading it.
    """
    state = st.session_state
    saved = state.get(SAVED_NS + "portfolios", {})
    names = list(saved) if isinstance(saved, dict) else []
    actual = loaded_portfolio_chart_name()
    selected = actual if actual in names else None
    if state.get(HISTORY_PORTFOLIO_KEY) != selected:
        state[HISTORY_PORTFOLIO_KEY] = selected
    return names


@st.cache_data(ttl=4 * 3600, show_spinner=False)
def _history_prices(
    symbols: tuple[str, ...], start: date, end: date,
) -> pd.DataFrame:
    return adjusted_history(symbols, start, end)


def _show_simulation_disclaimer() -> None:
    st.caption(
        "Simulated historical performance is not your actual trading return. "
        "No transaction history, cash flows, taxes, fees, or survivorship "
        "adjustment for today's holdings is included. "
        "Excess return = portfolio return minus SPY return, in percentage points."
    )


def _render_single_history(data: dict) -> None:
    st.caption(
        f"Common observed closing dates: {data['start']} to {data['end']}. "
        "Initial allocation held without rebalancing; cash assumed 0% yield."
    )
    a, b, c = st.columns(3)
    a.metric("Portfolio return", f"{data['portfolio_pct']:+.2f}%")
    b.metric("SPY return", f"{data['spy_pct']:+.2f}%")
    c.metric("Excess return", f"{data['excess_pp']:+.2f} pp")
    chart = go.Figure()
    chart.add_trace(go.Scatter(
        x=data["chart"]["Date"], y=data["chart"]["Portfolio"],
        mode="lines", name="Portfolio", line=dict(width=2.7, color="#50B9F1"),
    ))
    chart.add_trace(go.Scatter(
        x=data["chart"]["Date"], y=data["chart"]["SPY"],
        mode="lines", name="SPY (dividends adjusted)",
        line=dict(width=2, color="#F3BD57"),
    ))
    chart.update_layout(
        height=360,
        xaxis_title="Date", yaxis_title="Growth of 100 (index, not dollars)",
        margin=dict(l=12, r=12, t=12, b=14),
        legend=dict(orientation="h", y=1.05, x=0),
        hovermode="x unified",
    )
    st.plotly_chart(style_blue_figure(chart), use_container_width=True)
    with st.expander("Returns and contributions by holding"):
        st.dataframe(
            data["contributions"], hide_index=True, use_container_width=True,
            column_config={
                "Starting weight %": st.column_config.NumberColumn(format="%.2f%%"),
                "Holding return %": st.column_config.NumberColumn(format="%+.2f%%"),
                "Contribution (pp)": st.column_config.NumberColumn(format="%+.2f"),
            },
        )
    _show_simulation_disclaimer()


def _render_multiple_history(data: dict) -> None:
    st.caption(
        f"Common observed closing dates: {data['start']} to {data['end']}. "
        "All portfolios are simulated on the same sessions with no rebalancing; "
        "cash assumes 0% yield."
    )
    st.metric("SPY return", f"{data['spy_pct']:+.2f}%")
    st.dataframe(
        data["summary"],
        hide_index=True, use_container_width=True,
        column_config={
            "Portfolio return %": st.column_config.NumberColumn(format="%+.2f%%"),
            "SPY return %": st.column_config.NumberColumn(format="%+.2f%%"),
            "Excess return (pp)": st.column_config.NumberColumn(format="%+.2f"),
        },
    )
    chart = go.Figure()
    colors = ["#50B9F1", "#BA8EFF", "#55D3B2", "#F099A6", "#81B1F4"]
    for idx, series in enumerate(data["series"]):
        chart.add_trace(go.Scatter(
            x=data["chart"]["Date"], y=data["chart"][series["key"]],
            name=series["name"], mode="lines",
            line=dict(width=2.5, color=colors[idx % len(colors)]),
        ))
    chart.add_trace(go.Scatter(
        x=data["chart"]["Date"], y=data["chart"]["SPY"],
        name="SPY (dividends adjusted)", mode="lines",
        line=dict(width=2.1, color="#F3BD57"),
    ))
    chart.update_layout(
        height=390,
        xaxis_title="Date", yaxis_title="Growth of 100 (index, not dollars)",
        margin=dict(l=12, r=12, t=16, b=14),
        legend=dict(orientation="h", y=1.15, x=0),
        hovermode="x unified",
    )
    st.plotly_chart(style_blue_figure(chart), use_container_width=True)
    with st.expander("Returns and contributions by portfolio"):
        detail = st.selectbox(
            "Portfolio details", options=list(data["outcomes"]),
            key="portfolio_xray_history_comparison_details",
        )
        if detail in data["outcomes"]:
            st.dataframe(
                data["outcomes"][detail]["contributions"],
                hide_index=True, use_container_width=True,
            )
    _show_simulation_disclaimer()


def render_historical_returns(
    analyzed_signature: tuple | None,
    analyzed_inputs_valid: bool,
) -> None:
    """Simulate one or more selected allocations through the same return workflow."""
    st.markdown("#### HISTORICAL PORTFOLIO RETURNS")
    st.caption("Starting allocations held without rebalancing, using dividend-adjusted prices.")
    state = st.session_state
    saved = state.get(SAVED_NS + "portfolios", {})
    names = list(saved)
    active = loaded_portfolio_chart_name()
    current_label = "Current portfolio"
    while current_label in names:
        current_label += " (unsaved)"
    include_current = bool(analyzed_inputs_valid and analyzed_signature and active not in names)
    options = names + ([current_label] if include_current else [])
    previous = state.get(HISTORY_MULTI_KEY)
    if not isinstance(previous, list):
        previous = [active] if active in names else ([current_label] if include_current else names[:1])
    state[HISTORY_MULTI_KEY] = [name for name in previous if name in options][:5]
    today = date.today()
    with st.container(width=640):
        portfolio_col, date_col = st.columns([2, 1], gap="small")
        with portfolio_col:
            selected = st.multiselect(
                "Portfolios", options, key=HISTORY_MULTI_KEY, max_selections=5,
                placeholder="Select up to five portfolios",
                on_change=_reset_historical_results,
            )
        with date_col:
            start = st.date_input(
                "Start date", value=max(date(2000, 1, 1), today - timedelta(days=365)),
                min_value=date(2000, 1, 1), max_value=today - timedelta(days=1),
                key="portfolio_xray_history_start",
            )
        clicked = st.button(
            "Calculate returns", type="primary", disabled=not selected,
            key="portfolio_xray_calculate_history", width="content",
        )
    if not selected:
        st.caption("Select a saved allocation or analyze your current Portfolio X-Ray holdings.")
        return
    try:
        snapshot = []
        for name in selected:
            if name == current_label and include_current:
                unit, holdings = analyzed_signature
                snapshot.append((name, unit, holdings))
            else:
                snapshot.extend(_comparison_snapshot([name]))
        snapshot = tuple(snapshot)
        portfolios = {
            name: [{"ticker": row[0], "amount": float(row[1])} for row in holdings]
            for name, unit, holdings in snapshot
        }
        signature = ("allocation", snapshot, start)
    except (KeyError, ValueError, TypeError) as exc:
        st.warning(f"Unable to load selected allocations: {exc}")
        return
    if clicked:
        state.pop(HISTORY_RESULT_KEY, None)
        try:
            symbols = {"SPY"}
            for positions in portfolios.values():
                symbols.update(portfolio_weights(positions))
            symbols.discard("Cash & Cash Inv")
            with st.spinner("Loading historical prices…"):
                prices = _history_prices(tuple(sorted(symbols)), start, today + timedelta(days=1))
                result = simulate_multiple_returns(portfolios, start, today, prices)
            state[HISTORY_RESULT_KEY] = (signature, result)
        except (HistoricalCoverageError, ValueError) as exc:
            st.warning(str(exc))
        except Exception:
            st.warning("Historical prices could not be retrieved. Please retry.")
    result = state.get(HISTORY_RESULT_KEY)
    if result and result[0] == signature:
        _render_multiple_history(result[1])
