"""
Read-Only DuckDB Analytical Query Service for Django REST API.

Queries partitioned Apache Parquet files under `settings.PARQUET_DATA_DIR` using
isolated read-only DuckDB connections so API reads never contend with background
crawler or ETL partition writes.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

from django.conf import settings

from etl.parquet_store import (
    HAS_DUCKDB, HAS_PYARROW, PartitionedParquetStore, _is_real_parquet_file, _is_legacy_gzip_jsonl,
    _read_partition_file, _validate_trade_date,
)
from crawler.config import CrawlerConfig
from crawler.storage import load_raw_gz

if HAS_DUCKDB:
    import duckdb  # type: ignore

logger = logging.getLogger("tsetmc.backend.duckdb_service")

_REPLAY_DATES_CACHE_LOCK = threading.Lock()
_REPLAY_DATES_CACHE: dict[str, tuple[float, list[str]]] = {}
_REPLAY_DATES_TTL_SECONDS = 300.0

_SNAPSHOT_CACHE_LOCK = threading.Lock()
_SNAPSHOT_CACHE: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}
_SNAPSHOT_CACHE_TTL_SECONDS = 300.0


def clear_replay_dates_cache() -> None:
    with _REPLAY_DATES_CACHE_LOCK:
        _REPLAY_DATES_CACHE.clear()
    with _SNAPSHOT_CACHE_LOCK:
        _SNAPSHOT_CACHE.clear()


def _safe_float(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return int(num) if math.isfinite(num) else default


class DuckDBMarketService:
    """Stateless analytical query facade over Parquet ticks, continuous series, and candles."""

    def __init__(self, parquet_dir: Optional[Path] = None) -> None:
        self.parquet_dir = Path(parquet_dir or settings.PARQUET_DATA_DIR)
        self.store = PartitionedParquetStore(self.parquet_dir)

    def get_available_replay_dates(self, use_cache: bool = True) -> list[str]:
        """Return sorted list of all trading dates (`YYYYMMDD`) available in Parquet partitions."""
        ticks_root = self.parquet_dir / "ticks"
        if not ticks_root.exists():
            return []

        cache_key = str(ticks_root.resolve())
        now = time.monotonic()
        if use_cache:
            with _REPLAY_DATES_CACHE_LOCK:
                cached = _REPLAY_DATES_CACHE.get(cache_key)
                if cached and (now - cached[0]) < _REPLAY_DATES_TTL_SECONDS:
                    return list(cached[1])

        min_trade_date = CrawlerConfig().start_date_yyyymmdd
        dates: set[str] = set()
        try:
            with os.scandir(ticks_root) as inst_entries:
                for inst_entry in inst_entries:
                    if not inst_entry.is_dir() or not inst_entry.name.startswith("ins_code="):
                        continue
                    with os.scandir(inst_entry.path) as date_entries:
                        for date_entry in date_entries:
                            if not date_entry.is_dir() or not date_entry.name.startswith("trade_date="):
                                continue
                            trade_date = date_entry.name.split("=", 1)[1]
                            if (
                                trade_date in dates
                                or len(trade_date) != 8
                                or not trade_date.isdigit()
                                or (min_trade_date and trade_date < min_trade_date)
                            ):
                                continue
                            with os.scandir(date_entry.path) as files:
                                for f_entry in files:
                                    if f_entry.is_file() and f_entry.name.endswith(".parquet"):
                                        dates.add(trade_date)
                                        break
        except OSError:
            return []

        result = sorted(dates)
        if use_cache:
            with _REPLAY_DATES_CACHE_LOCK:
                _REPLAY_DATES_CACHE[cache_key] = (now, result)
        return result

    def get_candles(
        self,
        ins_code: str,
        timeframe: str = "5m",
        trade_date: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return OHLCV candles + aligned `underlying_close` for Lightweight Charts."""
        if timeframe not in ("1m", "5m", "15m", "1h"):
            raise ValueError("timeframe must be one of: 1m, 5m, 15m, 1h")
        if trade_date:
            trade_date = _validate_trade_date(trade_date)
        rows = self.store.query_candles(ins_code=str(ins_code), timeframe=timeframe, trade_date=trade_date)
        cleaned: list[dict[str, Any]] = []
        for r in rows:
            o = _safe_float(r.get("open"), None)
            h = _safe_float(r.get("high"), None)
            lo = _safe_float(r.get("low"), None)
            c = _safe_float(r.get("close"), None)
            if o is None or h is None or lo is None or c is None:
                continue
            cleaned.append(
                {
                    "time": _safe_int(r.get("time"), 0),
                    "ts_tehran_iso": str(r.get("ts_tehran_iso", "")),
                    "trade_date": str(r.get("trade_date", "")),
                    "open": o,
                    "high": h,
                    "low": lo,
                    "close": c,
                    "volume": _safe_int(r.get("volume"), 0),
                    "trade_value": _safe_float(r.get("trade_value"), 0.0) or 0.0,
                    "trade_count": _safe_int(r.get("trade_count"), 0),
                    "underlying_close": _safe_float(r.get("underlying_close"), 0.0) or 0.0,
                    "synthetic_bars": _safe_int(r.get("synthetic_bars"), 0),
                }
            )
        return cleaned

    def get_ticks(
        self,
        ins_code: str,
        trade_date: Optional[str] = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Return chronological tick-by-tick trades with `as-of` underlying spot prices."""
        rows = self.store.query_ticks(
            ins_code=str(ins_code),
            trade_date=trade_date,
            limit=min(max(1, limit), 5000),
        )
        cleaned: list[dict[str, Any]] = []
        for r in rows:
            cleaned.append(
                {
                    "n_tran": _safe_int(r.get("n_tran"), 0),
                    "trade_date": str(r.get("trade_date", "")),
                    "h_even": _safe_int(r.get("h_even"), 0),
                    "time_tehran": str(r.get("time_tehran", "")),
                    "ts_tehran_iso": str(r.get("ts_tehran_iso", "")),
                    "ts_utc": str(r.get("ts_utc", "")),
                    "epoch_sec": _safe_int(r.get("epoch_sec"), 0),
                    "price": _safe_float(r.get("price"), 0.0) or 0.0,
                    "volume": _safe_int(r.get("volume"), 0),
                    "trade_value": _safe_float(r.get("trade_value"), 0.0) or 0.0,
                    "underlying_price": _safe_float(r.get("underlying_price"), 0.0) or 0.0,
                    "underlying_time_tehran": str(r.get("underlying_time_tehran", "")),
                    "intrinsic_value": _safe_float(r.get("intrinsic_value"), 0.0) or 0.0,
                    "time_value": _safe_float(r.get("time_value"), 0.0) or 0.0,
                    "moneyness_pct": _safe_float(r.get("moneyness_pct"), 0.0) or 0.0,
                    "moneyness_status": str(r.get("moneyness_status", "")),
                }
            )
        return cleaned

    def _official_daily_values(self, ins_code: str, trade_date: str) -> tuple[float | None, float | None]:
        """Return (official close, previous official close) for a specific trade date."""
        daily_path = Path(settings.RAW_DATA_DIR) / str(ins_code) / "daily_history_all.json.gz"
        if not daily_path.is_file():
            return None, None
        try:
            payload = load_raw_gz(daily_path)
            rows = payload.get("closingPriceDaily") or []
            for row in rows:
                if str(row.get("dEven") or "").strip() == str(trade_date):
                    close = row.get("pClosing")
                    previous = row.get("priceYesterday")
                    return (float(close) if close not in (None, "") else None,
                            float(previous) if previous not in (None, "") else None)
        except Exception:
            logger.exception("Unable to load official daily close for ins_code=%s date=%s", ins_code, trade_date)
        return None, None

    def get_session_snapshots_by_date(self, trade_date: str) -> dict[str, dict[str, Any]]:
        """Build replay snapshots using chronological ticks and official daily close fields.

        A first intraday trade is the session open, never the previous day's close.
        `priceYesterday` in the corresponding TSETMC daily row is the official previous close.
        """
        trade_date = _validate_trade_date(trade_date)
        cache_key = f"{self.parquet_dir.resolve()}:{trade_date}"
        now = time.monotonic()
        with _SNAPSHOT_CACHE_LOCK:
            cached = _SNAPSHOT_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _SNAPSHOT_CACHE_TTL_SECONDS:
                return cached[1]

        ticks_root = self.parquet_dir / "ticks"
        if not ticks_root.exists():
            return {}

        glob_path = ticks_root / "ins_code=*" / f"trade_date={trade_date}" / "*.parquet"
        matching_files = list(ticks_root.glob(f"ins_code=*/trade_date={trade_date}/*.parquet"))
        if not matching_files:
            return {}

        snapshots: dict[str, dict[str, Any]] = {}
        if HAS_DUCKDB and HAS_PYARROW and all(_is_real_parquet_file(fp) for fp in matching_files):
            con = duckdb.connect(database=":memory:")
            try:
                safe_glob = glob_path.resolve().as_posix().replace("'", "''")
                sql = f"""
                    SELECT
                        CAST(ins_code AS VARCHAR) AS ins_code,
                        FIRST(price ORDER BY epoch_sec ASC, n_tran ASC) AS first_price,
                        LAST(price ORDER BY epoch_sec ASC, n_tran ASC) AS last_price,
                        SUM(volume) AS daily_volume,
                        SUM(trade_value) AS daily_value,
                        COUNT(*) AS daily_trades
                    FROM read_parquet('{safe_glob}', hive_partitioning=false)
                    GROUP BY ins_code
                """
                rows = con.execute(sql).df().to_dict(orient="records")
            finally:
                con.close()
        else:
            rows = []
            for fp in matching_files:
                frame = _read_partition_file(fp)
                if frame.empty:
                    continue
                frame = frame.sort_values(["epoch_sec", "n_tran"], ascending=[True, True])
                rows.append({
                    "ins_code": str(frame["ins_code"].iloc[0]),
                    "first_price": float(frame["price"].iloc[0]),
                    "last_price": float(frame["price"].iloc[-1]),
                    "daily_volume": int(frame["volume"].sum()),
                    "daily_value": float(frame["trade_value"].sum()),
                    "daily_trades": int(len(frame)),
                })

        for row in rows:
            ins_code = str(row["ins_code"])
            official_close, previous_close = self._official_daily_values(ins_code, trade_date)
            last_price = float(row.get("last_price") or 0.0)
            snapshots[ins_code] = {
                "first_price": float(row.get("first_price") or 0.0),
                "last_price": last_price,
                "close_price": official_close if official_close is not None else last_price,
                "prev_close": previous_close,
                "daily_volume": int(row.get("daily_volume") or 0),
                "daily_value": float(row.get("daily_value") or 0.0),
                "daily_trades": int(row.get("daily_trades") or 0),
            }
        with _SNAPSHOT_CACHE_LOCK:
            _SNAPSHOT_CACHE[cache_key] = (now, snapshots)
        return snapshots

    def load_quality_report_json(self) -> Optional[dict[str, Any]]:
        """Read the generated `quality_report.json` summary if present on disk."""
        report_path = Path(settings.QUALITY_REPORTS_DIR) / "quality_report.json"
        if not report_path.exists():
            return None
        try:
            return json.loads(report_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed reading quality_report.json: %s", exc)
            return None
