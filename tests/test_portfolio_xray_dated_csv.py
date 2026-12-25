"""Legacy dated X-Ray inputs stay usable as allocation CSVs and saved portfolios."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from portfolio_xray_csv import export_portfolio_csv, parse_portfolio_csv
from portfolio_xray_saved import (
    _sanitize_positions, _load_selected, _save_current,
    allocation_signature, loaded_portfolio_chart_name, NS
)
from portfolio_xray_ui import _analyzed_portfolio_share_csv, _import_portfolio_csv


data = (
    b"Date,Ticker,Amount\n"
    b"2025-01-02,VOO,50%\n"
    b"2024-10-01,VGT,25%\n"
    b",NVDA,15%\n"
    b",Cash & Cash Inv,10%\n"
)
expected = [
    {"date": "2025-01-02", "ticker": "VOO", "amount": 50.0},
    {"date": "2024-10-01", "ticker": "VGT", "amount": 25.0},
    {"ticker": "NVDA", "amount": 15.0},
    {"ticker": "Cash & Cash Inv", "amount": 10.0},
]
rows, units, notices = parse_portfolio_csv(data)
assert units == "pct" and not notices
assert rows == expected
undated = [{k: v for k, v in row.items() if k != "date"} for row in expected]
exported = export_portfolio_csv(rows, units)
assert exported.decode("utf-8-sig").startswith("Ticker,Amount")
assert parse_portfolio_csv(exported)[0] == undated
assert "VOO,50.0%" in exported.decode("utf-8-sig")
assert "NVDA,15.0%" in exported.decode("utf-8-sig")
assert _sanitize_positions(expected) == expected

# Two-column files still round trip with the same header.
old, old_units, _ = parse_portfolio_csv(b"Ticker,Amount\nSPY,70%\nNVDA,30%\n")
assert old_units == "pct"
assert old == [
    {"ticker": "SPY", "amount": 70.0},
    {"ticker": "NVDA", "amount": 30.0},
]
assert export_portfolio_csv(old, old_units).decode("utf-8-sig").startswith(
    "Ticker,Amount\r\nSPY"
)

for invalid in [
    b"Date,Ticker,Amount\n2028-01-01,SPY,100%\n",
    b"Date,Ticker,Amount\n2020/01/01,SPY,100%\n",
    b"Date,Ticker,Amount\n2018-01-01,SPY,100%\n",
    b"Date,Ticker,Amount\n2025-01-01,,100%\n",
]:
    try:
        parse_portfolio_csv(invalid)
    except ValueError:
        pass
    else:
        raise AssertionError(f"Invalid date/row accepted: {invalid!r}")

class Uploaded:
    def __init__(self, payload):
        self.payload = payload
    def getvalue(self):
        return self.payload

# CSV upload uses the same holdings and warns that old dates are ignored.
state = {"portfolio_xray_csv_file_0": Uploaded(data)}
with patch("portfolio_xray_ui.st.session_state", state):
    _import_portfolio_csv()
assert state["portfolio_xray_auto_analyze"] is True
assert not any(key.startswith("portfolio_xray_date_") for key in state)
assert "Dates were skipped" in state["portfolio_xray_csv_feedback"][1]
assert state["portfolio_xray_ticker_3"] == "Cash & Cash Inv"
assert state["portfolio_xray_row_count"] == 5
assert "portfolio_xray_results_signature" not in state

# Export depends on the analyzed allocation regardless of legacy dates.
signature = ("pct", allocation_signature(expected))
state["portfolio_xray_results"] = ([], {"total": 100.0})
state["portfolio_xray_results_signature"] = signature
with patch("portfolio_xray_ui.st.session_state", state):
    exported_data = _analyzed_portfolio_share_csv()
    assert exported_data is not None
    assert parse_portfolio_csv(exported_data[0])[0] == undated

# A dated browser entry loads as a current allocation and keeps its name.
state[NS + "portfolios"] = {"Legacy allocation": expected}
state[NS + "units"] = {"Legacy allocation": "pct"}
state[NS + "selected"] = "Legacy allocation"
state["portfolio_xray_unit_mode"] = "pct"
with patch("portfolio_xray_saved.st.session_state", state):
    _load_selected()
    assert state["portfolio_xray_auto_analyze"] is True
    assert state["portfolio_xray_row_count"] == 5
    assert not any(key.startswith("portfolio_xray_date_") for key in state)
    state["portfolio_xray_results"] = ([], {"total": 100.0})
    state["portfolio_xray_results_signature"] = signature
    assert loaded_portfolio_chart_name() == "Legacy allocation"
    _save_current("Current allocation")
assert state[NS + "portfolios"]["Legacy allocation"] == expected
assert state[NS + "portfolios"]["Current allocation"] == undated
print("PASS: legacy dated CSV and saved portfolio compatibility")
