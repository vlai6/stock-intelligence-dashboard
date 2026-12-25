"""Offline test of New York schedule gating and dated email subjects."""
import ast
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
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
assert "github.event_name != 'schedule' || vars.REGRESSION_EMAIL_SCHEDULER != 'external'" in gate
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
