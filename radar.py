#!/usr/bin/env python3
"""India Small-cap Catalyst Radar v2.

Evidence-first research queue. It does not make buy/sell recommendations.
The key design change from v1 is that a credible catalyst is always visible:
missing financial data downgrades it to WATCHLIST instead of silently deleting it.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yaml

try:
    import feedparser
except ImportError:  # tiny RSS fallback keeps diagnostics/tests usable
    import xml.etree.ElementTree as ET
    from types import SimpleNamespace

    class _FeedParserFallback:
        @staticmethod
        def parse(content: bytes) -> Any:
            root = ET.fromstring(content)
            entries = []
            for item in root.findall(".//item"):
                get = lambda tag: (item.findtext(tag) or "").strip()
                entries.append(SimpleNamespace(title=get("title"), link=get("link"), published=get("pubDate"), updated="", summary=get("description"), source=SimpleNamespace(title=get("source"))))
            return SimpleNamespace(entries=entries)

    feedparser = _FeedParserFallback()

ROOT = Path(__file__).resolve().parent
IST = ZoneInfo("Asia/Kolkata")
USER_AGENT = "Mozilla/5.0 (compatible; IndiaSmallcapCatalystRadar/2.1; research-only)"
OFFICIAL_UNIVERSE_URLS = [
    "https://www.niftyindices.com/IndexConstituent/ind_niftysmallcap250list.csv",
    "https://archives.nseindia.com/content/indices/ind_niftysmallcap250list.csv",
]
GOOGLE_RSS = "https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
NSE_ANNOUNCEMENTS_RSS = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"
BSE_ANNOUNCEMENTS_RSS = "https://www.bseindia.com/data/xml/announcements.xml"

LEGAL_WORDS = {
    "limited", "ltd", "india", "industries", "industry", "company", "corporation",
    "corp", "private", "pvt", "technologies", "technology", "systems", "system",
    "and", "the",
}
POSITIVE_TERMS = {
    "order": 6, "contract": 6, "award": 6, "purchase order": 8,
    "letter of award": 7, "loa": 5, "commissioned": 6, "commissioning": 5,
    "approval": 6, "approved": 6, "capacity expansion": 5, "new facility": 5,
    "export order": 8, "tender won": 7, "lowest bidder": 3, "l1 bidder": 3,
    "production linked incentive": 5, "pli": 4, "acquisition": 3,
    "wins": 6, "won": 6, "secures": 6, "receives": 4, "bags": 6,
    "signs agreement": 4, "order book": 3,
}
NEGATIVE_TERMS = {
    "order cancelled": 8, "contract cancelled": 8, "cancellation": 6,
    "default": 9, "downgrade": 6, "fraud": 10, "sebi order": 8,
    "insolvency": 10, "delay": 4, "cost overrun": 5, "recall": 6,
    "regulatory action": 7, "promoter pledge": 5, "auditor resignation": 7,
    "rejected": 8, "denied": 8, "refused": 8, "fails": 7, "failed": 7,
    "pushed back": 7, "setback": 7, "dims": 7, "sinking": 7, "sinks": 7,
    "slumps": 6, "plunges": 6, "warning letter": 7, "import alert": 8,
}
SOURCE_WEIGHTS = {
    "bseindia.com": 5, "nseindia.com": 5, "sebi.gov.in": 5, "pib.gov.in": 5,
    "gov.in": 5, "reuters.com": 4, "livemint.com": 3, "economictimes": 3,
    "moneycontrol.com": 3, "business-standard.com": 3, "cnbctv18.com": 3,
}


@dataclass
class NewsItem:
    title: str
    url: str
    published: str
    source: str
    summary: str = ""
    sector: str = ""
    polarity: str = "neutral"
    source_weight: int = 2
    age_hours: float = 999.0
    id: str = ""

    def finalize(self, now: datetime) -> "NewsItem":
        text = f"{self.title} {self.summary}".lower()
        self.polarity = classify_polarity(text)
        self.source_weight = source_weight(self.url, self.source)
        dt = parse_date(self.published)
        self.age_hours = max(0.0, (now - dt).total_seconds() / 3600) if dt else 999.0
        self.id = hashlib.sha1(f"{self.title}|{self.url}".encode()).hexdigest()[:12]
        return self


def clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))).strip()


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def parse_date(value: str) -> datetime | None:
    if not value:
        return None
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(value)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            return None


def source_weight(url: str, source: str = "") -> int:
    hay = f"{url} {source}".lower()
    for token, weight in SOURCE_WEIGHTS.items():
        if token in hay:
            return weight
    return 2


def classify_polarity(text: str) -> str:
    norm = normalize(text)
    pos = max((v for k, v in POSITIVE_TERMS.items() if normalize(k) in norm), default=0)
    neg = max((v for k, v in NEGATIVE_TERMS.items() if normalize(k) in norm), default=0)
    # Negative outcome language must override a merely mentioned positive event.
    # Example: "FDA dims ... hopes of approval, sinking stock" contains the word
    # approval but describes a setback, not a catalyst.
    if neg >= 6 or neg >= max(5, pos):
        return "negative"
    if pos:
        return "positive"
    return "neutral"


def company_aliases(company: str, symbol: str) -> list[str]:
    """Create strict but practical aliases; fixes v1 exact legal-name matching."""
    base = normalize(company)
    tokens = [t for t in base.split() if t not in LEGAL_WORDS]
    aliases = {base, " ".join(tokens)}
    if len(tokens) >= 2:
        aliases.add(" ".join(tokens[:2]))
    sym = normalize(symbol)
    if len(sym) >= 4:  # exact token boundaries below keep short symbols controlled
        aliases.add(sym)
    return sorted((a for a in aliases if len(a) >= 5), key=len, reverse=True)


def match_company(item: NewsItem, universe: pd.DataFrame) -> tuple[pd.Series | None, str]:
    text = f" {normalize(item.title + ' ' + item.summary)} "
    best: tuple[int, pd.Series, str] | None = None
    for _, row in universe.iterrows():
        for alias in company_aliases(str(row["Company Name"]), str(row["Symbol"])):
            if f" {alias} " in text or (len(alias) >= 12 and alias in text):
                score = len(alias)
                if best is None or score > best[0]:
                    best = (score, row, alias)
    return (best[1], best[2]) if best else (None, "")


def contains_phrase(text: str, phrase: str) -> bool:
    hay, needle = f" {normalize(text)} ", normalize(phrase)
    return bool(needle and f" {needle} " in hay)


def is_india_relevant(item: NewsItem, universe: pd.DataFrame | None = None) -> bool:
    """Reject global false positives while retaining Indian company/sector news."""
    hay = f"{item.title} {item.summary} {item.source} {item.url}"
    official = any(token in hay.lower() for token in (
        "nseindia.com", "nsearchives.nseindia.com", "bseindia.com", "sebi.gov.in", "pib.gov.in"
    ))
    if official:
        return True
    if universe is not None and not universe.empty and match_company(item, universe)[0] is not None:
        return True
    markers = [
        "india", "indian", "nse", "bse", "sebi", "₹", "crore", "lakh",
        "ministry of defence", "hindustan aeronautics", "hal", "bharat electronics",
        "bel", "drdo", "isro", "powergrid", "power grid corporation", "indian railways",
    ]
    return any(contains_phrase(hay, marker) if marker.isalnum() else marker.lower() in hay.lower() for marker in markers)


def request(url: str, timeout: int = 25) -> requests.Response:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/csv,application/rss+xml,text/xml,application/xml,*/*",
        "Accept-Language": "en-IN,en;q=0.9",
        "Referer": "https://www.google.com/",
    }
    r = requests.get(url, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r


def load_universe() -> tuple[pd.DataFrame, str, list[str]]:
    warnings: list[str] = []
    cache = ROOT / "state" / "universe.csv"
    for url in OFFICIAL_UNIVERSE_URLS:
        try:
            r = request(url)
            if len(r.content) < 1000:
                raise ValueError("response too small")
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(r.content)
            frame = pd.read_csv(cache)
            return standardize_universe(frame), url, warnings
        except Exception as exc:
            warnings.append(f"Universe source failed: {url} ({type(exc).__name__})")
    if cache.exists():
        warnings.append("Using the last successful cached universe; verify its date in Run Health.")
        return standardize_universe(pd.read_csv(cache)), str(cache), warnings
    seed = ROOT / "data" / "universe_seed.csv"
    if seed.exists():
        warnings.append("Official universe unavailable; using the bundled seed universe. Candidate coverage is partial.")
        return standardize_universe(pd.read_csv(seed)), str(seed), warnings
    raise RuntimeError("No small-cap universe available. Add data/universe_seed.csv or rerun when NSE is reachable.")


def standardize_universe(frame: pd.DataFrame) -> pd.DataFrame:
    renames = {}
    for col in frame.columns:
        low = col.strip().lower()
        if "company" in low and "name" in low:
            renames[col] = "Company Name"
        elif low == "symbol" or "nse symbol" in low:
            renames[col] = "Symbol"
        elif "industry" in low or "sector" in low:
            renames[col] = "Industry"
    frame = frame.rename(columns=renames)
    missing = {"Company Name", "Symbol"} - set(frame.columns)
    if missing:
        raise ValueError(f"Universe missing columns: {sorted(missing)}")
    if "Industry" not in frame:
        frame["Industry"] = "Unclassified"
    frame = frame[["Company Name", "Symbol", "Industry"]].dropna(subset=["Company Name", "Symbol"])
    frame["Symbol"] = frame["Symbol"].astype(str).str.strip()
    return frame.drop_duplicates("Symbol").reset_index(drop=True)


def load_sectors() -> dict[str, dict[str, Any]]:
    return yaml.safe_load((ROOT / "sectors.yml").read_text(encoding="utf-8"))["sectors"]


def load_value_chain() -> list[dict[str, Any]]:
    """Load only mappings that carry explicit relationship evidence."""
    path = ROOT / "value_chain.yml"
    if not path.exists():
        return []
    rows = yaml.safe_load(path.read_text(encoding="utf-8")).get("relationships", [])
    required = {"sector", "trigger_aliases", "beneficiary_symbol", "relationship", "evidence_url", "evidence_title"}
    return [row for row in rows if required.issubset(row) and str(row.get("evidence_url", "")).startswith("http")]


def fixture_news(path: str, now: datetime) -> list[NewsItem]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [NewsItem(**x).finalize(now) for x in raw]


def fetch_feed(url: str, sector: str, now: datetime, source_label: str = "") -> tuple[list[NewsItem], str | None]:
    try:
        parsed = feedparser.parse(request(url).content)
        items = []
        for e in parsed.entries[:250]:
            source = clean_text(getattr(getattr(e, "source", None), "title", "")) or source_label
            item = NewsItem(
                title=clean_text(getattr(e, "title", "")),
                url=str(getattr(e, "link", "")),
                published=str(getattr(e, "published", getattr(e, "updated", ""))),
                source=source,
                summary=clean_text(getattr(e, "summary", "")),
                sector=sector,
            ).finalize(now)
            if item.title:
                items.append(item)
        if not items:
            return [], f"Feed returned no usable items: {source_label or sector or url}"
        return items, None
    except Exception as exc:
        return [], f"Feed failed for {source_label or sector or url}: {type(exc).__name__}: {exc}"


def collect_news(
    sectors: dict[str, dict[str, Any]],
    now: datetime,
    lookback_hours: int,
    universe: pd.DataFrame | None = None,
) -> tuple[list[NewsItem], list[str], list[dict[str, Any]], dict[str, int]]:
    items: list[NewsItem] = []
    warnings: list[str] = []
    source_health: list[dict[str, Any]] = []

    # Official machine-readable feeds. NSE's JSON page API is often blocked on
    # hosted runners, while its archive RSS endpoint is intended for feed readers.
    # BSE also publishes a corporate-announcements RSS feed.
    exchange_sources = [
        ("NSE Corporate Announcements", NSE_ANNOUNCEMENTS_RSS),
        ("BSE Corporate Announcements", BSE_ANNOUNCEMENTS_RSS),
    ]
    exchange_count = 0
    for label, url in exchange_sources:
        found, err = fetch_feed(url, "", now, label)
        exchange_count += len(found)
        items.extend(found)
        source_health.append({"source": label, "url": url, "status": "FAILED" if err else "OK", "items": len(found), "message": err or ""})
        if err:
            warnings.append(err)

    # Google News is a discovery fallback, not the sole source. Two query
    # families per sector improve recall without issuing 251 company queries.
    catalysts = '"order received" OR "wins order" OR contract OR tender OR approval OR commissioning OR capex OR investment OR cancellation OR downgrade'
    google_count = 0
    google_failures = 0
    for name, spec in sectors.items():
        terms = spec.get("search_terms", [])
        anchors = " OR ".join(f'"{x}"' for x in terms[:6])
        queries = [
            f"India ({anchors}) ({catalysts}) when:{max(1, lookback_hours // 24 + 1)}d",
            f"India ({anchors}) (smallcap OR NSE OR BSE OR company) when:{max(1, lookback_hours // 24 + 1)}d",
        ]
        sector_seen: dict[str, NewsItem] = {}
        sector_errors: list[str] = []
        for raw_query in queries:
            query = quote_plus(raw_query)
            found, err = fetch_feed(GOOGLE_RSS.format(query=query), name, now, f"Google News · {name}")
            for item in found:
                sector_seen.setdefault(item.id, item)
            if err:
                sector_errors.append(err)
                google_failures += 1
            time.sleep(0.10)
        google_count += len(sector_seen)
        items.extend(sector_seen.values())
        source_health.append({
            "source": f"Google News · {name}", "url": "Google News RSS",
            "status": "FAILED" if len(sector_errors) == len(queries) else "PARTIAL" if sector_errors else "OK",
            "items": len(sector_seen), "message": "; ".join(sector_errors),
        })
    if google_count == 0:
        warnings.append("Google News discovery returned zero usable items across all sectors.")
    elif google_failures:
        warnings.append(f"Google News discovery had {google_failures} failed/empty sector queries; see source health.")
    if exchange_count == 0:
        warnings.append("Both exchange announcement feeds returned zero items; corporate-filing coverage is incomplete.")

    # Deduplicate while preserving sector tags as a list encoded later.
    unique: dict[str, NewsItem] = {}
    stale_count = 0
    for item in items:
        if item.age_hours <= lookback_hours or item.age_hours == 999.0:
            unique.setdefault(item.id, item)
        else:
            stale_count += 1
    relevant = [item for item in unique.values() if is_india_relevant(item, universe)]
    irrelevant_count = len(unique) - len(relevant)
    if not relevant:
        warnings.append("No India-relevant items survived relevance filtering; treat this run as inconclusive.")
    stats = {
        "raw_items": len(items), "deduplicated_items": len(unique),
        "india_relevant_items": len(relevant), "irrelevant_items_filtered": irrelevant_count,
        "stale_items_filtered": stale_count, "exchange_items": exchange_count,
        "google_items": google_count,
    }
    return relevant, warnings, source_health, stats


def sector_for_text(text: str, sectors: dict[str, dict[str, Any]], fallback: str = "") -> str:
    norm = normalize(text)
    scored = []
    for name, spec in sectors.items():
        vocabulary = list(spec.get("keywords", [])) + list(spec.get("search_terms", []))
        hits = sum(1 for k in vocabulary if contains_phrase(norm, str(k)))
        scored.append((hits, name))
    hits, name = max(scored, default=(0, fallback))
    return name if hits else fallback


def sector_score(items: list[NewsItem]) -> tuple[int, str, dict[str, int]]:
    pos = [x for x in items if x.polarity == "positive"]
    neg = [x for x in items if x.polarity == "negative"]
    weighted = sum(x.source_weight * (1.0 if x.age_hours <= 24 else 0.6) for x in pos)
    volume = min(7, round(2.5 * math.log1p(weighted)))
    quality = min(5, max((x.source_weight for x in pos), default=0))
    breadth = min(5, len({normalize(x.source) or x.url.split("/")[2] for x in pos}))
    recency = 4 if any(x.age_hours <= 12 for x in pos) else 3 if any(x.age_hours <= 24 for x in pos) else 2 if pos else 0
    momentum = min(4, max(0, len(pos) - len(neg)))
    penalty = min(10, sum(max(2, x.source_weight) for x in neg))
    score = max(0, min(25, volume + quality + breadth + recency + momentum - penalty))
    if pos and len(pos) > len(neg):
        direction = "BULLISH"
    elif neg and len(neg) > len(pos):
        direction = "BEARISH"
    elif pos or neg:
        direction = "MIXED"
    else:
        direction = "NEUTRAL"
    return score, direction, {"volume": volume, "source_quality": quality, "breadth": breadth, "recency": recency, "momentum": momentum, "negative_penalty": -penalty}


def catalyst_score(item: NewsItem, corroboration: int) -> int:
    text = normalize(item.title + " " + item.summary)
    event = max((v for k, v in POSITIVE_TERMS.items() if k in text), default=0)
    recency = 4 if item.age_hours <= 12 else 3 if item.age_hours <= 24 else 2 if item.age_hours <= 48 else 1
    return min(25, event + item.source_weight + recency + min(5, max(0, corroboration - 1) * 2))


def safe_float(v: Any) -> float | None:
    try:
        value = float(v)
        return value if math.isfinite(value) else None
    except Exception:
        return None


def cagr(first: float | None, last: float | None, years: int) -> float | None:
    if first is None or last is None or first <= 0 or years <= 0:
        return None
    return (last / first) ** (1 / years) - 1


def financials_for(symbol: str) -> tuple[dict[str, Any], list[str]]:
    """Fetch only for detected candidates, not all 250 symbols."""
    cache_path = ROOT / "state" / "financials.json"
    cache: dict[str, Any] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except Exception:
            cache = {}
    cached = cache.get(symbol)
    if cached and cached.get("fetched_at", "") >= (datetime.now(timezone.utc) - timedelta(hours=18)).isoformat():
        return cached["data"], cached.get("warnings", [])
    warnings: list[str] = []
    data: dict[str, Any] = {}
    try:
        import yfinance as yf
        t = yf.Ticker(f"{symbol}.NS")
        inc, bal, cf = t.financials, t.balance_sheet, t.cashflow
        info = t.info or {}

        def row(df: pd.DataFrame, names: list[str]) -> list[float]:
            for n in names:
                if n in df.index:
                    return [float(x) for x in df.loc[n].dropna().iloc[::-1].tolist()]
            return []

        rev = row(inc, ["Total Revenue", "Operating Revenue"])
        pat = row(inc, ["Net Income", "Net Income Common Stockholders"])
        equity = row(bal, ["Stockholders Equity", "Total Equity Gross Minority Interest"])
        debt = row(bal, ["Total Debt"])
        ebit = row(inc, ["EBIT", "Operating Income"])
        interest = row(inc, ["Interest Expense", "Interest Expense Non Operating"])
        ocf = row(cf, ["Operating Cash Flow", "Total Cash From Operating Activities"])
        years = max(1, min(len(rev), 4) - 1)
        revenue_cagr = cagr(rev[0] if rev else None, rev[-1] if rev else None, years)
        profit_cagr = cagr(pat[0] if pat else None, pat[-1] if pat else None, max(1, min(len(pat), 4) - 1))
        roe = pat[-1] / equity[-1] if pat and equity and equity[-1] else None
        de = debt[-1] / equity[-1] if debt and equity and equity[-1] else None
        ic = abs(ebit[-1] / interest[-1]) if ebit and interest and interest[-1] else None
        ocf_pat = ocf[-1] / pat[-1] if ocf and pat and pat[-1] else None
        data = {
            "revenue_cagr_3y": safe_float(revenue_cagr), "profit_cagr_3y": safe_float(profit_cagr),
            "roe": safe_float(roe), "debt_equity": safe_float(de), "interest_cover": safe_float(ic),
            "ocf_pat": safe_float(ocf_pat), "market_cap_inr": safe_float(info.get("marketCap")),
            "trailing_pe": safe_float(info.get("trailingPE")), "price_to_book": safe_float(info.get("priceToBook")),
            "data_periods": max(len(rev), len(pat)),
        }
    except Exception as exc:
        warnings.append(f"Financial retrieval failed: {type(exc).__name__}: {exc}")
    cache[symbol] = {"fetched_at": datetime.now(timezone.utc).isoformat(), "data": data, "warnings": warnings}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, indent=2))
    return data, warnings


def financial_score(data: dict[str, Any]) -> tuple[int, int, list[str]]:
    score, penalty = 0, 0
    risks: list[str] = []
    rev = data.get("revenue_cagr_3y")
    pat = data.get("profit_cagr_3y")
    roe = data.get("roe")
    de = data.get("debt_equity")
    ic = data.get("interest_cover")
    ocf = data.get("ocf_pat")
    score += 8 if rev is not None and rev >= .15 else 5 if rev is not None and rev >= .08 else 2 if rev is not None and rev > 0 else 0
    score += 7 if pat is not None and pat >= .15 else 4 if pat is not None and pat >= .05 else 1 if pat is not None and pat > 0 else 0
    score += 6 if roe is not None and roe >= .18 else 4 if roe is not None and roe >= .12 else 1 if roe is not None and roe > 0 else 0
    score += 5 if de is not None and de <= .5 else 3 if de is not None and de <= 1 else 0
    score += 4 if ic is not None and ic >= 5 else 2 if ic is not None and ic >= 2.5 else 0
    score += 5 if ocf is not None and ocf >= 1 else 3 if ocf is not None and ocf >= .8 else 0
    if not data or data.get("data_periods", 0) < 3:
        penalty -= 3; risks.append("Insufficient financial history; verify annual reports manually.")
    if de is not None and de > 1.5:
        penalty -= 5; risks.append(f"High debt/equity ({de:.2f}x).")
    if ic is not None and ic < 2.5:
        penalty -= 5; risks.append(f"Weak interest cover ({ic:.2f}x).")
    if ocf is not None and ocf < .5:
        penalty -= 5; risks.append(f"Weak cash conversion: OCF/PAT {ocf:.2f}x.")
    return min(35, score), penalty, risks


def build_report(
    universe: pd.DataFrame,
    universe_source: str,
    items: list[NewsItem],
    sectors: dict[str, dict[str, Any]],
    now: datetime,
    warnings: list[str],
    value_chain: list[dict[str, Any]] | None = None,
    source_health: list[dict[str, Any]] | None = None,
    collection_stats: dict[str, int] | None = None,
    financials_enabled: bool = True,
) -> dict[str, Any]:
    value_chain = value_chain or []
    source_health = source_health or []
    collection_stats = collection_stats or {}
    for item in items:
        item.sector = sector_for_text(item.title + " " + item.summary, sectors, item.sector)

    sector_rows = []
    sector_scores: dict[str, int] = {}
    for name in sectors:
        evidence = [x for x in items if x.sector == name]
        score, direction, components = sector_score(evidence)
        sector_scores[name] = score
        sector_rows.append({
            "name": name, "score": score, "direction": direction, "score_components": components,
            "evidence_count": len(evidence), "positive_count": sum(x.polarity == "positive" for x in evidence),
            "negative_count": sum(x.polarity == "negative" for x in evidence),
            "evidence": [asdict(x) for x in sorted(evidence, key=lambda z: z.age_hours)[:8]],
        })

    matches: dict[str, list[tuple[NewsItem, str]]] = {}
    neutral_matches: dict[str, list[tuple[NewsItem, str]]] = {}
    company_match_evidence_count = 0
    for item in items:
        row, alias = match_company(item, universe)
        if row is not None:
            company_match_evidence_count += 1
            if item.polarity in {"positive", "negative"}:
                matches.setdefault(str(row["Symbol"]), []).append((item, alias))
            else:
                neutral_matches.setdefault(str(row["Symbol"]), []).append((item, alias))

    candidates = []
    near_misses = []
    for symbol, found in matches.items():
        row = universe[universe["Symbol"] == symbol].iloc[0]
        positives = [x for x, _ in found if x.polarity == "positive"]
        negatives = [x for x, _ in found if x.polarity == "negative"]
        if not positives:
            near_misses.append({"symbol": symbol, "company": row["Company Name"], "reason": "Only negative catalyst evidence", "evidence": [asdict(x) for x, _ in found]})
            continue
        best = max(positives, key=lambda x: catalyst_score(x, len(positives)))
        cat_score = catalyst_score(best, len(positives))
        fin, fin_warnings = financials_for(symbol) if financials_enabled else ({}, ["Financial retrieval skipped for this diagnostic run."])
        f_score, risk_penalty, risks = financial_score(fin)
        if negatives:
            risk_penalty -= min(10, 3 * len(negatives))
            risks.append("Recent negative catalyst also detected; read both sides before acting.")
        sec = best.sector or sector_for_text(str(row["Industry"]), sectors) or "Other / unclassified"
        s_score = sector_scores.get(sec, 0)
        total = max(0, min(85, s_score + cat_score + f_score + risk_penalty))
        hard_block = any(k in normalize(" ".join(x.title for x in negatives)) for k in ["fraud", "default", "insolvency", "order cancelled"])
        if hard_block:
            status = "REJECTED"
        elif cat_score >= 12 and total >= 45:
            status = "FLAGGED"
        else:
            status = "WATCHLIST"
        confidence = "HIGH" if best.source_weight >= 5 or len(positives) >= 2 else "MEDIUM" if best.source_weight >= 3 else "LOW"
        candidates.append({
            "symbol": symbol, "company": str(row["Company Name"]), "industry": str(row["Industry"]), "sector": sec,
            "beneficiary_type": "DIRECT", "linkage": None,
            "status": status, "confidence": confidence, "total_score": total, "sector_score": s_score,
            "catalyst_score": cat_score, "financial_score": f_score, "risk_penalty": risk_penalty,
            "matched_alias": next(a for x, a in found if x.id == best.id), "catalyst": asdict(best),
            "corroborating_evidence": [asdict(x) for x in positives if x.id != best.id][:4],
            "negative_evidence": [asdict(x) for x in negatives][:4], "financials": fin,
            "risks": risks + fin_warnings + ["Promoter pledge, auditor qualifications and related-party transactions still require primary-document verification."],
            "universe_member": True,
        })

    for symbol, found in neutral_matches.items():
        if symbol in matches:
            continue
        row = universe[universe["Symbol"] == symbol].iloc[0]
        near_misses.append({
            "symbol": symbol, "company": row["Company Name"],
            "reason": "Company matched, but the evidence did not contain a positive or negative catalyst phrase",
            "evidence": [asdict(x) for x, _ in found],
        })

    # Second-order beneficiaries are triggered by the prime/sector terms in any
    # positive evidence item, even when the prime contractor is a large-cap and
    # therefore absent from the small-cap universe. Every mapping must include
    # a source and is shown as a hypothesis, never as a confirmed order.
    existing_symbols = {str(c["symbol"]).upper() for c in candidates}
    for link in value_chain:
        symbol = str(link["beneficiary_symbol"])
        eligible = universe[universe["Symbol"].astype(str).str.upper() == symbol.upper()]
        if symbol.upper() in existing_symbols:
            continue
        triggers: list[tuple[NewsItem, str]] = []
        for item in items:
            if item.polarity != "positive":
                continue
            text = normalize(item.title + " " + item.summary)
            for trigger in link.get("trigger_aliases", []):
                if contains_phrase(text, str(trigger)):
                    triggers.append((item, str(trigger)))
                    break
            else:
                # Optional broad demand-node triggers allow a sector catalyst to
                # surface a curated supplier even when no prime is named.
                if item.sector == str(link["sector"]):
                    for trigger in link.get("sector_trigger_terms", []):
                        if contains_phrase(text, str(trigger)):
                            triggers.append((item, f"sector: {trigger}"))
                            break
        if not triggers:
            continue
        best, trigger = max(triggers, key=lambda pair: catalyst_score(pair[0], len(triggers)))
        universe_member = not eligible.empty
        row = eligible.iloc[0] if universe_member else pd.Series({
            "Company Name": link.get("beneficiary_company", symbol),
            "Symbol": symbol,
            "Industry": link.get("role", "Curated value-chain supplier"),
        })
        map_conf = int(link.get("mapping_confidence", 2))
        # Adjacent names receive the same checks but a haircut because the
        # revenue pass-through is uncertain until a supplier order is filed.
        cat_score = max(5, min(22, catalyst_score(best, len(triggers)) - 5 + map_conf))
        fin, fin_warnings = financials_for(symbol) if financials_enabled else ({}, ["Financial retrieval skipped for this diagnostic run."])
        f_score, risk_penalty, risks = financial_score(fin)
        sec = str(link["sector"])
        s_score = sector_scores.get(sec, 0)
        total = max(0, min(85, s_score + cat_score + f_score + risk_penalty))
        status = "FLAGGED" if cat_score >= 12 and total >= 45 and map_conf >= 4 else "WATCHLIST"
        confidence = "HIGH" if map_conf >= 5 and best.source_weight >= 4 else "MEDIUM" if map_conf >= 3 else "LOW"
        risks.insert(0, "Second-order hypothesis: the prime/sector catalyst does not prove an order for this supplier. Verify a new filing and quantify revenue exposure.")
        if not universe_member:
            risks.insert(1, "This curated supplier is outside the current Nifty Smallcap 250 universe; verify current market-cap and liquidity eligibility.")
        candidates.append({
            "symbol": symbol, "company": str(row["Company Name"]), "industry": str(row["Industry"]), "sector": sec,
            "beneficiary_type": "ADJACENT", "status": status, "confidence": confidence, "total_score": total,
            "sector_score": s_score, "catalyst_score": cat_score, "financial_score": f_score, "risk_penalty": risk_penalty,
            "matched_alias": trigger, "catalyst": asdict(best), "corroborating_evidence": [asdict(x) for x, _ in triggers if x.id != best.id][:4],
            "negative_evidence": [], "financials": fin,
            "linkage": {
                "trigger": trigger, "role": link.get("role", "value-chain supplier"), "relationship": link["relationship"],
                "evidence_title": link["evidence_title"], "evidence_url": link["evidence_url"],
                "revenue_exposure": link.get("revenue_exposure", "undisclosed"), "mapping_confidence": map_conf,
            },
            "risks": risks + fin_warnings + ["Promoter pledge, auditor qualifications and related-party transactions still require primary-document verification."],
            "universe_member": universe_member,
        })
        existing_symbols.add(symbol.upper())
    candidates.sort(key=lambda x: (x["status"] == "FLAGGED", x["total_score"]), reverse=True)
    sector_rows.sort(key=lambda x: x["score"], reverse=True)
    return {
        "meta": {
            "version": "2.1", "generated_at_utc": now.isoformat(), "generated_at_ist": now.astimezone(IST).isoformat(),
            "universe_count": len(universe), "universe_source": universe_source, "news_items_seen": len(items),
            "candidate_count": len(candidates), "flagged_count": sum(x["status"] == "FLAGGED" for x in candidates),
            "direct_count": sum(x.get("beneficiary_type") == "DIRECT" for x in candidates),
            "adjacent_count": sum(x.get("beneficiary_type") == "ADJACENT" for x in candidates),
            "value_chain_mappings_loaded": len(value_chain),
            "company_match_evidence_count": company_match_evidence_count,
            "source_health": source_health, "collection_stats": collection_stats,
            "warnings": warnings,
            "disclaimer": "Research queue only. Not investment advice. Verify primary filings, valuation, governance and liquidity before technical analysis or any investment decision.",
        },
        "score_guide": {
            "sector_score": "0-25 opportunity score: volume 0-7 + source quality 0-5 + breadth 0-5 + recency 0-4 + momentum 0-4 - negative penalty 0-10. Higher means stronger, fresher, broader and more credible positive catalyst evidence; it is not a probability of return.",
            "candidate_score": "0-85 before technical analysis: sector 25 + company catalyst 25 + financial quality 35 + risk penalties.",
        },
        "sectors": sector_rows, "candidates": candidates, "near_misses": near_misses,
    }


def fmt_pct(v: Any) -> str:
    return "n/a" if v is None else f"{100 * float(v):.1f}%"


def markdown(report: dict[str, Any]) -> str:
    m = report["meta"]
    lines = ["# India Small-cap Catalyst Radar", "", f"Generated: **{m['generated_at_ist']}**", "", f"> {m['disclaimer']}", "", "## Sector score: what 25 means", "", report["score_guide"]["sector_score"], "", "| Sector | Score / 25 | Direction | + / - evidence |", "|---|---:|---|---:|"]
    for s in report["sectors"]:
        lines.append(f"| {s['name']} | {s['score']} | {s['direction']} | {s['positive_count']} / {s['negative_count']} |")
    lines += ["", "## Candidate stocks", ""]
    if not report["candidates"]:
        lines += ["No company name in the monitored small-cap universe matched a current catalyst. Check **Run Health** in the frontend: this is not the same as proving no catalysts exist.", ""]
    else:
        lines += ["| Status | Company | Sector | Total / 85 | Catalyst / 25 | Financial / 35 | Risk |", "|---|---|---|---:|---:|---:|---:|"]
        for c in report["candidates"]:
            lines.append(f"| {c['status']} · {c.get('beneficiary_type','DIRECT')} | {c['company']} ({c['symbol']}) | {c['sector']} | {c['total_score']} | {c['catalyst_score']} | {c['financial_score']} | {c['risk_penalty']} |")
        for c in report["candidates"]:
            f = c["financials"]
            lines += ["", f"### {c['status']}: {c['company']} ({c['symbol']})", f"- Catalyst: [{c['catalyst']['title']}]({c['catalyst']['url']})", f"- Confidence: {c['confidence']}; matched as: `{c['matched_alias']}`", f"- Revenue CAGR: {fmt_pct(f.get('revenue_cagr_3y'))}; Profit CAGR: {fmt_pct(f.get('profit_cagr_3y'))}; ROE: {fmt_pct(f.get('roe'))}", f"- Debt/equity: {f.get('debt_equity', 'n/a')}; Interest cover: {f.get('interest_cover', 'n/a')}; OCF/PAT: {f.get('ocf_pat', 'n/a')}", "- Risks: " + "; ".join(c["risks"])]
            if c.get("linkage"):
                l = c["linkage"]
                lines += [f"- Adjacent linkage: {l['relationship']}", f"- Link evidence: [{l['evidence_title']}]({l['evidence_url']})", f"- Revenue exposure: {l['revenue_exposure']}"]
    if m["warnings"]:
        lines += ["", "## Run health warnings", ""] + [f"- {x}" for x in m["warnings"]]
    if m.get("source_health"):
        lines += ["", "## Source health", "", "| Source | Status | Items |", "|---|---|---:|"]
        for source in m["source_health"]:
            lines.append(f"| {source['source']} | {source['status']} | {source['items']} |")
    return "\n".join(lines) + "\n"


def save_report(report: dict[str, Any]) -> tuple[Path, Path]:
    out = ROOT / "reports"
    out.mkdir(parents=True, exist_ok=True)
    dt = datetime.fromisoformat(report["meta"]["generated_at_utc"])
    stamp = dt.strftime("%Y%m%d-%H%M%SZ")
    json_text = json.dumps(report, indent=2, ensure_ascii=False)
    md_text = markdown(report)
    jp, mp = out / f"radar-{stamp}.json", out / f"radar-{stamp}.md"
    jp.write_text(json_text, encoding="utf-8"); mp.write_text(md_text, encoding="utf-8")
    (out / "latest.json").write_text(json_text, encoding="utf-8")
    (out / "latest.md").write_text(md_text, encoding="utf-8")
    return jp, mp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", help="Use a local JSON news fixture instead of live feeds")
    parser.add_argument("--lookback-hours", type=int, default=int(os.getenv("LOOKBACK_HOURS", "72")))
    parser.add_argument("--no-financials", action="store_true", help="Skip yfinance during diagnostics/validation")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    sectors = load_sectors()
    value_chain = load_value_chain()
    universe, source, warnings = load_universe()
    if args.fixture:
        fixture_items = fixture_news(args.fixture, now)
        items = [item for item in fixture_items if is_india_relevant(item, universe)]
        source_health = [{"source": "Local validation fixture", "url": args.fixture, "status": "OK", "items": len(items), "message": ""}]
        collection_stats = {"raw_items": len(fixture_items), "deduplicated_items": len(fixture_items), "india_relevant_items": len(items), "irrelevant_items_filtered": len(fixture_items) - len(items), "stale_items_filtered": 0, "exchange_items": 0, "google_items": 0}
    else:
        items, feed_warnings, source_health, collection_stats = collect_news(sectors, now, args.lookback_hours, universe)
        warnings += feed_warnings
    report = build_report(
        universe, source, items, sectors, now, warnings, value_chain,
        source_health=source_health, collection_stats=collection_stats,
        financials_enabled=not args.no_financials,
    )
    jp, mp = save_report(report)
    print(json.dumps({"json": str(jp), "markdown": str(mp), "flagged": report["meta"]["flagged_count"], "all_candidates": report["meta"]["candidate_count"], "warnings": len(warnings)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
