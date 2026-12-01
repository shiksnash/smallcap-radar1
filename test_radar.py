from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import radar

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc)


def healthy_financials(_symbol):
    return ({"revenue_cagr_3y": .18, "profit_cagr_3y": .20, "roe": .19, "debt_equity": .35, "interest_cover": 7.0, "ocf_pat": 1.1, "data_periods": 4}, [])


def test_legal_name_alias_matching():
    u = pd.DataFrame([{"Company Name":"Apollo Micro Systems Ltd.", "Symbol":"APOLLO", "Industry":"Capital Goods"}])
    item = radar.NewsItem("Apollo Micro Systems secures a defence order", "https://bseindia.com/x", "Tue, 01 Dec 2026 06:00:00 GMT", "BSE").finalize(NOW)
    row, alias = radar.match_company(item, u)
    assert row is not None and row["Symbol"] == "APOLLO"
    assert "apollo micro" in alias


def test_sector_score_is_bounded_and_explained():
    items = [radar.NewsItem("Company wins purchase order", "https://bseindia.com/x", "Tue, 01 Dec 2026 06:00:00 GMT", "BSE").finalize(NOW)]
    score, direction, parts = radar.sector_score(items)
    assert 0 <= score <= 25
    assert set(parts) == {"volume", "source_quality", "breadth", "recency", "momentum", "negative_penalty"}
    assert direction == "BULLISH"


def test_sector_direction_is_neutral_without_directional_evidence():
    item = radar.NewsItem("India manufacturing conference opens", "https://example.com/x", "Tue, 01 Dec 2026 06:00:00 GMT", "Example").finalize(NOW)
    _, direction, _ = radar.sector_score([item])
    assert direction == "NEUTRAL"


def test_negative_outcome_overrides_approval_keyword_and_global_item_is_filtered():
    item = radar.NewsItem(
        "FDA dims Candel's hopes of prostate cancer drug approval, sinking stock",
        "https://example.com/candel", "Tue, 01 Dec 2026 06:00:00 GMT", "Fierce Biotech",
    ).finalize(NOW)
    assert item.polarity == "negative"
    universe = pd.DataFrame([{"Company Name":"Apollo Micro Systems Ltd.", "Symbol":"APOLLO", "Industry":"Capital Goods"}])
    assert not radar.is_india_relevant(item, universe)


def test_company_matching_handles_ampersand_and_legal_suffixes():
    universe = pd.DataFrame([{"Company Name":"Transformers And Rectifiers (India) Ltd.", "Symbol":"TRIL", "Industry":"Capital Goods"}])
    item = radar.NewsItem("Transformers & Rectifiers wins order", "https://bseindia.com/x", "Tue, 01 Dec 2026 06:00:00 GMT", "BSE").finalize(NOW)
    row, alias = radar.match_company(item, universe)
    assert row is not None and row["Symbol"] == "TRIL"
    assert alias == "transformers rectifiers"


def test_direct_and_adjacent_candidates_are_visible(monkeypatch):
    monkeypatch.setattr(radar, "financials_for", healthy_financials)
    universe = radar.standardize_universe(pd.read_csv(ROOT / "data" / "universe_seed.csv"))
    sectors = radar.load_sectors()
    links = radar.load_value_chain()
    items = radar.fixture_news(str(ROOT / "tests" / "fixtures" / "sample_news.json"), NOW)
    report = radar.build_report(universe, "fixture", items, sectors, NOW, [], links)
    by_symbol = {x["symbol"]: x for x in report["candidates"]}
    assert by_symbol["APOLLO"]["beneficiary_type"] == "DIRECT"
    assert by_symbol["ASTRAMICRO"]["beneficiary_type"] == "ADJACENT"
    assert by_symbol["TRIL"]["beneficiary_type"] == "ADJACENT"
    assert by_symbol["ASTRAMICRO"]["linkage"]["evidence_url"].startswith("http")
    assert report["meta"]["adjacent_count"] >= 2


def test_missing_financials_do_not_silence_catalyst(monkeypatch):
    monkeypatch.setattr(radar, "financials_for", lambda _s: ({}, ["unavailable"]))
    universe = pd.DataFrame([{"Company Name":"Apollo Micro Systems Ltd.", "Symbol":"APOLLO", "Industry":"Capital Goods"}])
    item = radar.NewsItem("Apollo Micro Systems wins confirmed purchase order", "https://bseindia.com/x", "Tue, 01 Dec 2026 06:00:00 GMT", "BSE", sector="Defence & aerospace").finalize(NOW)
    report = radar.build_report(universe, "fixture", [item], radar.load_sectors(), NOW, [], [])
    assert len(report["candidates"]) == 1
    assert report["candidates"][0]["status"] in {"FLAGGED", "WATCHLIST"}
    assert "unavailable" in report["candidates"][0]["risks"]


def test_hal_triggers_curated_supplier_even_outside_index_universe(monkeypatch):
    monkeypatch.setattr(radar, "financials_for", healthy_financials)
    universe = pd.DataFrame([{"Company Name":"Apollo Micro Systems Ltd.", "Symbol":"APOLLO", "Industry":"Capital Goods"}])
    item = radar.NewsItem(
        "HAL hits 52-week high on defence order prospects and aircraft production expansion",
        "https://example.com/hal", "Tue, 01 Dec 2026 10:00:00 GMT", "Kotak Neo",
        sector="Defence & aerospace",
    ).finalize(NOW)
    report = radar.build_report(universe, "fixture", [item], radar.load_sectors(), NOW, [], radar.load_value_chain())
    by_symbol = {candidate["symbol"]: candidate for candidate in report["candidates"]}
    assert by_symbol["DYNAMATECH"]["beneficiary_type"] == "ADJACENT"
    assert by_symbol["DYNAMATECH"]["universe_member"] is False
    assert by_symbol["DYNAMATECH"]["matched_alias"] == "HAL"


def test_empty_sources_are_visible_in_warnings_and_source_health(monkeypatch):
    def fake_fetch(url, sector, now, source_label=""):
        return [], f"Feed returned no usable items: {source_label}"
    monkeypatch.setattr(radar, "fetch_feed", fake_fetch)
    monkeypatch.setattr(radar.time, "sleep", lambda _seconds: None)
    items, warnings, health, stats = radar.collect_news(radar.load_sectors(), NOW, 72, pd.DataFrame())
    assert items == []
    assert any("exchange announcement feeds" in warning for warning in warnings)
    assert all(row["status"] == "FAILED" for row in health)
    assert stats["india_relevant_items"] == 0
