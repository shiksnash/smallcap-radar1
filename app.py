from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent
LATEST = ROOT / "reports" / "latest.json"
REFRESH_LOCK = ROOT / "state" / "dashboard-refresh.lock"

st.set_page_config(page_title="Small-cap Catalyst Radar", page_icon="📡", layout="wide")
st.markdown("""
<style>
.block-container {padding-top: 1.4rem; padding-bottom: 3rem;}
[data-testid="stMetric"] {background:#f6f8fb;border:1px solid #e5e7eb;padding:14px;border-radius:12px;}
.flagged {border-left:5px solid #14b86e;padding:10px 14px;background:#f0fff7;border-radius:8px;}
.watch {border-left:5px solid #f4b400;padding:10px 14px;background:#fffaf0;border-radius:8px;}
.reject {border-left:5px solid #d93025;padding:10px 14px;background:#fff4f3;border-radius:8px;}
.small {color:#5f6368;font-size:.88rem;}
</style>
""", unsafe_allow_html=True)


def load_latest() -> dict[str, Any] | None:
    if not LATEST.exists():
        return None
    try:
        return json.loads(LATEST.read_text(encoding="utf-8"))
    except Exception as exc:
        st.error(f"latest.json could not be read: {exc}")
        return None


def pct(v: Any) -> str:
    return "—" if v is None else f"{float(v)*100:.1f}%"


def num(v: Any, suffix: str = "") -> str:
    return "—" if v is None else f"{float(v):.2f}{suffix}"


def score_band(score: int) -> str:
    return "Strong" if score >= 18 else "Developing" if score >= 12 else "Weak / noisy"


st.title("📡 India Small-cap Catalyst Radar")
st.caption("An evidence-first research queue — not a buy/sell signal. Your technical analysis remains the final timing gate.")

refresh_col, schedule_col = st.columns([1, 3])
with refresh_col:
    refresh_clicked = st.button("🔄 Refresh / run scan now", type="primary", use_container_width=True)
with schedule_col:
    st.caption("Automatic scans continue at 08:00 and 18:30 IST. Refresh runs an immediate scan in this app and can take a few minutes.")

if refresh_clicked:
    REFRESH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    lock_age = time.time() - REFRESH_LOCK.stat().st_mtime if REFRESH_LOCK.exists() else 10_000
    if lock_age < 20 * 60:
        st.warning("A refresh started recently. Please wait a few minutes and reload the page.")
    else:
        REFRESH_LOCK.write_text(str(time.time()), encoding="utf-8")
        try:
            with st.spinner("Scanning exchange announcements and news, then checking candidates…"):
                completed = subprocess.run(
                    [sys.executable, str(ROOT / "radar.py")], cwd=ROOT,
                    capture_output=True, text=True, timeout=20 * 60,
                )
            if completed.returncode:
                detail = (completed.stderr or completed.stdout or "Unknown scan error")[-1500:]
                st.error(f"Refresh failed. The previous report is still shown.\n\n{detail}")
            else:
                st.success("Scan complete. Loading the new report…")
                st.rerun()
        except subprocess.TimeoutExpired:
            st.error("Refresh exceeded 20 minutes. The previous report is still shown; check Run Health after the next automatic scan.")
        finally:
            REFRESH_LOCK.unlink(missing_ok=True)

report = load_latest()
if report is None:
    st.warning("No report is available yet. In GitHub, open Actions → India Small-cap Radar → Run workflow. Refresh this app when the run finishes.")
    st.stop()

meta = report["meta"]
sectors = pd.DataFrame(report.get("sectors", []))
candidates = report.get("candidates", [])

with st.sidebar:
    st.header("Filters")
    status_options = sorted({c["status"] for c in candidates})
    selected_status = st.multiselect("Candidate status", status_options, default=status_options)
    sector_options = sorted({s["name"] for s in report.get("sectors", [])} | {c.get("sector", "Other / unclassified") for c in candidates})
    selected_sectors = st.multiselect("Sectors", sector_options, default=sector_options)
    min_total = st.slider("Minimum candidate score", 0, 85, 0)
    confidence = st.multiselect("Confidence", ["HIGH", "MEDIUM", "LOW"], default=["HIGH", "MEDIUM", "LOW"])
    beneficiary_types = st.multiselect("Beneficiary type", ["DIRECT", "ADJACENT"], default=["DIRECT", "ADJACENT"])
    st.divider()
    st.caption(f"Last updated (IST): {meta.get('generated_at_ist', 'unknown')}")
    st.caption(f"Universe: {meta.get('universe_count', 0)} stocks")

filtered = [c for c in candidates if c["status"] in selected_status and c.get("sector") in selected_sectors and c.get("total_score", 0) >= min_total and c.get("confidence") in confidence and c.get("beneficiary_type", "DIRECT") in beneficiary_types]
flagged = [c for c in candidates if c["status"] == "FLAGGED"]

m1, m2, m3, m4 = st.columns(4)
m1.metric("Flagged now", len(flagged))
m2.metric("Watchlist + flagged", len([c for c in candidates if c["status"] != "REJECTED"]))
m3.metric("Adjacent names", meta.get("adjacent_count", 0))
m4.metric("Top sector", f"{sectors.iloc[0]['name']} · {int(sectors.iloc[0]['score'])}/25" if not sectors.empty else "—")

tab1, tab2, tab3, tab4, tab5 = st.tabs(["Sector radar", "Candidate stocks", "Financials & risks", "Evidence", "Run health"])

with tab1:
    st.subheader("What does a higher sector score mean?")
    st.info(report.get("score_guide", {}).get("sector_score", "The sector score ranks catalyst evidence."))
    if not sectors.empty:
        show = sectors[["name", "score", "direction", "positive_count", "negative_count", "evidence_count"]].copy()
        show.columns = ["Sector", "Score", "Direction", "Positive", "Negative", "All evidence"]
        show["Band"] = show["Score"].apply(score_band)
        fig = px.bar(show.sort_values("Score"), x="Score", y="Sector", orientation="h", color="Direction", range_x=[0, 25], color_discrete_map={"BULLISH":"#14b86e", "MIXED":"#f4b400", "BEARISH":"#d93025", "NEUTRAL":"#9aa0a6"})
        fig.update_layout(height=max(420, len(show)*35), margin=dict(l=0,r=10,t=20,b=0))
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(show.sort_values("Score", ascending=False), use_container_width=True, hide_index=True)
        st.caption("18–25 = strong evidence; 12–17 = developing; 0–11 = weak/noisy. A high score is not a forecast or expected return.")

with tab2:
    st.subheader(f"Showing {len(filtered)} candidates")
    if not candidates:
        st.warning("No company catalyst matched the monitored universe in this run. Check Run health for feed and universe coverage. This does not prove that no Indian small-cap catalyst exists.")
    elif not filtered:
        st.info("No candidates match the selected filters.")
    for c in filtered:
        css = "flagged" if c["status"] == "FLAGGED" else "watch" if c["status"] == "WATCHLIST" else "reject"
        st.markdown(f"<div class='{css}'><b>{c['status']} · {c.get('beneficiary_type','DIRECT')} · {c['company']} ({c['symbol']})</b><br><span class='small'>{c.get('sector','')} · confidence {c.get('confidence','')} · total {c.get('total_score',0)}/85</span></div>", unsafe_allow_html=True)
        a,b,c3,d = st.columns(4)
        a.metric("Sector", f"{c['sector_score']}/25")
        b.metric("Catalyst", f"{c['catalyst_score']}/25")
        c3.metric("Financial", f"{c['financial_score']}/35")
        d.metric("Risk penalty", c["risk_penalty"])
        st.markdown(f"**Catalyst:** [{c['catalyst']['title']}]({c['catalyst']['url']})")
        st.caption(f"Why matched: “{c.get('matched_alias','')}” · source weight {c['catalyst'].get('source_weight','—')}/5")
        if c.get("linkage"):
            link = c["linkage"]
            st.markdown(f"**Why it is adjacent:** {link['relationship']}")
            st.markdown(f"**Supplies/role:** {link.get('role','value-chain supplier')}  \n**Revenue exposure:** {link.get('revenue_exposure','undisclosed')}  \n**Relationship evidence:** [{link['evidence_title']}]({link['evidence_url']})")
            st.warning("Adjacent does not mean the supplier has won an order. It is a value-chain hypothesis until a company filing confirms pass-through and materiality.")
        with st.expander("See evidence, financials and risks"):
            st.json({"financials": c.get("financials", {}), "risks": c.get("risks", []), "corroborating_evidence": c.get("corroborating_evidence", []), "negative_evidence": c.get("negative_evidence", [])}, expanded=False)
        st.divider()

with tab3:
    rows = []
    for c in filtered:
        f = c.get("financials", {})
        rows.append({"Status":c["status"], "Type":c.get("beneficiary_type","DIRECT"), "Company":c["company"], "Symbol":c["symbol"], "Revenue CAGR":pct(f.get("revenue_cagr_3y")), "Profit CAGR":pct(f.get("profit_cagr_3y")), "ROE":pct(f.get("roe")), "Debt/equity":num(f.get("debt_equity"),"x"), "Interest cover":num(f.get("interest_cover"),"x"), "OCF/PAT":num(f.get("ocf_pat"),"x"), "P/E":num(f.get("trailing_pe")), "Risks":" | ".join(c.get("risks",[]))})
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info("Financials appear after at least one company catalyst is detected.")
    st.warning("The automated checks do not yet prove clean governance. Open the annual report and latest exchange filing to verify promoter pledge, auditor remarks, related-party balances, dilution and order terms.")

with tab4:
    for s in report.get("sectors", []):
        if s["name"] not in selected_sectors:
            continue
        with st.expander(f"{s['name']} — {s['score']}/25 — {len(s.get('evidence', []))} items"):
            st.write("Score components", s.get("score_components", {}))
            for e in s.get("evidence", []):
                st.markdown(f"- **{e.get('polarity','').upper()}** [{e['title']}]({e['url']}) · {e.get('source','source')} · {e.get('age_hours',0):.0f}h old")

with tab5:
    warnings = meta.get("warnings", [])
    if warnings:
        st.error("This run has coverage warnings. Treat ‘no candidates’ as inconclusive.")
        for w in warnings:
            st.write("-", w)
    else:
        st.success("No feed or universe warnings were recorded.")
    if meta.get("source_health"):
        st.subheader("Source coverage")
        health = pd.DataFrame(meta["source_health"])
        keep = [c for c in ["source", "status", "items", "message"] if c in health.columns]
        st.dataframe(health[keep], use_container_width=True, hide_index=True)
    if meta.get("collection_stats"):
        st.subheader("Collection diagnostics")
        st.json(meta["collection_stats"], expanded=False)
    st.json({k:v for k,v in meta.items() if k != "warnings"}, expanded=False)
    st.subheader("Near misses / exclusions")
    if report.get("near_misses"):
        st.dataframe(pd.DataFrame([{k:v for k,v in x.items() if k != "evidence"} for x in report["near_misses"]]), use_container_width=True, hide_index=True)
    else:
        st.caption("None recorded in this run.")
    st.subheader("Download")
    c1,c2 = st.columns(2)
    c1.download_button("Download JSON", json.dumps(report, indent=2), "smallcap-radar.json", "application/json", use_container_width=True)
    md = (ROOT / "reports" / "latest.md").read_text(encoding="utf-8") if (ROOT / "reports" / "latest.md").exists() else ""
    c2.download_button("Download Markdown", md, "smallcap-radar.md", "text/markdown", use_container_width=True)

st.divider()
st.caption(meta.get("disclaimer", "Research only; not investment advice."))
