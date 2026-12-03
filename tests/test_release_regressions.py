from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from crawler.config import CrawlerConfig
from crawler.crawler import TsetmcResumableCrawler
import crawler.crawler as crawler_module


class _DiscoveryStore:
    def __init__(self, watermark: str) -> None:
        self.watermark = watermark
        self.contracts: dict[str, Any] = {}
        self.statuses: dict[str, bool] = {}

    def seed_underlying_universe(self) -> int:
        return 25

    def get_discovery_watermark(self) -> str:
        return self.watermark

    def get_option_contracts_count(self) -> int:
        return len(self.contracts)

    def get_failed_discovery_dates(self) -> list[str]:
        return []

    def set_discovery_date_status(self, trade_date: str, success: bool) -> None:
        self.statuses[trade_date] = success

    def set_discovery_watermark(self, trade_date: str) -> None:
        self.watermark = max(self.watermark, trade_date)

    def upsert_option_contract(self, contract: Any) -> bool:
        is_new = contract.ins_code not in self.contracts
        self.contracts[contract.ins_code] = contract
        return is_new


class _DiscoveryClient:
    def __init__(self) -> None:
        self.detail_calls: list[str] = []

    async def fetch_market_watch_by_date(self, trade_date: str) -> dict[str, Any]:
        return {
            "closingPriceDailyHistoryWithInstDetails": [
                {
                    "insCode": "46348559193224090",
                    "lVal18AFC": "فولاد",
                    "lVal30": "فولاد مبارکه اصفهان",
                    "yVal": "300",
                },
                {
                    "insCode": "91010050014",
                    "lVal18AFC": "ضفول1005",
                    "lVal30": "اختیارخ فولاد-4800-14050726",
                    "yVal": "305",
                    "cSize": 1000,
                },
            ]
        }

    async def fetch_instrument_info(self, ins_code: str) -> dict[str, Any]:
        self.detail_calls.append(ins_code)
        return {}


def test_discovery_extracts_real_tsetmc_wrapper_and_skips_stock_detail_calls(monkeypatch: Any, tmp_path: Path) -> None:
    # Fix the clock to a valid TSE weekday so the test has exactly one candidate date.
    fixed_today = date(2026, 11, 25)  # Wednesday
    monkeypatch.setattr(crawler_module, "tehran_today", lambda: fixed_today)
    store = _DiscoveryStore(watermark=(fixed_today - timedelta(days=1)).strftime("%Y%m%d"))
    client = _DiscoveryClient()
    cfg = CrawlerConfig(
        raw_data_dir=tmp_path / "raw",
        parquet_data_dir=tmp_path / "parquet",
        fixtures_dir=tmp_path / "fixtures",
        quality_reports_dir=tmp_path / "quality",
        start_jalali_year=1404,
        enforce_market_hours_guard=False,
    )
    crawler = TsetmcResumableCrawler(cfg, store, client)  # type: ignore[arg-type]

    new_count, seen_count = asyncio.run(crawler.run_discovery())

    assert new_count == 1
    assert seen_count == 1
    assert "91010050014" in store.contracts
    assert client.detail_calls == []
    assert store.statuses == {"20261125": True}


def test_discovery_extractor_handles_nested_closing_price_wrapper() -> None:
    payload = {
        "data": {
            "closingPriceDailyHistoryWithInstDetails": [
                {"insCode": 123, "lVal18AFC": "ضفول1005"}
            ]
        }
    }
    rows = TsetmcResumableCrawler._extract_discovery_rows(payload)
    assert len(rows) == 1
    assert rows[0]["insCode"] == 123


def test_fresh_database_discovers_full_configured_history(monkeypatch: Any, tmp_path: Path) -> None:
    fixed_today = date(2026, 11, 25)
    historical_dates = ["20230321", "20230322", "20261125"]
    monkeypatch.setattr(crawler_module, "tehran_today", lambda: fixed_today)
    monkeypatch.setattr(crawler_module, "generate_candidate_trading_dates", lambda **kwargs: historical_dates)
    store = _DiscoveryStore(watermark="")
    cfg = CrawlerConfig(
        raw_data_dir=tmp_path / "raw",
        parquet_data_dir=tmp_path / "parquet",
        fixtures_dir=tmp_path / "fixtures",
        quality_reports_dir=tmp_path / "quality",
        start_jalali_year=1402,
        enforce_market_hours_guard=False,
    )
    crawler = TsetmcResumableCrawler(cfg, store, _DiscoveryClient())  # type: ignore[arg-type]
    assert crawler.compute_discovery_dates() == historical_dates


def test_new_contract_requests_all_available_daily_history(tmp_path: Path) -> None:
    class Store:
        def get_instrument_max_synced_date(self, ins_code: str) -> None:
            return None

    cfg = CrawlerConfig(
        raw_data_dir=tmp_path / "raw",
        parquet_data_dir=tmp_path / "parquet",
        fixtures_dir=tmp_path / "fixtures",
        quality_reports_dir=tmp_path / "quality",
        enforce_market_hours_guard=False,
    )
    crawler = TsetmcResumableCrawler(cfg, Store(), _DiscoveryClient())  # type: ignore[arg-type]
    assert crawler.compute_daily_sync_days_param("91010050014") == 0
