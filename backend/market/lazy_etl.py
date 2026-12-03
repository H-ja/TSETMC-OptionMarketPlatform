"""Thread-safe on-demand lazy ETL for single option contracts."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Optional

from django.conf import settings
import pandas as pd

from crawler.storage import get_file_fingerprint
from etl.asof_join import align_option_ticks_with_underlying
from etl.cleaner import clean_raw_tick_file
from etl.config import EtlConfig
from etl.continuous import build_continuous_1m_series, resample_ohlcv_candles
from etl.parquet_store import PartitionedParquetStore, _is_real_parquet_file, _read_partition_file
from etl.pipeline import _candles_exist_for_all_timeframes
from market.models import OptionContract

logger = logging.getLogger("tsetmc.backend.lazy_etl")

_LOCKS_GUARD = threading.Lock()
_CONTRACT_LOCKS: dict[str, threading.Lock] = {}


def _get_contract_lock(ins_code: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _CONTRACT_LOCKS.get(ins_code)
        if lock is None:
            lock = threading.Lock()
            _CONTRACT_LOCKS[ins_code] = lock
        return lock


def _make_etl_config() -> EtlConfig:
    cfg = EtlConfig(
        data_root=Path(getattr(settings, "DATA_ROOT", "/app/data")),
        raw_data_dir=Path(getattr(settings, "RAW_DATA_DIR", "/app/data/raw")),
        parquet_data_dir=Path(getattr(settings, "PARQUET_DATA_DIR", "/app/data/parquet")),
        fixtures_dir=Path(getattr(settings, "FIXTURES_DIR", "/app/data/fixtures")),
        quality_reports_dir=Path(getattr(settings, "QUALITY_REPORTS_DIR", "/app/data/quality")),
    )
    cfg.ensure_directories()
    return cfg


def ensure_contract_parquet(
    contract: OptionContract,
    trade_date: Optional[str] = None,
    max_recent_days: int = 7,
) -> bool:
    """
    Build missing Parquet ticks/continuous/candles on-demand from `data/raw/` for `contract`.

    Processes either the explicitly requested `trade_date` (plus missing recent context days
    up to `max_recent_days`) or the contract's most recent `max_recent_days` raw trade days.
    Returns True if any new Parquet partition was written.
    """
    c_ins = str(contract.ins_code)
    lock = _get_contract_lock(c_ins)
    with lock:
        cfg = _make_etl_config()
        c_dir = cfg.raw_data_dir / c_ins
        if not c_dir.is_dir():
            return False

        store = PartitionedParquetStore(cfg.parquet_data_dir)
        all_raw_days = sorted(
            p
            for p in c_dir.glob("20*.json.gz")
            if p.stem.replace(".json", "").isdigit()
            and (not cfg.min_trade_date or p.name.split(".")[0] >= cfg.min_trade_date)
        )
        if not all_raw_days:
            return False

        recent_cap = max(1, int(max_recent_days))
        selected_paths: list[Path] = list(all_raw_days[-recent_cap:])
        if trade_date:
            exact_path = c_dir / f"{trade_date}.json.gz"
            if exact_path.is_file() and exact_path not in selected_paths:
                selected_paths = sorted([exact_path, *selected_paths])

        missing_paths: list[Path] = []
        for gz_path in selected_paths:
            td = gz_path.name.split(".")[0]
            tick_p = store.ticks_root / f"ins_code={c_ins}" / f"trade_date={td}" / "part-0.parquet"
            cont_p = store.continuous_root / f"ins_code={c_ins}" / f"trade_date={td}" / "part-0.parquet"
            if not (_is_real_parquet_file(tick_p) and _is_real_parquet_file(cont_p)):
                missing_paths.append(gz_path)

        candles_ok = _candles_exist_for_all_timeframes(store, c_ins, cfg.candle_timeframes)
        if not missing_paths and candles_ok:
            return False

        u_ins = str(contract.underlying.ins_code)
        u_ticker = str(contract.underlying.ticker)
        fallback_spot = float(contract.underlying.last_price or 0.0)
        prev_opt_close = float(contract.prev_close or 0.0)
        wrote_any = False

        for gz_path in missing_paths:
            td = gz_path.name.split(".")[0]
            try:
                # Touch fingerprint check to avoid reading truncated/corrupt files silently
                get_file_fingerprint(gz_path)
                raw_ticks_df, _ = clean_raw_tick_file(
                    gz_path=gz_path,
                    ins_code=c_ins,
                    trade_date=td,
                    symbol=contract.symbol,
                    instrument_kind="OPTION",
                    underlying_ticker=u_ticker,
                    contract_size=int(contract.contract_size or 1000),
                )
            except Exception as exc:
                logger.warning("Lazy ETL skipping unreadable raw file %s: %s", gz_path, exc)
                continue

            u_ticks = None
            u_ticks_p = store.ticks_root / f"ins_code={u_ins}" / f"trade_date={td}" / "part-0.parquet"
            if u_ticks_p.is_file():
                try:
                    u_ticks = _read_partition_file(u_ticks_p)
                except Exception:
                    u_ticks = None

            enriched_ticks_df = align_option_ticks_with_underlying(
                option_ticks=raw_ticks_df,
                underlying_ticks=u_ticks,
                option_type=str(contract.option_type),
                strike_price=float(contract.strike_price),
                fallback_spot=fallback_spot,
            )
            store.write_ticks_partition(c_ins, td, enriched_ticks_df)

            u_1m = None
            u_cont_p = store.continuous_root / f"ins_code={u_ins}" / f"trade_date={td}" / "part-0.parquet"
            if u_cont_p.is_file():
                try:
                    u_1m = _read_partition_file(u_cont_p)
                except Exception:
                    u_1m = None

            cont_1m = build_continuous_1m_series(
                ticks_df=enriched_ticks_df,
                ins_code=c_ins,
                trade_date=td,
                symbol=contract.symbol,
                prev_close=prev_opt_close,
                underlying_1m_df=u_1m,
                config=cfg,
            )
            store.write_continuous_partition(c_ins, td, cont_1m)
            if not cont_1m.empty and pd.notna(cont_1m["close"].iloc[-1]):
                prev_opt_close = float(cont_1m["close"].iloc[-1])
            wrote_any = True

        if wrote_any or not candles_ok:
            cont_files = sorted((store.continuous_root / f"ins_code={c_ins}").glob("trade_date=*/*.parquet"))
            if cont_files:
                non_empty_frames = [f for f in (_read_partition_file(p) for p in cont_files) if not f.empty]
                if non_empty_frames:
                    full_1m = pd.concat(non_empty_frames, ignore_index=True)
                    for tf in cfg.candle_timeframes:
                        candles_df = resample_ohlcv_candles(full_1m, timeframe=tf)
                        store.write_candles_partition(tf, c_ins, candles_df)
                    wrote_any = True

        if wrote_any:
            try:
                from market.duckdb_service import clear_replay_dates_cache
                clear_replay_dates_cache()
            except Exception:
                pass
            logger.info("Lazy ETL generated Parquet for %s (%s new days)", contract.symbol, len(missing_paths))

        return wrote_any
