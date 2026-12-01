#!/usr/bin/env python3
"""Event study for the documented historical cases.

This intentionally uses the first close on/after the publication date and fixed
trading-day horizons. It does not tune thresholds or claim causation.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import yaml
import yfinance as yf

ROOT = Path(__file__).resolve().parent
HORIZONS = [1, 20, 60, 120, 240]


def close_series(symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    data = yf.download(f"{symbol}.NS", start=start.date(), end=end.date(), auto_adjust=True, progress=False, timeout=30)
    if data.empty:
        return pd.Series(dtype=float)
    close = data["Close"]
    return close.iloc[:, 0] if isinstance(close, pd.DataFrame) else close


def event_metrics(series: pd.Series, event: pd.Timestamp) -> dict[str, Any]:
    if series.empty:
        return {"error": "no price data"}
    idx = series.index.searchsorted(event)
    if idx >= len(series):
        return {"error": "event is outside price data"}
    base = float(series.iloc[idx])
    out: dict[str, Any] = {"entry_date": str(series.index[idx].date()), "entry_close": round(base, 2)}
    for horizon in HORIZONS:
        j = min(idx + horizon, len(series) - 1)
        out[f"return_{horizon}d_pct"] = round((float(series.iloc[j]) / base - 1) * 100, 2)
    window = series.iloc[idx:min(idx + 241, len(series))]
    running_max = window.cummax()
    out["max_drawdown_240d_pct"] = round(float(((window / running_max) - 1).min() * 100), 2)
    return out


def main() -> int:
    cases = yaml.safe_load((ROOT / "historical_cases.yml").read_text())["cases"]
    rows = []
    for case in cases:
        event = pd.Timestamp(case["event_date"])
        start, end = event - pd.Timedelta(days=10), event + pd.Timedelta(days=400)
        symbol = case["symbol"]
        prices = close_series(symbol, start, end)
        if prices.empty and case.get("fallback_symbol"):
            symbol = case["fallback_symbol"]
            prices = close_series(symbol, start, end)
        metrics = event_metrics(prices, event)
        row = {**case, "price_symbol_used": symbol, **metrics}
        # A transparent outcome label; not used to tune the radar.
        ret = metrics.get("return_120d_pct")
        dd = metrics.get("max_drawdown_240d_pct")
        row["outcome"] = "DATA GAP" if ret is None else "WORKED" if ret > 15 else "FAILED / WEAK" if ret < 0 or (dd is not None and dd < -35) else "MIXED"
        rows.append(row)
    out = ROOT / "docs"
    out.mkdir(exist_ok=True)
    (out / "backtest_results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    md = ["# Historical event study", "", "Fixed horizons; adjusted closing prices; no threshold tuning. A result does not prove the catalyst caused the return.", "", "| Case | Type | Outcome | 1d | 20d | 60d | 120d | Max DD (240d) |", "|---|---|---|---:|---:|---:|---:|---:|"]
    for r in rows:
        f = lambda k: "n/a" if r.get(k) is None else f"{r[k]:.2f}%"
        md.append(f"| {r['name']} | {r['beneficiary_type']} | {r['outcome']} | {f('return_1d_pct')} | {f('return_20d_pct')} | {f('return_60d_pct')} | {f('return_120d_pct')} | {f('max_drawdown_240d_pct')} |")
    md += ["", "## Guardrails", "", "- Survivorship: membership and symbol history can change; point-in-time universe reconstruction is required for a publication-grade backtest.", "- Publication timing: an after-market filing enters at the next available close, so same-day gaps may already be captured.", "- No causation claim: returns include all contemporaneous news and market effects.", "- Adjacent cases are hypotheses until a supplier filing confirms program content and revenue materiality."]
    (out / "backtest_results.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} cases to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
