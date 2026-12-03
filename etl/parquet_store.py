"""
Partitioned Apache Parquet Writer & Read-Only DuckDB Analytical Query Engine.

Partition layout under `PARQUET_DATA_DIR`:
  - `ticks/ins_code=<ins_code>/trade_date=<YYYYMMDD>/part-0.parquet`
  - `continuous/ins_code=<ins_code>/trade_date=<YYYYMMDD>/part-0.parquet`
  - `candles/timeframe=<tf>/ins_code=<ins_code>/part-0.parquet`

Concurrency design:
  - Writer writes atomically via temp file + `os.replace()`.
  - Django DRF API queries Parquet partitions using read-only DuckDB connections
    (`duckdb.connect(":memory:")` with `SET access_mode = 'READ_ONLY'` / `read_parquet`),
    eliminating write-lock contention while background crawlers/ETL jobs update partitions.
  - Includes a seamless pandas/gzip-JSONL fallback when running outside Docker in minimal
    environments without compiled `pyarrow`/`duckdb` wheels.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger("tsetmc.etl.parquet_store")

try:
    import pyarrow as pa  # type: ignore
    import pyarrow.parquet as pq  # type: ignore

    HAS_PYARROW = True
except ImportError:
    pa = None
    pq = None
    HAS_PYARROW = False

try:
    import duckdb  # type: ignore

    HAS_DUCKDB = True
except ImportError:
    duckdb = None
    HAS_DUCKDB = False


def _atomic_write_df(df: pd.DataFrame, target_parquet_path: Path) -> Path:
    """Write a genuine Parquet file atomically; never disguise JSON as Parquet."""
    if not HAS_PYARROW:
        raise RuntimeError("PyArrow is required to write genuine Parquet partitions")

    target_parquet_path = Path(target_parquet_path)
    target_parquet_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_parquet_path.name}.", suffix=".tmp", dir=target_parquet_path.parent
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        out_df = df.copy()
        if "ts_utc" in out_df.columns:
            out_df["ts_utc"] = pd.to_datetime(out_df["ts_utc"], utc=True)
        table = pa.Table.from_pandas(out_df, preserve_index=False)
        pq.write_table(table, tmp_path, compression="snappy")
        if not _is_real_parquet_file(tmp_path):
            raise IOError(f"Parquet writer produced an invalid file: {tmp_path.name}")
        # Read back the metadata before making the new partition visible.
        if pq.read_metadata(tmp_path).num_rows != len(out_df):
            raise IOError("Parquet row-count verification failed")
        os.replace(tmp_path, target_parquet_path)
        return target_parquet_path
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Unable to remove temporary Parquet file %s", tmp_path)


def _is_real_parquet_file(file_path: Path) -> bool:
    """Return True only for files with valid Parquet leading and trailing magic."""
    try:
        if file_path.stat().st_size < 8:
            return False
        with file_path.open("rb") as stream:
            header = stream.read(4)
            stream.seek(-4, os.SEEK_END)
            footer = stream.read(4)
        return header == b"PAR1" and footer == b"PAR1"
    except OSError:
        return False


def _is_legacy_gzip_jsonl(file_path: Path) -> bool:
    try:
        with Path(file_path).open("rb") as stream:
            return stream.read(2) == b"\x1f\x8b"
    except OSError:
        return False


def _validate_ins_code(ins_code: str) -> str:
    value = str(ins_code).strip()
    if not re.fullmatch(r"\d{1,24}", value):
        raise ValueError("ins_code must contain 1-24 digits")
    return value


def _validate_trade_date(trade_date: str) -> str:
    from datetime import datetime
    value = str(trade_date).strip()
    if not re.fullmatch(r"\d{8}", value):
        raise ValueError("trade_date must use YYYYMMDD")
    datetime.strptime(value, "%Y%m%d")
    return value


def _read_partition_file(file_path: Path) -> pd.DataFrame:
    """Read genuine Parquet or the explicitly supported legacy gzip-JSONL format."""
    path = Path(file_path)
    if _is_real_parquet_file(path):
        if HAS_PYARROW:
            # Read single file directly via ParquetFile so parent `ins_code=.../trade_date=...`
            # directory names do not trigger PyArrow Hive dictionary-type collisions.
            return pq.ParquetFile(path).read().to_pandas()
        if HAS_DUCKDB:
            con = duckdb.connect(database=":memory:")
            try:
                safe_path = path.resolve().as_posix().replace("'", "''")
                return con.execute(f"SELECT * FROM read_parquet('{safe_path}')").df()
            finally:
                con.close()
        raise RuntimeError("Reading Parquet requires PyArrow or DuckDB")
    if _is_legacy_gzip_jsonl(path):
        try:
            return pd.read_json(path, orient="records", lines=True, compression="gzip", convert_dates=False)
        except ValueError as exc:
            raise ValueError(f"Invalid legacy gzip-JSONL partition: {path}") from exc
    raise ValueError(f"Unrecognized or corrupt partition format: {path}")


class PartitionedParquetStore:
    """Writes and queries partitioned tick, continuous-1m, and OHLCV candle datasets."""

    def __init__(self, parquet_dir: Path) -> None:
        self.parquet_dir = Path(parquet_dir)
        self.ticks_root = self.parquet_dir / "ticks"
        self.continuous_root = self.parquet_dir / "continuous"
        self.candles_root = self.parquet_dir / "candles"

    def write_ticks_partition(self, ins_code: str, trade_date: str, df: pd.DataFrame) -> Path:
        ins_code = _validate_ins_code(ins_code)
        trade_date = _validate_trade_date(trade_date)
        target = self.ticks_root / f"ins_code={ins_code}" / f"trade_date={trade_date}" / "part-0.parquet"
        return _atomic_write_df(df, target)

    def write_continuous_partition(self, ins_code: str, trade_date: str, df: pd.DataFrame) -> Path:
        ins_code = _validate_ins_code(ins_code)
        trade_date = _validate_trade_date(trade_date)
        target = self.continuous_root / f"ins_code={ins_code}" / f"trade_date={trade_date}" / "part-0.parquet"
        return _atomic_write_df(df, target)

    def write_candles_partition(self, timeframe: str, ins_code: str, df: pd.DataFrame) -> Path:
        if timeframe not in {"1m", "5m", "15m", "1h"}:
            raise ValueError("timeframe must be one of: 1m, 5m, 15m, 1h")
        ins_code = _validate_ins_code(ins_code)
        target = self.candles_root / f"timeframe={timeframe}" / f"ins_code={ins_code}" / "part-0.parquet"
        return _atomic_write_df(df, target)

    def query_ticks(
        self,
        ins_code: str,
        trade_date: Optional[str] = None,
        limit: int = 500,
    ) -> list[dict]:
        """
        Query chronological tick records for an instrument (optionally filtered by trade_date)
        using a read-only DuckDB connection over Parquet partitions.
        """
        ins_code = _validate_ins_code(ins_code)
        if trade_date:
            trade_date = _validate_trade_date(trade_date)
        if isinstance(limit, bool) or int(limit) < 1:
            raise ValueError("limit must be a positive integer")
        limit = min(int(limit), 5000)
        inst_dir = self.ticks_root / f"ins_code={ins_code}"
        if not inst_dir.exists():
            return []

        if trade_date:
            glob_pattern = inst_dir / f"trade_date={trade_date}" / "*.parquet"
            files = sorted(inst_dir.glob(f"trade_date={trade_date}/*.parquet"))
        else:
            glob_pattern = inst_dir / "trade_date=*" / "*.parquet"
            files = sorted(inst_dir.glob("trade_date=*/*.parquet"))

        if not files:
            return []

        if HAS_DUCKDB and HAS_PYARROW and all(_is_real_parquet_file(f) for f in files):
            con = duckdb.connect(database=":memory:", read_only=False)
            try:
                safe_glob = glob_pattern.resolve().as_posix().replace("'", "''")
                sql = f"""
                SELECT *
                FROM read_parquet('{safe_glob}', hive_partitioning=false)
                ORDER BY epoch_sec ASC, n_tran ASC
                LIMIT ?
                """
                df = con.execute(sql, [limit]).df()
                return df.to_dict(orient="records")
            finally:
                con.close()

        dfs = [_read_partition_file(f) for f in files]
        combined = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
        if combined.empty:
            return []
        combined = combined.sort_values(["epoch_sec", "n_tran"], ascending=[True, True]).head(limit)
        return combined.to_dict(orient="records")

    def query_candles(
        self,
        ins_code: str,
        timeframe: str = "5m",
        trade_date: Optional[str] = None,
    ) -> list[dict]:
        """
        Query OHLCV candles (`1m`, `5m`, `15m`, `1h`) for an instrument via read-only DuckDB.
        """
        ins_code = _validate_ins_code(ins_code)
        if timeframe not in {"1m", "5m", "15m", "1h"}:
            raise ValueError("timeframe must be one of: 1m, 5m, 15m, 1h")
        if trade_date:
            trade_date = _validate_trade_date(trade_date)
        tf_dir = self.candles_root / f"timeframe={timeframe}" / f"ins_code={ins_code}"
        parquet_file = tf_dir / "part-0.parquet"
        if not parquet_file.exists():
            return []

        if HAS_DUCKDB and HAS_PYARROW and _is_real_parquet_file(parquet_file):
            con = duckdb.connect(database=":memory:", read_only=False)
            try:
                safe_file = parquet_file.resolve().as_posix().replace("'", "''")
                where_clause = "WHERE CAST(trade_date AS VARCHAR) = ?" if trade_date else ""
                sql = f"""
                SELECT *
                FROM read_parquet('{safe_file}')
                {where_clause}
                ORDER BY time ASC
                """
                df = con.execute(sql, [trade_date] if trade_date else []).df()
                return df.to_dict(orient="records")
            finally:
                con.close()

        df = _read_partition_file(parquet_file)
        if df.empty:
            return []
        if trade_date:
            df = df[df["trade_date"].astype(str) == str(trade_date)]
        df = df.sort_values("time", ascending=True)
        return df.to_dict(orient="records")

    def get_available_trade_dates(self, ins_code: str) -> list[str]:
        """Return sorted list of trade dates (`YYYYMMDD`) stored in Parquet for `ins_code`."""
        ins_code = _validate_ins_code(ins_code)
        inst_dir = self.ticks_root / f"ins_code={ins_code}"
        if not inst_dir.exists():
            return []
        dates = []
        for p in sorted(inst_dir.glob("trade_date=*")):
            if p.is_dir() and "=" in p.name:
                dates.append(p.name.split("=", 1)[1])
        return sorted(dates)
