"""Offline coverage for storing and comparing saved historical portfolios."""
from datetime import date
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import portfolio_xray_purchase_saved as storage
import portfolio_xray_purchase_ui as editor


def trade(ticker, amount, action="BUY"):
    return {"date": date(2025, 1, 2), "ticker": ticker, "action": action, "amount": amount}


state = {}
with patch.object(storage.st, "session_state", state), patch.object(
    storage, "read_portfolio_storage", return_value={"version": 1},
), patch.object(storage, "write_portfolio_storage", return_value="saved") as write:
    assert storage.saved_transaction_portfolios() == {}
    state[editor.DRAFT_KEY] = {"Portfolio": [trade("SPY", 100), trade("SPY", 30, "SELL")]}
    state[editor.ACTIVE_KEY] = "Portfolio"
    state[storage.NS + "name_input"] = "Core trades"
    editor._save_active_portfolio()
    assert state[editor.ACTIVE_KEY] == "Core trades"
    assert set(state[editor.DRAFT_KEY]) == {"Core trades"}
    assert state[storage.NS + "pending"]
    storage.saved_transaction_portfolios()
    persisted = write.call_args.args[2]
    assert "SELL" in persisted["portfolios"]["Core trades"]
    assert storage.NS + "pending" not in state

restored = {}
with patch.object(storage.st, "session_state", restored), patch.object(
    storage, "read_portfolio_storage", return_value=persisted,
):
    assert list(storage.saved_transaction_portfolios()) == ["Core trades"]
    restored[editor.DRAFT_KEY] = {"Growth": [trade("QQQ", 200)]}
    restored[editor.ACTIVE_KEY] = "Growth"
    restored[editor.RESULT_KEY] = "old comparison"
    restored[storage.NS + "selection"] = ["Core trades"]
    editor._add_saved_portfolios()
    assert list(restored[editor.DRAFT_KEY]) == ["Growth", "Core trades"]
    assert restored[editor.ACTIVE_KEY] == "Growth"
    assert restored[editor.DRAFT_KEY]["Core trades"][-1]["action"] == "SELL"
    assert editor.RESULT_KEY not in restored

    # Loading a saved copy again must preserve edits already in the comparison.
    restored[editor.DRAFT_KEY]["Core trades"][0]["amount"] = 80
    restored[storage.NS + "selection"] = ["Core trades"]
    editor._add_saved_portfolios()
    assert restored[editor.DRAFT_KEY]["Core trades"][0]["amount"] == 80

    restored[editor.ACTIVE_KEY] = "Core trades"
    editor._remove_portfolio("Core trades")
    assert set(restored[editor.DRAFT_KEY]) == {"Growth"}
    assert "Core trades" in restored[storage.NS + "portfolios"]
    editor._clear_transactions()
    assert "Core trades" in restored[storage.NS + "portfolios"]
    assert restored[editor.DRAFT_KEY] == {"Portfolio": []}

    restored[storage.NS + "selection"] = ["Core trades"]
    editor._add_saved_portfolios()
    assert list(restored[editor.DRAFT_KEY]) == ["Core trades"]

print("PASS: saved trades round-trip, work in comparisons, and survive removal or Clear All")

# Multi-portfolio CSV imports save every portfolio and display only the first.
class Upload:
    name = "trade_history.csv"
    def getvalue(self):
        return (
            b"Portfolio,Date,Ticker,Action,Amount\n"
            b"My portfolio,2025-01-02,SPY,BUY,100\n"
            b"My portfolio,2025-01-03,SPY,SELL,25\n"
            b"Second portfolio,2025-01-02,QQQ,BUY,200\n"
        )

state = {storage.NS + "portfolios": {}}
with patch.object(storage.st, "session_state", state):
    state[editor._upload_key()] = Upload()
    editor._import_transactions()
    assert list(state[editor.DRAFT_KEY]) == ["My portfolio"]
    assert set(state[storage.NS + "portfolios"]) == {"My portfolio", "Second portfolio"}
    assert state[editor.SELECTION_VERSION_KEY]
    state[storage.NS + "selection"] = ["Second portfolio"]
    editor._add_saved_portfolios()
    assert list(state[editor.DRAFT_KEY]) == ["My portfolio", "Second portfolio"]
    editor._remove_portfolio("Second portfolio")
    assert list(state[editor.DRAFT_KEY]) == ["My portfolio"]
    assert "Second portfolio" in state[storage.NS + "portfolios"]

    # Invalid CSV must leave both the active draft and saved history untouched.
    class BadUpload:
        def getvalue(self):
            return b"Date,Ticker,Action,Amount\n2025-01-02,SPY,SELL,bad"
    previous_draft = state[editor.DRAFT_KEY]
    previous_saved = state[storage.NS + "portfolios"].copy()
    state[editor._upload_key()] = BadUpload()
    editor._import_transactions()
    assert state[editor.DRAFT_KEY] is previous_draft
    assert state[storage.NS + "portfolios"] == previous_saved

state = {
    storage.NS + "portfolios": {},
    editor.DRAFT_KEY: {"Original": [trade("SPY", 100)], "Old control": [trade("QQQ", 200)]},
}
with patch.object(storage.st, "session_state", state):
    editor._initialize_portfolio_selection({})
    assert list(state[editor.DRAFT_KEY]) == ["Original"]
    assert set(state[storage.NS + "portfolios"]) == {"Original", "Old control"}
    editor._initialize_portfolio_selection({})
    assert list(state[editor.DRAFT_KEY]) == ["Original"]

# Imported files without a Portfolio column use their filename.
state = {storage.NS + "portfolios": {}}
with patch.object(storage.st, "session_state", state):
    class SingleUpload:
        name = "My investments.csv"
        def getvalue(self):
            return b"Date,Ticker,Action,Amount\n2025-01-02,SPY,BUY,100\n"
    state[editor._upload_key()] = SingleUpload()
    editor._import_transactions()
    assert list(state[editor.DRAFT_KEY]) == ["My investments"]
    assert list(state[storage.NS + "portfolios"]) == ["My investments"]

print("PASS: automatic CSV saving, single default portfolio, removable comparisons, and legacy migration")
