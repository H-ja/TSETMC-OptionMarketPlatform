from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

try:
    import pytest
except ImportError:
    class _PytestStub:
        class mark:
            @staticmethod
            def skipif(*args: Any, **kwargs: Any) -> Any:
                return lambda fn: fn
    pytest = _PytestStub()  # type: ignore

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from crawler.config import CrawlerConfig
from crawler.crawler import TsetmcResumableCrawler
from crawler.jalali import tehran_today_yyyymmdd
from crawler.storage import has_valid_raw_gz, save_raw_gz

try:
    import httpx
    HAS_HTTPX = True
except ImportError:
    httpx = None  # type: ignore
    HAS_HTTPX = False

try:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ["USE_SQLITE_FOR_TESTS"] = "True"
    import django

    if not django.apps.apps.ready:
        django.setup()
    from django.core.management import call_command
    from django.test import override_settings
    from rest_framework.test import APIRequestFactory, force_authenticate
    from market.duckdb_service import DuckDBMarketService
    from market.models import (
        CrawlTask,
        DataQualityReport,
        OptionContract,
        SystemSyncState,
        UnderlyingAsset,
    )
    from market.views import execute_incremental_sync_from_api, sync_refresh, sync_status

    HAS_DJANGO = True
except Exception:
    HAS_DJANGO = False


class DictStateStore:
    def __init__(self) -> None:
        self.watermark = ""
        self.daily_watermark = ""
        self.underlyings: dict[str, dict[str, Any]] = {}
        self.contracts: dict[str, Any] = {}
        self.tasks: dict[tuple[str, str], dict[str, Any]] = {}

    def get_discovery_watermark(self) -> str:
        return self.watermark

    def set_discovery_watermark(self, trade_date: str) -> None:
        if trade_date > self.watermark:
            self.watermark = trade_date

    def set_daily_sync_watermark(self, trade_date: str) -> None:
        if trade_date > self.daily_watermark:
            self.daily_watermark = trade_date

    def get_instrument_max_synced_date(self, ins_code: str) -> str | None:
        dates = [
            td
            for (ic, td), row in self.tasks.items()
            if ic == str(ins_code) and row["status"] in ("COMPLETED", "SKIPPED_NO_TRADES")
        ]
        return max(dates) if dates else None

    def get_option_contracts_count(self) -> int:
        return len(self.contracts)

    def seed_underlying_universe(self) -> int:
        from crawler.discovery import UNDERLYING_UNIVERSE_25

        for u in UNDERLYING_UNIVERSE_25:
            self.underlyings[u["ins_code"]] = dict(u)
        return len(self.underlyings)

    def upsert_option_contract(self, contract: Any) -> bool:
        is_new = contract.ins_code not in self.contracts
        self.contracts[contract.ins_code] = contract
        return is_new

    def update_instrument_daily_metrics(
        self, ins_code: str, instrument_kind: str, latest_bar: dict[str, Any], is_active: bool | None = None
    ) -> None:
        pass

    def should_fetch_trade_history(
        self,
        ins_code: str,
        trade_date: str,
        expected_trades: int = 0,
        raw_dir: Path | None = None,
        force_today: bool = False,
        now_utc: datetime | None = None,
    ) -> bool:
        from crawler.guards import is_before_tehran_session_close, is_current_tehran_trading_day

        key = (str(ins_code), str(trade_date))
        is_today = is_current_tehran_trading_day(trade_date, now_utc=now_utc)
        file_ok = has_valid_raw_gz(raw_dir, ins_code, trade_date) if raw_dir is not None else False
        task = self.tasks.get(key)

        if task is None:
            if file_ok and not is_today:
                return False
            return True
        if task["status"] == "SKIPPED_NO_TRADES" and expected_trades <= 0:
            return False
        if task["status"] == "COMPLETED":
            if raw_dir is not None and not file_ok:
                return True
            if not is_today:
                return False
            if expected_trades > task.get("fetched_record_count", 0):
                return True
            if force_today and is_before_tehran_session_close(now_utc=now_utc):
                return True
            return False
        return True

    def enqueue_crawl_task(
        self,
        ins_code: str,
        symbol: str,
        instrument_kind: str,
        trade_date: str,
        expected_trades: int,
        raw_dir: Path | None = None,
        force_today: bool = False,
        now_utc: datetime | None = None,
    ) -> bool:
        key = (str(ins_code), str(trade_date))
        if expected_trades <= 0:
            self.tasks.setdefault(key, {"status": "SKIPPED_NO_TRADES", "expected_trades": 0, "fetched_record_count": 0})
            return False

        if not self.should_fetch_trade_history(
            ins_code=ins_code,
            trade_date=trade_date,
            expected_trades=expected_trades,
            raw_dir=raw_dir,
            force_today=force_today,
            now_utc=now_utc,
        ):
            if raw_dir is not None and has_valid_raw_gz(raw_dir, ins_code, trade_date):
                self.tasks.setdefault(
                    key,
                    {
                        "status": "COMPLETED",
                        "expected_trades": expected_trades,
                        "fetched_record_count": expected_trades,
                    },
                )
            return False

        self.tasks[key] = {
            "id": len(self.tasks) + 1,
            "ins_code": str(ins_code),
            "symbol": symbol,
            "instrument_kind": instrument_kind,
            "trade_date": str(trade_date),
            "expected_trades": expected_trades,
            "status": "PENDING",
            "fetched_record_count": 0,
        }
        return True

    def get_pending_tasks(self, limit: int = 100) -> list[dict[str, Any]]:
        return [v for v in self.tasks.values() if v["status"] == "PENDING"][:limit]

    def mark_task_completed(self, task_id: int, artifact: Any) -> None:
        for row in self.tasks.values():
            if row.get("id") == task_id:
                row["status"] = "COMPLETED"
                row["fetched_record_count"] = artifact.record_count

    def mark_task_failed(self, task_id: int, error_message: str) -> None:
        for row in self.tasks.values():
            if row.get("id") == task_id:
                row["status"] = "FAILED"

    def get_all_tracked_instruments(self) -> list[dict[str, str]]:
        out = [{"ins_code": k, "symbol": v["ticker"], "instrument_kind": "UNDERLYING"} for k, v in self.underlyings.items()]
        out.extend({"ins_code": k, "symbol": v.symbol, "instrument_kind": "OPTION"} for k, v in self.contracts.items())
        return out


class FakeTsetmcClient:
    def __init__(self, responses_by_date: dict[str, dict[str, Any]]) -> None:
        self.responses_by_date = responses_by_date
        self.requested_dates: list[str] = []

    async def __aenter__(self) -> "FakeTsetmcClient":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        return None

    async def fetch_market_watch_by_date(self, date_yyyymmdd: str) -> dict[str, Any]:
        self.requested_dates.append(date_yyyymmdd)
        return self.responses_by_date.get(date_yyyymmdd, {"tradeDate": []})

    async def fetch_instrument_info(self, ins_code: str) -> dict[str, Any]:
        return {}


def test_incremental_watermark_discovery_skips_historical_dates(tmp_path: Path) -> None:
    store = DictStateStore()
    store.set_discovery_watermark("20261124")

    cfg = CrawlerConfig(
        raw_data_dir=tmp_path / "raw",
        parquet_data_dir=tmp_path / "parquet",
        fixtures_dir=tmp_path / "fixtures",
        quality_reports_dir=tmp_path / "quality",
        start_jalali_year=1402,
        rate_limit_rps=50.0,
    )
    cfg.ensure_directories()

    today_str = tehran_today_yyyymmdd()
    fake_client = FakeTsetmcClient(
        {
            today_str: {
                "tradeDate": [
                    {
                        "insCode": "99900011122",
                        "lVal18AFC": "ضفول901",
                        "lVal30": "اختیارخ فولاد-5000-1406/12/25",
                        "yVal": "305",
                        "cSize": 1000,
                    }
                ]
            }
        }
    )

    crawler = TsetmcResumableCrawler(config=cfg, state_store=store, client=fake_client)  # type: ignore[arg-type]
    dates = crawler.compute_discovery_dates()
    assert all(d > "20261124" for d in dates)

    new_count, seen_count = asyncio.run(crawler.run_discovery())
    assert new_count == 1
    assert seen_count == 1
    assert "99900011122" in store.contracts
    assert not any(d.startswith("2023") or d.startswith("2024") for d in fake_client.requested_dates)


def test_idempotent_enqueue_and_gz_disk_check_prevents_refetch(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    store = DictStateStore()

    ins_code = "46348559193224090"
    hist_date = "20250218"
    payload = {
        "tradeHistory": [
            {"dEven": 20250218, "nTran": 1, "hEven": 90500, "pTran": 4800, "qTitTran": 100, "canceled": 0}
        ]
    }
    save_raw_gz(ins_code=ins_code, trade_date=hist_date, payload=payload, raw_dir=raw_dir)
    assert has_valid_raw_gz(raw_dir, ins_code, hist_date) is True

    assert (
        store.enqueue_crawl_task(
            ins_code=ins_code,
            symbol="فولاد",
            instrument_kind="UNDERLYING",
            trade_date=hist_date,
            expected_trades=1,
            raw_dir=raw_dir,
        )
        is False
    )
    assert store.tasks[(ins_code, hist_date)]["status"] == "COMPLETED"

    assert (
        store.enqueue_crawl_task(
            ins_code=ins_code,
            symbol="فولاد",
            instrument_kind="UNDERLYING",
            trade_date=hist_date,
            expected_trades=1,
            raw_dir=raw_dir,
        )
        is False
    )

    today_str = tehran_today_yyyymmdd()
    save_raw_gz(ins_code=ins_code, trade_date=today_str, payload=payload, raw_dir=raw_dir)
    store.tasks[(ins_code, today_str)] = {
        "status": "COMPLETED",
        "expected_trades": 1,
        "fetched_record_count": 1,
    }
    assert (
        store.enqueue_crawl_task(
            ins_code=ins_code,
            symbol="فولاد",
            instrument_kind="UNDERLYING",
            trade_date=today_str,
            expected_trades=5,
            raw_dir=raw_dir,
        )
        is True
    )
    assert store.tasks[(ins_code, today_str)]["status"] == "PENDING"


def test_incremental_daily_sync_days_parameter(tmp_path: Path) -> None:
    store = DictStateStore()
    store.seed_underlying_universe()

    cfg = CrawlerConfig(raw_data_dir=tmp_path / "raw", rate_limit_rps=50.0)
    crawler = TsetmcResumableCrawler(config=cfg, state_store=store, client=MagicMock())

    new_ins = "46348559193224090"
    assert crawler.compute_daily_sync_days_param(new_ins) == 0

    recent_date = tehran_today_yyyymmdd()
    store.tasks[(new_ins, recent_date)] = {"status": "COMPLETED", "expected_trades": 10}
    days_param = crawler.compute_daily_sync_days_param(new_ins)
    assert 4 <= days_param <= 5


@pytest.mark.skipif(not (HAS_DJANGO and HAS_HTTPX), reason="Django/DRF/httpx required for endpoint integration test")
def test_sync_refresh_endpoint_deduplicates_and_updates_storage(tmp_path: Path) -> None:
    call_command("migrate", "--run-syncdb", verbosity=0)
    DataQualityReport.objects.all().delete()
    CrawlTask.objects.all().delete()
    OptionContract.objects.all().delete()
    UnderlyingAsset.objects.all().delete()
    SystemSyncState.objects.all().delete()

    raw_dir = tmp_path / "raw"
    parquet_dir = tmp_path / "parquet"
    fixtures_dir = tmp_path / "fixtures"
    quality_dir = tmp_path / "quality"
    for d in (raw_dir, parquet_dir, fixtures_dir, quality_dir):
        d.mkdir(parents=True, exist_ok=True)

    today_str = tehran_today_yyyymmdd()
    today_int = int(today_str)
    underlying_ins = "46348559193224090"
    option_ins = "88811122233"

    def mock_handler(request: Any) -> Any:
        url = str(request.url)
        if "/api/ClosingPrice/GetInstrmentsHistoryInDay/" in url:
            return httpx.Response(
                200,
                json={
                    "tradeDate": [
                        {
                            "insCode": option_ins,
                            "lVal18AFC": "ضفول999",
                            "lVal30": "اختیارخ فولاد-5000-1406/12/25",
                            "yVal": "305",
                            "cSize": 1000,
                        }
                    ]
                },
            )
        if f"/api/ClosingPrice/GetClosingPriceDailyList/{underlying_ins}/" in url:
            return httpx.Response(
                200,
                json={
                    "closingPriceDaily": [
                        {
                            "dEven": today_int,
                            "pDrCotVal": 5100,
                            "pClosing": 5080,
                            "priceYesterday": 5000,
                            "qTotTran5J": 100000,
                            "qTotCap": 510000000,
                            "zTotTran": 1,
                        }
                    ]
                },
            )
        if f"/api/ClosingPrice/GetClosingPriceDailyList/{option_ins}/" in url:
            return httpx.Response(
                200,
                json={
                    "closingPriceDaily": [
                        {
                            "dEven": today_int,
                            "pDrCotVal": 320,
                            "pClosing": 315,
                            "priceYesterday": 300,
                            "qTotTran5J": 50,
                            "qTotCap": 16000000,
                            "zTotTran": 1,
                        }
                    ]
                },
            )
        if "/api/ClosingPrice/GetClosingPriceDailyList/" in url:
            return httpx.Response(200, json={"closingPriceDaily": []})
        if f"/api/Trade/GetTradeHistory/{underlying_ins}/{today_str}/false" in url:
            return httpx.Response(
                200,
                json={
                    "tradeHistory": [
                        {"dEven": today_int, "nTran": 1, "hEven": 100000, "pTran": 5100, "qTitTran": 100000, "canceled": 0}
                    ]
                },
            )
        if f"/api/Trade/GetTradeHistory/{option_ins}/{today_str}/false" in url:
            return httpx.Response(
                200,
                json={
                    "tradeHistory": [
                        {"dEven": today_int, "nTran": 1, "hEven": 100500, "pTran": 320, "qTitTran": 50, "canceled": 0}
                    ]
                },
            )
        return httpx.Response(200, json={})

    from crawler.client import TsetmcHttpClient

    transport = httpx.MockTransport(mock_handler)

    class OrmAdapter(DictStateStore):
        @staticmethod
        def _run_sync(fn: Any, *args: Any, **kwargs: Any) -> Any:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(fn, *args, **kwargs).result()

        def seed_underlying_universe(self) -> int:
            from market.management.commands.seed_platform import seed_canonical_25_underlyings

            def _do() -> int:
                seed_canonical_25_underlyings()
                return UnderlyingAsset.objects.count()

            super().seed_underlying_universe()
            return self._run_sync(_do)

        def upsert_option_contract(self, contract: Any) -> bool:
            super().upsert_option_contract(contract)

            def _do() -> bool:
                u = UnderlyingAsset.objects.get(ins_code=contract.underlying_ins_code)
                _, created = OptionContract.objects.update_or_create(
                    ins_code=contract.ins_code,
                    defaults={
                        "symbol": contract.symbol,
                        "title_fa": contract.title_fa,
                        "underlying": u,
                        "option_type": contract.option_type,
                        "strike_price": contract.strike_price,
                        "maturity_jalali": contract.maturity_jalali,
                        "maturity_date": contract.maturity_date,
                        "contract_size": contract.contract_size,
                        "is_active": contract.is_active,
                    },
                )
                return created

            return self._run_sync(_do)

        def enqueue_crawl_task(self, ins_code: str, symbol: str, instrument_kind: str, trade_date: str, expected_trades: int, raw_dir: Path | None = None, force_today: bool = False, now_utc: datetime | None = None) -> bool:
            ok = super().enqueue_crawl_task(ins_code, symbol, instrument_kind, trade_date, expected_trades, raw_dir, force_today, now_utc)
            if ok:
                self._run_sync(
                    lambda: CrawlTask.objects.update_or_create(
                        ins_code=ins_code,
                        trade_date=trade_date,
                        defaults={"symbol": symbol, "instrument_kind": instrument_kind, "expected_trades": expected_trades, "status": "PENDING"},
                    )
                )
            return ok

        def mark_task_completed(self, task_id: int, artifact: Any) -> None:
            super().mark_task_completed(task_id, artifact)
            self._run_sync(
                lambda: CrawlTask.objects.filter(ins_code=artifact.ins_code, trade_date=artifact.trade_date).update(
                    status="COMPLETED",
                    raw_file_path=artifact.relative_path,
                    fetched_record_count=artifact.record_count,
                )
            )

    with override_settings(
        DATA_ROOT=tmp_path,
        RAW_DATA_DIR=raw_dir,
        PARQUET_DATA_DIR=parquet_dir,
        FIXTURES_DIR=fixtures_dir,
        QUALITY_REPORTS_DIR=quality_dir,
    ):
        st, _ = SystemSyncState.objects.get_or_create(key="default")
        st.is_syncing = True
        st.save()

        from django.contrib.auth import get_user_model
        factory = APIRequestFactory()
        admin_user, _ = get_user_model().objects.get_or_create(username="release-test-admin", defaults={"is_staff": True, "is_superuser": True})
        admin_user.is_staff = True
        admin_user.is_superuser = True
        admin_user.save()
        concurrent_request = factory.post("/api/sync/refresh/", {"trigger": "page_reload"}, format="json")
        force_authenticate(concurrent_request, user=admin_user)
        resp_concurrent = sync_refresh(concurrent_request)
        assert resp_concurrent.status_code == 202
        assert resp_concurrent.data["status"] == "already_running"

        st.is_syncing = False
        st.save()

        from datetime import timedelta
        from crawler.jalali import tehran_today

        adapter = OrmAdapter()
        adapter.set_discovery_watermark((tehran_today() - timedelta(days=7)).strftime("%Y%m%d"))
        prev_rps = os.environ.get("CRAWLER_RATE_LIMIT_RPS")
        os.environ["CRAWLER_RATE_LIMIT_RPS"] = "1000.0"
        try:
            payload, code = execute_incremental_sync_from_api(
                trigger="manual",
                force_today=True,
                client_factory=lambda cfg: TsetmcHttpClient(config=cfg, transport=transport),
                state_store=adapter,
            )
        finally:
            if prev_rps is None:
                os.environ.pop("CRAWLER_RATE_LIMIT_RPS", None)
            else:
                os.environ["CRAWLER_RATE_LIMIT_RPS"] = prev_rps

        assert code == 200
        assert payload["status"] == "completed"
        assert payload["new_contracts"] == 1
        assert payload["new_ticks"] == 2

        duck_svc = DuckDBMarketService(parquet_dir=parquet_dir)
        assert today_str in duck_svc.get_available_replay_dates()
        ticks = duck_svc.get_ticks(option_ins, trade_date=today_str)
        assert len(ticks) == 1
        assert ticks[0]["price"] == 320.0
        assert ticks[0]["underlying_price"] == 5100.0
