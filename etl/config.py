"""
Configuration for the TSETMC Tick Cleaning, Parquet Storage, Quality Validation,
and Continuous Series / Candle Aggregation ETL Pipeline.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class EtlConfig:
    """Immutable runtime settings for ETL transformations and Parquet layout."""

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

    # Tehran Stock Exchange continuous trading session bounds (Asia/Tehran)
    session_start_hour: int = 9
    session_start_minute: int = 0
    session_end_hour: int = 12
    session_end_minute: int = 30

    # Supported OHLCV candle resolutions
    candle_timeframes: tuple[str, ...] = ("1m", "5m", "15m", "1h")

    # Target minimum tick-vs-daily trade count match percentage
    target_match_pct: float = 98.0

    # Maximum number of consecutive one-minute synthetic bars derived from a stale price.
    max_ffill_minutes: int = field(default_factory=lambda: max(1, int(os.getenv("ETL_MAX_FFILL_MINUTES", "60"))))

    # Minimum trade date boundary (1402/01/01 Jalali = 2023-03-21)
    min_trade_date: str = field(default_factory=lambda: os.getenv("ETL_MIN_TRADE_DATE", "20230321"))

    def ensure_directories(self) -> None:
        for d in (
            self.data_root,
            self.raw_data_dir,
            self.parquet_data_dir,
            self.fixtures_dir,
            self.quality_reports_dir,
            self.parquet_data_dir / "ticks",
            self.parquet_data_dir / "continuous",
            self.parquet_data_dir / "candles",
        ):
            d.mkdir(parents=True, exist_ok=True)


def get_etl_config() -> EtlConfig:
    cfg = EtlConfig()
    cfg.ensure_directories()
    return cfg
