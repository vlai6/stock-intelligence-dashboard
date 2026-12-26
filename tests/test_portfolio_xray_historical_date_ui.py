"""Current allocation and separate return-date UI contracts."""
from __future__ import annotations

import ast
from datetime import date, timedelta
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sources = {
    path: (ROOT / path).read_text(encoding="utf-8")
    for path in (
        "portfolio_xray_ui.py", "portfolio_xray_history_ui.py",
        "portfolio_xray_dates.py", "portfolio_xray_csv.py",
        "portfolio_xray_history_holdings.py",
    )
}
for path, source in sources.items():
    ast.parse(source, filename=path)

xray = sources["portfolio_xray_ui.py"]
history_ui = sources["portfolio_xray_history_ui.py"]
csv = sources["portfolio_xray_csv.py"]
holder = sources["portfolio_xray_history_holdings.py"]

# Keep historical dates out of the allocation editor and chart.
assert "header_ticker, header_amount = st.columns(2" in xray
assert "st.date_input(" not in xray
assert "portfolio_xray_date_" not in xray
assert "historical_issuer_holdings" not in xray
assert "Full Table" not in xray
assert 'with st.expander("Compare distributions")' in xray
assert 'writer.writerow(["Ticker", "Amount"])' in csv
assert "has_date = len(headers) == 3" in csv

page = (ROOT / "pages/00_Investment_Philosophy.py").read_text(encoding="utf-8")
assert "render_historical_returns" not in xray
assert 'editor_col, chart_col = st.columns([2, 3], gap="medium")' in xray
assert "with editor_col:" in xray and "with chart_col:" in xray
assert (
    "\n".join([
        "analyzed_signature = render_portfolio_xray()",
        "st.divider()",
        "render_historical_returns(analyzed_signature, analyzed_signature is not None)",
    ])
    in page
)

from portfolio_xray_dates import (
    normalized_position_date, position_signature,
    position_with_date, historical_dates_for_positions,
)
assert normalized_position_date(None) == ""
assert normalized_position_date(date(2025, 11, 22)) == "2025-11-22"
assert position_with_date("SPY", 10, None) == {"ticker": "SPY", "amount": 10.0}
assert position_with_date("VGT", 20, "2025-11-22") == {
    "ticker": "VGT", "amount": 20.0, "date": "2025-11-22",
}
assert position_signature([
    {"ticker": "SPY", "amount": 10},
    {"ticker": "VGT", "amount": 20, "date": "2025-11-22"},
]) == (("SPY", 10.0), ("VGT", 20.0, "2025-11-22"))

for invalid in ["2025/11/22", (date.today() + timedelta(days=1)).isoformat(), "2018-01-01", "not-a-date"]:
    try:
        normalized_position_date(invalid)
    except ValueError:
        pass
    else:
        raise AssertionError(f"Invalid date accepted: {invalid}")

mixed = [
    {"ticker": "VGT", "amount": 10, "date": "2025-11-22"},
    {"ticker": "VGT", "amount": 20},
]
try:
    historical_dates_for_positions(mixed, {"VGT"})
except ValueError as exc:
    assert "different holdings dates" in str(exc)
else:
    raise AssertionError("Conflicting ETF dates must never be silently merged")

# Price-return dates are an independent calculation.
assert 'key="portfolio_xray_history_start"' in history_ui
assert '"Return calculation method"' not in history_ui
assert '"Analysis mode"' not in history_ui
assert 'max_selections=5' in history_ui
assert 'f"{URL_ROOT}/history/{symbol.lower()}/{as_of.isoformat()}.json"' in holder
print("PASS: allocation-only X-Ray and separate historical performance controls")
