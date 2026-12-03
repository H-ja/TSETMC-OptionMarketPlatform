from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from dataclasses import asdict
from datetime import time as dtime

from crawler.client import TsetmcHttpClient
from crawler.config import CrawlerConfig, get_crawler_config
from crawler.crawler import TsetmcResumableCrawler
from crawler.db_state import CrawlerStateStore
from crawler.guards import TSE_TRADING_WEEKDAYS
from crawler.jalali import tehran_now, tehran_today
from crawler.seed_fixtures import generate_seed_fixtures

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tsetmc.crawler.daemon")


async def execute_locked_incremental_sync(
    cfg: CrawlerConfig,
    state_store: CrawlerStateStore,
    trigger: str,
    force_market_hours: bool = False,
    force_today: bool = False,
    max_discovery_dates: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    if not state_store.try_acquire_sync_lock(trigger=trigger):
        logger.info("Skipping %s sync because another sync job is currently active.", trigger)
        return {"status": "already_running"}

    try:
        async with TsetmcHttpClient(config=cfg) as client:
            orchestrator = TsetmcResumableCrawler(
                config=cfg,
                state_store=state_store,
                client=client,
                force_market_hours=force_market_hours,
            )
            report = await orchestrator.run_incremental_online_sync(
                force_today=force_today,
                max_discovery_dates=max_discovery_dates,
                run_etl=True,
                start_date=start_date,
                end_date=end_date,
            )
            summary = asdict(report)
            state_store.release_sync_lock(status="completed", summary=summary, error="")
            logger.info("Incremental sync (%s) completed: %s", trigger, summary)
            return {"status": "completed", **summary}
    except Exception as exc:
        logger.exception("Incremental sync (%s) failed: %s", trigger, exc)
        state_store.release_sync_lock(status="failed", summary={}, error=str(exc))
        return {"status": "failed", "error": str(exc)}


async def _run_online_daemon(
    cfg: CrawlerConfig,
    state_store: CrawlerStateStore,
    force_market_hours: bool,
    max_discovery_dates: int | None,
) -> None:
    state_store.seed_underlying_universe()

    if cfg.live_sync_on_startup:
        latest_collected = state_store.get_latest_collected_date(cfg.start_date_yyyymmdd)
        today_str = tehran_today().strftime("%Y%m%d")
        logger.info(
            "Starting automatic one-time live incremental catch-up on startup "
            "(from=%s to=%s, Market Hours Guard=%s, Rate Limit=%.2f req/s)...",
            latest_collected or cfg.start_date_yyyymmdd,
            today_str,
            cfg.enforce_market_hours_guard,
            cfg.rate_limit_rps,
        )
        await execute_locked_incremental_sync(
            cfg=cfg,
            state_store=state_store,
            trigger="startup",
            force_market_hours=force_market_hours,
            force_today=False,
            max_discovery_dates=max_discovery_dates,
            start_date=latest_collected or None,
            end_date=today_str if latest_collected else None,
        )
    else:
        logger.info("LIVE_SYNC_ON_STARTUP=False; skipping initial startup sync.")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    last_post_close_run_date = tehran_now().strftime("%Y%m%d")
    post_close_time = dtime(cfg.daily_close_hour_tehran, cfg.daily_close_minute_tehran)

    logger.info(
        "Worker scheduler active (daily post-close sync at %02d:%02d Asia/Tehran Sat-Wed).",
        cfg.daily_close_hour_tehran,
        cfg.daily_close_minute_tehran,
    )

    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            break
        except asyncio.TimeoutError:
            pass

        # Process API-queued manual or visitor auto-catchup sync jobs persisted by PostgreSQL.
        try:
            sync_state = state_store.get_sync_state()
            trigger_val = str(sync_state.get("last_sync_trigger") or "")
            if sync_state.get("last_sync_status") == "queued" and trigger_val in {"manual", "auto_catchup"}:
                summary = sync_state.get("last_sync_summary") or {}
                from_date = str(summary.get("from_date") or "").strip() or None
                to_date = str(summary.get("to_date") or "").strip() or None
                logger.info(
                    "Worker picked up queued %s sync job_id=%s window=%s->%s",
                    trigger_val,
                    sync_state.get("last_sync_job_id", ""),
                    from_date or "-",
                    to_date or "-",
                )
                await execute_locked_incremental_sync(
                    cfg=cfg,
                    state_store=state_store,
                    trigger=trigger_val,
                    force_market_hours=force_market_hours,
                    force_today=bool(summary.get("force_today", True)),
                    max_discovery_dates=max_discovery_dates,
                    start_date=from_date,
                    end_date=to_date,
                )
        except Exception:
            logger.exception("Unable to inspect or process queued sync job")

        now_th = tehran_now()
        today_str = now_th.strftime("%Y%m%d")
        if (
            now_th.weekday() in TSE_TRADING_WEEKDAYS
            and now_th.time() >= post_close_time
            and last_post_close_run_date != today_str
        ):
            last_post_close_run_date = today_str
            logger.info("Triggering scheduled daily post-close incremental sync for %s...", today_str)
            await execute_locked_incremental_sync(
                cfg=cfg,
                state_store=state_store,
                trigger="scheduled_post_close",
                force_market_hours=force_market_hours,
                force_today=False,
                max_discovery_dates=max_discovery_dates,
            )

    logger.info("Worker received shutdown signal; exiting cleanly.")


async def _run_pipeline(
    mode: str,
    force_market_hours: bool,
    max_discovery_dates: int | None,
    restart_full_history: bool = False,
    max_tasks: int | None = None,
) -> None:
    cfg = get_crawler_config()
    state_store = CrawlerStateStore(cfg.database_url)
    if state_store.recover_stale_sync_state():
        logger.warning("Recovered stale is_syncing=True lock flag from an interrupted run.")

    if mode == "seed":
        summary = generate_seed_fixtures(cfg.fixtures_dir, cfg.raw_data_dir)
        state_store.seed_underlying_universe()
        logger.info("Seed fixture generation complete: %s", summary)
        return

    if mode in ("online", "auto"):
        await _run_online_daemon(cfg, state_store, force_market_hours, max_discovery_dates)
        return

    if mode in ("discover", "crawl", "bootstrap"):
        async with TsetmcHttpClient(config=cfg) as client:
            orchestrator = TsetmcResumableCrawler(
                config=cfg,
                state_store=state_store,
                client=client,
                force_market_hours=force_market_hours,
            )
            if mode == "discover":
                await orchestrator.run_discovery(max_dates=max_discovery_dates, full_history=restart_full_history)
            elif mode == "crawl":
                await orchestrator.sync_daily_trade_schedules()
                await orchestrator.process_pending_tick_tasks(max_tasks=max_tasks, on_etl_checkpoint=orchestrator._run_etl_sync)
                orchestrator._run_etl_sync()
            elif mode == "bootstrap":
                if not state_store.try_acquire_sync_lock(trigger="historical_bootstrap"):
                    logger.warning("Historical bootstrap not started: another sync job holds the database lock.")
                    return
                try:
                    summary = await orchestrator.run_historical_bootstrap(
                        restart_discovery=restart_full_history,
                        max_tasks=max_tasks,
                    )
                    state_store.release_sync_lock(status="completed", summary=asdict(summary), error="")
                    logger.info("Historical bootstrap finished: %s", asdict(summary))
                except Exception as exc:
                    state_store.release_sync_lock(status="failed", summary={}, error=str(exc))
                    raise
        return

    state_store.seed_underlying_universe()
    logger.info(
        "Worker service ready in standby idle mode (Rate limit: %.2f req/s).",
        cfg.rate_limit_rps,
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await stop_event.wait()
    logger.info("Worker received shutdown signal; exiting cleanly.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="TSETMC Option Tick Crawler & Incremental Live Worker")
    parser.add_argument(
        "--mode",
        choices=["online", "auto", "idle", "seed", "discover", "crawl", "bootstrap"],
        default="online",
        help="Execution mode (default: online)",
    )
    parser.add_argument(
        "--force-market-hours",
        action="store_true",
        help="Override Tehran market-hours guard (09:00-12:30 Asia/Tehran)",
    )
    parser.add_argument(
        "--max-discovery-dates",
        type=int,
        default=None,
        help="Limit discovery scan to most recent N candidate trading dates",
    )
    parser.add_argument("--restart-full-history", action="store_true", help="Reset only the historical discovery cursor before bootstrap; preserves all existing records and files.")
    parser.add_argument("--max-tasks", type=int, default=None, help="Optional cap on tick tasks processed in one crawl/bootstrap invocation.")
    args = parser.parse_args(argv)
    asyncio.run(_run_pipeline(args.mode, args.force_market_hours, args.max_discovery_dates, args.restart_full_history, args.max_tasks))


if __name__ == "__main__":
    main(sys.argv[1:])
