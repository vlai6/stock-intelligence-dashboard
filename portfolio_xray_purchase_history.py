"""Cash-flow-adjusted returns from a dated ledger of stock and ETF trades."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal
import io
import math
import re

import pandas as pd

from portfolio_xray import ticker_of
from portfolio_xray_history import HistoricalCoverageError


MAX_BYTES = 256_000
MAX_ROWS = 500
MAX_PORTFOLIOS = 5
EARLIEST = date(2000, 1, 1)


def dated_trade(trade_date, ticker, action, amount) -> dict:
    """Validate a trade from the CSV importer or the editable ledger."""
    if not isinstance(trade_date, date):
        try:
            trade_date = date.fromisoformat(trade_date)
        except (TypeError, ValueError) as exc:
            raise ValueError("Date must be YYYY-MM-DD.") from exc
    if not EARLIEST <= trade_date <= date.today():
        raise ValueError(f"Date must be between {EARLIEST} and today.")
    try:
        ticker = ticker_of(ticker)
    except ValueError as exc:
        raise ValueError("Enter a valid ticker.") from exc
    if ticker == "Cash & Cash Inv" or re.fullmatch(r"[0-9][A-Z0-9]{8}", ticker):
        raise ValueError(f"{ticker} is not a supported traded stock or ETF.")
    action = str(action).strip().upper()
    if action not in {"BUY", "SELL"}:
        raise ValueError("Action must be BUY or SELL.")
    if isinstance(amount, str):
        amount = amount.replace("$", "").replace(",", "")
        if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", amount):
            raise ValueError("Amount must be a positive trade amount.")
    try:
        amount = float(amount)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Amount must be a positive trade amount.") from exc
    if not math.isfinite(amount) or not 0 < amount <= 1e12:
        raise ValueError("Amount must be positive and at most one trillion.")
    return {"date": trade_date, "ticker": ticker, "amount": amount, "action": action}


def parse_purchase_csv(payload: bytes) -> dict[str, list[dict]]:
    """Read dated trades. Legacy files without an action column contain buys."""
    if not isinstance(payload, bytes) or not payload:
        raise ValueError("Upload a nonempty transaction CSV.")
    if len(payload) > MAX_BYTES:
        raise ValueError("Transaction CSV exceeds the 256 KB limit.")
    try:
        raw = payload.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(raw, newline=""), strict=True)
        columns = [h.strip().lower().replace("buy/sell", "action") for h in (reader.fieldnames or [])]
        required = {"date", "ticker", "amount"}
        if (not required <= set(columns) or len(columns) != len(set(columns))
                or set(columns) - required - {"portfolio", "action"}):
            raise ValueError("Use Date,Ticker,Action,Amount, with an optional Portfolio column.")
        reader.fieldnames = columns
        groups: dict[str, list[dict]] = {}
        for row_number, row in enumerate(reader, 2):
            if row_number > MAX_ROWS + 1:
                raise ValueError("CSV exceeds 500 transaction records.")
            if None in row:
                raise ValueError(f"Row {row_number}: unexpected extra columns.")
            if not any((value or "").strip() for value in row.values()):
                continue
            if any(value is None for value in row.values()):
                raise ValueError(f"Row {row_number}: missing columns.")
            row = {column: value.strip() for column, value in row.items()}
            name = row.get("portfolio", "Uploaded Portfolio")
            if not name or len(name) > 40:
                raise ValueError(f"Row {row_number}: invalid portfolio name.")
            try:
                trade = dated_trade(row["date"], row["ticker"], row.get("action", "BUY"), row["amount"])
            except ValueError as exc:
                raise ValueError(f"Row {row_number}: {exc}") from exc
            if "action" not in row:
                trade.pop("action")
            groups.setdefault(name, []).append(trade)
            if len(groups) > MAX_PORTFOLIOS:
                raise ValueError("Upload up to five portfolios per comparison.")
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("Upload a valid UTF-8 transaction CSV.") from exc
    if not groups:
        raise ValueError("The CSV does not contain any transactions.")
    return groups


def export_transaction_csv(portfolios: dict[str, list[dict]]) -> bytes:
    """Serialize validated trades, retaining portfolio names and input units."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Portfolio", "Date", "Ticker", "Action", "Amount"])
    for name, trades in portfolios.items():
        for row in trades:
            writer.writerow([
                name, row["date"].isoformat(), row["ticker"], row.get("action", "BUY"),
                format(Decimal(str(row["amount"])), "f"),
            ])
    return output.getvalue().encode("utf-8-sig")


def _day_prices(prices: pd.DataFrame, through: date) -> pd.DataFrame:
    if prices is None or prices.empty or "SPY" not in prices.columns:
        raise HistoricalCoverageError("SPY adjusted-price history is unavailable.")
    data = prices.copy()
    data.index = pd.DatetimeIndex(data.index).tz_localize(None).normalize()
    data = data.loc[~data.index.duplicated(keep="last")].sort_index()
    data = data.loc[data.index <= pd.Timestamp(through)].apply(
        pd.to_numeric, errors="coerce"
    )
    data = data.loc[data["SPY"].gt(0) & data["SPY"].map(math.isfinite)]
    if len(data) < 2:
        raise HistoricalCoverageError("At least two price sessions are required.")
    if data.index[-1].date() < through - timedelta(days=7):
        raise HistoricalCoverageError(
            "SPY has stale historical prices; no return is reported."
        )
    return data


def _execute_day(trade_date: date, data: pd.DataFrame, ticker: str, action: str) -> pd.Timestamp:
    eligible = data.index[data.index >= pd.Timestamp(trade_date)]
    if len(eligible) == 0 or eligible[0].date() > trade_date + timedelta(days=5):
        raise HistoricalCoverageError(
            f"{ticker}: no trading session within five days of {trade_date}."
        )
    day = eligible[0]
    if ticker not in data.columns:
        raise HistoricalCoverageError(f"No adjusted price history for {ticker}.")
    p = data.at[day, ticker]
    if pd.isna(p) or not math.isfinite(float(p)) or float(p) <= 0:
        kind = "sale" if action == "SELL" else "purchase"
        raise HistoricalCoverageError(
            f"{ticker}: no valid price on {kind} session {day.date()}. "
            "The trade was not shifted to a later quote."
        )
    return day


def _one_portfolio(
    name: str, transactions: list[dict], data: pd.DataFrame
) -> dict:
    orders: dict[pd.Timestamp, list[dict]] = {}
    if not transactions:
        raise ValueError(f"{name}: add at least one transaction.")
    for order in sorted(transactions, key=lambda trade: trade["date"]):
        day = _execute_day(order["date"], data, order["ticker"], order.get("action", "BUY"))
        orders.setdefault(day, []).append(order)
    first = min(orders)
    calendar = data.loc[data.index >= first]
    shares = {t["ticker"]: 0.0 for t in transactions}
    spy_shares = 0.0
    prev_value = 0.0
    prev_spy = 0.0
    growth = 100.0
    spy_growth = 100.0
    invested = 0.0
    cash = 0.0
    rows = []
    for day, bar in calendar.iterrows():
        # Never substitute a stale price for an active holding.
        current = cash
        for ticker, quantity in shares.items():
            if quantity == 0:
                continue
            p = bar.get(ticker, float("nan"))
            if pd.isna(p) or not math.isfinite(float(p)) or p <= 0:
                raise HistoricalCoverageError(
                    f"{name}: missing {ticker} price on {day.date()} "
                    "while the portfolio holds it."
                )
            current += quantity * float(p)
        spy_before = spy_shares * float(bar["SPY"])
        if prev_value:
            growth *= current / prev_value
            spy_growth *= spy_before / prev_spy
        cash_in = 0.0
        for order in orders.get(day, []):
            ticker = order["ticker"]
            price = float(bar[ticker])
            amount = order["amount"]
            if order.get("action", "BUY") == "SELL":
                held_value = shares[ticker] * price
                if math.isclose(amount, held_value, rel_tol=1e-9):
                    cash += held_value
                    shares[ticker] = 0.0
                elif amount <= held_value:
                    shares[ticker] -= amount / price
                    cash += amount
                else:
                    raise HistoricalCoverageError(
                        f"{name}: the {ticker} sale on {day.date()} exceeds the "
                        f"modeled position value of {held_value:,.4g} units."
                    )
            else:
                cash_used = min(cash, amount)
                cash -= cash_used
                cash_in += amount - cash_used
                shares[ticker] += amount / price
        invested += cash_in
        spy_shares += cash_in / float(bar["SPY"])
        prev_value = current + cash_in
        prev_spy = spy_before + cash_in
        rows.append({
            "Date": day, "Portfolio": growth, "SPY": spy_growth,
            "Value": prev_value, "SPY Value": prev_spy,
        })
    series = pd.DataFrame(rows).set_index("Date")
    return {
        "name": name, "series": series, "start": first.date(),
        "end": calendar.index[-1].date(), "invested": invested,
        "ending_value": prev_value, "ending_cash": cash, "net_profit": prev_value - invested,
        "spy_ending_value": prev_spy, "spy_profit": prev_spy - invested,
        "since_inception_return_pct": growth - 100.0,
        "spy_since_inception_pct": spy_growth - 100.0,
        "purchase_count": sum(t.get("action", "BUY") == "BUY" for t in transactions),
    }


def simulate_purchase_history(
    portfolios: dict[str, list[dict]], prices: pd.DataFrame, through: date
) -> dict:
    """Time-weight daily returns, excluding same-day external contributions.

    For comparisons, rebase each strategy to 100 on the SAME first shared
    trading session. SPY receives the same external contributions as the portfolio.
    Sales release cash for later buys. Amounts use the ledger's input units.
    """
    if not portfolios or len(portfolios) > MAX_PORTFOLIOS:
        raise ValueError("Provide between one and five purchase portfolios.")
    data = _day_prices(prices, through)
    outcomes = {
        name: _one_portfolio(name, records, data)
        for name, records in portfolios.items()
    }
    common_start = max(v["start"] for v in outcomes.values())
    common = data.loc[data.index >= pd.Timestamp(common_start)]
    if len(common) < 2:
        raise HistoricalCoverageError(
            "Not enough common sessions after the latest portfolio began."
        )
    chart = pd.DataFrame({"Date": common.index})
    spy_base = float(data.at[common.index[0], "SPY"])
    chart["SPY"] = 100 * data.loc[common.index, "SPY"].to_numpy() / spy_base
    summary, series = [], []
    for index, (name, outcome) in enumerate(outcomes.items()):
        history = outcome["series"].loc[common.index]
        base = float(history["Portfolio"].iloc[0])
        if base <= 0:
            raise HistoricalCoverageError(
                f"{name}: invalid portfolio value at comparison start."
            )
        key = f"portfolio_{index}"
        chart[key] = 100 * history["Portfolio"].to_numpy() / base
        pct = float(chart[key].iloc[-1] - 100.0)
        spy_pct = float(chart["SPY"].iloc[-1] - 100.0)
        series.append({"key": key, "name": name})
        summary.append({
            "Portfolio": name,
            "Common-period return %": pct,
            "SPY return %": spy_pct,
            "Excess return (pp)": pct - spy_pct,
            "Invested (units)": outcome["invested"],
            "Ending value (units)": outcome["ending_value"],
            "Ending cash (units)": outcome["ending_cash"],
            "Profit (units)": outcome["net_profit"],
            "SPY profit (units)": outcome["spy_profit"],
        })
    return {
        "chart": chart, "summary": pd.DataFrame(summary),
        "series": series, "outcomes": outcomes,
        "start": common.index[0].date(), "end": common.index[-1].date(),
        "spy_pct": float(chart["SPY"].iloc[-1] - 100.0),
    }
