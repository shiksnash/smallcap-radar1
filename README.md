# India Small-cap Catalyst Radar v2.1

An evidence-first research queue for Indian small-cap catalysts. The primary interface is an interactive Streamlit dashboard with a **Refresh / run scan now** button. GitHub Actions continues the 08:00 and 18:30 IST scans and email alerts in the background. It is **not** a buy/sell system.

## One-time setup (recommended)

1. In GitHub, open `shiksnash/smallcap-radar1` → **Add file → Upload files**. Drag the **contents** of the supplied `repo-update/` folder onto the page and commit. GitHub preserves the included folder paths.
2. Open <https://share.streamlit.io/> → **Create app** → choose `shiksnash/smallcap-radar1`, branch `main`, file `app.py` → **Deploy**.
3. Bookmark the Streamlit link. That dashboard is now the normal interface; use **Refresh / run scan now** whenever you want an immediate scan.

No desktop GitHub app, command line, manual folder moves, or artifact downloads are needed for normal use.

## What changed from v1

1. **No silent empty result:** a credible catalyst remains visible as `WATCHLIST` when financial data is missing; `FLAGGED` is reserved for stronger total scores.
2. **Better company matching:** legal suffixes are removed and strict aliases are used instead of requiring an exact full company name.
3. **Direct vs adjacent:** `value_chain.yml` maps prime/sector triggers to evidence-backed small-cap suppliers and ancillary providers. Adjacent names receive the same financial/risk checks and an explicit uncertainty haircut.
4. **Transparent exclusions:** negative-only matches and run-health failures are shown.
5. **Frontend:** `app.py` gives filters, sector charts, candidate cards, financials, risks, evidence links and downloads.
6. **Alerts:** the workflow runs at 08:00 and 18:30 IST and emails both direct and adjacent names.
7. **Validation:** `historical_cases.yml` plus `backtest.py` run a fixed-horizon event study and preserve failures.

## Sector score (0–25)

`volume (0–7) + source quality (0–5) + breadth (0–5) + recency (0–4) + momentum (0–4) − negative penalty (0–10)`, capped at 0–25.

A higher score means that positive sector evidence is **more recent, numerous, independently sourced and credible**, with fewer offsetting negative events. It does **not** mean “25% upside,” a 25/25 probability of profit, or a buy signal.

Suggested reading bands:

- **18–25:** strong, broad, recent evidence
- **12–17:** developing; investigate
- **0–11:** weak, stale, sparse or offset by negatives

## Candidate score

- Sector: up to 25
- Company catalyst: up to 25
- Financial quality: up to 35
- Risk penalties: negative
- Technical analysis: deliberately separate

`DIRECT` means the small-cap itself appears in catalyst evidence. `ADJACENT` means an evidence-backed value-chain link was triggered. Adjacent is a hypothesis until a supplier filing confirms an order and material revenue exposure.

## Update the existing repository in one go

Upload the supplied `repo-update/` folder contents in one drag-and-drop operation at the repository root and allow GitHub to replace files with the same names. The workflow must end up at `.github/workflows/radar.yml`, not at the root.

Required root files:

- `radar.py`, `app.py`, `alert.py`, `backtest.py`
- `sectors.yml`, `value_chain.yml`, `historical_cases.yml`
- `requirements.txt`
- `data/universe_seed.csv`
- `tests/`
- `.github/workflows/radar.yml`

## Test in GitHub

1. Open **Actions → India Small-cap Radar → Run workflow**.
2. Open the run. `Run tests` must pass before the live scan starts.
3. Confirm `Build radar report` prints counts for `flagged`, `all_candidates`, and warnings.
4. Open `reports/latest.md` in the Code tab or use the dashboard.
5. If `Run health` reports a failed universe/feed, do not interpret zero candidates as “nothing exists.”

## Configure twice-daily email alerts

The cron is already set to 08:00 and 18:30 IST. GitHub schedules can start several minutes late.

Go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Example for Gmail |
|---|---|
| `ALERT_EMAIL_TO` | your destination email |
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` | your Gmail address |
| `SMTP_PASSWORD` | a 16-character Google App Password, not your normal password |
| `SMTP_FROM` | usually the same Gmail address |
| `DASHBOARD_URL` | add after Streamlit deployment |

For Gmail: enable two-step verification, create an App Password, and use it as `SMTP_PASSWORD`. If `ALERT_EMAIL_TO` is absent the radar still runs and simply skips email.

## Interactive dashboard

1. Visit <https://share.streamlit.io/> and sign in with GitHub.
2. Click **Create app**.
3. Select repository `shiksnash/smallcap-radar1`, branch `main`, file `app.py`.
4. Click **Deploy**. Private repositories require Streamlit’s GitHub permission for that repository.
5. Copy the app URL.
6. In GitHub, create/update the `DASHBOARD_URL` Actions secret with that URL.
7. Run the workflow once. The email will contain the dashboard link.

The dashboard shows sector scores and score explanations, direct and adjacent candidates, financials, risks, evidence links, source-by-source Run Health, and downloads. Its refresh button runs a scan inside the app and displays the result immediately. Scheduled GitHub Actions runs remain the durable background record and continue to send alerts.

The workflow commits `reports/latest.json`, `reports/latest.md` and caches back to `main`; Streamlit then reloads the new report. If branch protection blocks the bot commit, allow GitHub Actions to push or create an exception for this workflow.

## Extend the supply-chain map safely

Edit `value_chain.yml`. Every row requires:

- trigger aliases (prime, program or demand node)
- beneficiary NSE symbol
- what it supplies / role
- plain-English relationship
- primary or company source URL
- revenue exposure, or explicitly `undisclosed`
- mapping confidence 1–5

Do not add a relationship based only on a broker/social-media claim. The engine ignores incomplete rows. A mapping can surface a `WATCHLIST` name; it cannot prove an order.

## Run locally (optional)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pytest -q
python radar.py
streamlit run app.py
```

Run historical event study:

```bash
python backtest.py
```

Outputs: `docs/backtest_results.md` and `.json`.

No local setup is required for this: after upload, open **Actions → Historical event study → Run workflow**, then download the `historical-event-study` artifact. The case definitions are visible in `historical_cases.yml` so wins and failures cannot be quietly removed.

## Interpreting zero candidates

A zero is valid only when all of these are true:

- universe loaded with the expected count;
- feeds returned evidence;
- no run-health warning exists;
- no direct alias matched;
- no evidence-backed value-chain trigger matched.

Otherwise the dashboard labels the run inconclusive. The system never invents a stock merely to fill a quota.

## Known limitations

- NSE and BSE announcement RSS feeds are the primary discovery sources; Google News RSS adds broader sector/company discovery. Open and verify the linked filing.
- The bundled universe seed is deliberately partial; normal runs refresh the official Nifty Smallcap 250 CSV and cache it.
- Point-in-time index membership is needed for rigorous historical backtests.
- Automated financials can contain provider mapping gaps; verify annual reports.
- Supplier relationships and revenue exposure change. Review `value_chain.yml` quarterly.
- Governance checks are not complete until promoter pledge, auditor remarks, related-party transactions, dilution and credit ratings are read from primary documents.
