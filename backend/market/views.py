from __future__ import annotations

import asyncio
from collections import OrderedDict
import csv
import io
import logging
import os
import threading
import uuid
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Count, Max, Min, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes, renderer_classes
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import IsAdminUser
from rest_framework.renderers import BaseRenderer, BrowsableAPIRenderer, JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.reverse import reverse

from crawler.client import TsetmcHttpClient
from crawler.config import CrawlerConfig
from crawler.crawler import TsetmcResumableCrawler
from crawler.db_state import CrawlerStateStore, SYNC_ADVISORY_LOCK_ID
from crawler.discovery import generate_candidate_trading_dates
from crawler.jalali import parse_yyyymmdd, tehran_today
from market.analytics import (
    DEFAULT_RISK_FREE_RATE,
    IRANIAN_MARKET_ASSUMPTIONS,
    STRATEGY_PRESETS,
    build_strategy_preset_legs,
    compute_black_scholes,
    compute_historical_volatility,
    evaluate_strategy_payoff,
    load_daily_history_rows,
    solve_implied_volatility,
)
from market.duckdb_service import DuckDBMarketService
from market.lazy_etl import ensure_contract_parquet
from market.models import (
    CrawlTask,
    DataQualityReport,
    OptionContract,
    SystemSyncState,
    UnderlyingAsset,
)
from market.serializers import (
    BlackScholesInputSerializer,
    CrawlTaskSerializer,
    DataQualityReportSerializer,
    ImpliedVolatilityInputSerializer,
    OptionContractSerializer,
    StrategyPayoffInputSerializer,
    UnderlyingAssetSerializer,
)

logger = logging.getLogger("tsetmc.backend.views")
_LOCAL_SYNC_LOCK = threading.Lock()


def _parse_ref_date(trade_date: Optional[str]) -> date:
    if not trade_date:
        return tehran_today()
    value = str(trade_date).strip()
    if len(value) != 8 or not value.isdigit():
        raise ValueError("trade_date must use YYYYMMDD")
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:8]))
    except ValueError as exc:
        raise ValueError("trade_date must be a valid calendar date in YYYYMMDD format") from exc


def _compute_moneyness_metrics(
    option_type: str,
    strike_price: float,
    spot_price: float,
    option_price: float,
) -> tuple[float, float, float, str]:
    strike = max(float(strike_price), 1.0)
    spot = float(spot_price)
    if option_type.upper() == "CALL":
        intrinsic = max(0.0, spot - strike)
        m_pct = ((spot - strike) / strike) * 100.0
    else:
        intrinsic = max(0.0, strike - spot)
        m_pct = ((strike - spot) / strike) * 100.0

    time_val = max(0.0, float(option_price) - intrinsic)
    if abs(m_pct) <= 1.5:
        m_status = "ATM"
    elif m_pct > 0:
        m_status = "ITM"
    else:
        m_status = "OTM"
    return round(intrinsic, 2), round(time_val, 2), round(m_pct, 2), m_status


def _enrich_contract_dict(
    contract: OptionContract,
    spot_price: float,
    ref_date: date,
    replay_snap: Optional[dict[str, Any]] = None,
    include_greeks: bool = False,
    model_vol: float = 0.45,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
) -> dict[str, Any]:
    last_p = replay_snap["last_price"] if replay_snap else contract.last_price
    close_p = replay_snap["close_price"] if replay_snap else contract.close_price
    prev_p = replay_snap.get("prev_close") if replay_snap else contract.prev_close
    vol = replay_snap["daily_volume"] if replay_snap else contract.daily_volume
    val = replay_snap["daily_value"] if replay_snap else contract.daily_value
    trades = replay_snap["daily_trades"] if replay_snap else contract.daily_trades

    change = round(last_p - prev_p, 2) if prev_p is not None and prev_p > 0 else None
    change_pct = round((change / prev_p) * 100.0, 2) if change is not None and prev_p and prev_p > 0 else None
    intrinsic, time_val, m_pct, m_status = _compute_moneyness_metrics(
        contract.option_type, contract.strike_price, spot_price, last_p
    )
    days_to_mat = max(0, (contract.maturity_date - ref_date).days)

    contract.last_price = last_p
    contract.close_price = close_p
    contract.prev_close = prev_p
    contract.daily_volume = vol
    contract.daily_value = val
    contract.daily_trades = trades
    contract.underlying_price = spot_price  # type: ignore[attr-defined]
    contract.price_change = change  # type: ignore[attr-defined]
    contract.price_change_pct = change_pct  # type: ignore[attr-defined]
    contract.intrinsic_value = intrinsic  # type: ignore[attr-defined]
    contract.time_value = time_val  # type: ignore[attr-defined]
    contract.moneyness_pct = m_pct  # type: ignore[attr-defined]
    contract.moneyness_status = m_status  # type: ignore[attr-defined]
    contract.days_to_maturity = days_to_mat  # type: ignore[attr-defined]

    payload = OptionContractSerializer(contract).data
    if include_greeks and spot_price > 0 and contract.strike_price > 0:
        mkt_ref = last_p if last_p > 0 else close_p
        iv_info = (
            solve_implied_volatility(
                market_price=mkt_ref,
                spot_price=spot_price,
                strike_price=contract.strike_price,
                days_to_expiry=days_to_mat,
                option_type=contract.option_type,
                risk_free_rate=risk_free_rate,
            )
            if (mkt_ref > 0 and days_to_mat > 0)
            else {"implied_volatility": None, "implied_volatility_pct": None, "status": "NO_PRICE"}
        )
        sigma = iv_info.get("implied_volatility") or model_vol
        bs = compute_black_scholes(
            spot_price=spot_price,
            strike_price=contract.strike_price,
            days_to_expiry=days_to_mat,
            volatility=sigma,
            option_type=contract.option_type,
            risk_free_rate=risk_free_rate,
        )
        payload.update(
            {
                "theoretical_price": round(bs.theoretical_price, 2),
                "delta": round(bs.delta, 4),
                "gamma": round(bs.gamma, 6),
                "theta_daily": round(bs.theta_daily, 2),
                "vega_per_1pct": round(bs.vega_per_1pct, 2),
                "leverage": round(bs.leverage, 2) if bs.leverage is not None else None,
                "implied_volatility_pct": iv_info.get("implied_volatility_pct"),
                "iv_status": iv_info.get("status"),
                "greeks_theoretical": True,
            }
        )
    return payload


def _serialize_sync_state(state_obj: SystemSyncState, status_override: Optional[str] = None) -> dict[str, Any]:
    summary = state_obj.last_sync_summary if isinstance(state_obj.last_sync_summary, dict) else {}
    return {
        "status": status_override or ("already_running" if state_obj.is_syncing else state_obj.last_sync_status),
        "job_id": state_obj.last_sync_job_id or summary.get("job_id", ""),
        "is_syncing": bool(state_obj.is_syncing),
        "last_discovered_date": state_obj.last_discovered_date or "",
        "last_daily_sync_date": state_obj.last_daily_sync_date or "",
        "last_sync_trigger": state_obj.last_sync_trigger or "",
        "last_sync_started_at": state_obj.last_sync_started_at.isoformat() if state_obj.last_sync_started_at else None,
        "last_sync_finished_at": state_obj.last_sync_finished_at.isoformat() if state_obj.last_sync_finished_at else None,
        "last_synced_at": state_obj.last_sync_finished_at.isoformat() if state_obj.last_sync_finished_at else None,
        "new_contracts": int(summary.get("new_contracts", 0)),
        "total_contracts": int(summary.get("total_contracts", OptionContract.objects.count())),
        "new_ticks": int(summary.get("new_ticks", 0)),
        "tasks_completed": int(summary.get("tasks_completed", 0)),
        "last_sync_summary": summary,
        "error": state_obj.last_error or "",
    }


def _build_runtime_crawler_config() -> CrawlerConfig:
    return CrawlerConfig(
        tsetmc_base_url=os.getenv("TSETMC_BASE_URL", "https://cdn.tsetmc.com").rstrip("/"),
        tsetmc_web_url=os.getenv("TSETMC_WEB_URL", "https://main.tsetmc.com").rstrip("/"),
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql://tsetmc_user:local-only-not-for-production@db:5432/tsetmc_options",
        ),
        data_root=Path(settings.DATA_ROOT),
        raw_data_dir=Path(settings.RAW_DATA_DIR),
        parquet_data_dir=Path(settings.PARQUET_DATA_DIR),
        fixtures_dir=Path(settings.FIXTURES_DIR),
        quality_reports_dir=Path(settings.QUALITY_REPORTS_DIR),
        rate_limit_rps=float(os.getenv("CRAWLER_RATE_LIMIT_RPS", "2.0")),
        max_retries=int(os.getenv("CRAWLER_MAX_RETRIES", "5")),
        timeout_seconds=float(os.getenv("CRAWLER_TIMEOUT_SECONDS", "20.0")),
        initial_lookback_days=max(1, int(os.getenv("CRAWLER_INITIAL_LOOKBACK_DAYS", "90"))),
        start_jalali_year=int(os.getenv("CRAWLER_START_JALALI_YEAR", "1402")),
        enforce_market_hours_guard=False,
    )


def execute_incremental_sync_from_api(
    trigger: str = "manual",
    force_today: bool = True,
    client_factory: Any = None,
    state_store: Optional[CrawlerStateStore] = None,
) -> tuple[dict[str, Any], int]:
    state_obj, _ = SystemSyncState.objects.get_or_create(key="default")
    use_pg_advisory = connection.vendor == "postgresql"

    if not _LOCAL_SYNC_LOCK.acquire(blocking=False):
        state_obj.refresh_from_db()
        return _serialize_sync_state(state_obj, status_override="already_running"), status.HTTP_202_ACCEPTED

    pg_locked = False
    try:
        if use_pg_advisory:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(%s);", [SYNC_ADVISORY_LOCK_ID])
                row = cursor.fetchone()
                pg_locked = bool(row and row[0])
            if not pg_locked:
                state_obj.refresh_from_db()
                return _serialize_sync_state(state_obj, status_override="already_running"), status.HTTP_202_ACCEPTED

        with transaction.atomic():
            state_obj = SystemSyncState.objects.select_for_update().get(key="default")
            if state_obj.is_syncing:
                return _serialize_sync_state(state_obj, status_override="already_running"), status.HTTP_202_ACCEPTED
            state_obj.is_syncing = True
            state_obj.last_sync_trigger = trigger
            state_obj.last_sync_started_at = datetime.now(timezone.utc)
            state_obj.last_sync_status = "running"
            state_obj.last_error = ""
            state_obj.save(
                update_fields=[
                    "is_syncing",
                    "last_sync_trigger",
                    "last_sync_started_at",
                    "last_sync_status",
                    "last_error",
                    "updated_at",
                ]
            )

        cfg = _build_runtime_crawler_config()
        cfg.ensure_directories()
        store = state_store or CrawlerStateStore(cfg.database_url)

        async def _run_async() -> dict[str, Any]:
            ctx = client_factory(cfg) if client_factory is not None else TsetmcHttpClient(config=cfg)
            async with ctx as client:
                orchestrator = TsetmcResumableCrawler(
                    config=cfg,
                    state_store=store,
                    client=client,
                    force_market_hours=True,
                )
                report = await orchestrator.run_incremental_online_sync(
                    force_today=force_today,
                    run_etl=True,
                )
                return asdict(report)

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            summary = asyncio.run(_run_async())
        else:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as pool:
                summary = pool.submit(asyncio.run, _run_async()).result()

        state_obj.refresh_from_db()
        state_obj.is_syncing = False
        state_obj.last_sync_finished_at = datetime.now(timezone.utc)
        state_obj.last_sync_status = "completed"
        state_obj.last_sync_summary = summary
        state_obj.last_error = ""
        state_obj.save(
            update_fields=[
                "is_syncing",
                "last_sync_finished_at",
                "last_sync_status",
                "last_sync_summary",
                "last_error",
                "updated_at",
            ]
        )
        return _serialize_sync_state(state_obj, status_override="completed"), status.HTTP_200_OK
    except Exception as exc:
        logger.exception("Live sync refresh failed: %s", exc)
        state_obj = SystemSyncState.objects.get(key="default")
        state_obj.is_syncing = False
        state_obj.last_sync_finished_at = datetime.now(timezone.utc)
        state_obj.last_sync_status = "failed"
        state_obj.last_error = str(exc)[:2000]
        state_obj.save(
            update_fields=[
                "is_syncing",
                "last_sync_finished_at",
                "last_sync_status",
                "last_error",
                "updated_at",
            ]
        )
        return _serialize_sync_state(state_obj, status_override="failed"), status.HTTP_500_INTERNAL_SERVER_ERROR
    finally:
        if pg_locked:
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(%s);", [SYNC_ADVISORY_LOCK_ID])
            except Exception:
                pass
        _LOCAL_SYNC_LOCK.release()


@api_view(["GET"])
def api_root(request: Request, format: Optional[str] = None) -> Response:
    """DRF Browsable API root endpoint listing available API resources."""
    links = OrderedDict(
        [
            ("auth-me", reverse("api-auth-me", request=request, format=format)),
            ("auth-login", reverse("api-auth-login", request=request, format=format)),
            ("auth-register", reverse("api-auth-register", request=request, format=format)),
            ("auth-logout", reverse("api-auth-logout", request=request, format=format)),
            ("health", reverse("api-health", request=request, format=format)),
            ("health-live", reverse("api-health-live", request=request, format=format)),
            ("health-ready", reverse("api-health-ready", request=request, format=format)),
            ("sync-status", reverse("api-sync-status", request=request, format=format)),
            ("sync-refresh", reverse("api-sync-refresh", request=request, format=format)),
            ("sync-auto-catchup", reverse("api-sync-auto-catchup", request=request, format=format)),
            ("market-overview", reverse("api-market-overview", request=request, format=format)),
            ("underlyings", reverse("api-underlyings", request=request, format=format)),
            ("options-watchlist", reverse("api-options-watchlist", request=request, format=format)),
            ("options-chain", reverse("api-options-chain", request=request, format=format)),
            ("market-map", reverse("api-market-map", request=request, format=format)),
            ("data-quality", reverse("api-data-quality", request=request, format=format)),
            ("analytics-black-scholes", reverse("api-analytics-black-scholes", request=request, format=format)),
            ("analytics-implied-volatility", reverse("api-analytics-implied-volatility", request=request, format=format)),
            ("analytics-strategy-payoff", reverse("api-analytics-strategy-payoff", request=request, format=format)),
        ]
    )
    if getattr(settings, "ENABLE_API_DOCS", False) and "drf_spectacular" in settings.INSTALLED_APPS:
        links["schema"] = reverse("api-schema", request=request, format=format)
        links["docs"] = reverse("api-swagger-ui", request=request, format=format)
        links["redoc"] = reverse("api-redoc", request=request, format=format)
    return Response(links)


@api_view(["GET"])
def health_check(request: Request) -> Response:
    """Frontend bootstrap summary; remains a liveness response if optional reads fail."""
    payload: dict[str, Any] = {
        "status": "ok",
        "service": "tsetmc-options-api",
        "check": "liveness",
        "underlyings_count": 0,
        "contracts_count": 0,
        "available_replay_dates": [],
        "default_replay_date": "",
        "sync": None,
    }
    try:
        payload["underlyings_count"] = UnderlyingAsset.objects.count()
        payload["contracts_count"] = OptionContract.objects.count()
        sync_state, _ = SystemSyncState.objects.get_or_create(key="default")
        payload["sync"] = _serialize_sync_state(sync_state)
    except Exception as exc:
        logger.warning("Health summary database lookup failed category=%s", type(exc).__name__)
        payload["database_summary_available"] = False

    try:
        replay_dates = DuckDBMarketService().get_available_replay_dates()
        payload["available_replay_dates"] = replay_dates
        payload["default_replay_date"] = replay_dates[-1] if replay_dates else ""
    except Exception as exc:
        logger.warning("Health summary replay-date lookup failed category=%s", type(exc).__name__)
        payload["replay_dates_available"] = False

    try:
        payload["catchup"] = _compute_catchup_window(payload.get("sync"))
    except Exception as exc:
        logger.warning("Health summary catchup window failed category=%s", type(exc).__name__)

    return Response(payload)


@api_view(["GET"])
def health_live(request: Request) -> Response:
    return Response({"status": "ok", "service": "tsetmc-options-api", "check": "liveness"})


@api_view(["GET"])
def health_ready(request: Request) -> Response:
    checks: dict[str, Any] = {"postgres": False, "data_lake": False, "duckdb": False}
    try:
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            checks["postgres"] = cursor.fetchone()[0] == 1
    except Exception as exc:
        logger.warning("Readiness PostgreSQL check failed category=%s", type(exc).__name__)

    try:
        data_root = Path(settings.DATA_ROOT)
        checks["data_lake"] = data_root.is_dir() and os.access(data_root, os.R_OK | os.W_OK)
    except OSError:
        checks["data_lake"] = False

    try:
        import duckdb
        con = duckdb.connect(database=":memory:")
        try:
            checks["duckdb"] = con.execute("SELECT 1").fetchone()[0] == 1
        finally:
            con.close()
    except Exception as exc:
        logger.warning("Readiness DuckDB check failed category=%s", type(exc).__name__)

    ready = all(checks.values())
    return Response(
        {"status": "ready" if ready else "not_ready", "service": "tsetmc-options-api", "checks": checks,
         "external_tsetmc": "not_checked"},
        status=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def _recover_stale_sync_state_if_unlocked(state_obj: SystemSyncState) -> None:
    """Clear stale `is_syncing=True` when no worker process holds the PostgreSQL advisory lock."""
    if not state_obj.is_syncing or connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s);", [SYNC_ADVISORY_LOCK_ID])
        row = cursor.fetchone()
        acquired = bool(row and row[0])
        if acquired:
            try:
                state_obj.is_syncing = False
                if state_obj.last_sync_status == "running":
                    state_obj.last_sync_status = "interrupted"
                state_obj.save(update_fields=["is_syncing", "last_sync_status", "updated_at"])
            finally:
                cursor.execute("SELECT pg_advisory_unlock(%s);", [SYNC_ADVISORY_LOCK_ID])


@api_view(["GET"])
def sync_status(request: Request) -> Response:
    state_obj, _ = SystemSyncState.objects.get_or_create(key="default")
    _recover_stale_sync_state_if_unlocked(state_obj)
    return Response(_serialize_sync_state(state_obj))


@api_view(["POST"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAdminUser])
def sync_refresh(request: Request) -> Response:
    """Queue a refresh for the existing worker; never run a crawler in the HTTP process."""
    force_today = (request.data or {}).get("force_today", True)
    if not isinstance(force_today, bool):
        return Response({"detail": "force_today must be a boolean"}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        state_obj, _ = SystemSyncState.objects.select_for_update().get_or_create(key="default")
        _recover_stale_sync_state_if_unlocked(state_obj)
        if state_obj.is_syncing or state_obj.last_sync_status == "queued":
            return Response(_serialize_sync_state(state_obj, status_override="already_running"), status=status.HTTP_202_ACCEPTED)

        job_id = str(uuid.uuid4())
        state_obj.is_syncing = False
        state_obj.last_sync_trigger = "manual"
        state_obj.last_sync_status = "queued"
        state_obj.last_sync_job_id = job_id
        state_obj.last_sync_summary = {"job_id": job_id, "force_today": force_today}
        state_obj.last_error = ""
        state_obj.save(update_fields=[
            "is_syncing", "last_sync_trigger", "last_sync_status",
            "last_sync_job_id", "last_sync_summary", "last_error", "updated_at",
        ])

    return Response(
        {"job_id": job_id, "status": "queued", "is_syncing": False, "detail": "Sync job queued for the worker."},
        status=status.HTTP_202_ACCEPTED,
    )


def _compute_catchup_window(sync_dict: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Compare locally collected date watermark against today (Tehran) to find exact missing days."""
    cfg = _build_runtime_crawler_config()
    start_bound = cfg.start_date_yyyymmdd
    today_dt = tehran_today()
    today_str = today_dt.strftime("%Y%m%d")

    candidates: list[str] = []
    if CrawlTask.objects.filter(status="COMPLETED", trade_date__gte=start_bound).exists():
        max_task_dt = (
            CrawlTask.objects.filter(status="COMPLETED", trade_date__gte=start_bound)
            .aggregate(max_d=Max("trade_date"))
            .get("max_d")
            or ""
        )
        if max_task_dt:
            candidates.append(str(max_task_dt))

    try:
        replay_dates = DuckDBMarketService().get_available_replay_dates()
        if replay_dates:
            candidates.append(str(replay_dates[-1]))
    except Exception:
        pass

    if not candidates:
        sync_obj = None if sync_dict else SystemSyncState.objects.filter(key="default").first()
        last_disc = (
            str((sync_dict or {}).get("last_discovered_date") or "")
            if sync_dict
            else (sync_obj.last_discovered_date if sync_obj else "")
        )
        if last_disc and last_disc >= start_bound:
            candidates.append(last_disc)

    last_collected = max(candidates) if candidates else ""
    all_trading = generate_candidate_trading_dates(
        start_jalali_year=cfg.start_jalali_year,
        end_date=today_dt,
    )
    if last_collected:
        missing_dates = [d for d in all_trading if last_collected <= d <= today_str]
        try:
            gap_calendar_days: Optional[int] = max(0, (today_dt - parse_yyyymmdd(last_collected)).days)
        except Exception:
            gap_calendar_days = None
    else:
        missing_dates = list(all_trading[-7:]) if all_trading else [today_str]
        gap_calendar_days = None

    max_catchup_days = max(1, int(getattr(settings, "AUTO_CATCHUP_MAX_DAYS", 14)))
    exceeds_max_days = (not last_collected) or (
        gap_calendar_days is not None and gap_calendar_days > max_catchup_days
    )

    return {
        "auto_catchup_enabled": bool(getattr(settings, "AUTO_CATCHUP_ON_VISIT", True)),
        "cooldown_seconds": int(getattr(settings, "AUTO_CATCHUP_COOLDOWN_SECONDS", 300)),
        "max_catchup_days": max_catchup_days,
        "gap_calendar_days": gap_calendar_days,
        "exceeds_max_days": exceeds_max_days,
        "last_collected_date": last_collected,
        "today_date": today_str,
        "from_date": last_collected or (missing_dates[0] if missing_dates else today_str),
        "to_date": today_str,
        "missing_dates": missing_dates,
        "has_gap": bool(last_collected and last_collected < today_str and len(missing_dates) > 0),
    }


@api_view(["GET", "POST"])
def sync_auto_catchup(request: Request) -> Response:
    """Inspect missing date gap (GET) or queue [last_date -> today] catch-up when AUTO_CATCHUP_ON_VISIT=True (POST)."""
    window = _compute_catchup_window()
    if request.method == "GET":
        state_obj, _ = SystemSyncState.objects.get_or_create(key="default")
        _recover_stale_sync_state_if_unlocked(state_obj)
        return Response({**window, **_serialize_sync_state(state_obj)})

    if not getattr(settings, "AUTO_CATCHUP_ON_VISIT", True):
        return Response(
            {
                **window,
                "status": "disabled",
                "is_syncing": False,
                "detail": "AUTO_CATCHUP_ON_VISIT is disabled; no collection triggered.",
            },
            status=status.HTTP_200_OK,
        )

    if window.get("exceeds_max_days"):
        return Response(
            {
                **window,
                "status": "gap_too_large",
                "is_syncing": False,
                "detail": (
                    f"Date gap exceeds AUTO_CATCHUP_MAX_DAYS={window['max_catchup_days']}; "
                    "run worker '--mode bootstrap' instead of auto-catchup on page visit."
                ),
            },
            status=status.HTTP_200_OK,
        )

    missing_dates = window.get("missing_dates") or []
    if not missing_dates:
        return Response({**window, "status": "up_to_date", "is_syncing": False})

    cooldown_secs = int(getattr(settings, "AUTO_CATCHUP_COOLDOWN_SECONDS", 300))
    now_utc = datetime.now(timezone.utc)

    with transaction.atomic():
        state_obj, _ = SystemSyncState.objects.select_for_update().get_or_create(key="default")
        _recover_stale_sync_state_if_unlocked(state_obj)
        if state_obj.is_syncing or state_obj.last_sync_status == "queued":
            return Response(
                {**window, **_serialize_sync_state(state_obj, status_override="already_running")},
                status=status.HTTP_202_ACCEPTED,
            )

        last_ts = state_obj.last_sync_finished_at or state_obj.last_sync_started_at
        if last_ts is not None and (now_utc - last_ts).total_seconds() < cooldown_secs and not window["has_gap"]:
            return Response(
                {**window, **_serialize_sync_state(state_obj, status_override="cooldown")},
                status=status.HTTP_200_OK,
            )
        if (
            state_obj.last_sync_started_at is not None
            and (now_utc - state_obj.last_sync_started_at).total_seconds() < min(120, cooldown_secs)
        ):
            return Response(
                {**window, **_serialize_sync_state(state_obj, status_override="cooldown")},
                status=status.HTTP_200_OK,
            )

        job_id = str(uuid.uuid4())
        state_obj.is_syncing = False
        state_obj.last_sync_trigger = "auto_catchup"
        state_obj.last_sync_status = "queued"
        state_obj.last_sync_job_id = job_id
        state_obj.last_sync_started_at = now_utc
        state_obj.last_sync_summary = {
            "job_id": job_id,
            "from_date": window["from_date"],
            "to_date": window["to_date"],
            "missing_dates": missing_dates,
            "force_today": True,
        }
        state_obj.last_error = ""
        state_obj.save(
            update_fields=[
                "is_syncing",
                "last_sync_trigger",
                "last_sync_status",
                "last_sync_job_id",
                "last_sync_started_at",
                "last_sync_summary",
                "last_error",
                "updated_at",
            ]
        )

    return Response(
        {
            **window,
            "job_id": job_id,
            "status": "queued",
            "is_syncing": False,
            "detail": f"Catch-up queued for {window['from_date']} -> {window['to_date']}.",
        },
        status=status.HTTP_202_ACCEPTED,
    )


@api_view(["GET"])
def underlyings_list(request: Request) -> Response:
    raw_date = request.query_params.get("trade_date", "").strip() or None
    try:
        _parse_ref_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    trade_date = request.query_params.get("trade_date", "").strip() or None
    search = request.query_params.get("search", "").strip()

    duck_svc = DuckDBMarketService()
    replay_dates = duck_svc.get_available_replay_dates()
    snapshots = duck_svc.get_session_snapshots_by_date(trade_date) if trade_date else {}

    qs = UnderlyingAsset.objects.annotate(
        active_options_count=Count("options", filter=Q(options__is_active=True)),
        expired_options_count=Count("options", filter=Q(options__is_active=False)),
        total_options_count=Count("options"),
        total_option_volume=Sum("options__daily_volume"),
        total_option_value=Sum("options__daily_value"),
    ).order_by("-total_options_count", "ticker")

    if search:
        qs = qs.filter(
            Q(ticker__icontains=search)
            | Q(name_fa__icontains=search)
            | Q(ins_code__icontains=search)
            | Q(sector__icontains=search)
        )

    results: list[dict[str, Any]] = []
    for u in qs:
        snap = snapshots.get(u.ins_code)
        last_p = snap["last_price"] if snap else u.last_price
        prev_p = snap.get("prev_close") if snap else u.prev_close
        vol = snap["daily_volume"] if snap else u.daily_volume
        val = snap["daily_value"] if snap else u.daily_value

        change = round(last_p - prev_p, 2) if prev_p is not None and prev_p > 0 else None
        change_pct = round((change / prev_p) * 100.0, 2) if change is not None and prev_p and prev_p > 0 else None

        u.last_price = last_p
        u.prev_close = prev_p
        u.daily_volume = vol
        u.daily_value = val
        u.price_change = change  # type: ignore[attr-defined]
        u.price_change_pct = change_pct  # type: ignore[attr-defined]
        u.total_option_volume = u.total_option_volume or 0  # type: ignore[attr-defined]
        u.total_option_value = u.total_option_value or 0.0  # type: ignore[attr-defined]
        results.append(UnderlyingAssetSerializer(u).data)

    return Response(
        {
            "count": len(results),
            "trade_date": trade_date or (replay_dates[-1] if replay_dates else ""),
            "available_replay_dates": replay_dates,
            "results": results,
        }
    )


_CHART_CODES_LOCK = threading.Lock()
_CHART_CODES_CACHE: tuple[float, set[str]] | None = None
_CHART_CODES_TTL_SECONDS = 300.0


def _get_chart_available_ins_codes() -> set[str]:
    """Return ins_codes that have either generated Parquet candles or local raw tick files (cached)."""
    global _CHART_CODES_CACHE
    import time as _time

    now = _time.monotonic()
    with _CHART_CODES_LOCK:
        if _CHART_CODES_CACHE is not None and (now - _CHART_CODES_CACHE[0]) < _CHART_CODES_TTL_SECONDS:
            return set(_CHART_CODES_CACHE[1])

    codes: set[str] = set()
    candles_5m = Path(settings.PARQUET_DATA_DIR) / "candles" / "timeframe=5m"
    if candles_5m.is_dir():
        try:
            with os.scandir(candles_5m) as entries:
                for entry in entries:
                    if entry.is_dir() and entry.name.startswith("ins_code="):
                        codes.add(entry.name.split("=", 1)[1])
        except OSError:
            pass
    raw_dir = Path(settings.RAW_DATA_DIR)
    if raw_dir.is_dir():
        try:
            with os.scandir(raw_dir) as entries:
                for entry in entries:
                    if entry.is_dir() and entry.name.isdigit():
                        codes.add(entry.name)
        except OSError:
            pass
    with _CHART_CODES_LOCK:
        _CHART_CODES_CACHE = (now, set(codes))
    return codes


@api_view(["GET"])
def options_watchlist(request: Request) -> Response:
    raw_date = request.query_params.get("trade_date", "").strip() or None
    try:
        _parse_ref_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    params = request.query_params
    underlying = params.get("underlying", "").strip()
    option_type = params.get("option_type", "").strip().upper()
    contract_status = params.get("status", "all").strip().lower()
    maturity = params.get("maturity", "").strip()
    moneyness_filter = params.get("moneyness", "").strip().upper()
    search = params.get("search", "").strip()
    trade_date = params.get("trade_date", "").strip() or None

    strike_min = params.get("strike_min")
    strike_max = params.get("strike_max")
    sort_by = params.get("sort_by", "daily_value").strip().lower()
    sort_dir = params.get("sort_dir", "desc").strip().lower()
    try:
        limit = int(params.get("limit", "300"))
        offset = int(params.get("offset", "0"))
    except (TypeError, ValueError):
        return Response({"detail": "limit and offset must be integers"}, status=status.HTTP_400_BAD_REQUEST)
    limit = max(1, min(limit, 5000))
    offset = max(0, offset)

    qs = OptionContract.objects.select_related("underlying").all()

    if underlying and underlying != "ALL":
        qs = qs.filter(Q(underlying__ticker=underlying) | Q(underlying__ins_code=underlying))
    if option_type in ("CALL", "PUT"):
        qs = qs.filter(option_type=option_type)
    if contract_status == "active":
        qs = qs.filter(is_active=True)
    elif contract_status == "expired":
        qs = qs.filter(is_active=False)
    if maturity and maturity != "ALL":
        qs = qs.filter(maturity_jalali=maturity)
    try:
        strike_min_value = float(strike_min) if strike_min not in (None, "") else None
        strike_max_value = float(strike_max) if strike_max not in (None, "") else None
    except (TypeError, ValueError):
        return Response({"detail": "strike_min and strike_max must be numeric"}, status=status.HTTP_400_BAD_REQUEST)
    if (strike_min_value is not None and strike_min_value <= 0) or (strike_max_value is not None and strike_max_value <= 0):
        return Response({"detail": "Strike filters must be positive"}, status=status.HTTP_400_BAD_REQUEST)
    if strike_min_value is not None and strike_max_value is not None and strike_min_value > strike_max_value:
        return Response({"detail": "strike_min cannot exceed strike_max"}, status=status.HTTP_400_BAD_REQUEST)
    if strike_min_value is not None:
        qs = qs.filter(strike_price__gte=strike_min_value)
    if strike_max_value is not None:
        qs = qs.filter(strike_price__lte=strike_max_value)
    if search:
        qs = qs.filter(
            Q(symbol__icontains=search)
            | Q(title_fa__icontains=search)
            | Q(ins_code__icontains=search)
            | Q(underlying__ticker__icontains=search)
        )

    include_greeks = params.get("include_greeks", "").strip().lower() in {"1", "true", "yes"}
    try:
        model_vol = float(params.get("volatility", "0.45") or "0.45")
        risk_free_rate = float(params.get("risk_free_rate", str(DEFAULT_RISK_FREE_RATE)) or DEFAULT_RISK_FREE_RATE)
    except (TypeError, ValueError):
        return Response({"detail": "volatility and risk_free_rate must be numeric"}, status=status.HTTP_400_BAD_REQUEST)

    duck_svc = DuckDBMarketService()
    replay_dates = duck_svc.get_available_replay_dates()
    snapshots = duck_svc.get_session_snapshots_by_date(trade_date) if trade_date else {}
    ref_date = _parse_ref_date(trade_date)

    contract_by_code: dict[str, OptionContract] = {}
    spot_by_code: dict[str, float] = {}
    snap_by_code: dict[str, Optional[dict[str, Any]]] = {}
    enriched: list[dict[str, Any]] = []
    for c in qs:
        u_snap = snapshots.get(c.underlying.ins_code)
        spot_p = u_snap["last_price"] if u_snap else c.underlying.last_price
        c_snap = snapshots.get(c.ins_code)
        item = _enrich_contract_dict(c, spot_price=spot_p, ref_date=ref_date, replay_snap=c_snap)

        if moneyness_filter in ("ITM", "ATM", "OTM") and item["moneyness_status"] != moneyness_filter:
            continue
        contract_by_code[c.ins_code] = c
        spot_by_code[c.ins_code] = spot_p
        snap_by_code[c.ins_code] = c_snap
        enriched.append(item)

    sort_key_map = {
        "symbol": lambda x: str(x.get("symbol") or ""),
        "strike_price": lambda x: float(x.get("strike_price") or 0.0),
        "last_price": lambda x: float(x.get("last_price") or 0.0),
        "daily_volume": lambda x: int(x.get("daily_volume") or 0),
        "daily_value": lambda x: float(x.get("daily_value") or 0.0),
        "open_interest": lambda x: int(x.get("open_interest") or 0),
        "days_to_maturity": lambda x: int(x.get("days_to_maturity") or 0),
        "price_change_pct": lambda x: float(x.get("price_change_pct") or 0.0),
    }
    if sort_by in sort_key_map:
        enriched.sort(key=sort_key_map[sort_by], reverse=(sort_dir != "asc"))

    total_count = len(enriched)
    paged_results = enriched[offset : offset + limit]
    chart_codes = _get_chart_available_ins_codes()
    if include_greeks:
        paged_results = [
            _enrich_contract_dict(
                contract_by_code[row["ins_code"]],
                spot_price=spot_by_code[row["ins_code"]],
                ref_date=ref_date,
                replay_snap=snap_by_code[row["ins_code"]],
                include_greeks=True,
                model_vol=max(0.01, min(10.0, model_vol)),
                risk_free_rate=risk_free_rate,
            )
            for row in paged_results
        ]
    for row in paged_results:
        row["has_chart_data"] = str(row.get("ins_code") or "") in chart_codes

    all_maturities = list(
        OptionContract.objects.values_list("maturity_jalali", flat=True).distinct().order_by("maturity_jalali")
    )
    active_underlyings = list(
        UnderlyingAsset.objects.filter(options__isnull=False)
        .values("ticker", "name_fa", "ins_code", "last_price")
        .distinct()
        .order_by("ticker")
    )

    return Response(
        {
            "count": len(paged_results),
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + limit) < total_count,
            "trade_date": trade_date or (replay_dates[-1] if replay_dates else ""),
            "available_replay_dates": replay_dates,
            "available_maturities": all_maturities,
            "available_underlyings": active_underlyings,
            "results": paged_results,
        }
    )


@api_view(["GET"])
def options_chain(request: Request) -> Response:
    raw_date = request.query_params.get("trade_date", "").strip() or None
    try:
        _parse_ref_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    underlying_ticker = request.query_params.get("underlying", "فولاد").strip() or "فولاد"
    maturity = request.query_params.get("maturity", "").strip()
    trade_date = request.query_params.get("trade_date", "").strip() or None

    underlying_obj = UnderlyingAsset.objects.filter(
        Q(ticker=underlying_ticker) | Q(ins_code=underlying_ticker)
    ).first()
    if underlying_obj is None:
        return Response({"detail": "Underlying not found."}, status=status.HTTP_404_NOT_FOUND)

    maturities = list(
        OptionContract.objects.filter(underlying=underlying_obj)
        .values_list("maturity_jalali", flat=True)
        .distinct()
        .order_by("-maturity_jalali")
    )
    selected_maturity = maturity if maturity in maturities else (maturities[0] if maturities else "")

    duck_svc = DuckDBMarketService()
    replay_dates = duck_svc.get_available_replay_dates()
    snapshots = duck_svc.get_session_snapshots_by_date(trade_date) if trade_date else {}
    ref_date = _parse_ref_date(trade_date)

    u_snap = snapshots.get(underlying_obj.ins_code)
    spot_price = u_snap["last_price"] if u_snap else underlying_obj.last_price

    include_greeks = request.query_params.get("include_greeks", "1").strip().lower() in {"1", "true", "yes"}
    try:
        model_vol = float(request.query_params.get("volatility", "0.45") or "0.45")
        risk_free_rate = float(request.query_params.get("risk_free_rate", str(DEFAULT_RISK_FREE_RATE)) or DEFAULT_RISK_FREE_RATE)
    except (TypeError, ValueError):
        return Response({"detail": "volatility and risk_free_rate must be numeric"}, status=status.HTTP_400_BAD_REQUEST)

    contracts_qs = OptionContract.objects.select_related("underlying").filter(
        underlying=underlying_obj,
        maturity_jalali=selected_maturity,
    ).order_by("strike_price", "option_type")

    by_strike: dict[float, dict[str, Any]] = {}
    for c in contracts_qs:
        c_snap = snapshots.get(c.ins_code)
        serialized = _enrich_contract_dict(
            c,
            spot_price=spot_price,
            ref_date=ref_date,
            replay_snap=c_snap,
            include_greeks=include_greeks,
            model_vol=max(0.01, min(10.0, model_vol)),
            risk_free_rate=risk_free_rate,
        )
        strike = float(c.strike_price)
        if strike not in by_strike:
            by_strike[strike] = {
                "strike_price": strike,
                "is_atm": False,
                "distance_from_spot_pct": round(((strike - spot_price) / max(spot_price, 1.0)) * 100.0, 2),
                "call": None,
                "put": None,
            }
        if c.option_type == "CALL":
            by_strike[strike]["call"] = serialized
        else:
            by_strike[strike]["put"] = serialized

    rows = [by_strike[k] for k in sorted(by_strike.keys())]
    if rows and spot_price > 0:
        atm_row = min(rows, key=lambda r: abs(r["strike_price"] - spot_price))
        atm_row["is_atm"] = True

    optionable_underlyings = list(
        UnderlyingAsset.objects.filter(options__isnull=False)
        .values("ticker", "name_fa", "ins_code", "last_price")
        .distinct()
        .order_by("ticker")
    )

    return Response(
        {
            "underlying": {
                "ticker": underlying_obj.ticker,
                "name_fa": underlying_obj.name_fa,
                "ins_code": underlying_obj.ins_code,
                "spot_price": spot_price,
            },
            "selected_maturity": selected_maturity,
            "available_maturities": maturities,
            "available_underlyings": optionable_underlyings,
            "trade_date": trade_date or (replay_dates[-1] if replay_dates else ""),
            "available_replay_dates": replay_dates,
            "rows": rows,
        }
    )


@api_view(["GET"])
def option_candles(request: Request, ins_code: str) -> Response:
    raw_date = request.query_params.get("trade_date", "").strip() or None
    try:
        _parse_ref_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if not ins_code.isdigit() or len(ins_code) > 24:
        return Response({"detail": "ins_code must contain digits only"}, status=status.HTTP_400_BAD_REQUEST)
    contract = get_object_or_404(OptionContract.objects.select_related("underlying"), ins_code=ins_code)
    timeframe = request.query_params.get("timeframe", "5m").strip()
    if timeframe not in {"1m", "5m", "15m", "1h"}:
        return Response({"detail": "timeframe must be one of: 1m, 5m, 15m, 1h"}, status=status.HTTP_400_BAD_REQUEST)
    trade_date = request.query_params.get("trade_date", "").strip() or None

    ensure_contract_parquet(contract, trade_date=trade_date)
    duck_svc = DuckDBMarketService()
    try:
        candles = duck_svc.get_candles(ins_code=ins_code, timeframe=timeframe, trade_date=trade_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    available_dates = duck_svc.store.get_available_trade_dates(ins_code)

    ref_date = _parse_ref_date(trade_date)
    snapshots = duck_svc.get_session_snapshots_by_date(trade_date) if trade_date else {}
    u_snap = snapshots.get(contract.underlying.ins_code)
    c_snap = snapshots.get(contract.ins_code)
    spot_price = u_snap["last_price"] if u_snap else contract.underlying.last_price
    contract_data = _enrich_contract_dict(
        contract,
        spot_price=spot_price,
        ref_date=ref_date,
        replay_snap=c_snap,
    )

    return Response(
        {
            "contract": contract_data,
            "timeframe": timeframe,
            "trade_date": trade_date or "ALL",
            "available_dates": available_dates,
            "count": len(candles),
            "candles": candles,
        }
    )


@api_view(["GET"])
def option_ticks(request: Request, ins_code: str) -> Response:
    raw_date = request.query_params.get("trade_date", "").strip() or None
    try:
        _parse_ref_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if not ins_code.isdigit() or len(ins_code) > 24:
        return Response({"detail": "ins_code must contain digits only"}, status=status.HTTP_400_BAD_REQUEST)
    contract = get_object_or_404(OptionContract.objects.select_related("underlying"), ins_code=ins_code)
    trade_date = raw_date
    try:
        limit = int(request.query_params.get("limit", "500"))
    except (TypeError, ValueError):
        return Response({"detail": "limit must be an integer between 1 and 5000"}, status=status.HTTP_400_BAD_REQUEST)
    if not 1 <= limit <= 5000:
        return Response({"detail": "limit must be between 1 and 5000"}, status=status.HTTP_400_BAD_REQUEST)

    ensure_contract_parquet(contract, trade_date=trade_date)
    duck_svc = DuckDBMarketService()
    ticks = duck_svc.get_ticks(ins_code=ins_code, trade_date=trade_date, limit=limit)
    available_dates = duck_svc.store.get_available_trade_dates(ins_code)

    ref_date = _parse_ref_date(trade_date)
    snapshots = duck_svc.get_session_snapshots_by_date(trade_date) if trade_date else {}
    u_snap = snapshots.get(contract.underlying.ins_code)
    c_snap = snapshots.get(contract.ins_code)
    spot_price = u_snap["last_price"] if u_snap else contract.underlying.last_price
    contract_data = _enrich_contract_dict(
        contract,
        spot_price=spot_price,
        ref_date=ref_date,
        replay_snap=c_snap,
    )

    return Response(
        {
            "contract": contract_data,
            "trade_date": trade_date or "ALL",
            "available_dates": available_dates,
            "count": len(ticks),
            "ticks": ticks,
        }
    )


@api_view(["GET"])
def market_map(request: Request) -> Response:
    raw_date = request.query_params.get("trade_date", "").strip() or None
    try:
        _parse_ref_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    trade_date = request.query_params.get("trade_date", "").strip() or None
    size_by = request.query_params.get("size_by", "value").strip().lower()
    if size_by not in {"value", "volume"}:
        return Response({"detail": "size_by must be 'value' or 'volume'"}, status=status.HTTP_400_BAD_REQUEST)

    duck_svc = DuckDBMarketService()
    replay_dates = duck_svc.get_available_replay_dates()
    snapshots = duck_svc.get_session_snapshots_by_date(trade_date) if trade_date else {}
    ref_date = _parse_ref_date(trade_date)

    underlyings = (
        UnderlyingAsset.objects.filter(options__isnull=False)
        .distinct()
        .prefetch_related("options")
        .order_by("ticker")
    )
    groups: list[dict[str, Any]] = []

    for u in underlyings:
        u_snap = snapshots.get(u.ins_code)
        spot_p = u_snap["last_price"] if u_snap else u.last_price
        all_contracts = list(u.options.all())
        active_contracts = [c for c in all_contracts if c.is_active]
        contracts = sorted(
            active_contracts if active_contracts else all_contracts,
            key=lambda c: float(c.daily_value or 0.0),
            reverse=True,
        )

        children: list[dict[str, Any]] = []
        call_val = 0.0
        put_val = 0.0
        tot_group_metric = 0.0

        for c in contracts:
            c_snap = snapshots.get(c.ins_code)
            item = _enrich_contract_dict(c, spot_price=spot_p, ref_date=ref_date, replay_snap=c_snap)
            metric_val = float(item["daily_value"]) if size_by == "value" else float(item["daily_volume"])
            metric_val = max(metric_val, 1.0)
            tot_group_metric += metric_val

            if c.option_type == "CALL":
                call_val += float(item["daily_value"])
            else:
                put_val += float(item["daily_value"])

            children.append(
                {
                    "ins_code": item["ins_code"],
                    "symbol": item["symbol"],
                    "title_fa": item["title_fa"],
                    "option_type": item["option_type"],
                    "strike_price": item["strike_price"],
                    "maturity_jalali": item["maturity_jalali"],
                    "last_price": item["last_price"],
                    "price_change_pct": item["price_change_pct"],
                    "daily_volume": item["daily_volume"],
                    "daily_value": item["daily_value"],
                    "moneyness_status": item["moneyness_status"],
                    "size_metric": metric_val,
                }
            )

        cp_ratio = round(call_val / max(put_val, 1.0), 2)
        groups.append(
            {
                "ticker": u.ticker,
                "name_fa": u.name_fa,
                "ins_code": u.ins_code,
                "spot_price": spot_p,
                "total_size_metric": tot_group_metric,
                "call_value": call_val,
                "put_value": put_val,
                "call_put_ratio": cp_ratio,
                "contracts_count": len(children),
                "contracts": children,
            }
        )

    groups.sort(key=lambda g: g["total_size_metric"], reverse=True)

    return Response(
        {
            "trade_date": trade_date or (replay_dates[-1] if replay_dates else ""),
            "available_replay_dates": replay_dates,
            "size_by": size_by,
            "groups": groups,
        }
    )


@api_view(["GET"])
def data_quality_overview(request: Request) -> Response:
    status_filter = request.query_params.get("status", "").strip().upper()
    only_gaps = request.query_params.get("only_gaps", "").strip().lower() in {"1", "true", "yes"}
    start_bound = _build_runtime_crawler_config().start_date_yyyymmdd

    total_underlyings = UnderlyingAsset.objects.count()
    underlyings_daily_synced = UnderlyingAsset.objects.filter(daily_history_synced=True).count()
    total_contracts = OptionContract.objects.count()
    active_contracts = OptionContract.objects.filter(is_active=True).count()
    expired_contracts = OptionContract.objects.filter(is_active=False).count()
    contracts_daily_synced = OptionContract.objects.filter(daily_history_synced=True).count()

    # 1402+ historical task scope (pre-1402 tasks are excluded from 1402 completion numerator/denominator)
    crawl_1402_qs = CrawlTask.objects.filter(trade_date__gte=start_bound)
    status_counts = {
        (row["instrument_kind"], row["status"]): int(row["cnt"])
        for row in crawl_1402_qs.values("instrument_kind", "status").annotate(cnt=Count("id"))
    }

    def _sum_status(st: str, kind: Optional[str] = None) -> int:
        if kind:
            return status_counts.get((kind, st), 0)
        return status_counts.get(("OPTION", st), 0) + status_counts.get(("UNDERLYING", st), 0)

    crawl_completed = _sum_status("COMPLETED")
    crawl_pending = _sum_status("PENDING")
    crawl_failed = _sum_status("FAILED")
    crawl_skipped = _sum_status("SKIPPED_NO_TRADES")
    crawl_unavail = _sum_status("UNAVAILABLE_UPSTREAM") + _sum_status("EMPTY_UPSTREAM")
    crawl_total = crawl_completed + crawl_pending + crawl_failed + crawl_skipped + crawl_unavail
    actionable_total = max(1, crawl_total - crawl_skipped)

    def _kind_breakdown(kind: str) -> dict[str, Any]:
        c_done = _sum_status("COMPLETED", kind)
        c_pend = _sum_status("PENDING", kind)
        c_fail = _sum_status("FAILED", kind)
        c_skip = _sum_status("SKIPPED_NO_TRADES", kind)
        c_unavail = _sum_status("UNAVAILABLE_UPSTREAM", kind) + _sum_status("EMPTY_UPSTREAM", kind)
        c_tot = c_done + c_pend + c_fail + c_skip + c_unavail
        cov = crawl_1402_qs.filter(instrument_kind=kind, status="COMPLETED").aggregate(
            min_date=Min("trade_date"),
            max_date=Max("trade_date"),
        )
        return {
            "total_tasks": c_tot,
            "completed_tasks": c_done,
            "pending_tasks": c_pend,
            "failed_tasks": c_fail,
            "skipped_no_trade_days": c_skip,
            "unavailable_tasks": c_unavail,
            "completion_pct": round((c_done / max(1, c_tot - c_skip)) * 100.0, 2) if (c_tot - c_skip) > 0 else 0.0,
            "earliest_collected_date": cov["min_date"] or "",
            "latest_collected_date": cov["max_date"] or "",
        }

    overall_cov = crawl_1402_qs.filter(status="COMPLETED").aggregate(
        min_date=Min("trade_date"),
        max_date=Max("trade_date"),
    )
    daily_cov_opt = OptionContract.objects.filter(daily_min_date__gt="").aggregate(
        min_d=Min("daily_min_date"), max_d=Max("daily_max_date")
    )
    daily_cov_und = UnderlyingAsset.objects.filter(daily_min_date__gt="").aggregate(
        min_d=Min("daily_min_date"), max_d=Max("daily_max_date")
    )

    sync_state, _ = SystemSyncState.objects.get_or_create(key="default")
    _recover_stale_sync_state_if_unlocked(sync_state)

    dq_qs = DataQualityReport.objects.all()
    agg = dq_qs.aggregate(
        total_expected=Sum("expected_trades"),
        total_cleaned=Sum("cleaned_ticks"),
        total_missing=Sum("missing_ticks"),
        total_canceled=Sum("canceled_ticks"),
        total_duplicates=Sum("duplicate_ticks"),
    )
    tot_expected = int(agg["total_expected"] or 0)
    tot_cleaned = int(agg["total_cleaned"] or 0)
    tot_missing = int(agg["total_missing"] or 0)
    overall_match_pct = round((tot_cleaned / max(1, tot_expected)) * 100.0, 4) if tot_expected > 0 else 100.0

    filtered_dq = dq_qs.order_by("-missing_ticks", "-trade_date", "ins_code")
    if status_filter in ("PASS", "WARN", "GAP"):
        filtered_dq = filtered_dq.filter(status=status_filter)
    if only_gaps:
        filtered_dq = filtered_dq.filter(missing_ticks__gt=0)

    recent_tasks = CrawlTaskSerializer(crawl_1402_qs.order_by("-updated_at")[:25], many=True).data
    recent_errors = CrawlTaskSerializer(
        crawl_1402_qs.filter(status__in=["FAILED", "UNAVAILABLE_UPSTREAM", "EMPTY_UPSTREAM"]).order_by("-updated_at")[:25],
        many=True,
    ).data
    quality_rows = DataQualityReportSerializer(filtered_dq[:250], many=True).data

    return Response(
        {
            "acceptance_target_pct": 98.0,
            "meets_acceptance_criteria": overall_match_pct >= 98.0 and tot_expected > 0,
            "historical_start_date": start_bound,
            "registry": {
                "total_underlyings": total_underlyings,
                "underlyings_daily_synced": underlyings_daily_synced,
                "total_discovered_contracts": total_contracts,
                "contracts_daily_synced": contracts_daily_synced,
                "active_contracts": active_contracts,
                "expired_contracts": expired_contracts,
            },
            "crawler": {
                "total_tasks": crawl_total,
                "completed_tasks": crawl_completed,
                "pending_tasks": crawl_pending,
                "failed_tasks": crawl_failed,
                "skipped_no_trade_days": crawl_skipped,
                "unavailable_tasks": crawl_unavail,
                "pre_1402_excluded_tasks": CrawlTask.objects.filter(trade_date__lt=start_bound).count(),
                "completion_pct": round((crawl_completed / actionable_total) * 100.0, 2) if (crawl_total - crawl_skipped) > 0 else 0.0,
                "earliest_collected_date": overall_cov["min_date"] or "",
                "latest_collected_date": overall_cov["max_date"] or "",
                "daily_coverage": {
                    "underlyings_min_date": daily_cov_und["min_d"] or "",
                    "underlyings_max_date": daily_cov_und["max_d"] or "",
                    "options_min_date": daily_cov_opt["min_d"] or "",
                    "options_max_date": daily_cov_opt["max_d"] or "",
                },
                "by_kind": {
                    "UNDERLYING": _kind_breakdown("UNDERLYING"),
                    "OPTION": _kind_breakdown("OPTION"),
                },
                "discovery": {
                    "last_discovered_date": sync_state.last_discovered_date or "",
                    "last_daily_sync_date": sync_state.last_daily_sync_date or "",
                    "historical_discovery_cursor": sync_state.historical_discovery_cursor or "",
                    "historical_discovery_completed": bool(sync_state.historical_discovery_completed),
                    "failed_discovery_dates_count": len(sync_state.discovery_failed_dates or []),
                    "is_syncing": bool(sync_state.is_syncing),
                    "last_sync_status": sync_state.last_sync_status or "",
                    "last_etl_run_at": sync_state.last_etl_run_at.isoformat() if sync_state.last_etl_run_at else None,
                    "crawler_activity": sync_state.crawler_activity or {},
                },
                "recent_tasks": recent_tasks,
                "recent_errors": recent_errors,
            },
            "quality": {
                "total_instrument_days": dq_qs.count(),
                "passed_days": dq_qs.filter(status="PASS").count(),
                "warn_days": dq_qs.filter(status="WARN").count(),
                "gap_days": dq_qs.filter(status="GAP").count(),
                "total_expected_trades": tot_expected,
                "total_cleaned_ticks": tot_cleaned,
                "total_missing_ticks": tot_missing,
                "total_canceled_ticks": int(agg["total_canceled"] or 0),
                "total_duplicate_ticks": int(agg["total_duplicates"] or 0),
                "overall_match_pct": overall_match_pct,
                "records": quality_rows,
            },
        }
    )


def _fetch_live_tsetmc_payload(coroutine_fn: Any) -> tuple[Optional[Any], str]:
    """Run an optional live TSETMC HTTP lookup with short timeout and safe error capture."""
    cfg = _build_runtime_crawler_config()
    cfg = CrawlerConfig(
        tsetmc_base_url=cfg.tsetmc_base_url,
        tsetmc_web_url=cfg.tsetmc_web_url,
        database_url=cfg.database_url,
        data_root=cfg.data_root,
        raw_data_dir=cfg.raw_data_dir,
        parquet_data_dir=cfg.parquet_data_dir,
        fixtures_dir=cfg.fixtures_dir,
        quality_reports_dir=cfg.quality_reports_dir,
        rate_limit_rps=max(2.0, cfg.rate_limit_rps),
        max_retries=2,
        timeout_seconds=4.0,
        enforce_market_hours_guard=False,
    )

    async def _runner() -> Any:
        async with TsetmcHttpClient(config=cfg) as client:
            return await coroutine_fn(client)

    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(_runner()), ""
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, _runner()).result(timeout=10.0), ""
    except Exception as exc:
        return None, str(exc)


@api_view(["GET"])
def market_overview(request: Request) -> Response:
    """Aggregated Iranian options & underlying market overview with optional live exchange summary."""
    include_live = request.query_params.get("include_live", "").strip().lower() in {"1", "true", "yes"}
    ref_date = tehran_today()

    active_qs = OptionContract.objects.select_related("underlying").filter(is_active=True)
    call_agg = active_qs.filter(option_type="CALL").aggregate(
        contracts=Count("id"),
        total_volume=Sum("daily_volume"),
        total_value=Sum("daily_value"),
        total_oi=Sum("open_interest"),
        total_trades=Sum("daily_trades"),
    )
    put_agg = active_qs.filter(option_type="PUT").aggregate(
        contracts=Count("id"),
        total_volume=Sum("daily_volume"),
        total_value=Sum("daily_value"),
        total_oi=Sum("open_interest"),
        total_trades=Sum("daily_trades"),
    )

    call_vol = int(call_agg["total_volume"] or 0)
    put_vol = int(put_agg["total_volume"] or 0)
    call_val = float(call_agg["total_value"] or 0.0)
    put_val = float(put_agg["total_value"] or 0.0)
    call_oi = int(call_agg["total_oi"] or 0)
    put_oi = int(put_agg["total_oi"] or 0)

    def _serialize_list(qs_slice: Any) -> list[dict[str, Any]]:
        return [
            _enrich_contract_dict(c, spot_price=c.underlying.last_price, ref_date=ref_date)
            for c in qs_slice
        ]

    top_options_by_value = _serialize_list(active_qs.order_by("-daily_value", "-daily_volume")[:10])
    top_calls = _serialize_list(active_qs.filter(option_type="CALL").order_by("-daily_value", "-daily_volume")[:10])
    top_puts = _serialize_list(active_qs.filter(option_type="PUT").order_by("-daily_value", "-daily_volume")[:10])
    top_oi = _serialize_list(active_qs.order_by("-open_interest", "-daily_value")[:10])

    underlyings_all = list(UnderlyingAsset.objects.all())
    u_rows: list[dict[str, Any]] = []
    opt_by_u = {
        row["underlying_id"]: row
        for row in active_qs.values("underlying_id").annotate(
            active_options=Count("id"),
            opt_volume=Sum("daily_volume"),
            opt_value=Sum("daily_value"),
            opt_oi=Sum("open_interest"),
        )
    }
    for u in underlyings_all:
        chg = round(u.last_price - u.prev_close, 2) if u.prev_close > 0 else 0.0
        chg_pct = round((chg / u.prev_close) * 100.0, 2) if u.prev_close > 0 else 0.0
        agg_u = opt_by_u.get(u.id, {})
        u_rows.append(
            {
                "ticker": u.ticker,
                "name_fa": u.name_fa,
                "ins_code": u.ins_code,
                "sector": u.sector,
                "last_price": u.last_price,
                "prev_close": u.prev_close,
                "price_change": chg,
                "price_change_pct": chg_pct,
                "daily_value": u.daily_value,
                "active_options_count": int(agg_u.get("active_options") or 0),
                "option_daily_volume": int(agg_u.get("opt_volume") or 0),
                "option_daily_value": float(agg_u.get("opt_value") or 0.0),
                "option_open_interest": int(agg_u.get("opt_oi") or 0),
            }
        )

    top_underlyings_by_opt_value = sorted(u_rows, key=lambda x: x["option_daily_value"], reverse=True)[:10]
    top_gainers = sorted((x for x in u_rows if x["last_price"] > 0), key=lambda x: x["price_change_pct"], reverse=True)[:8]
    top_losers = sorted((x for x in u_rows if x["last_price"] > 0), key=lambda x: x["price_change_pct"])[:8]

    maturities = list(
        active_qs.values("maturity_jalali", "maturity_date")
        .annotate(
            contracts=Count("id"),
            total_volume=Sum("daily_volume"),
            total_value=Sum("daily_value"),
            total_oi=Sum("open_interest"),
        )
        .order_by("maturity_date")[:16]
    )

    live_overview: Optional[dict[str, Any]] = None
    live_error = ""
    if include_live:
        async def _get_both_overviews(client: TsetmcHttpClient) -> dict[str, Any]:
            bourse = await client.fetch_market_overview(flow=1)
            farabourse = await client.fetch_market_overview(flow=2)
            return {
                "bourse": bourse.get("marketOverview"),
                "farabourse": farabourse.get("marketOverview"),
            }

        live_overview, live_error = _fetch_live_tsetmc_payload(_get_both_overviews)

    return Response(
        {
            "summary": {
                "total_underlyings": len(underlyings_all),
                "total_discovered_contracts": OptionContract.objects.count(),
                "active_contracts": active_qs.count(),
                "expired_contracts": OptionContract.objects.filter(is_active=False).count(),
                "call_contracts": int(call_agg["contracts"] or 0),
                "put_contracts": int(put_agg["contracts"] or 0),
                "call_daily_volume": call_vol,
                "put_daily_volume": put_vol,
                "total_daily_volume": call_vol + put_vol,
                "call_daily_value": call_val,
                "put_daily_value": put_val,
                "total_daily_value": call_val + put_val,
                "call_open_interest": call_oi,
                "put_open_interest": put_oi,
                "put_call_volume_ratio": round(put_vol / call_vol, 4) if call_vol > 0 else None,
                "put_call_value_ratio": round(put_val / call_val, 4) if call_val > 0 else None,
                "put_call_oi_ratio": round(put_oi / call_oi, 4) if call_oi > 0 else None,
            },
            "top_options_by_value": top_options_by_value,
            "top_calls": top_calls,
            "top_puts": top_puts,
            "top_open_interest": top_oi,
            "top_underlyings": top_underlyings_by_opt_value,
            "top_gainers": top_gainers,
            "top_losers": top_losers,
            "maturity_breakdown": [
                {
                    "maturity_jalali": m["maturity_jalali"],
                    "maturity_date": m["maturity_date"].isoformat() if m["maturity_date"] else None,
                    "contracts": int(m["contracts"] or 0),
                    "total_volume": int(m["total_volume"] or 0),
                    "total_value": float(m["total_value"] or 0.0),
                    "total_oi": int(m["total_oi"] or 0),
                }
                for m in maturities
            ],
            "live_overview": live_overview,
            "live_overview_error": live_error,
        }
    )


class CsvPassthroughRenderer(BaseRenderer):
    media_type = "text/csv"
    format = "csv"
    charset = "utf-8"

    def render(self, data: Any, accepted_media_type: Any = None, renderer_context: Any = None) -> Any:
        if isinstance(data, (bytes, str)):
            return data
        return ""


@api_view(["GET"])
@renderer_classes([JSONRenderer, BrowsableAPIRenderer, CsvPassthroughRenderer])
def instrument_daily_history(request: Request, ins_code: str) -> Response | HttpResponse:
    """Serve locally archived ClosingPriceDailyList OHLCV history and computed HV for an instrument."""
    if not ins_code.isdigit() or len(ins_code) > 24:
        return Response({"detail": "ins_code must contain digits only"}, status=status.HTTP_400_BAD_REQUEST)

    underlying = UnderlyingAsset.objects.filter(ins_code=ins_code).first()
    contract = OptionContract.objects.select_related("underlying").filter(ins_code=ins_code).first() if underlying is None else None
    if underlying is None and contract is None:
        return Response({"detail": "Instrument not found."}, status=status.HTTP_404_NOT_FOUND)

    start_bound = _build_runtime_crawler_config().start_date_yyyymmdd
    start_date = request.query_params.get("start_date", "").strip()
    if start_date and (len(start_date) != 8 or not start_date.isdigit()):
        return Response({"detail": "start_date must use YYYYMMDD"}, status=status.HTTP_400_BAD_REQUEST)
    if not start_date or start_date < start_bound:
        start_date = start_bound

    try:
        limit = int(request.query_params.get("days", request.query_params.get("limit", "365")))
    except (TypeError, ValueError):
        return Response({"detail": "days must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
    limit = max(1, min(limit, 5000))

    raw_dir = Path(settings.RAW_DATA_DIR)
    rows = load_daily_history_rows(raw_dir, ins_code=ins_code, start_date=start_date)
    hv = compute_historical_volatility(rows)

    export_mode = request.query_params.get("download", "").strip().lower()
    if export_mode == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=["trade_date", "open", "high", "low", "close", "last", "prev_close", "volume", "value", "trades_count"],
        )
        writer.writeheader()
        for r in rows[-limit:]:
            writer.writerow(r)
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{ins_code}_daily_history.csv"'
        return resp

    meta = (
        {
            "ins_code": underlying.ins_code,
            "symbol": underlying.ticker,
            "name_fa": underlying.name_fa,
            "instrument_kind": "UNDERLYING",
            "daily_history_synced": underlying.daily_history_synced,
        }
        if underlying is not None
        else {
            "ins_code": contract.ins_code,  # type: ignore[union-attr]
            "symbol": contract.symbol,  # type: ignore[union-attr]
            "name_fa": contract.title_fa,  # type: ignore[union-attr]
            "instrument_kind": "OPTION",
            "underlying_ticker": contract.underlying.ticker,  # type: ignore[union-attr]
            "daily_history_synced": contract.daily_history_synced,  # type: ignore[union-attr]
        }
    )

    return Response(
        {
            "instrument": meta,
            "total_available_days": len(rows),
            "returned_days": len(rows[-limit:]),
            "historical_volatility": hv,
            "rows": rows[-limit:],
        }
    )


class BlackScholesAnalyticsView(GenericAPIView):
    """Theoretical Black-Scholes-Merton pricing & Greeks endpoint (GET & POST)."""

    serializer_class = BlackScholesInputSerializer

    def _run_calculation(self, data: dict[str, Any]) -> Response:
        ins_code = str(data.get("ins_code") or "").strip()
        contract_ctx: Optional[dict[str, Any]] = None
        if ins_code:
            contract = OptionContract.objects.select_related("underlying").filter(ins_code=ins_code).first()
            if contract is None:
                return Response({"detail": "Option contract not found"}, status=status.HTTP_404_NOT_FOUND)
            contract_ctx = {
                "ins_code": contract.ins_code,
                "symbol": contract.symbol,
                "underlying_ticker": contract.underlying.ticker,
                "market_last_price": contract.last_price,
                "market_close_price": contract.close_price,
                "bid_price": contract.bid_price,
                "ask_price": contract.ask_price,
            }

        res = compute_black_scholes(
            spot_price=float(data["spot_price"]),
            strike_price=float(data["strike_price"]),
            days_to_expiry=float(data["days_to_expiry"]),
            volatility=float(data["volatility"]),
            option_type=str(data.get("option_type") or "CALL"),
            risk_free_rate=float(data.get("risk_free_rate", DEFAULT_RISK_FREE_RATE)),
            dividend_yield=float(data.get("dividend_yield", 0.0)),
        )
        return Response(
            {
                "result": res.to_dict(),
                "contract": contract_ctx,
                "assumptions": IRANIAN_MARKET_ASSUMPTIONS,
            }
        )

    def get(self, request: Request) -> Response:
        defaults = {
            "ins_code": request.query_params.get("ins_code", "").strip(),
            "option_type": request.query_params.get("option_type", "CALL"),
            "spot_price": request.query_params.get("spot_price", "10000"),
            "strike_price": request.query_params.get("strike_price", "10500"),
            "days_to_expiry": request.query_params.get("days_to_expiry", "30"),
            "volatility": request.query_params.get("volatility", "0.45"),
            "risk_free_rate": request.query_params.get("risk_free_rate", str(DEFAULT_RISK_FREE_RATE)),
            "dividend_yield": request.query_params.get("dividend_yield", "0.0"),
        }
        if defaults["ins_code"] and "spot_price" not in request.query_params:
            c = OptionContract.objects.select_related("underlying").filter(ins_code=defaults["ins_code"]).first()
            if c is not None:
                defaults["option_type"] = c.option_type
                defaults["spot_price"] = str(max(c.underlying.last_price, 1.0))
                defaults["strike_price"] = str(c.strike_price)
                defaults["days_to_expiry"] = str(max(0, (c.maturity_date - tehran_today()).days))

        ser = self.get_serializer(data=defaults)
        ser.is_valid(raise_exception=True)
        return self._run_calculation(ser.validated_data)

    def post(self, request: Request) -> Response:
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return self._run_calculation(ser.validated_data)


class ImpliedVolatilityView(GenericAPIView):
    """Implied Volatility solver with arbitrage-bounds validation (GET & POST)."""

    serializer_class = ImpliedVolatilityInputSerializer

    def _run_solve(self, data: dict[str, Any]) -> Response:
        result = solve_implied_volatility(
            market_price=float(data["market_price"]),
            spot_price=float(data["spot_price"]),
            strike_price=float(data["strike_price"]),
            days_to_expiry=float(data["days_to_expiry"]),
            option_type=str(data.get("option_type") or "CALL"),
            risk_free_rate=float(data.get("risk_free_rate", DEFAULT_RISK_FREE_RATE)),
            dividend_yield=float(data.get("dividend_yield", 0.0)),
        )
        return Response({"result": result, "assumptions": IRANIAN_MARKET_ASSUMPTIONS})

    def get(self, request: Request) -> Response:
        sample_bs = compute_black_scholes(10000, 10500, 30, 0.45, "CALL", DEFAULT_RISK_FREE_RATE)
        defaults = {
            "ins_code": request.query_params.get("ins_code", "").strip(),
            "option_type": request.query_params.get("option_type", "CALL"),
            "market_price": request.query_params.get("market_price", f"{round(sample_bs.theoretical_price, 2)}"),
            "spot_price": request.query_params.get("spot_price", "10000"),
            "strike_price": request.query_params.get("strike_price", "10500"),
            "days_to_expiry": request.query_params.get("days_to_expiry", "30"),
            "risk_free_rate": request.query_params.get("risk_free_rate", str(DEFAULT_RISK_FREE_RATE)),
            "dividend_yield": request.query_params.get("dividend_yield", "0.0"),
        }
        ser = self.get_serializer(data=defaults)
        ser.is_valid(raise_exception=True)
        return self._run_solve(ser.validated_data)

    def post(self, request: Request) -> Response:
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return self._run_solve(ser.validated_data)


@api_view(["GET"])
def instrument_volatility_analysis(request: Request, ins_code: str) -> Response:
    """Historical volatility (HV20/60/90/120 + Parkinson) and active-contract IV smile."""
    if not ins_code.isdigit() or len(ins_code) > 24:
        return Response({"detail": "ins_code must contain digits only"}, status=status.HTTP_400_BAD_REQUEST)

    underlying = UnderlyingAsset.objects.filter(ins_code=ins_code).first()
    if underlying is None:
        return Response({"detail": "Underlying not found"}, status=status.HTTP_404_NOT_FOUND)

    try:
        risk_free_rate = float(request.query_params.get("risk_free_rate", str(DEFAULT_RISK_FREE_RATE)))
    except (TypeError, ValueError):
        return Response({"detail": "risk_free_rate must be numeric"}, status=status.HTTP_400_BAD_REQUEST)

    raw_dir = Path(settings.RAW_DATA_DIR)
    rows = load_daily_history_rows(raw_dir, ins_code=underlying.ins_code, start_date="20230321")
    hv = compute_historical_volatility(rows)

    maturity = request.query_params.get("maturity", "").strip()
    active_opts = OptionContract.objects.filter(underlying=underlying, is_active=True)
    avail_mats = list(active_opts.values_list("maturity_jalali", flat=True).distinct().order_by("maturity_jalali"))
    selected_maturity = maturity if maturity in avail_mats else (avail_mats[0] if avail_mats else "")

    ref_date = tehran_today()
    smile: list[dict[str, Any]] = []
    if selected_maturity and underlying.last_price > 0:
        mat_contracts = active_opts.filter(maturity_jalali=selected_maturity).order_by("strike_price", "option_type")
        for c in mat_contracts:
            dte = max(0, (c.maturity_date - ref_date).days)
            mkt_p = c.last_price if c.last_price > 0 else c.close_price
            if dte <= 0 or mkt_p <= 0:
                continue
            iv = solve_implied_volatility(
                market_price=mkt_p,
                spot_price=underlying.last_price,
                strike_price=c.strike_price,
                days_to_expiry=dte,
                option_type=c.option_type,
                risk_free_rate=risk_free_rate,
            )
            smile.append(
                {
                    "ins_code": c.ins_code,
                    "symbol": c.symbol,
                    "option_type": c.option_type,
                    "strike_price": c.strike_price,
                    "days_to_maturity": dte,
                    "market_price": mkt_p,
                    "implied_volatility": iv.get("implied_volatility"),
                    "implied_volatility_pct": iv.get("implied_volatility_pct"),
                    "iv_status": iv.get("status"),
                }
            )

    return Response(
        {
            "underlying": {
                "ins_code": underlying.ins_code,
                "ticker": underlying.ticker,
                "name_fa": underlying.name_fa,
                "last_price": underlying.last_price,
                "daily_history_synced": underlying.daily_history_synced,
            },
            "selected_maturity": selected_maturity,
            "available_maturities": avail_mats,
            "historical_volatility": hv,
            "iv_smile": smile,
            "assumptions": IRANIAN_MARKET_ASSUMPTIONS,
        }
    )


class StrategyPayoffView(GenericAPIView):
    """Multi-leg options strategy payoff diagram and risk metrics engine (GET presets & POST evaluate)."""

    serializer_class = StrategyPayoffInputSerializer

    def _evaluate(self, data: dict[str, Any]) -> Response:
        spot = float(data["spot_price"])
        preset_id = str(data.get("strategy_preset") or "").strip()
        raw_legs = list(data.get("legs") or [])
        if not raw_legs:
            if not preset_id:
                preset_id = "bull_call_spread"
            if preset_id not in STRATEGY_PRESETS:
                return Response({"detail": f"Unknown strategy_preset '{preset_id}'"}, status=status.HTTP_400_BAD_REQUEST)
            raw_legs = build_strategy_preset_legs(
                strategy_id=preset_id,
                spot_price=spot,
                volatility=float(data.get("volatility", 0.45)),
                days_to_expiry=float(data.get("days_to_expiry", 30.0)),
                risk_free_rate=float(data.get("risk_free_rate", DEFAULT_RISK_FREE_RATE)),
                contract_size=int(data.get("contract_size", 1000)),
            )

        try:
            evaluated = evaluate_strategy_payoff(
                spot_price=spot,
                legs=raw_legs,
                risk_free_rate=float(data.get("risk_free_rate", DEFAULT_RISK_FREE_RATE)),
                dividend_yield=float(data.get("dividend_yield", 0.0)),
                include_fees=bool(data.get("include_fees", False)),
                min_spot=data.get("min_spot"),
                max_spot=data.get("max_spot"),
                num_points=int(data.get("num_points", 81)),
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "presets": [{"id": k, **v} for k, v in STRATEGY_PRESETS.items()],
                "strategy_preset": preset_id or "custom",
                **evaluated,
            }
        )

    def get(self, request: Request) -> Response:
        defaults = {
            "spot_price": request.query_params.get("spot_price", "10000"),
            "strategy_preset": request.query_params.get("strategy_preset", "bull_call_spread"),
            "volatility": request.query_params.get("volatility", "0.45"),
            "days_to_expiry": request.query_params.get("days_to_expiry", "30"),
            "contract_size": request.query_params.get("contract_size", "1000"),
            "risk_free_rate": request.query_params.get("risk_free_rate", str(DEFAULT_RISK_FREE_RATE)),
            "include_fees": request.query_params.get("include_fees", "false"),
        }
        ser = self.get_serializer(data=defaults)
        ser.is_valid(raise_exception=True)
        return self._evaluate(ser.validated_data)

    def post(self, request: Request) -> Response:
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return self._evaluate(ser.validated_data)


@api_view(["GET"])
def option_orderbook_live(request: Request, ins_code: str) -> Response:
    """Live orderbook depth and real/legal client-type snapshot with DB fallback."""
    if not ins_code.isdigit() or len(ins_code) > 24:
        return Response({"detail": "ins_code must contain digits only"}, status=status.HTTP_400_BAD_REQUEST)
    contract = get_object_or_404(OptionContract.objects.select_related("underlying"), ins_code=ins_code)

    async def _fetch_live_book(client: TsetmcHttpClient) -> dict[str, Any]:
        limits, client_type, price_info = await asyncio.gather(
            client.fetch_best_limits(ins_code),
            client.fetch_client_type(ins_code),
            client.fetch_closing_price_info(ins_code),
        )
        return {
            "best_limits": limits.get("bestLimits") if isinstance(limits, dict) else [],
            "client_type": client_type.get("clientType") if isinstance(client_type, dict) else None,
            "closing_info": price_info.get("closingPriceInfo") if isinstance(price_info, dict) else None,
        }

    live_data, live_err = _fetch_live_tsetmc_payload(_fetch_live_book)
    fallback_row = [
        {
            "number": 1,
            "pMeDem": contract.bid_price,
            "qTitMeDem": contract.bid_volume,
            "zOrdMeDem": 0,
            "pMeOf": contract.ask_price,
            "qTitMeOf": contract.ask_volume,
            "zOrdMeOf": 0,
        }
    ]
    return Response(
        {
            "ins_code": contract.ins_code,
            "symbol": contract.symbol,
            "live_source_available": live_data is not None,
            "live_error": live_err,
            "best_limits": (live_data.get("best_limits") if live_data else None) or fallback_row,
            "client_type": live_data.get("client_type") if live_data else None,
            "closing_info": live_data.get("closing_info") if live_data else None,
            "snapshot": {
                "last_price": contract.last_price,
                "close_price": contract.close_price,
                "bid_price": contract.bid_price,
                "bid_volume": contract.bid_volume,
                "ask_price": contract.ask_price,
                "ask_volume": contract.ask_volume,
                "open_interest": contract.open_interest,
            },
        }
    )
