"""Current ETF and direct-stock allocation charts for Portfolio X-Ray."""
from __future__ import annotations
from html import escape
import re
import plotly.graph_objects as go
import streamlit as st

from dashboard_theme import style_blue_figure
from portfolio_xray_saved import (
    render_saved_portfolio_controls, loaded_portfolio_chart_name,
    portfolio_png_filename, allocation_signature, current_positions,
    NS as SAVED_NS,
)
from portfolio_xray_csv import parse_portfolio_csv, export_portfolio_csv
from portfolio_xray import (
    ticker_of, issuer_holdings, portfolio_rows, pie_data,
    security_type, tickerinside_identifiers,
)

@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _cached_issuer_holdings(ticker: str):
    return issuer_holdings(ticker)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _cached_tickerinside_identifiers() -> dict[str, str]:
    """Download the single-provider stock/ETF identifier catalogue once daily."""
    return tickerinside_identifiers()


def _security_type(ticker: str) -> str:
    """Identify stocks/ETFs via TickerInside; recognize known cash/CUSIPs locally."""
    symbol = ticker_of(ticker)
    if symbol == "Cash & Cash Inv" or re.fullmatch(r"\d[A-Z0-9]{8}", symbol):
        return "OTHER"
    return security_type(symbol, _cached_tickerinside_identifiers())


def _analyze(positions):
    classified, errors = [], {}
    for position in positions:
        try:
            kind = _security_type(position["ticker"])
        except Exception as exc:
            kind = "UNKNOWN"
            errors[position["ticker"]] = (
                "Unable to classify position using TickerInside: "
                + str(exc).splitlines()[0][:170]
            )
        classified.append({**position, "type": kind})
    etfs = {pos["ticker"] for pos in classified if pos["type"] == "ETF"}
    snapshots = {}
    for ticker in sorted(etfs):
        try:
            snapshots[ticker] = _cached_issuer_holdings(ticker)
        except Exception as exc:
            errors[ticker] = str(exc).splitlines()[0][:185]
    return portfolio_rows(classified, snapshots, errors)


def _append_xray_row_when_started():
    """Append one blank row when either last-row field has content.

    Ordinary Streamlit controls rerun on edit, so the next row is created
    without an extra Add Row button. Changing earlier rows adds nothing.
    """
    count = st.session_state.get("portfolio_xray_row_count", 1)
    if count >= 30:
        return
    last = count - 1
    ticker = str(st.session_state.get(f"portfolio_xray_ticker_{last}", "")).strip()
    amount = st.session_state.get(f"portfolio_xray_amount_{last}", 0.0)
    if ticker or (amount is not None and float(amount) > 0):
        st.session_state["portfolio_xray_row_count"] = count + 1


def _portfolio_input_changed():
    """Mark edited inputs as unsaved, retaining existing auto-row behavior."""
    st.session_state[SAVED_NS + "loaded_name"] = None
    st.session_state.pop("portfolio_xray_historical_result", None)
    _append_xray_row_when_started()


def _csv_upload_key():
    return "portfolio_xray_csv_file_" + str(
        st.session_state.get("portfolio_xray_csv_generation", 0)
    )


def _clear_portfolio_xray():
    """Reset the working editor and analysis, not saved browser portfolios."""
    state = st.session_state
    for index in range(30):
        state[f"portfolio_xray_ticker_{index}"] = ""
        state[f"portfolio_xray_amount_{index}"] = 0.0
    state["portfolio_xray_row_count"] = 1
    state["portfolio_xray_unit_mode"] = "usd"
    state[SAVED_NS + "loaded_name"] = None
    for key in (
        "portfolio_xray_results", "portfolio_xray_results_signature",
        "portfolio_xray_results_unit", "portfolio_xray_historical_result",
        "portfolio_xray_auto_analyze", "portfolio_xray_csv_feedback",
        "portfolio_xray_comparison",
    ):
        state.pop(key, None)
    # A new uploader identity discards the previous file without assigning
    # a value to Streamlit's read-only file uploader widget state.
    state["portfolio_xray_csv_generation"] = (
        state.get("portfolio_xray_csv_generation", 0) + 1
    )


def _import_portfolio_csv():
    """Upload callback: assign input widget state before the editor renders."""
    upload = st.session_state.get(_csv_upload_key())
    if upload is None:
        return
    try:
        positions, unit, notices = parse_portfolio_csv(upload.getvalue())
    except ValueError as exc:
        st.session_state["portfolio_xray_csv_feedback"] = ("error", str(exc))
        return
    if any(row.get("date") for row in positions):
        notices.append("Dates were skipped. X-Ray uses the latest ETF holdings.")
    for index in range(30):
        row = positions[index] if index < len(positions) else None
        st.session_state[f"portfolio_xray_ticker_{index}"] = row["ticker"] if row else ""
        st.session_state[f"portfolio_xray_amount_{index}"] = (
            float(row["amount"]) if row else 0.0
        )
    st.session_state["portfolio_xray_row_count"] = min(30, len(positions) + 1)
    st.session_state["portfolio_xray_unit_mode"] = unit
    st.session_state["portfolio_xray_results"] = None
    st.session_state.pop("portfolio_xray_results_signature", None)
    st.session_state.pop("portfolio_xray_historical_result", None)
    st.session_state["portfolio_xray_auto_analyze"] = True
    st.session_state[SAVED_NS + "loaded_name"] = None
    st.session_state["portfolio_xray_csv_feedback"] = (
        "warning" if notices else "success",
        (f"Imported {len(positions)} positions in "
         + ("percentage" if unit == "pct" else "dollar")
         + " mode. " + " ".join(notices)),
    )


def _analyzed_signature() -> tuple | None:
    state = st.session_state
    if not state.get("portfolio_xray_results"):
        return None
    try:
        signature = (
            state.get("portfolio_xray_unit_mode", "usd"),
            allocation_signature(current_positions()),
        )
    except ValueError:
        return None
    if signature == state.get("portfolio_xray_results_signature"):
        return signature
    return None


def _analyzed_portfolio_share_csv() -> tuple[bytes, str] | None:
    """Export the ticker and amount inputs behind the current analysis."""
    signature = _analyzed_signature()
    if signature is None:
        return None
    try:
        data = export_portfolio_csv(current_positions(), signature[0])
    except (ValueError, TypeError, OverflowError):
        return None

    name = loaded_portfolio_chart_name()
    filename = (
        portfolio_png_filename(name) + ".csv"
        if name else "portfolio_xray_portfolio.csv"
    )
    return data, filename


def _pie_domain(size_pct: int, position: str, has_title: bool) -> dict:
    """Reserve a true Plotly pie domain; don't let auto-margin override it.

    Title is rendered as a top-layer annotation in a separate upper band.
    Center positioning keeps the donut visibly below the named heading.
    """
    if size_pct not in range(60, 91, 5):
        raise ValueError("Pie size must be 60–90%, in steps of 5.")
    positions = {
        "Higher": 0.47,
        "Center": 0.42,
        "Lower": 0.37,
    } if has_title else {
        "Higher": 0.55,
        "Center": 0.50,
        "Lower": 0.45,
    }
    if position not in positions:
        raise ValueError("Unknown pie position.")
    # Keep enough room for the outside ticker labels on both sides.
    height = 0.45 + (size_pct - 60) * 0.008
    width = min(0.86, height + 0.14)
    center_y = positions[position]
    return {
        "x": [round((1 - width) / 2, 3), round((1 + width) / 2, 3)],
        "y": [round(center_y - height / 2, 3), round(center_y + height / 2, 3)],
    }



def _render_distribution(
    rows, info, unit, chart_portfolio_name, *,
    chart_key, pie_size, shared_colors=None, fallback_title=None,
):
    chart_title = chart_portfolio_name or fallback_title
    labels, amounts = pie_data(rows)
    total = sum(amounts)
    percentages = [100 * amount / total for amount in amounts]
    pie_domain = _pie_domain(pie_size, "Higher", bool(chart_title))
    is_pct = unit == "pct"
    st.caption(
        (f"Imported allocation: {info['total']:.2f}%  ·  "
         if is_pct else f"Total: USD {info['total']:,.2f}  ·  ")
        + f"Identified: {info['mapped'] / info['total']:.1%}"
    )

    palette = (
        "#286C9F", "#6271B2", "#168CB1", "#3180B4", "#556C99",
        "#26799A", "#7C98B5", "#4A91A8", "#789CBA", "#416A85",
    )
    resolved_count = sum(not row["Unresolved"] for row in rows)
    ticker_colors = dict(shared_colors or {})
    colors = []
    for index, (label, pct) in enumerate(zip(labels, percentages)):
        if index >= resolved_count:
            color = "#88939F"
        elif pct >= 1:
            color = ticker_colors.setdefault(label, palette[len(ticker_colors) % len(palette)])
        else:
            color = "#284558" if index % 2 == 0 else "#315469"
        colors.append(color)
    fig = go.Figure(go.Pie(
        labels=labels, values=amounts, hole=.58, sort=False, domain=pie_domain,
        ids=[f"xray-holding-{i}" for i in range(len(labels))],
        text=[f"{label}  {pct:.1f}%" if pct >= 1 else ""
              for label, pct in zip(labels, percentages)],
        textinfo="text",
        textposition=["outside" if pct >= 1 else "none" for pct in percentages],
        outsidetextfont=dict(size=12, color="#DDEAF7"),
        automargin=False,
        hovertemplate=(
            "%{label}: %{value:.3f} allocation points (%{percent})<extra></extra>"
            if is_pct else "%{label}: $%{value:,.2f} (%{percent})<extra></extra>"
        ),
        marker=dict(colors=colors, line=dict(color="#091624", width=0.4)),
    ))
    fig.update_layout(
        height=440 if chart_title else 370,
        margin=dict(l=22, r=22, t=76 if chart_title else 16, b=16),
        showlegend=False,
    )
    fig.add_annotation(
        text="Portfolio", x=.5, y=sum(pie_domain["y"]) / 2,
        xref="paper", yref="paper", showarrow=False,
        font=dict(size=13, color="#B8D3E7"),
    )
    if chart_title:
        fig.add_annotation(
            text=escape(chart_title), x=.5, y=1.085, xref="paper", yref="paper",
            xanchor="center", yanchor="middle", showarrow=False,
            font=dict(size=18, color="#DEEAF7"),
        )
    st.plotly_chart(
        style_blue_figure(fig), use_container_width=True, key=chart_key,
        config={
            "displayModeBar": True, "displaylogo": False,
            "modeBarButtons": [["toImage"]],
            "toImageButtonOptions": {
                "format": "png", "filename": portfolio_png_filename(chart_portfolio_name),
                "width": 1200, "height": 650, "scale": 2,
            },
        },
    )
    if info["unresolved"] > (0.001 if is_pct else 0.01):
        st.warning(
            f"{info['unresolved'] / info['total']:.1%} of the allocation could not "
            "be verified and is shown as unresolved exposure."
        )
        if info["failed"]:
            with st.expander("Unresolved holdings"):
                for ticker, problem in info["failed"].items():
                    st.caption(f"{ticker}: {problem}")
    return ticker_colors


def _render_holdings_sources(portfolios: list[tuple[str, list[dict]]]) -> None:
    if not any(sources for _, sources in portfolios):
        return
    with st.expander("ETF Sources"):
        for name, sources in portfolios:
            if not sources:
                continue
            if len(portfolios) > 1:
                st.caption(name)
            for entry in sources:
                st.caption(f"{entry['ETF']} · {entry.get('As of') or 'Report date unavailable'}")
        st.markdown("[TickerInside](https://tickerinside.com) (CC BY 4.0).")


def _select_comparisons(signature, active_name):
    """Return analyzed comparisons matching the selected saved allocations."""
    state = st.session_state
    saved = state.get(SAVED_NS + "portfolios", {})
    names = [name for name in saved if name != active_name]
    with st.expander("Compare distributions"):
        if not names:
            st.caption("Save another portfolio to compare its distribution.")
            return []
        selection_key = "portfolio_xray_compare_selection"
        limit = 2
        previous_selection = state.get(selection_key)
        # Migrate the previous single-portfolio selector and drop deleted portfolios.
        if isinstance(previous_selection, str):
            previous_selection = [previous_selection]
        valid_selection = [name for name in (previous_selection or []) if name in names][:limit]
        if state.get(selection_key) != valid_selection:
            state[selection_key] = valid_selection
        compare_button = st.empty()
        selected = st.multiselect(
            "Saved portfolios", names, key=selection_key, max_selections=limit,
            placeholder="Select up to two portfolios",
        )
        with compare_button:
            clicked = st.button(
                "Compare distributions", disabled=not selected,
                key="portfolio_xray_compare_button",
            )
        if not selected:
            return []
        units = state.get(SAVED_NS + "units", {})
        selections = tuple(
            (name, units.get(name, "usd"), allocation_signature(saved[name]))
            for name in selected
        )
        comparison_signature = (signature, selections)
        if clicked:
            state.pop("portfolio_xray_comparison", None)
            try:
                with st.spinner("Loading ETF holdings for comparison…"):
                    results = [
                        (name, unit, _analyze(saved[name])) for name, unit, _ in selections
                    ]
                state["portfolio_xray_comparison"] = (comparison_signature, results)
            except Exception as exc:
                st.error(str(exc))
        comparison = state.get("portfolio_xray_comparison")
        if comparison and comparison[0] == comparison_signature:
            return comparison[1]
    return []


def _render_xray_editor() -> None:
    render_saved_portfolio_controls()
    import_col, export_col = st.columns([1, 1], gap="small")
    with import_col:
        with st.popover("Import CSV", use_container_width=True):
            st.file_uploader(
                "Ticker, Amount CSV", type=["csv"],
                key=_csv_upload_key(),
                on_change=_import_portfolio_csv,
                help="Use dollar amounts or percentage weights throughout. "
                     "Older files with a Date column also work.",
            )
    with export_col:
        csv_export_slot = st.empty()

    csv_feedback = st.session_state.pop("portfolio_xray_csv_feedback", None)
    if csv_feedback:
        status, message = csv_feedback
        getattr(st, status)(message)
    with st.container(key="portfolio_xray_left"):
        # Fresh portfolios start with SPY filled in and a blank second row.
        # Never overwrite previously entered values or a loaded saved portfolio.
        if "portfolio_xray_row_count" not in st.session_state:
            st.session_state.setdefault("portfolio_xray_ticker_0", "SPY")
            st.session_state["portfolio_xray_row_count"] = 2
        count = st.session_state["portfolio_xray_row_count"]
        input_unit = st.session_state.get("portfolio_xray_unit_mode", "usd")
        is_pct = input_unit == "pct"
        analyze_col, clear_col = st.columns([2, 1], gap="small")
        with analyze_col:
            submitted = st.button(
                "Analyze portfolio", type="primary", use_container_width=True,
                key="portfolio_xray_analyze",
            )
        with clear_col:
            st.button(
                "Clear All", use_container_width=True,
                key="portfolio_xray_clear_all", on_click=_clear_portfolio_xray,
                help="Clear current holdings and results; saved portfolios are kept.",
            )
        header_ticker, header_amount = st.columns(2, gap="small")
        with header_ticker:
            st.caption("Ticker")
        with header_amount:
            st.caption("Weight (%)" if is_pct else "Amount ($)")
        for index in range(count):
            ticker_col, amount_col = st.columns(2, gap="small")
            with ticker_col:
                st.text_input(
                    f"Ticker {index + 1}",
                    key=f"portfolio_xray_ticker_{index}",
                    placeholder="e.g. SPY" if index == 0 else "Ticker",
                    label_visibility="collapsed",
                    on_change=_portfolio_input_changed,
                )
            with amount_col:
                st.number_input(
                    f"{'Weight (%)' if is_pct else 'Amount ($)'} {index + 1}",
                    key=f"portfolio_xray_amount_{index}",
                    min_value=0.0, step=0.1 if is_pct else 100.0, format="%.2f",
                    icon=None if is_pct else ":material/attach_money:",
                    label_visibility="collapsed",
                    on_change=_portfolio_input_changed,
                )
        st.caption("ETF exposure uses the latest available holdings.")
        # Loading a saved portfolio queues this after widget state is restored.
        # Both Load and Analyze use the same validation and X-Ray pipeline.
        auto_analyze = bool(st.session_state.pop("portfolio_xray_auto_analyze", False))
        if submitted or auto_analyze:
            try:
                positions = current_positions()
                with st.spinner("Loading ETF holdings…"):
                    st.session_state["portfolio_xray_results"] = _analyze(positions)
                    st.session_state["portfolio_xray_results_signature"] = (
                        input_unit,
                        allocation_signature(positions),
                    )
            except Exception as exc:
                st.session_state["portfolio_xray_results"] = None
                st.session_state.pop("portfolio_xray_results_signature", None)
                st.error(str(exc))

    # Fill the already-reserved slot after Analyze / Load completes, so
    # the download and upload controls remain side by side on first render.
    share_file = _analyzed_portfolio_share_csv()
    with csv_export_slot:
        st.download_button(
            "Download CSV",
            data=share_file[0] if share_file else b"",
            file_name=share_file[1] if share_file else "portfolio_xray_portfolio.csv",
            mime="text/csv",
            disabled=share_file is None,
            use_container_width=True,
            key="portfolio_xray_export_csv",
        )


def render_portfolio_xray() -> tuple | None:
    """Render the current allocation and return its analyzed input signature."""
    st.markdown("#### PORTFOLIO X-RAY")
    st.caption("Look through ETFs and directly held stocks to see combined stock exposure.")
    st.markdown("""
    <style>
    .st-key-portfolio_xray_left {
       background:linear-gradient(150deg,rgba(8,20,34,.70),rgba(7,15,27,.60)) !important;
       border:1px solid rgba(71,120,158,.27);border-radius:12px;
       backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);
       padding:10px 12px;
    }
    /* Tighten portfolio inputs only: slightly shorter fields and row spacing. */
    .st-key-portfolio_xray_left [data-testid="stVerticalBlock"] {gap:0.55rem;}
    .st-key-portfolio_xray_left [data-testid="stTextInput"] [data-baseweb="input"],
    .st-key-portfolio_xray_left [data-testid="stNumberInput"] [data-baseweb="input"] {
        min-height:34px !important;
        height:34px !important;
    }
    .st-key-portfolio_xray_left [data-testid="stTextInput"] input,
    .st-key-portfolio_xray_left [data-testid="stNumberInput"] input {
        min-height:34px !important;
        height:34px !important;
        padding-top:0 !important;
        padding-bottom:0 !important;
    }
    </style>
    """, unsafe_allow_html=True)

    editor_col, chart_col = st.columns([2, 3], gap="medium")
    with editor_col:
        _render_xray_editor()
    with chart_col:
        signature = _analyzed_signature()
        if signature is None:
            st.info("Analyze a portfolio to see its allocation.")
            return None
        rows, info = st.session_state["portfolio_xray_results"]
        name = loaded_portfolio_chart_name()
        sources = [(name or "Current portfolio", info["sources"])]
        comparisons = _select_comparisons(signature, name)
        pie_size = 70 if len(comparisons) == 2 else 90
        chart_columns = (
            st.columns(1 + len(comparisons), gap="small") if comparisons else [st.container()]
        )
        with chart_columns[0]:
            colors = _render_distribution(
                rows, info, signature[0], name, chart_key="portfolio_xray_current_chart",
                pie_size=pie_size, fallback_title="Current portfolio" if comparisons else None,
            )
        for index, comparison in enumerate(comparisons, start=1):
            comparison_name, comparison_unit, (comparison_rows, comparison_info) = comparison
            sources.append((comparison_name, comparison_info["sources"]))
            with chart_columns[index]:
                colors = _render_distribution(
                    comparison_rows, comparison_info, comparison_unit, comparison_name,
                    chart_key=f"portfolio_xray_compare_chart_{index}", pie_size=pie_size,
                    shared_colors=colors,
                )
    with editor_col:
        _render_holdings_sources(sources)
    return signature
