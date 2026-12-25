# Schedule the regression email at 8:30 a.m. Eastern

GitHub's 8:30 a.m. cron started at 2:37 p.m. Eastern on Dec. 24, 2026.
The scanner sent the email four minutes later. An independent scheduler can
request the existing workflow at 8:30 a.m. Eastern on weekdays. GitHub still
queues and runs the scan, so the email arrives after processing completes.

## One-time setup (free cron-job.org option)

1. Create a free account at https://cron-job.org/ and enable two-factor
   authentication. Do not put your GitHub credential in the repository,
   Streamlit secrets, chat messages, or source files.
2. In GitHub, open Settings -> Developer settings -> Personal access tokens
   -> Fine-grained tokens and create a token scoped to **only**
   `vlai6/stock-intelligence-dashboard`. Give it repository **Actions:
   Read and write** permissions. Set a short expiration and renew it before
   expiration. (Use the minimum permissions GitHub allows for workflow
   dispatch.)
3. Create a new cron-job.org cron job and leave it paused during setup.
   - **Name:** Stock Intelligence Toolkit - Regression Email
   - **URL:**
     `https://api.github.com/repos/vlai6/stock-intelligence-dashboard/actions/workflows/cloud-email-scanner.yml/dispatches`
   - **Schedule:** Monday–Friday, **08:30**, time zone **America/New_York**
   - **HTTP method:** `POST`
   - **Content-Type:** `application/json`
   - **Header:** `Authorization: Bearer YOUR_FINE_GRAINED_GITHUB_TOKEN`
   - **Header:** `Accept: application/vnd.github+json`
   - **Request body:**
     ```json
     {"ref":"main","inputs":{"mode":"live","automated":"true"}}
     ```
4. To verify access without sending an email, temporarily use
   `{"ref":"main","inputs":{"mode":"dry-run-small","automated":"false"}}`
   for the test request. Check for HTTP **200** or **204**, then open the run in
   [GitHub Actions](https://github.com/vlai6/stock-intelligence-dashboard/actions)
   and confirm it ran in dry-run mode. Restore the live request body from step 3.
5. Enable the external job after confirming the dry-run dispatch. The workflow
   defaults to external scheduling, and native cron runs skip the scan. To move
   back to the GitHub timer, pause the external job and set
   `REGRESSION_EMAIL_SCHEDULER` to `github` in the repository's
   **Settings → Secrets and variables → Actions → Variables**. Remove the
   variable to return to external scheduling.
6. After the first scheduled trading day, compare the scheduler's request time
   with `[schedule] actual Eastern` and `[mail] Email sent successfully` in
   the Actions logs. The published `state/alerts.json` contains the send timestamp.

## Safeguards already built into the workflow

- The external service only requests the **existing** GitHub Actions job.
  SMTP credentials remain entirely in GitHub Actions Secrets.
- External scheduled dispatches are accepted only Monday–Friday between
  **08:20 and 10:30 America/New_York**, including daylight-saving changes.
- External dispatch runs by default. To use the native cron, set
  `REGRESSION_EMAIL_SCHEDULER` to `github` and pause the external job.
- The scanner skips a live digest if the same Eastern calendar date already
  has a recorded successful send.
- **Manual LIVE scans also count toward that same daily digest limit.** If you
  manually send the digest at 04:30 ET, the 08:30 scheduled attempt will skip.
  **Dry runs do not send email**; selecting `test-email` deliberately sends
  a separate SMTP diagnostic message.
- Scan failures are logged in GitHub Actions, **not emailed as an additional
  "cloud run failed" message**.
- Workflows still skip NYSE holidays and may include partial-scan warnings.
- The state marker is restored from the Actions cache; a cache outage/loss,
  concurrent external systems, or a crash between SMTP acceptance and saving
  the marker can break deduplication. This is best-effort one-email-per-day
  protection, not a mathematically strict delivery guarantee.

## If automatic triggering still does not work

- Confirm the workflow is **enabled** in Actions and located on the default
  `main` branch. A disabled workflow does not react to external dispatches
  or GitHub cron.
- Check the cron-job.org history: **401** usually indicates an invalid token;
  **403** can be missing Actions permission or policy; **404** can be a wrong
  URL, branch/workflow or inaccessible repository; **200/204** is accepted.
- Then check GitHub Actions logs separately: queueing, market-day gating,
  price source failures and SMTP can all prevent an email after a dispatch.

Sources:
- GitHub workflow dispatch: https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event
- GitHub scheduled event limits: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule
- External scheduler: https://docs.cron-job.org/creating-cron-jobs.html
