"""Readable plain-text and HTML digests for scheduled regression signals.

Presentation only: never changes signal selection, regression or DCF calculations.
"""
from __future__ import annotations

from datetime import datetime
from html import escape
from urllib.parse import urlsplit


def _money(value) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "N/A"


def _percent(value) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        return f"{float(value):+.1f}%"
    except (TypeError, ValueError):
        return "N/A"


def _z(value) -> str:
    return f"{float(value):+.2f}σ".replace("-", "−")


def _zone(row: dict) -> str:
    z = float(row["z_score"])
    if z <= -4.0:
        return "BELOW −4σ"
    if z <= -3.0:
        return "BETWEEN −3σ AND −4σ"
    return "BETWEEN −2.75σ AND −3σ" if row.get("bucket") == "50B+" else "ABOVE −3σ"


def _extra_threshold(row: dict) -> str | None:
    if row.get("bucket") != "50B+":
        return None
    try:
        line = float(row["regression"])
        if row.get("sigma") is not None:
            sigma = float(row["sigma"])
        else:
            sigma = (line - float(row["lower_3"])) / 3.0
        if sigma <= 0:
            return None
        return _money(line - 2.75 * sigma)
    except (ValueError, TypeError, KeyError, ZeroDivisionError):
        return None


def _price_thresholds(row: dict) -> list[tuple[str, str]]:
    thresholds = [("−3σ", _money(row.get("lower_3"))), ("−4σ", _money(row.get("lower_4")))]
    extra = _extra_threshold(row)
    if extra:
        thresholds.insert(0, ("−2.75σ", extra))
    return thresholds


def _safe_link(value: str) -> str:
    """Reject non-web schemes; escape the result separately for HTML attributes."""
    url = str(value or "").strip()
    parts = urlsplit(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else ""


BUCKET_ORDER = ("50B+", "25-50B", "10-25B", "5-10B", "2-5B")


def grouped_signals(signals: list[dict]) -> list[tuple[str, list[dict]]]:
    """Large-cap first; strongest (most negative) Z-score first within a bucket."""
    groups = []
    for bucket in BUCKET_ORDER:
        members = sorted(
            (row for row in signals if row.get("bucket") == bucket),
            key=lambda row: float(row["z_score"]),
        )
        if members:
            groups.append((bucket, members))
    # Retain any unfamiliar bucket instead of silently dropping its alerts.
    extras = sorted({str(row.get("bucket", "Other")) for row in signals} - set(BUCKET_ORDER))
    for bucket in extras:
        members = sorted((row for row in signals if str(row.get("bucket", "Other")) == bucket),
                         key=lambda row: float(row["z_score"]))
        groups.append((bucket, members))
    return groups


def formatted_signal(row: dict) -> str:
    """Plain-text presentation of one signal (usable outside the email digest too)."""
    zone = _zone(row)
    z = _z(row["z_score"])
    lines = [
        f"{row['ticker']} — {row.get('name', '')}  |  Market cap: {row.get('bucket', '')}",
        f"  SIGNAL: {zone}  |  Z-score: {z}",
        f"  Share price: {_money(row.get('close'))}  |  Regression trend: {_money(row.get('regression'))}",
        f"  Thresholds: −3σ = {_money(row.get('lower_3'))}  |  −4σ = {_money(row.get('lower_4'))}",
    ]
    if row.get("bucket") == "50B+" and float(row["z_score"]) <= -3.0:
        lines.insert(1, "  PRIME RESEARCH SIGNAL: $50B+ at/below −3σ. Verify fundamentals before buying.")
    if row.get("bucket") == "50B+":
        threshold = _extra_threshold(row)
        if threshold:
            lines.append(f"  −2.75σ alert threshold: {threshold}")
    value = row.get("intrinsic_value")
    if value is None or value == "":
        lines.append(f"  Intrinsic value: N/A — {row.get('valuation_note') or 'Financial data unavailable'}")
    else:
        lines += [
            f"  Intrinsic value (DCF): {_money(value)}/share",
            f"  DCF upside/downside: {_percent(row.get('upside_downside_pct'))}"
            f"  |  Margin of safety: {_percent(row.get('margin_of_safety_pct'))}",
        ]
    link = _safe_link(row.get("tradingview", ""))
    if link:
        lines.append(f"  Chart: {link}")
    return "\n".join(lines)


def _session_label(signals: list[dict], reports: list[dict]) -> str:
    for row in signals + reports:
        value = row.get("session")
        if value:
            return str(value)
    return "not available"


def _coverage_text(failed: list[str]) -> str:
    if failed:
        return "PARTIAL SCAN — missing data in: " + ", ".join(failed) + ". Some signals may be missing."
    return "Coverage: all five buckets completed without reported data errors."


def plain_report(*, started: datetime, signals: list[dict], alerts: list[dict], failed: list[str],
                 reports: list[dict], years: float, assumptions=None, ai_summary: str | None = None) -> str:
    new = {row["ticker"] for row in alerts}
    at_four = sum(float(row["z_score"]) <= -4 for row in signals)
    at_275_or_lower = sum(row.get("bucket") == "50B+" and float(row["z_score"]) <= -2.75 for row in signals)
    lines = [
        "POTENTIALLY UNDERVALUED STOCKS — REGRESSION SCANNER",
        f"Run: {started:%b %d, %Y at %I:%M %p} Eastern",
        f"Stock prices through: {_session_label(signals, reports)}",
        "=" * 52,
        f"{len(signals)} ACTIVE SIGNALS  |  {at_four} below −4σ  |  {at_275_or_lower} $50B+ at or below −2.75σ",
        f"{len(alerts)} NEW OR WORSENED  |  {years:g}-year regression",
        _coverage_text(failed),
        "",
        "STOCKS — LARGEST MARKET CAP FIRST; MOST NEGATIVE Z-SCORE WITHIN EACH GROUP",
        "-" * 52,
    ]
    if not signals:
        lines.append("No active qualifying deviation signals found in the successfully checked symbols.")
    shown = 0
    for bucket, bucket_rows in grouped_signals(signals):
        if shown >= 100:
            break
        lines.extend(["", f"${bucket} STOCKS  |  {len(bucket_rows)} qualifying", "=" * 52])
        for row in bucket_rows:
            if shown >= 100:
                break
            shown += 1
            status = "NEW / WORSENED" if row["ticker"] in new else "EXISTING"
            if bucket == "50B+" and float(row["z_score"]) <= -3.0:
                status += ", PRIME RESEARCH SIGNAL"
            thresholds = ", ".join(f"{label} {value}" for label, value in _price_thresholds(row))
            values = [
                f"{row['ticker']} {row.get('name') or ''}".rstrip(), status,
                f"{_z(row['z_score'])} ({_zone(row)})",
                f"Close {_money(row.get('close'))}", f"Trend {_money(row.get('regression'))}",
                f"Thresholds {thresholds}", f"DCF/share {_money(row.get('intrinsic_value'))}",
            ]
            if row.get("intrinsic_value") in (None, ""):
                values.append(str(row.get("valuation_note") or "Financial data unavailable"))
            else:
                values.extend([
                    f"Upside/downside {_percent(row.get('upside_downside_pct'))}",
                    f"Margin of safety {_percent(row.get('margin_of_safety_pct'))}",
                ])
            link = _safe_link(row.get("tradingview", ""))
            if link:
                values.append(f"Chart {link}")
            lines.append(" | ".join(values))
    if len(signals) > 100:
        lines.append(f"Only the first 100 of {len(signals)} signals are shown; the full CSV is saved locally.")
    lines += [
        "",
        "HOW TO READ THE SIGNAL",
        "−3σ and −4σ are 3 and 4 historical residual standard deviations below the regression trend.",
        "Alert threshold: $2–50B at −3σ or lower; $50B+ at −2.75σ or lower.",
        "A $50B+ stock at or below −3σ is flagged for further fundamental research.",
        "Threshold prices mark signal boundaries.",
        "",
        "MODEL NOTES",
        f"Regression: {years:g} years, 250 trading sessions/year, regular-session closing prices.",
        "Intrinsic values use a scenario-based five-year cash-flow DCF, where financial data permits.",
        "Valuation does not affect which stocks qualify for this report.",
    ]
    if assumptions is not None:
        lines.append(
            f"DCF assumptions: FCFF growth {assumptions.growth:.1%}; "
            f"WACC {assumptions.wacc:.1%}; terminal growth {assumptions.terminal_growth:.1%}."
        )
    if ai_summary:
        lines += ["", "QUANTITATIVE RESEARCH SUMMARY", ai_summary]
    lines += [
        "",
        "A statistical deviation or model valuation is not an investment recommendation.",
        "Review financial statements, catalysts and data quality before acting.",
    ]
    return "\n".join(lines)


def _html_signal_row(row: dict, new: set[str]) -> str:
    ticker = row["ticker"]
    company = escape(str(row.get("name") or ""))
    status = "NEW / WORSENED" if ticker in new else "EXISTING"
    score = float(row["z_score"])
    prime = ""
    if row.get("bucket") == "50B+" and score <= -3.0:
        prime = (' <strong style="display:inline-block;color:#b3f5d0;background:#193a30;'
                 'padding:2px 4px;border-radius:3px;">Prime research signal</strong>')
    stock = (f'<strong style="color:#f0f7ff;">{escape(ticker)}</strong> '
             f'<span style="font-size:11px;color:#b6cbdc;">{company}</span>'
             f'<div style="font-size:10px;color:#a3b8cc;margin-top:3px;">{status}{prime}</div>')
    score_color = "#ffc5d2" if score <= -4.0 else "#ffe1a3"
    signal = (f'<strong style="color:{score_color};white-space:nowrap;">{escape(_z(score))}</strong>'
              f'<div style="font-size:10px;color:{score_color};margin-top:2px;">{escape(_zone(row).capitalize())}</div>')
    thresholds = ' &nbsp; '.join(
        f'<span style="white-space:nowrap;"><span style="color:#a3b8cc;">{escape(label)}</span> {escape(value)}</span>'
        for label, value in _price_thresholds(row)
    )
    intrinsic = row.get("intrinsic_value")
    dcf = escape(_money(intrinsic))
    upside = margin = "—"
    if intrinsic in (None, ""):
        note = escape(str(row.get("valuation_note") or "Financial data unavailable"))
        dcf += f'<div style="font-size:10px;color:#a8bed2;overflow-wrap:anywhere;">{note}</div>'
    else:
        upside = escape(_percent(row.get("upside_downside_pct")))
        margin = escape(_percent(row.get("margin_of_safety_pct")))
    chart = "—"
    link = _safe_link(row.get("tradingview", ""))
    if link:
        chart = (f'<a href="{escape(link, quote=True)}" style="color:#85cef7;text-decoration:underline;">'
                 'TradingView ↗</a>')
    values = (stock, signal, escape(_money(row.get("close"))), escape(_money(row.get("regression"))),
              thresholds, dcf, upside, margin, chart)
    cell_style = ('padding:6px 8px;vertical-align:middle;text-align:left;background:#0f1c2a;'
                  'border-bottom:1px solid #263b50;color:#d8e7f2;font-weight:normal;')
    cells = [f'<th scope="row" style="{cell_style}">{values[0]}</th>']
    cells.extend(f'<td style="{cell_style}">{value}</td>' for value in values[1:])
    return '<tr>' + ''.join(cells) + '</tr>'


def _html_signal_table(signals: list[dict], new: set[str]) -> str:
    columns = (("Stock / status", 18), ("Z-score / zone", 10), ("Closing price", 8),
               ("Regression trend", 9), ("Price thresholds", 18), ("DCF / share", 9),
               ("Upside / downside", 10), ("Margin of safety", 10), ("Chart", 8))
    blocks = ['<div style="width:100%;overflow-x:auto;">'
              '<table aria-label="Qualifying stocks" cellpadding="0" cellspacing="0" '
              'style="width:100%;min-width:880px;table-layout:fixed;border-collapse:collapse;'
              'border:1px solid #29435c;font-size:12px;line-height:1.35;"><thead><tr>']
    for label, width in columns:
        blocks.append(f'<th scope="col" style="width:{width}%;background:#172a3d;padding:7px 8px;'
                      f'text-align:left;font-size:11px;color:#b9d2e8;">{label}</th>')
    blocks.append('</tr></thead>')
    remaining = 100
    for bucket, rows in grouped_signals(signals):
        if remaining <= 0:
            break
        blocks.append(f'<tbody><tr><th scope="rowgroup" colspan="{len(columns)}" '
                      'style="background:#132e45;border-left:3px solid #429fd0;padding:5px 8px;'
                      'text-align:left;color:#f1f9ff;font-size:12px;">'
                      f'${escape(bucket)} Stocks &nbsp; <span style="font-weight:normal;color:#a9c2d8;">'
                      f'{len(rows)} qualifying</span></th></tr>')
        blocks.extend(_html_signal_row(row, new) for row in rows[:remaining])
        blocks.append('</tbody>')
        remaining -= len(rows)
    blocks.append('</table></div>')
    return ''.join(blocks)


def html_report(*, started: datetime, signals: list[dict], alerts: list[dict], failed: list[str],
                reports: list[dict], years: float, assumptions=None, ai_summary: str | None = None) -> str:
    """Gmail-friendly inline CSS. Every dynamic company name/link is escaped."""
    new = {row["ticker"] for row in alerts}
    at_four = sum(float(row["z_score"]) <= -4 for row in signals)
    at_275_or_lower = sum(row.get("bucket") == "50B+" and float(row["z_score"]) <= -2.75 for row in signals)
    e = escape
    session = _session_label(signals, reports)
    blocks: list[str] = []
    blocks.append('''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><meta name="supported-color-schemes" content="dark"></head>
<body bgcolor="#050912" style="margin:0;padding:0;background:#050912;color:#e4edf7;font-family:Arial,Helvetica,sans-serif;color-scheme:dark;">
<div style="max-width:1200px;margin:0 auto;padding:24px 12px;">
<div style="background:#0b1420;border:1px solid #22364a;border-top:3px solid #368dbb;border-radius:12px;padding:24px;">
<div style="font-size:12px;letter-spacing:1.5px;font-weight:bold;color:#66b7e5;">REGRESSION STOCK SCANNER</div>''')
    blocks.append(f'<h1 style="font-size:24px;line-height:1.25;margin:10px 0 8px;color:#f1f7fd;">Potentially Undervalued Stocks — {len(signals)} signals</h1>')
    blocks.append(f'<div style="color:#99aec4;font-size:13px;">{e(started.strftime("%b %d, %Y • %I:%M %p"))} ET &nbsp;·&nbsp; Prices through {e(session)} &nbsp;·&nbsp; {years:g}-year lookback</div>')
    blocks.append('<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%;margin:16px 0 8px;border-collapse:collapse;"><tr>')
    for value,label in ((at_four,"BELOW −4σ"),(at_275_or_lower,"$50B+ AT OR BELOW −2.75σ"),(len(alerts),"NEW / WORSENED")):
        blocks.append(f'<td style="width:33.3%;border:1px solid #29435c;background:#101f30;padding:7px 9px;vertical-align:middle;">'
                      f'<strong style="font-size:19px;color:#f2f9ff;vertical-align:middle;">{value}</strong> &nbsp;'
                      f'<span style="font-size:10px;color:#a6c1d8;line-height:1.45;">{label}</span></td>')
    blocks.append('</tr></table>')
    if failed:
        blocks.append('<div style="background:#342719;border:1px solid #9c7139;border-radius:8px;'
                      'padding:7px 10px;margin-bottom:10px;color:#ffdfaa;font-size:12px;line-height:1.5;">'
                      '<strong>PARTIAL SCAN.</strong> Some opportunities may be missing. '
                      f'Incomplete buckets: {e(", ".join(failed))}</div>')
    else:
        blocks.append('<div style="font-size:12px;color:#9fb5c7;margin-bottom:14px;">'
                      'All five market-cap buckets completed without reported data errors.</div>')
    blocks.append('<h2 style="font-size:16px;margin:12px 0 8px;color:#e9f4fd;">Qualifying stocks</h2>')
    if signals:
        blocks.append(_html_signal_table(signals, new))
    else:
        blocks.append('<p style="font-size:14px;color:#bcd0e2;">No qualifying stocks identified in the covered symbols.</p>')
    if len(signals) > 100:
        blocks.append(f'<p style="font-size:12px;color:#9fb5c8;">Only 100 of {len(signals)} displayed. Full CSV saved locally.</p>')
    blocks.append('<div style="margin:15px 0 0;color:#b6cbdc;font-size:12px;line-height:1.55;">'
                  '<strong>Reading the signals.</strong> A Z-score of −3σ or −4σ means the price is 3 or 4 '
                  'historical residual standard deviations below its regression trend. Alert thresholds are '
                  '−3σ for $2–50B stocks and −2.75σ for $50B+ stocks. A $50B+ stock at or below −3σ is flagged '
                  'for further fundamental research. Threshold prices mark signal boundaries.</div>')
    blocks.append('<div style="border-top:1px solid #293e54;padding-top:16px;margin-top:17px;'
                  'font-size:12px;color:#a6bbce;line-height:1.6;">'
                  f'<strong>Method:</strong> {years:g}-year linear regression using 250 trading sessions/year and regular-session closes.<br>'
                  'Intrinsic values are indicative five-year discounted cash-flow scenarios and are not screening filters.<br>')
    if assumptions is not None:
        blocks.append(f'DCF scenario: {assumptions.growth:.1%} annual cash-flow growth; '
                      f'{assumptions.wacc:.1%} discount rate; {assumptions.terminal_growth:.1%} terminal growth.<br>')
    blocks.append('These signals do not establish a buying opportunity. Confirm news, financials, data quality and model assumptions.</div>')
    if ai_summary:
        blocks.append('<div style="margin-top:19px;padding:15px;background:#14263b;border:1px solid #2b4562;border-radius:8px;color:#dfedfa;">'
                      '<strong style="font-size:14px;">Quantitative research summary</strong>'
                      f'<div style="white-space:pre-line;font-size:13px;line-height:1.7;margin-top:8px;">{e(ai_summary)}</div></div>')
    blocks.append('</div></div></body></html>')
    return "".join(blocks)
