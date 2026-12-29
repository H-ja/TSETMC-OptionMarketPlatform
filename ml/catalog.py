"""
Scalable read-only data catalog for Phase 2 ML pipelines.

Loads relational metadata (`market_underlyingasset`, `market_optioncontract`,
and `market_crawltask`) from PostgreSQL via `psycopg` when reachable, with an
automatic fallback to `data/snapshot/market_snapshot.json.gz`. Scans Parquet
tick partitions via `os.scandir` without touching any Phase 1 tables or files.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Optional

import pandas as pd

from etl.cleaner import clean_raw_tick_file
from etl.parquet_store import _read_partition_file
from ml.config import MLConfig

logger = logging.getLogger("tsetmc.ml.catalog")

_RAW_TICK_FILENAME_RE = re.compile(r"^((?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))\.json\.gz$")

try:
    import psycopg  # type: ignore
    from psycopg.rows import dict_row  # type: ignore

    HAS_PSYCOPG = True
except ImportError:
    psycopg = None
    dict_row = None
    HAS_PSYCOPG = False


def _normalize_trade_date(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if len(s) != 8 or not s.isdigit():
        raise ValueError(f"trade_date must use YYYYMMDD format, got {value!r}")
    datetime.strptime(s, "%Y%m%d")
    return s


def _normalize_maturity_dates(value: Any) -> tuple[str, str]:
    """Return `(YYYY-MM-DD, YYYYMMDD)` for a maturity date, or `('', '')` if invalid."""
    if value is None:
        return "", ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d"), value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d"), value.strftime("%Y%m%d")
    raw = str(value).strip()
    if not raw:
        return "", ""
    compact = raw.replace("-", "").replace("/", "")
    if len(compact) == 8 and compact.isdigit():
        try:
            dt = datetime.strptime(compact, "%Y%m%d")
        except ValueError:
            return "", ""
        return dt.strftime("%Y-%m-%d"), compact
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return "", ""
    return dt.strftime("%Y-%m-%d"), dt.strftime("%Y%m%d")


def _in_date_range(trade_date: str, start_date: Optional[str], end_date: Optional[str]) -> bool:
    if start_date and trade_date < start_date:
        return False
    if end_date and trade_date > end_date:
        return False
    return True


def _parse_raw_tick_date(filename: str) -> Optional[str]:
    match = _RAW_TICK_FILENAME_RE.match(filename)
    if not match:
        return None
    trade_date = match.group(1)
    try:
        datetime.strptime(trade_date, "%Y%m%d")
    except ValueError:
        return None
    return trade_date


@dataclass(frozen=True)
class ContractDayEntry:
    """Single option contract-day in the active ML universe (traded or zero-trade)."""

    ins_code: str
    symbol: str
    underlying_ins_code: str
    underlying_ticker: str
    option_type: str
    strike_price: float
    maturity_jalali: str
    maturity_date: str
    contract_size: int
    trade_date: str
    has_tick_file: bool
    task_status: str
    expected_trades: int
    is_zero_trade_day: bool
    tick_source: str = "none"

    @property
    def has_tick_partition(self) -> bool:
        return self.has_tick_file


class MarketCatalog:
    """Read-only metadata and Parquet tick partition catalog."""

    def __init__(self, config: Optional[MLConfig] = None, prefer_db: bool = True) -> None:
        self.config = config or MLConfig()
        self.prefer_db = prefer_db
        self.metadata_source: str = "none"

        self.underlyings: dict[str, dict[str, Any]] = {}
        self.contracts: dict[str, dict[str, Any]] = {}
        self.crawl_task_counts: dict[str, dict[str, int]] = {}

        # Compact option crawl-task state to keep memory small on multi-month datasets
        self._option_task_info: dict[tuple[str, str], tuple[str, int]] = {}
        self._skipped_option_by_date: dict[str, list[str]] = defaultdict(list)

        # Lazily scanned tick partitions (`os.scandir` cache): Parquet first, raw `.json.gz` fallback
        self._partitions_scanned = False
        self._parquet_option_partitions: dict[str, dict[str, Path]] = {}
        self._parquet_underlying_partitions: dict[str, dict[str, Path]] = {}
        self._raw_option_files: dict[str, dict[str, Path]] = {}
        self._raw_underlying_files: dict[str, dict[str, Path]] = {}
        self._raw_only_option_files: dict[str, dict[str, Path]] = {}
        self._raw_only_underlying_files: dict[str, dict[str, Path]] = {}
        self._option_partitions: dict[str, dict[str, Path]] = {}
        self._underlying_partitions: dict[str, dict[str, Path]] = {}
        self._parquet_partitions_set: set[tuple[str, str]] = set()
        self._raw_only_partitions_set: set[tuple[str, str]] = set()
        self._tick_partitions_set: set[tuple[str, str]] = set()
        self._unmatched_parquet_set: set[tuple[str, str]] = set()
        self._unmatched_raw_only_count: int = 0
        self._unmatched_partition_count: int = 0

        self._load_metadata()

    @property
    def tick_partitions(self) -> frozenset[tuple[str, str]]:
        self._ensure_partitions_scanned()
        return frozenset(self._tick_partitions_set)

    @property
    def parquet_option_tick_count(self) -> int:
        self._ensure_partitions_scanned()
        return sum(len(v) for v in self._parquet_option_partitions.values())

    @property
    def raw_only_option_tick_count(self) -> int:
        self._ensure_partitions_scanned()
        return sum(len(v) for v in self._raw_only_option_files.values())

    @property
    def total_option_tick_count(self) -> int:
        self._ensure_partitions_scanned()
        return sum(len(v) for v in self._option_partitions.values())

    @property
    def parquet_underlying_tick_count(self) -> int:
        self._ensure_partitions_scanned()
        return sum(len(v) for v in self._parquet_underlying_partitions.values())

    @property
    def raw_only_underlying_tick_count(self) -> int:
        self._ensure_partitions_scanned()
        return sum(len(v) for v in self._raw_only_underlying_files.values())

    @property
    def total_underlying_tick_count(self) -> int:
        self._ensure_partitions_scanned()
        return sum(len(v) for v in self._underlying_partitions.values())

    @property
    def unmatched_parquet_partition_count(self) -> int:
        self._ensure_partitions_scanned()
        return len(self._unmatched_parquet_set)

    @property
    def unmatched_raw_only_file_count(self) -> int:
        self._ensure_partitions_scanned()
        return self._unmatched_raw_only_count

    @property
    def unmatched_tick_partition_count(self) -> int:
        self._ensure_partitions_scanned()
        return self._unmatched_partition_count

    def _load_metadata(self) -> None:
        if self.prefer_db and self._try_load_from_db():
            self.metadata_source = "postgresql"
            return

        snapshot_path = self.config.snapshot_dir / "market_snapshot.json.gz"
        if snapshot_path.is_file():
            self._load_from_snapshot(snapshot_path)
            self.metadata_source = "snapshot"
            return

        logger.warning(
            "No metadata source available (prefer_db=%s, snapshot_path=%s missing).",
            self.prefer_db,
            snapshot_path,
        )
        self.metadata_source = "none"

    def _reset_metadata_containers(self) -> None:
        self.underlyings = {}
        self.contracts = {}
        self.crawl_task_counts = {}
        self._option_task_info = {}
        self._skipped_option_by_date = defaultdict(list)

    def _try_load_from_db(self) -> bool:
        if not HAS_PSYCOPG:
            logger.warning("psycopg is not installed; falling back to snapshot metadata.")
            return False

        try:
            with psycopg.connect(
                self.config.database_url,
                row_factory=dict_row,
                connect_timeout=5,
                options="-c default_transaction_read_only=on -c statement_timeout=30000",
            ) as conn:
                self._reset_metadata_containers()
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT ins_code, ticker, name_fa, sector
                        FROM market_underlyingasset;
                        """
                    )
                    for row in cur.fetchall():
                        ins_code = str(row["ins_code"]).strip()
                        if not ins_code:
                            continue
                        self.underlyings[ins_code] = {
                            "ins_code": ins_code,
                            "ticker": str(row.get("ticker") or ""),
                            "name_fa": str(row.get("name_fa") or ""),
                            "sector": str(row.get("sector") or ""),
                        }

                    cur.execute(
                        """
                        SELECT
                            c.ins_code,
                            c.symbol,
                            u.ins_code AS underlying_ins_code,
                            u.ticker AS underlying_ticker,
                            c.option_type,
                            c.strike_price,
                            c.maturity_jalali,
                            c.maturity_date,
                            c.contract_size,
                            c.is_active
                        FROM market_optioncontract c
                        JOIN market_underlyingasset u ON u.id = c.underlying_id;
                        """
                    )
                    for row in cur.fetchall():
                        ins_code = str(row["ins_code"]).strip()
                        if not ins_code:
                            continue
                        mat_iso, mat_yyyymmdd = _normalize_maturity_dates(row.get("maturity_date"))
                        self.contracts[ins_code] = {
                            "ins_code": ins_code,
                            "symbol": str(row.get("symbol") or ""),
                            "underlying_ins_code": str(row.get("underlying_ins_code") or ""),
                            "underlying_ticker": str(row.get("underlying_ticker") or ""),
                            "option_type": str(row.get("option_type") or ""),
                            "strike_price": float(row.get("strike_price") or 0.0),
                            "maturity_jalali": str(row.get("maturity_jalali") or ""),
                            "maturity_date": mat_iso,
                            "maturity_date_yyyymmdd": mat_yyyymmdd,
                            "contract_size": int(row.get("contract_size") or 1000),
                            "is_active": bool(row.get("is_active", True)),
                        }

                    cur.execute(
                        """
                        SELECT instrument_kind, status, COUNT(*) AS cnt
                        FROM market_crawltask
                        GROUP BY instrument_kind, status;
                        """
                    )
                    counts_by_kind: dict[str, dict[str, int]] = defaultdict(dict)
                    for row in cur.fetchall():
                        kind = str(row.get("instrument_kind") or "UNKNOWN")
                        status = str(row.get("status") or "UNKNOWN")
                        counts_by_kind[kind][status] = int(row.get("cnt") or 0)
                    self.crawl_task_counts = {k: dict(sorted(v.items())) for k, v in sorted(counts_by_kind.items())}

                    cur.execute(
                        """
                        SELECT ins_code, trade_date, status, expected_trades
                        FROM market_crawltask
                        WHERE instrument_kind = 'OPTION';
                        """
                    )
                    for row in cur.fetchall():
                        ins_code = str(row["ins_code"]).strip()
                        trade_date = str(row["trade_date"]).strip()
                        status = str(row.get("status") or "")
                        expected = int(row.get("expected_trades") or 0)
                        if not ins_code or len(trade_date) != 8:
                            continue
                        self._option_task_info[(ins_code, trade_date)] = (status, expected)
                        if status == "SKIPPED_NO_TRADES":
                            self._skipped_option_by_date[trade_date].append(ins_code)

            if not self.contracts:
                logger.warning("PostgreSQL connected but returned 0 option contracts.")
            return True
        except Exception as exc:  # noqa: BLE001 — fallback cleanly on any DB connectivity/schema error
            if psycopg is not None and not isinstance(exc, (OSError, psycopg.Error)):
                raise
            logger.warning(
                "PostgreSQL metadata load failed (%s); falling back to snapshot.", exc
            )
            self._reset_metadata_containers()
            return False

    def _load_from_snapshot(self, snapshot_path: Path) -> None:
        self._reset_metadata_containers()
        with gzip.open(snapshot_path, "rt", encoding="utf-8") as stream:
            payload = json.load(stream)

        for row in payload.get("underlyings") or []:
            ins_code = str(row.get("ins_code") or "").strip()
            if not ins_code:
                continue
            self.underlyings[ins_code] = {
                "ins_code": ins_code,
                "ticker": str(row.get("ticker") or ""),
                "name_fa": str(row.get("name_fa") or ""),
                "sector": str(row.get("sector") or ""),
            }

        for row in payload.get("contracts") or []:
            ins_code = str(row.get("ins_code") or "").strip()
            if not ins_code:
                continue
            u_code = str(row.get("underlying_ins_code") or "").strip()
            u_ticker = str(
                row.get("underlying_ticker")
                or self.underlyings.get(u_code, {}).get("ticker")
                or ""
            )
            mat_iso, mat_yyyymmdd = _normalize_maturity_dates(row.get("maturity_date"))
            self.contracts[ins_code] = {
                "ins_code": ins_code,
                "symbol": str(row.get("symbol") or ""),
                "underlying_ins_code": u_code,
                "underlying_ticker": u_ticker,
                "option_type": str(row.get("option_type") or ""),
                "strike_price": float(row.get("strike_price") or 0.0),
                "maturity_jalali": str(row.get("maturity_jalali") or ""),
                "maturity_date": mat_iso,
                "maturity_date_yyyymmdd": mat_yyyymmdd,
                "contract_size": int(row.get("contract_size") or 1000),
                "is_active": bool(row.get("is_active", True)),
            }

        counts_counter: dict[str, Counter[str]] = defaultdict(Counter)
        for row in payload.get("crawl_tasks") or []:
            kind = str(row.get("instrument_kind") or "UNKNOWN")
            status = str(row.get("status") or "UNKNOWN")
            counts_counter[kind][status] += 1
            if kind != "OPTION":
                continue
            ins_code = str(row.get("ins_code") or "").strip()
            trade_date = str(row.get("trade_date") or "").strip()
            expected = int(row.get("expected_trades") or 0)
            if not ins_code or len(trade_date) != 8:
                continue
            self._option_task_info[(ins_code, trade_date)] = (status, expected)
            if status == "SKIPPED_NO_TRADES":
                self._skipped_option_by_date[trade_date].append(ins_code)

        self.crawl_task_counts = {
            kind: dict(sorted(counter.items())) for kind, counter in sorted(counts_counter.items())
        }

    def _ensure_partitions_scanned(self) -> None:
        if self._partitions_scanned:
            return

        self._parquet_option_partitions = {}
        self._parquet_underlying_partitions = {}
        self._raw_option_files = {}
        self._raw_underlying_files = {}
        self._raw_only_option_files = {}
        self._raw_only_underlying_files = {}
        self._option_partitions = {}
        self._underlying_partitions = {}
        self._parquet_partitions_set = set()
        self._raw_only_partitions_set = set()
        self._tick_partitions_set = set()
        self._unmatched_parquet_set = set()
        self._unmatched_raw_only_count = 0
        self._unmatched_partition_count = 0

        # 1. Scan materialized Apache Parquet partitions first (preferred source)
        ticks_root = self.config.parquet_data_dir / "ticks"
        if ticks_root.is_dir():
            with os.scandir(ticks_root) as inst_entries:
                for inst_entry in inst_entries:
                    if not inst_entry.is_dir() or not inst_entry.name.startswith("ins_code="):
                        continue
                    ins_code = inst_entry.name.split("=", 1)[1].strip()
                    if not ins_code or not ins_code.isdigit():
                        continue

                    if ins_code in self.contracts:
                        pq_bucket: Optional[dict[str, dict[str, Path]]] = self._parquet_option_partitions
                        union_bucket: Optional[dict[str, dict[str, Path]]] = self._option_partitions
                    elif ins_code in self.underlyings:
                        pq_bucket = self._parquet_underlying_partitions
                        union_bucket = self._underlying_partitions
                    else:
                        pq_bucket = None
                        union_bucket = None

                    with os.scandir(inst_entry.path) as date_entries:
                        for date_entry in date_entries:
                            if not date_entry.is_dir() or not date_entry.name.startswith("trade_date="):
                                continue
                            trade_date = date_entry.name.split("=", 1)[1].strip()
                            if len(trade_date) != 8 or not trade_date.isdigit():
                                continue
                            part_file = os.path.join(date_entry.path, "part-0.parquet")
                            if not os.path.isfile(part_file):
                                continue
                            key = (ins_code, trade_date)
                            if pq_bucket is None or union_bucket is None:
                                self._unmatched_parquet_set.add(key)
                            else:
                                path = Path(part_file)
                                pq_bucket.setdefault(ins_code, {})[trade_date] = path
                                union_bucket.setdefault(ins_code, {})[trade_date] = path
                                self._parquet_partitions_set.add(key)
                                self._tick_partitions_set.add(key)

        # 2. Scan raw intraday GetTradeHistory archives (`<ins_code>/<YYYYMMDD>.json.gz`)
        raw_root = self.config.raw_data_dir
        if raw_root.is_dir():
            with os.scandir(raw_root) as inst_entries:
                for inst_entry in inst_entries:
                    if not inst_entry.is_dir() or not inst_entry.name.isdigit():
                        continue
                    ins_code = inst_entry.name

                    if ins_code in self.contracts:
                        raw_bucket: Optional[dict[str, dict[str, Path]]] = self._raw_option_files
                        raw_only_bucket: Optional[dict[str, dict[str, Path]]] = self._raw_only_option_files
                        union_bucket = self._option_partitions
                    elif ins_code in self.underlyings:
                        raw_bucket = self._raw_underlying_files
                        raw_only_bucket = self._raw_only_underlying_files
                        union_bucket = self._underlying_partitions
                    else:
                        raw_bucket = None
                        raw_only_bucket = None
                        union_bucket = None

                    with os.scandir(inst_entry.path) as file_entries:
                        for file_entry in file_entries:
                            if not file_entry.is_file():
                                continue
                            trade_date = _parse_raw_tick_date(file_entry.name)
                            if trade_date is None:
                                continue
                            key = (ins_code, trade_date)
                            if raw_bucket is None or raw_only_bucket is None or union_bucket is None:
                                if key not in self._unmatched_parquet_set:
                                    self._unmatched_raw_only_count += 1
                                continue

                            path = Path(file_entry.path)
                            raw_bucket.setdefault(ins_code, {})[trade_date] = path
                            if key not in self._parquet_partitions_set:
                                raw_only_bucket.setdefault(ins_code, {})[trade_date] = path
                                union_bucket.setdefault(ins_code, {})[trade_date] = path
                                self._raw_only_partitions_set.add(key)
                                self._tick_partitions_set.add(key)

        self._unmatched_partition_count = len(self._unmatched_parquet_set) + self._unmatched_raw_only_count
        self._partitions_scanned = True

    def get_option_tick_partitions(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> list[tuple[str, str, Path]]:
        """Return sorted `(ins_code, trade_date, path)` tuples for option tick partitions."""
        self._ensure_partitions_scanned()
        s_date = _normalize_trade_date(start_date)
        e_date = _normalize_trade_date(end_date)
        rows: list[tuple[str, str, Path]] = []
        for ins_code, by_date in self._option_partitions.items():
            for trade_date, path in by_date.items():
                if _in_date_range(trade_date, s_date, e_date):
                    rows.append((ins_code, trade_date, path))
        rows.sort(key=lambda item: (item[1], item[0]))
        return rows

    def get_underlying_tick_partitions(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> list[tuple[str, str, Path]]:
        """Return sorted `(ins_code, trade_date, path)` tuples for underlying tick partitions."""
        self._ensure_partitions_scanned()
        s_date = _normalize_trade_date(start_date)
        e_date = _normalize_trade_date(end_date)
        rows: list[tuple[str, str, Path]] = []
        for ins_code, by_date in self._underlying_partitions.items():
            for trade_date, path in by_date.items():
                if _in_date_range(trade_date, s_date, e_date):
                    rows.append((ins_code, trade_date, path))
        rows.sort(key=lambda item: (item[1], item[0]))
        return rows

    def get_available_option_dates(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> list[str]:
        """Return sorted unique `YYYYMMDD` trading dates with option tick partitions."""
        self._ensure_partitions_scanned()
        s_date = _normalize_trade_date(start_date)
        e_date = _normalize_trade_date(end_date)
        dates: set[str] = set()
        for by_date in self._option_partitions.values():
            for trade_date in by_date:
                if _in_date_range(trade_date, s_date, e_date):
                    dates.add(trade_date)
        return sorted(dates)

    def _resolve_tick_source(self, ins_code: str, trade_date: str) -> tuple[str, Optional[Path]]:
        self._ensure_partitions_scanned()
        ins_code_str = str(ins_code).strip()
        trade_date_str = _normalize_trade_date(trade_date)
        if not trade_date_str or not ins_code_str.isdigit():
            return "none", None

        # Prefer Parquet first
        path = self._parquet_option_partitions.get(ins_code_str, {}).get(trade_date_str)
        if path is not None:
            return "parquet", path
        path = self._parquet_underlying_partitions.get(ins_code_str, {}).get(trade_date_str)
        if path is not None:
            return "parquet", path
        pq_candidate = (
            self.config.parquet_data_dir
            / "ticks"
            / f"ins_code={ins_code_str}"
            / f"trade_date={trade_date_str}"
            / "part-0.parquet"
        )
        if pq_candidate.is_file():
            return "parquet", pq_candidate

        # Fallback to raw intraday `.json.gz`
        path = self._raw_option_files.get(ins_code_str, {}).get(trade_date_str)
        if path is not None:
            return "raw", path
        path = self._raw_underlying_files.get(ins_code_str, {}).get(trade_date_str)
        if path is not None:
            return "raw", path
        raw_candidate = self.config.raw_data_dir / ins_code_str / f"{trade_date_str}.json.gz"
        if raw_candidate.is_file():
            return "raw", raw_candidate

        return "none", None

    def get_tick_source(self, ins_code: str, trade_date: str) -> str:
        """Return `'parquet'`, `'raw'`, or `'none'` for `(ins_code, trade_date)`."""
        source, _ = self._resolve_tick_source(ins_code, trade_date)
        return source

    def has_ticks(self, ins_code: str, trade_date: str) -> bool:
        """Return True if tick data exists in Parquet or raw `.json.gz` for `(ins_code, trade_date)`."""
        source, _ = self._resolve_tick_source(ins_code, trade_date)
        return source != "none"

    def load_clean_ticks(self, ins_code: str, trade_date: str) -> pd.DataFrame:
        """
        Load clean chronologically sorted ticks for `(ins_code, trade_date)`:
          1. If a Parquet partition exists, read via `etl.parquet_store._read_partition_file`.
          2. Otherwise, if `raw/<ins_code>/<YYYYMMDD>.json.gz` exists, clean directly via
             `etl.cleaner.clean_raw_tick_file`.
          3. Otherwise, return an empty DataFrame.
        """
        ins_code_str = str(ins_code).strip()
        trade_date_str = _normalize_trade_date(trade_date)
        if not trade_date_str:
            return pd.DataFrame()

        source, path = self._resolve_tick_source(ins_code_str, trade_date_str)
        if source == "none" or path is None:
            return pd.DataFrame()

        if source == "parquet":
            df = _read_partition_file(path)
            if df.empty:
                return df.copy()
            mask = pd.Series(True, index=df.index)
            if "canceled" in df.columns:
                mask &= pd.to_numeric(df["canceled"], errors="coerce").fillna(0) == 0
            if "i_anu_tran" in df.columns:
                mask &= pd.to_numeric(df["i_anu_tran"], errors="coerce").fillna(0) == 0
            cleaned = df.loc[mask].copy()
        else:
            if ins_code_str in self.contracts:
                meta = self.contracts[ins_code_str]
                symbol = meta["symbol"]
                instrument_kind = "OPTION"
                underlying_ticker = meta["underlying_ticker"]
                contract_size = meta["contract_size"]
            elif ins_code_str in self.underlyings:
                meta = self.underlyings[ins_code_str]
                symbol = meta["ticker"]
                instrument_kind = "UNDERLYING"
                underlying_ticker = meta["ticker"]
                contract_size = 1
            else:
                symbol = ""
                instrument_kind = "OPTION"
                underlying_ticker = ""
                contract_size = 1

            cleaned, _stats = clean_raw_tick_file(
                gz_path=path,
                ins_code=ins_code_str,
                trade_date=trade_date_str,
                symbol=symbol,
                instrument_kind=instrument_kind,
                underlying_ticker=underlying_ticker,
                contract_size=contract_size,
            )

        if cleaned.empty:
            return cleaned.reset_index(drop=True)

        if "ts_utc" in cleaned.columns:
            cleaned = cleaned.copy()
            cleaned["ts_utc"] = pd.to_datetime(cleaned["ts_utc"], utc=True, errors="coerce")
            cleaned = cleaned.dropna(subset=["ts_utc"])
            sort_cols = ["ts_utc", "n_tran"] if "n_tran" in cleaned.columns else ["ts_utc"]
            cleaned = cleaned.sort_values(sort_cols, ascending=True, kind="mergesort")

        return cleaned.reset_index(drop=True)

    def _build_entry(
        self,
        meta: dict[str, Any],
        trade_date: str,
        has_tick_file: bool,
        task_status: str,
        expected_trades: int,
        is_zero_trade_day: bool,
        tick_source: str = "none",
    ) -> ContractDayEntry:
        return ContractDayEntry(
            ins_code=meta["ins_code"],
            symbol=meta["symbol"],
            underlying_ins_code=meta["underlying_ins_code"],
            underlying_ticker=meta["underlying_ticker"],
            option_type=meta["option_type"],
            strike_price=meta["strike_price"],
            maturity_jalali=meta["maturity_jalali"],
            maturity_date=meta["maturity_date"],
            contract_size=meta["contract_size"],
            trade_date=trade_date,
            has_tick_file=has_tick_file,
            task_status=task_status,
            expected_trades=expected_trades,
            is_zero_trade_day=is_zero_trade_day,
            tick_source=tick_source,
        )

    def get_active_contract_days(
        self,
        trade_dates: Optional[Iterable[str]] = None,
        include_zero_trade: bool = True,
    ) -> list[ContractDayEntry]:
        """
        Return the active option contract-day universe for `trade_dates` (defaulting to
        all available option tick dates across Parquet and raw archives). Includes both
        traded contract-days (`parquet` first, `raw` fallback) and active zero-trade
        contract-days (`status == 'SKIPPED_NO_TRADES'` and `maturity_date >= trade_date`)
        to prevent selection bias.
        """
        self._ensure_partitions_scanned()
        if trade_dates is None:
            target_dates = self.get_available_option_dates()
        else:
            target_dates = sorted(
                {
                    normalized
                    for raw in trade_dates
                    if (normalized := _normalize_trade_date(raw)) is not None
                }
            )

        if not target_dates:
            return []

        target_date_set = set(target_dates)
        entries: list[ContractDayEntry] = []
        seen_keys: set[tuple[str, str]] = set()

        for ins_code, by_date in self._option_partitions.items():
            meta = self.contracts.get(ins_code)
            if meta is None:
                continue
            pq_dates = self._parquet_option_partitions.get(ins_code, {})
            for trade_date in by_date:
                if trade_date not in target_date_set:
                    continue
                key = (ins_code, trade_date)
                seen_keys.add(key)
                task_status, expected_trades = self._option_task_info.get(key, ("", 0))
                tick_source = "parquet" if trade_date in pq_dates else "raw"
                entries.append(
                    self._build_entry(
                        meta=meta,
                        trade_date=trade_date,
                        has_tick_file=True,
                        task_status=task_status,
                        expected_trades=expected_trades,
                        is_zero_trade_day=False,
                        tick_source=tick_source,
                    )
                )

        if include_zero_trade:
            for trade_date in target_dates:
                for ins_code in self._skipped_option_by_date.get(trade_date, ()):
                    key = (ins_code, trade_date)
                    if key in seen_keys:
                        continue
                    meta = self.contracts.get(ins_code)
                    if meta is None:
                        continue
                    mat_yyyymmdd = meta.get("maturity_date_yyyymmdd") or ""
                    if not mat_yyyymmdd or mat_yyyymmdd < trade_date:
                        continue
                    seen_keys.add(key)
                    entries.append(
                        self._build_entry(
                            meta=meta,
                            trade_date=trade_date,
                            has_tick_file=False,
                            task_status="SKIPPED_NO_TRADES",
                            expected_trades=0,
                            is_zero_trade_day=True,
                            tick_source="none",
                        )
                    )

        entries.sort(key=lambda entry: (entry.trade_date, entry.ins_code))
        return entries
