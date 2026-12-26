"""Offline test of New York schedule gating and dated email subjects."""
import ast
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from regression_scanner.email_report import html_report, plain_report
from regression_scanner.schedule_guard import (
    EDT_CRON, EST_CRON, EDT_BACKUP_CRON, EST_BACKUP_CRON, LOCAL_CRONS,
    should_send, scheduled_delivery_exists, daily_delivery_exists, is_scheduled_trigger,
)

def at(year, month, day, hour, minute, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)

# UTC conversion, NY daylight saving, weekends, and holiday-adjacent weekdays.
# A UTC schedule starts only Mon-Fri, and the scanner separately checks the
# NYSE calendar before downloading any stocks.
assert should_send("schedule", EST_CRON, at(2026, 11, 23, 13, 35))
assert not should_send("schedule", EDT_CRON, at(2026, 11, 23, 12, 35))
assert should_send("schedule", EDT_CRON, at(2026, 7, 20, 12, 35))
# Backup runs at 8:55 ET, but the opposite season's backup must be ignored.
assert should_send("schedule", EST_BACKUP_CRON, at(2026, 11, 23, 13, 55))
assert should_send("schedule", EDT_BACKUP_CRON, at(2026, 7, 20, 12, 55))
assert not should_send("schedule", EDT_BACKUP_CRON, at(2026, 11, 23, 12, 55))
assert not should_send("schedule", EST_BACKUP_CRON, at(2026, 7, 20, 13, 55))
assert not should_send("schedule", EST_CRON, at(2026, 7, 20, 13, 35))
# A matching native cron delivered many hours late is allowed to send
# its trading-day digest instead of silently skipping all email.
assert should_send("schedule", EST_CRON, at(2026, 11, 20, 21, 26))
assert should_send("schedule", EST_CRON, at(2026, 11, 23, 16, 0))
assert not should_send("schedule", EST_CRON, at(2026, 11, 21, 13, 30))  # Saturday
assert not should_send("schedule", EST_CRON, at(2026, 11, 22, 13, 30))  # Sunday
assert should_send("schedule", EST_CRON, at(2026, 11, 23, 15, 30))  # 10:30 ET native late
assert not should_send("schedule", EST_CRON, at(2026, 11, 23, 13, 0))  # before morning window
# Actual 2026-11-23 GitHub runs arrived at 19:12 and 20:07 EST;
# only the correct EST cron is eligible, and daily dedup ensures one digest.
assert not should_send("schedule", EDT_CRON, at(2026, 11, 24, 0, 12))
assert should_send("schedule", EST_CRON, at(2026, 11, 24, 1, 7))
assert not should_send("schedule", EST_CRON, at(2026, 11, 24, 6, 7))  # 1:07 AM Tue
assert should_send("schedule", EST_CRON, at(2026, 11, 23, 15, 29))  # 10:29 AM ET
# Summer/winter DST switchover is handled by the expected UTC cron.
assert not should_send("push", EST_CRON, at(2026, 11, 23, 13, 35))
assert should_send("workflow_dispatch", "", at(2026, 11, 21, 1, 0))
assert should_send(
    "workflow_dispatch", "", at(2026, 11, 23, 13, 30),
    externally_scheduled=True,
)
assert not should_send(
    "workflow_dispatch", "", at(2026, 11, 23, 16, 30),
    externally_scheduled=True,
)
assert not should_send(
    "workflow_dispatch", "", at(2026, 11, 24, 1, 7),
    externally_scheduled=True,
)
assert not should_send(
    "workflow_dispatch", "", at(2026, 11, 22, 13, 30),
    externally_scheduled=True,
)
assert is_scheduled_trigger("workflow_dispatch", True)
assert not is_scheduled_trigger("workflow_dispatch")
assert is_scheduled_trigger("schedule")
# Backup dedup recognizes only successfully delivered scheduled emails.
delivery = {"last_delivery": "2026-11-23T04:29:22-05:00",
            "last_scheduled_delivery_date": "2026-11-23"}
assert scheduled_delivery_exists(delivery, at(2026, 11, 23, 13, 55), "schedule")
assert not scheduled_delivery_exists(delivery, at(2026, 11, 24, 13, 55), "schedule")
assert not scheduled_delivery_exists(delivery, at(2026, 11, 23, 13, 55), "workflow_dispatch")
assert scheduled_delivery_exists(
    delivery, at(2026, 11, 23, 13, 55),
    "workflow_dispatch", externally_scheduled=True,
)
assert not scheduled_delivery_exists(
    {"last_delivery": "2026-11-23T04:29:22-05:00"},
    at(2026, 11, 23, 13, 55), "schedule",
)
# Exactly one live digest per Eastern calendar day. Even the 4:29 a.m.
# manual report counts; a subsequent 8:30/8:55 scheduled run must skip it.
assert daily_delivery_exists(
    {"last_delivery": "2026-11-23T04:29:22-05:00"},
    at(2026, 11, 23, 13, 30),
)
assert daily_delivery_exists(
    {"last_daily_delivery_date": "2026-11-23"},
    at(2026, 11, 23, 13, 55),
)
assert daily_delivery_exists(
    {"last_scheduled_delivery_date": "2026-11-23"},
    at(2026, 11, 23, 13, 55),
)
assert not daily_delivery_exists(
    {"last_delivery": "2026-11-23T04:29:22-05:00"},
    at(2026, 11, 24, 13, 30),
)
assert not daily_delivery_exists(
    {"last_delivery": "not-a-date"},
    at(2026, 11, 23, 13, 30),
)
assert not daily_delivery_exists(
    {}, at(2026, 11, 23, 13, 30),
)

workflow = (ROOT / ".github/workflows/cloud-email-scanner.yml").read_text()
for cron in LOCAL_CRONS:
    assert f"cron: '{cron}'\n      timezone: America/New_York" in workflow
    hour, minute = map(int, (cron.split()[1], cron.split()[0]))
    for year, month, day, offset in [(2026, 11, 23, 5), (2026, 7, 20, 4)]:
        assert should_send("schedule", cron, at(year, month, day, hour + offset, minute))
    assert should_send("schedule", cron, at(2026, 11, 24, 1, 7))
    assert not should_send("schedule", cron, at(2026, 11, 21, 15, 0))
    assert not should_send("schedule", cron, at(2026, 11, 23, 12, 0))
assert "automated:" in workflow
assert "EXTERNAL_SCHEDULED: ${{ inputs.automated || 'false' }}" in workflow
assert "default: false" in workflow
assert workflow.count("timezone: America/New_York") == len(LOCAL_CRONS)
gate, email_job = workflow.split("\n  email-alerts:\n", maxsplit=1)
assert "github.event_name != 'schedule' || vars.REGRESSION_EMAIL_SCHEDULER == 'github'" in gate
assert "concurrency:" not in gate
assert "group: dashboard-regression-scanner-cloud-email" in email_job
assert "SEND_EVERY_SCAN: '1'" in workflow
assert "SMTP_HOST: ${{ secrets.SMTP_HOST }}" in workflow
assert "SMTP_PASSWORD: ${{ secrets.SMTP_PASSWORD }}" in workflow
assert "ALERT_TO: ${{ vars.ALERT_TO || secrets.ALERT_TO }}" in workflow
assert "if: ${{ needs.schedule-gate.outputs.run_scan == 'true' }}" in workflow
# A weekday job must get a live scanner, not the manual test-email default.
assert 'github.event_name == \'schedule\' && \'live\' || inputs.mode' in workflow
assert "needs.schedule-gate.outputs.run_scan == 'true'" in workflow
assert "python regression_scanner/schedule_guard.py" in workflow

# Extract the production subject builder to execute with stubbed helpers:
# automated_scan.py imports pandas and market APIs, unavailable to fast CI.
source = (ROOT / "regression_scanner/automated_scan.py").read_text()
parsed = ast.parse(source)
target = next(n for n in parsed.body
              if isinstance(n, ast.FunctionDef) and n.name == "email_subject")
namespace = {
    "datetime": datetime,
    "ET": ZoneInfo("America/New_York"),
    "BUCKETS": [("2-5B", 2, 5), ("50B+", 50, None)],
    "zone_for": lambda z, bucket="": "-4σ" if z <= -4 else "-3σ",
    "prime_opportunity": lambda row: True,
    "_level_rank": lambda level: 1,
    "Counter": Counter,
}
# The current function imports collections.Counter itself.
exec(compile(ast.Module(body=[target], type_ignores=[]),
             "regression_scanner/automated_scan.py", "exec"), namespace)
subject = namespace["email_subject"]
one = subject([], [], run_at=at(2026, 11, 23, 13, 31, 12))
two = subject([], [], run_at=at(2026, 11, 23, 13, 31, 13))
next_day = subject([], [], run_at=at(2026, 11, 24, 13, 31, 13))
assert one.startswith("Nov 23, 2026 | Potentially Undervalued Stocks:")
assert one == two, "The user requested date-only subjects, not times"
assert next_day.startswith("Nov 24, 2026 | Potentially Undervalued Stocks:")
assert next_day != one, "Different trading days should have different subjects"
assert "new/worsened" in one

scanner_src = (ROOT / "regression_scanner/automated_scan.py").read_text()
assert 'if not force_market_day and not market_open_today()' in scanner_src
assert 'send_every_scan = os.getenv("SEND_EVERY_SCAN", "1")' in scanner_src
assert 'if alerts or send_failures or send_every_scan:' in scanner_src
assert 'send_email(subject, body, html_body=html_body)' in scanner_src
assert "daily_delivery_exists(read_state(), started)" in scanner_src
assert 'previous["last_daily_delivery_date"]' in scanner_src
assert "is_scheduled_trigger(run_event, external_schedule)" in scanner_src
assert 'previous["last_scheduled_delivery_date"]' in scanner_src
assert "[mail] Today's regression digest has already been sent." in scanner_src
assert "Show scanner failure in Actions without emailing" in workflow
assert "send_email('[Regression Scanner] CLOUD RUN FAILED'" not in workflow
assert "Save delivered alert state for next cloud run" in workflow
assert "if: ${{ !cancelled() && " in workflow
mailer = (ROOT / "regression_scanner/emailer.py").read_text()
assert 'message["Message-ID"] = make_msgid()' in mailer
assert 'message["Date"] = format_datetime' in mailer
html = (ROOT / "regression_scanner/email_report.py").read_text()
assert "<details" not in html and 'style="display:none' not in html
print("PASS: native late-day fallback, external morning gate, DST and one-digest deduplication")

prime = dict(ticker="BIG", name="Big & Co. <Holdings>", bucket="50B+", session="2026-12-24",
             z_score=-3.22, close=104.25, regression=120, sigma=5,
             lower_3=105, lower_4=100, intrinsic_value=130,
             upside_downside_pct=24.7, margin_of_safety_pct=19.8,
             tradingview='https://www.tradingview.com/chart/?symbol=BIG&layout="daily"')
small = dict(ticker="SMALL", name="Small Co.", bucket="2-5B", z_score=-4.05,
             close=30, regression=50, lower_3=35, lower_4=30,
             valuation_note="No cash flow <reported>", tradingview="javascript:alert(1)")
report_args = dict(started=at(2026, 12, 24, 13, 30), signals=[small, prime], alerts=[prime],
                   failed=["2-5B"], reports=[], years=10,
                   assumptions=SimpleNamespace(growth=.05, wacc=.1, terminal_growth=.025))
rendered = html_report(**report_args)
assert rendered.count('aria-label="Qualifying stocks"') == 1
assert rendered.count('scope="col"') == 9
assert rendered.count('scope="row"') == 2
assert rendered.index("$50B+ Stocks") < rendered.index("$2-5B Stocks")
assert rendered.index("Qualifying stocks") < rendered.index("Reading the signals.")
assert "Prime research signal" in rendered and "NEW / WORSENED" in rendered
assert "Big &amp; Co. &lt;Holdings&gt;" in rendered and "No cash flow &lt;reported&gt;" in rendered
assert 'symbol=BIG&amp;layout=&quot;daily&quot;' in rendered and "javascript:" not in rendered
for expected in ("−3.22σ", "$104.25", "$120.00", "−2.75σ</span> $106.25", "$105.00", "$100.00",
                 "$130.00", "+24.7%", "+19.8%", "N/A", "PARTIAL SCAN", "2.5% terminal growth"):
    assert expected in rendered, expected
plain = plain_report(**report_args)
stock_lines = [line for line in plain.splitlines() if line.startswith(("BIG ", "SMALL "))]
assert len(stock_lines) == 2
assert all(value in stock_lines[0] for value in ("−3.22σ", "$104.25", "$120.00", "$106.25", "$130.00", "+24.7%", "+19.8%", "Chart https://"))
assert "No cash flow <reported>" in stock_lines[1] and "javascript:" not in plain
assert "No qualifying stocks identified" in html_report(**{**report_args, "signals": []})
limited = html_report(**{**report_args, "signals": [prime] * 101})
assert limited.count('scope="row"') == 100 and "Only 100 of 101 displayed" in limited
print("PASS: horizontal email layout, populated fields, text fallback, safe links and display limits")
