from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time
from typing import Optional

import pytz

from crawler.config import CrawlerConfig

logger = logging.getLogger("tsetmc.crawler.guards")

TEHRAN_TZ = pytz.timezone("Asia/Tehran")
TSE_TRADING_WEEKDAYS = {5, 6, 0, 1, 2}


class MarketHoursGuardError(RuntimeError):
    pass


class IPBlockDetectedError(RuntimeError):
    pass


def _to_tehran_dt(now_utc: Optional[datetime] = None) -> datetime:
    if now_utc is None:
        return datetime.now(TEHRAN_TZ)
    if now_utc.tzinfo is None:
        return pytz.UTC.localize(now_utc).astimezone(TEHRAN_TZ)
    return now_utc.astimezone(TEHRAN_TZ)


def is_tehran_market_open(
    now_utc: Optional[datetime] = None,
    config: Optional[CrawlerConfig] = None,
) -> tuple[bool, datetime]:
    cfg = config or CrawlerConfig()
    tehran_now = _to_tehran_dt(now_utc)

    if tehran_now.weekday() not in TSE_TRADING_WEEKDAYS:
        return False, tehran_now

    open_t = time(cfg.market_open_hour, cfg.market_open_minute)
    close_t = time(cfg.market_close_hour, cfg.market_close_minute)
    current_t = tehran_now.time()

    is_open = open_t <= current_t <= close_t
    return is_open, tehran_now


def is_current_tehran_trading_day(
    trade_date: str,
    now_utc: Optional[datetime] = None,
) -> bool:
    tehran_now = _to_tehran_dt(now_utc)
    return str(trade_date).strip() == tehran_now.strftime("%Y%m%d")


def is_before_tehran_session_close(
    now_utc: Optional[datetime] = None,
    config: Optional[CrawlerConfig] = None,
) -> bool:
    cfg = config or CrawlerConfig()
    tehran_now = _to_tehran_dt(now_utc)
    close_t = time(cfg.market_close_hour, cfg.market_close_minute)
    return tehran_now.time() <= close_t


def enforce_market_hours_guard(
    config: CrawlerConfig,
    force: bool = False,
    now_utc: Optional[datetime] = None,
) -> None:
    is_open, tehran_now = is_tehran_market_open(now_utc=now_utc, config=config)
    if not is_open:
        return

    msg = (
        f"[MARKET HOURS GUARD] Tehran local time is {tehran_now.strftime('%Y-%m-%d %H:%M:%S %Z')} "
        f"(active TSE trading window {config.market_open_hour:02d}:{config.market_open_minute:02d}-"
        f"{config.market_close_hour:02d}:{config.market_close_minute:02d} Sat-Wed)."
    )
    if config.enforce_market_hours_guard and not force:
        logger.error(msg + " Halting crawl. Pass --force-market-hours to override.")
        raise MarketHoursGuardError(msg)

    logger.debug(msg + " Proceeding because incremental online override is active.")


@dataclass
class BlockCircuitBreaker:
    threshold: int = 5
    consecutive_blocks: int = 0
    total_blocks: int = 0

    def record_success(self) -> None:
        self.consecutive_blocks = 0

    def record_block(self, status_code: int, url: str, reason: str = "") -> None:
        self.consecutive_blocks += 1
        self.total_blocks += 1
        logger.warning(
            "[CIRCUIT BREAKER] Block signal (%d/%d) on %s [HTTP %s]: %s",
            self.consecutive_blocks,
            self.threshold,
            url,
            status_code,
            reason,
        )
        if self.consecutive_blocks >= self.threshold:
            halt_msg = (
                f"Auto-halting crawler after {self.consecutive_blocks} consecutive block/rate-limit "
                f"responses (last HTTP {status_code} at {url}). Checkpoints saved safely in PostgreSQL."
            )
            logger.critical(halt_msg)
            raise IPBlockDetectedError(halt_msg)
