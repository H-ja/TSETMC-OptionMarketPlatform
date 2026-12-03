from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(key: str, default: bool) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class CrawlerConfig:
    tsetmc_base_url: str = field(
        default_factory=lambda: os.getenv("TSETMC_BASE_URL", "https://cdn.tsetmc.com").rstrip("/")
    )
    tsetmc_web_url: str = field(
        default_factory=lambda: os.getenv("TSETMC_WEB_URL", "https://main.tsetmc.com").rstrip("/")
    )
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            "postgresql://tsetmc_user:local-only-not-for-production@db:5432/tsetmc_options",
        )
    )
    data_root: Path = field(default_factory=lambda: Path(os.getenv("DATA_ROOT", "/app/data")))
    raw_data_dir: Path = field(default_factory=lambda: Path(os.getenv("RAW_DATA_DIR", "/app/data/raw")))
    parquet_data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("PARQUET_DATA_DIR", "/app/data/parquet"))
    )
    fixtures_dir: Path = field(
        default_factory=lambda: Path(os.getenv("FIXTURES_DIR", "/app/data/fixtures"))
    )
    quality_reports_dir: Path = field(
        default_factory=lambda: Path(os.getenv("QUALITY_REPORTS_DIR", "/app/data/quality"))
    )

    auto_seed_fixture: bool = field(
        default_factory=lambda: _env_bool("AUTO_SEED_FIXTURE", False)
    )
    live_sync_on_startup: bool = field(
        default_factory=lambda: _env_bool("LIVE_SYNC_ON_STARTUP", True)
    )

    rate_limit_rps: float = field(
        default_factory=lambda: float(os.getenv("CRAWLER_RATE_LIMIT_RPS", "2.0"))
    )
    max_retries: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_MAX_RETRIES", "5"))
    )
    timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("CRAWLER_TIMEOUT_SECONDS", "20.0"))
    )
    user_agent: str = field(
        default_factory=lambda: os.getenv(
            "CRAWLER_USER_AGENT",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
    )
    initial_lookback_days: int = field(
        default_factory=lambda: max(1, int(os.getenv("CRAWLER_INITIAL_LOOKBACK_DAYS", "90")))
    )
    start_jalali_year: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_START_JALALI_YEAR", "1402"))
    )
    tick_concurrency: int = field(
        default_factory=lambda: max(1, min(16, int(os.getenv("CRAWLER_TICK_CONCURRENCY", "4"))))
    )
    daily_sync_concurrency: int = field(
        default_factory=lambda: max(1, min(16, int(os.getenv("CRAWLER_DAILY_SYNC_CONCURRENCY", "4"))))
    )
    discover_all_option_underlyings: bool = field(
        default_factory=lambda: _env_bool("CRAWLER_DISCOVER_ALL_OPTION_UNDERLYINGS", True)
    )
    etl_batch_interval: int = field(
        default_factory=lambda: max(50, int(os.getenv("CRAWLER_ETL_BATCH_INTERVAL", "250")))
    )

    @property
    def start_date_yyyymmdd(self) -> str:
        from crawler.jalali import jalali_to_gregorian

        return jalali_to_gregorian(self.start_jalali_year, 1, 1).strftime("%Y%m%d")

    enforce_market_hours_guard: bool = field(
        default_factory=lambda: _env_bool("CRAWLER_ENFORCE_MARKET_HOURS_GUARD", False)
    )
    market_open_hour: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_MARKET_OPEN_HOUR", "9"))
    )
    market_open_minute: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_MARKET_OPEN_MINUTE", "0"))
    )
    market_close_hour: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_MARKET_CLOSE_HOUR", "12"))
    )
    market_close_minute: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_MARKET_CLOSE_MINUTE", "30"))
    )
    daily_close_hour_tehran: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_DAILY_CLOSE_HOUR_TEHRAN", "13"))
    )
    daily_close_minute_tehran: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_DAILY_CLOSE_MINUTE_TEHRAN", "5"))
    )

    block_threshold: int = field(
        default_factory=lambda: int(os.getenv("CRAWLER_BLOCK_THRESHOLD", "5"))
    )

    def default_headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.user_agent,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate, br",
            "Origin": self.tsetmc_web_url,
            "Referer": f"{self.tsetmc_web_url}/",
            "Connection": "keep-alive",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        }

    def ensure_directories(self) -> None:
        for directory in (
            self.data_root,
            self.raw_data_dir,
            self.parquet_data_dir,
            self.fixtures_dir,
            self.quality_reports_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def get_crawler_config() -> CrawlerConfig:
    cfg = CrawlerConfig()
    cfg.ensure_directories()
    return cfg
