"""Browser-local saved trade ledgers for Historical Portfolio Returns."""
from __future__ import annotations

import time

import streamlit as st

from portfolio_xray_purchase_history import MAX_BYTES, export_transaction_csv, parse_purchase_csv
from portfolio_xray_saved import MAX_NAME_LENGTH, read_portfolio_storage, write_portfolio_storage


STORAGE_KEY = "stock_intelligence_saved_transaction_portfolios_v1"
NS = "historical_saved_"
MAX_SAVED_PORTFOLIOS = 15


def _valid_name(name: object) -> bool:
    return isinstance(name, str) and 1 <= len(name) <= MAX_NAME_LENGTH and name == name.strip()


def _restore_saved(record) -> dict[str, str]:
    raw = record.get("portfolios") if isinstance(record, dict) else None
    if not isinstance(raw, dict):
        return {}
    saved = {}
    for name, csv_text in raw.items():
        if not _valid_name(name) or not isinstance(csv_text, str) or len(csv_text) > MAX_BYTES:
            continue
        try:
            portfolios = parse_purchase_csv(csv_text.encode("utf-8"))
        except (ValueError, UnicodeEncodeError):
            continue
        if list(portfolios) == [name]:
            saved[name] = csv_text
            if len(saved) == MAX_SAVED_PORTFOLIOS:
                break
    return saved


def saved_transaction_portfolios() -> dict[str, str] | None:
    """Restore saved CSVs and flush edits after a widget callback."""
    state = st.session_state
    if NS + "portfolios" not in state:
        record = read_portfolio_storage(STORAGE_KEY, NS + "read")
        if record is None:
            return None
        state[NS + "unavailable"] = record == "unavailable"
        state[NS + "portfolios"] = _restore_saved(record)
        try:
            state[NS + "revision"] = int(record.get("version", 0)) if isinstance(record, dict) else 0
        except (ValueError, TypeError, OverflowError):
            state[NS + "revision"] = 0

    saved = state[NS + "portfolios"]
    version = state.get(NS + "pending")
    if version is not None and not state.get(NS + "unavailable"):
        response = write_portfolio_storage(
            STORAGE_KEY, f"{NS}write_{version}", {"version": version, "portfolios": saved},
        )
        if response in ("saved", "error", "conflict"):
            state.pop(NS + "pending", None)
        if response == "saved":
            state.pop(NS + "conflict", None)
        elif response == "error":
            state[NS + "unavailable"] = True
            state[NS + "warning"] = "Browser storage is blocked. Saved portfolios are available for this session."
        elif response == "conflict":
            state[NS + "conflict"] = True
            state[NS + "warning"] = (
                "Another tab saved a newer portfolio list. This change is available in this session."
            )
    return saved


def _queue_save() -> None:
    state = st.session_state
    if not state.get(NS + "unavailable"):
        version = max(time.time_ns() // 1_000, state.get(NS + "revision", 0) + 1)
        state[NS + "revision"] = version
        state[NS + "pending"] = version


def save_transaction_portfolios(portfolios: dict[str, list[dict]]) -> None:
    """Validate a complete import before changing any saved portfolio."""
    saved = st.session_state[NS + "portfolios"]
    if len(set(saved) | set(portfolios)) > MAX_SAVED_PORTFOLIOS:
        raise ValueError(f"Save up to {MAX_SAVED_PORTFOLIOS} portfolios in this browser.")
    serialized = {}
    for name, trades in portfolios.items():
        if not _valid_name(name):
            raise ValueError(f"Enter a portfolio name with 1–{MAX_NAME_LENGTH} characters.")
        if not trades:
            raise ValueError("Enter at least one transaction before saving.")
        csv_text = export_transaction_csv({name: trades}).decode("utf-8-sig")
        if len(csv_text.encode("utf-8")) > MAX_BYTES:
            raise ValueError("The portfolio exceeds the transaction CSV size limit.")
        parse_purchase_csv(csv_text.encode("utf-8"))
        serialized[name] = csv_text
    saved.update(serialized)
    _queue_save()


def save_transaction_portfolio(name: str, trades: list[dict]) -> None:
    save_transaction_portfolios({name: trades})


def delete_transaction_portfolios(names: list[str]) -> None:
    saved = st.session_state[NS + "portfolios"]
    for name in names:
        saved.pop(name, None)
    _queue_save()
