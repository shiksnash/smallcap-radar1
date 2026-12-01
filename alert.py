#!/usr/bin/env python3
"""Send the latest radar summary through SMTP when secrets are configured."""
from __future__ import annotations

import html
import json
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing {name}")
    return value


def candidate_row(c: dict) -> str:
    typ = c.get("beneficiary_type", "DIRECT")
    link = ""
    if c.get("linkage"):
        l = c["linkage"]
        link = f"<br><small><b>Link:</b> {html.escape(l['relationship'])}<br><b>Exposure:</b> {html.escape(l.get('revenue_exposure','undisclosed'))}</small>"
    return f"<tr><td>{c['status']}</td><td>{typ}</td><td><b>{html.escape(c['company'])}</b> ({html.escape(c['symbol'])}){link}</td><td>{html.escape(c.get('sector',''))}</td><td>{c.get('total_score',0)}/85</td><td><a href='{html.escape(c['catalyst']['url'])}'>catalyst</a></td></tr>"


def main() -> int:
    report = json.loads((ROOT / "reports" / "latest.json").read_text(encoding="utf-8"))
    to_addr = os.getenv("ALERT_EMAIL_TO", "").strip()
    if not to_addr:
        print("ALERT_EMAIL_TO is not set; skipping email.")
        return 0
    host = required("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = required("SMTP_USER")
    password = required("SMTP_PASSWORD")
    from_addr = os.getenv("SMTP_FROM", user).strip()
    dashboard = os.getenv("DASHBOARD_URL", "").strip()
    sectors = report.get("sectors", [])[:5]
    candidates = [x for x in report.get("candidates", []) if x["status"] in {"FLAGGED", "WATCHLIST"}][:10]
    top = ", ".join(f"{x['name']} {x['score']}/25" for x in sectors) or "no sector evidence"
    period = "Morning" if "T0" not in report["meta"].get("generated_at_ist", "") else "Radar"
    subject = f"Small-cap Radar: {report['meta'].get('flagged_count',0)} flagged, {report['meta'].get('adjacent_count',0)} adjacent — {top[:80]}"
    sector_rows = "".join(f"<tr><td>{html.escape(x['name'])}</td><td>{x['score']}/25</td><td>{x['direction']}</td><td>{x['positive_count']} / {x['negative_count']}</td></tr>" for x in sectors)
    candidate_rows = "".join(candidate_row(c) for c in candidates) or "<tr><td colspan='6'>No direct or adjacent candidate matched this run. Check Run Health; this is not proof that no catalyst exists.</td></tr>"
    warnings = "".join(f"<li>{html.escape(w)}</li>" for w in report["meta"].get("warnings", [])) or "<li>None recorded</li>"
    body = f"""
    <html><body style='font-family:Segoe UI,Arial,sans-serif;max-width:900px;margin:auto'>
    <h2>India Small-cap Catalyst Radar</h2>
    <p><b>Generated:</b> {html.escape(report['meta']['generated_at_ist'])}</p>
    <p>A higher sector score means fresher, broader and more credible positive catalyst evidence. It is <b>not</b> an expected return or buy signal.</p>
    <h3>Top sectors</h3><table border='1' cellpadding='7' cellspacing='0'><tr><th>Sector</th><th>Score</th><th>Direction</th><th>+ / - evidence</th></tr>{sector_rows}</table>
    <h3>Direct and adjacent candidates</h3><table border='1' cellpadding='7' cellspacing='0'><tr><th>Status</th><th>Type</th><th>Company / linkage</th><th>Sector</th><th>Total</th><th>Source</th></tr>{candidate_rows}</table>
    <h3>Coverage warnings</h3><ul>{warnings}</ul>
    {f"<p><a href='{html.escape(dashboard)}'>Open interactive dashboard</a></p>" if dashboard else ""}
    <p><small>Research queue only, not investment advice. Adjacent means a value-chain hypothesis, not a confirmed supplier order. Verify primary filings, materiality, governance, valuation and liquidity.</small></p>
    </body></html>"""
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, from_addr, to_addr
    msg.set_content("Your email client does not display HTML. Open reports/latest.md in the repository.")
    msg.add_alternative(body, subtype="html")
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
            smtp.login(user, password); smtp.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            smtp.starttls(); smtp.login(user, password); smtp.send_message(msg)
    print(f"Alert sent to {to_addr}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
