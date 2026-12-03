from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import OrderedDict
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from crawler.jalali import tehran_today
from crawler.storage import get_file_fingerprint, load_raw_gz
from etl.asof_join import align_option_ticks_with_underlying
from etl.cleaner import clean_raw_tick_file
from etl.config import EtlConfig, get_etl_config
from etl.continuous import build_continuous_1m_series, resample_ohlcv_candles
from etl.parquet_store import PartitionedParquetStore, _read_partition_file
from etl.quality import (
    InstrumentDayQuality,
    build_and_save_quality_report,
    evaluate_instrument_day_quality,
    load_daily_expected_counts,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tsetmc.etl.pipeline")


@dataclass
class EtlRunSummary:
    underlyings_processed: int
    contracts_processed: int
    tick_partitions_written: int
    tick_partitions_skipped_cached: int
    candle_partitions_written: int
    total_clean_ticks: int
    overall_match_pct: float
    meets_acceptance_criteria: bool
    quality_report_path: str


def _load_etl_state(parquet_dir: Path) -> dict[str, Any]:
    state_path = Path(parquet_dir) / ".etl_state.json"
    if not state_path.exists():
        return {"partitions": {}, "quality": {}}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("partitions", {})
            data.setdefault("quality", {})
            return data
    except Exception:
        pass
    return {"partitions": {}, "quality": {}}


def _save_etl_state(parquet_dir: Path, state: dict[str, Any]) -> None:
    state_path = Path(parquet_dir) / ".etl_state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.parent / ".etl_state.json.tmp"
    # Use compact JSON once state grows large to keep periodic checkpoints fast.
    use_indent = 2 if len(state.get("partitions", {})) < 1000 else None
    tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=use_indent), encoding="utf-8")
    tmp_path.replace(state_path)


def _load_instrument_metadata(cfg: EtlConfig) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    u_by_code: dict[str, dict[str, Any]] = {}
    c_by_code: dict[str, dict[str, Any]] = {}

    manifest_path = cfg.fixtures_dir / "seed_manifest.json"
    if manifest_path.exists():
        try:
            bundle = json.loads(manifest_path.read_text(encoding="utf-8"))
            for u in bundle.get("underlyings", []):
                u_by_code[str(u["ins_code"])] = dict(u)
            for c in bundle.get("contracts", []):
                c_by_code[str(c["ins_code"])] = dict(c)
        except Exception as exc:
            logger.warning("Failed reading seed_manifest.json: %s", exc)

    use_django_sqlite = False
    try:
        import django
        if django.apps.apps.ready:
            from django.conf import settings as dj_settings
            db_engine = dj_settings.DATABASES.get("default", {}).get("ENGINE", "")
            use_django_sqlite = "sqlite3" in db_engine
    except Exception:
        use_django_sqlite = False

    if not use_django_sqlite:
        try:
            import psycopg
            from psycopg.rows import dict_row

            with psycopg.connect(cfg.database_url, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT * FROM market_underlyingasset;")
                    for row in cur.fetchall():
                        u_by_code[str(row["ins_code"])] = dict(row)
                    cur.execute(
                        """
                        SELECT c.*, u.ticker AS underlying_ticker, u.ins_code AS underlying_ins_code
                        FROM market_optioncontract c
                        JOIN market_underlyingasset u ON c.underlying_id = u.id;
                        """
                    )
                    for row in cur.fetchall():
                        c_by_code[str(row["ins_code"])] = dict(row)
            return list(u_by_code.values()), list(c_by_code.values())
        except Exception as exc:
            logger.debug("PostgreSQL metadata lookup skipped/unavailable: %s", exc)

    try:
        import asyncio
        import django
        if django.apps.apps.ready:
            from market.models import OptionContract, UnderlyingAsset

            def _fetch_from_orm() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
                u_rows = [dict(u) for u in UnderlyingAsset.objects.all().values()]
                c_rows = [
                    {
                        "ins_code": c.ins_code,
                        "symbol": c.symbol,
                        "title_fa": c.title_fa,
                        "underlying_ticker": c.underlying.ticker,
                        "underlying_ins_code": c.underlying.ins_code,
                        "option_type": c.option_type,
                        "strike_price": c.strike_price,
                        "maturity_jalali": c.maturity_jalali,
                        "maturity_date": c.maturity_date,
                        "contract_size": c.contract_size,
                        "is_active": c.is_active,
                        "prev_close": c.prev_close,
                    }
                    for c in OptionContract.objects.select_related("underlying").all()
                ]
                return u_rows, c_rows

            try:
                asyncio.get_running_loop()
                from concurrent.futures import ThreadPoolExecutor

                with ThreadPoolExecutor(max_workers=1) as pool:
                    u_rows, c_rows = pool.submit(_fetch_from_orm).result()
            except RuntimeError:
                u_rows, c_rows = _fetch_from_orm()

            for row in u_rows:
                u_by_code[str(row["ins_code"])] = row
            for row in c_rows:
                c_by_code[str(row["ins_code"])] = row
    except Exception as exc:
        logger.debug("Django ORM metadata lookup skipped/unavailable: %s", exc)

    return list(u_by_code.values()), list(c_by_code.values())


def _get_fast_file_stat(file_path: Path) -> dict[str, Any]:
    st = file_path.stat()
    return {"mtime_ns": st.st_mtime_ns, "byte_size": st.st_size}


def _is_partition_cached(
    store: PartitionedParquetStore,
    state: dict[str, Any],
    ins_code: str,
    trade_date: str,
    fast_stat: dict[str, Any],
    gz_path: Path,
) -> bool:
    key = f"{ins_code}/{trade_date}"
    cached_fp = state["partitions"].get(key)
    if not cached_fp or key not in state["quality"]:
        return False
    if cached_fp.get("mtime_ns") != fast_stat.get("mtime_ns") or cached_fp.get("byte_size") != fast_stat.get("byte_size"):
        # Fallback to content hash check in case mtime shifted without content change
        fp = get_file_fingerprint(gz_path)
        if cached_fp.get("sha256") != fp.get("sha256") or cached_fp.get("byte_size") != fp.get("byte_size"):
            return False

    ticks_file = store.ticks_root / f"ins_code={ins_code}" / f"trade_date={trade_date}" / "part-0.parquet"
    cont_file = store.continuous_root / f"ins_code={ins_code}" / f"trade_date={trade_date}" / "part-0.parquet"
    return ticks_file.is_file() and cont_file.is_file()


def _candles_exist_for_all_timeframes(
    store: PartitionedParquetStore,
    ins_code: str,
    timeframes: tuple[str, ...],
) -> bool:
    for tf in timeframes:
        p = store.candles_root / f"timeframe={tf}" / f"ins_code={ins_code}" / "part-0.parquet"
        if not p.is_file():
            return False
    return True


def _is_django_sqlite_active() -> bool:
    try:
        import django
        if django.apps.apps.ready:
            from django.conf import settings as dj_settings
            db_engine = dj_settings.DATABASES.get("default", {}).get("ENGINE", "")
            return "sqlite3" in db_engine
    except Exception:
        pass
    return False


def _rollup_instrument_summaries_to_postgres(
    cfg: EtlConfig,
    underlyings: list[dict[str, Any]],
    contracts: list[dict[str, Any]],
    store: PartitionedParquetStore,
) -> None:
    if _is_django_sqlite_active():
        return
    try:
        import psycopg
    except ImportError:
        return

    today_dt = tehran_today()

    try:
        with psycopg.connect(cfg.database_url) as conn:
            with conn.cursor() as cur:
                for u in underlyings:
                    u_ins = str(u["ins_code"])
                    daily_path = cfg.raw_data_dir / u_ins / "daily_history_all.json.gz"
                    latest_bar: Optional[dict[str, Any]] = None
                    if daily_path.is_file():
                        try:
                            payload = load_raw_gz(daily_path)
                            bars = payload.get("closingPriceDaily") or []
                            if bars:
                                latest_bar = sorted(bars, key=lambda r: str(r.get("dEven", "")))[-1]
                        except Exception:
                            latest_bar = None

                    if latest_bar:
                        last_p = float(latest_bar.get("pDrCotVal") or latest_bar.get("pClosing") or 0.0)
                        prev_p = float(latest_bar.get("priceYesterday") or 0.0)
                        vol = int(latest_bar.get("qTotTran5J") or 0)
                        val = float(latest_bar.get("qTotCap") or 0.0)
                        cur.execute(
                            """
                            UPDATE market_underlyingasset
                            SET last_price = CASE WHEN %s > 0 THEN %s ELSE last_price END,
                                prev_close = CASE WHEN %s > 0 THEN %s ELSE prev_close END,
                                daily_volume = %s,
                                daily_value = %s,
                                updated_at = NOW()
                            WHERE ins_code = %s;
                            """,
                            (last_p, last_p, prev_p, prev_p, vol, val, u_ins),
                        )
                    else:
                        dates = store.get_available_trade_dates(u_ins)
                        if dates:
                            ticks = store.query_ticks(u_ins, trade_date=dates[-1], limit=5000)
                            if ticks:
                                last_p = float(ticks[-1]["price"])
                                vol = sum(int(t.get("volume", 0)) for t in ticks)
                                val = sum(float(t.get("trade_value", 0.0)) for t in ticks)
                                cur.execute(
                                    """
                                    UPDATE market_underlyingasset
                                    SET last_price = %s,
                                        daily_volume = %s,
                                        daily_value = %s,
                                        updated_at = NOW()
                                    WHERE ins_code = %s;
                                    """,
                                    (last_p, vol, val, u_ins),
                                )

                for c in contracts:
                    c_ins = str(c["ins_code"])
                    mat_val = c.get("maturity_date")
                    is_active: Optional[bool] = None
                    if isinstance(mat_val, date):
                        is_active = mat_val >= today_dt
                    elif isinstance(mat_val, str) and len(mat_val) >= 10:
                        try:
                            is_active = date.fromisoformat(mat_val[:10]) >= today_dt
                        except ValueError:
                            is_active = None

                    daily_path = cfg.raw_data_dir / c_ins / "daily_history_all.json.gz"
                    latest_bar = None
                    if daily_path.is_file():
                        try:
                            payload = load_raw_gz(daily_path)
                            bars = payload.get("closingPriceDaily") or []
                            if bars:
                                latest_bar = sorted(bars, key=lambda r: str(r.get("dEven", "")))[-1]
                        except Exception:
                            latest_bar = None

                    if latest_bar:
                        last_p = float(latest_bar.get("pDrCotVal") or latest_bar.get("pClosing") or 0.0)
                        close_p = float(latest_bar.get("pClosing") or 0.0)
                        prev_p = float(latest_bar.get("priceYesterday") or 0.0)
                        vol = int(latest_bar.get("qTotTran5J") or 0)
                        val = float(latest_bar.get("qTotCap") or 0.0)
                        trades = int(latest_bar.get("zTotTran") or 0)
                        last_td = str(latest_bar.get("dEven") or "")
                        cur.execute(
                            """
                            UPDATE market_optioncontract
                            SET last_price = CASE WHEN %s > 0 THEN %s ELSE last_price END,
                                close_price = CASE WHEN %s > 0 THEN %s ELSE close_price END,
                                prev_close = CASE WHEN %s > 0 THEN %s ELSE prev_close END,
                                daily_volume = %s,
                                daily_value = %s,
                                daily_trades = %s,
                                last_trade_date = CASE WHEN %s <> '' THEN %s ELSE last_trade_date END,
                                is_active = COALESCE(%s, is_active),
                                updated_at = NOW()
                            WHERE ins_code = %s;
                            """,
                            (
                                last_p,
                                last_p,
                                close_p,
                                close_p,
                                prev_p,
                                prev_p,
                                vol,
                                val,
                                trades,
                                last_td,
                                last_td,
                                is_active,
                                c_ins,
                            ),
                        )
                    else:
                        dates = store.get_available_trade_dates(c_ins)
                        if dates:
                            latest_d = dates[-1]
                            ticks = store.query_ticks(c_ins, trade_date=latest_d, limit=5000)
                            if ticks:
                                last_p = float(ticks[-1]["price"])
                                vol = sum(int(t.get("volume", 0)) for t in ticks)
                                val = sum(float(t.get("trade_value", 0.0)) for t in ticks)
                                cur.execute(
                                    """
                                    UPDATE market_optioncontract
                                    SET last_price = %s,
                                        daily_volume = %s,
                                        daily_value = %s,
                                        daily_trades = %s,
                                        last_trade_date = %s,
                                        is_active = COALESCE(%s, is_active),
                                        updated_at = NOW()
                                    WHERE ins_code = %s;
                                    """,
                                    (last_p, vol, val, len(ticks), latest_d, is_active, c_ins),
                                )
            conn.commit()
    except Exception as exc:
        logger.warning("Skipping PostgreSQL instrument summary rollup: %s", exc)


class _BoundedCache(OrderedDict):
    """In-memory LRU cache with bounded entry count to prevent OOM on large historical runs."""

    def __init__(self, maxsize: int = 128) -> None:
        super().__init__()
        self.maxsize = maxsize

    def __getitem__(self, key):
        value = super().__getitem__(key)
        self.move_to_end(key)
        return value

    def get(self, key, default=None):
        if key in self:
            self.move_to_end(key)
            return super().__getitem__(key)
        return default

    def __setitem__(self, key, value) -> None:
        if key in self:
            self.move_to_end(key)
        super().__setitem__(key, value)
        while len(self) > self.maxsize:
            self.popitem(last=False)


def run_etl_pipeline(
    config: Optional[EtlConfig] = None,
    sync_db: bool = True,
) -> EtlRunSummary:
    cfg = config or get_etl_config()
    store = PartitionedParquetStore(cfg.parquet_data_dir)
    etl_state = _load_etl_state(cfg.parquet_data_dir)
    underlyings, contracts = _load_instrument_metadata(cfg)

    quality_records: list[InstrumentDayQuality] = []
    underlying_ticks_cache: _BoundedCache = _BoundedCache(maxsize=128)
    underlying_1m_cache: _BoundedCache = _BoundedCache(maxsize=128)

    tick_partitions_written = 0
    tick_partitions_cached = 0
    candle_partitions = 0
    total_clean_ticks = 0
    underlyings_processed = 0

    for u in underlyings:
        u_ins = str(u["ins_code"])
        u_ticker = str(u["ticker"])
        u_dir = cfg.raw_data_dir / u_ins
        if not u_dir.exists():
            continue

        day_files = sorted(
            p
            for p in u_dir.glob("20*.json.gz")
            if p.stem.replace(".json", "").isdigit()
            and (not cfg.min_trade_date or p.name.split(".")[0] >= cfg.min_trade_date)
        )
        if not day_files:
            continue

        underlyings_processed += 1
        expected_map = load_daily_expected_counts(cfg.raw_data_dir, u_ins)
        prev_close = float(u.get("prev_close") or 0.0)
        any_day_updated = False

        for gz_path in day_files:
            trade_date = gz_path.name.split(".")[0]
            fast_stat = _get_fast_file_stat(gz_path)
            part_key = f"{u_ins}/{trade_date}"

            if _is_partition_cached(store, etl_state, u_ins, trade_date, fast_stat, gz_path):
                tick_partitions_cached += 1
                q_dict = dict(etl_state["quality"][part_key])
                cached_close = q_dict.pop("last_close", None)
                quality_records.append(InstrumentDayQuality(**q_dict))
                total_clean_ticks += int(q_dict.get("cleaned_ticks", 0))
                if cached_close is not None:
                    prev_close = float(cached_close)
                else:
                    cont_p = store.continuous_root / f"ins_code={u_ins}" / f"trade_date={trade_date}" / "part-0.parquet"
                    cont_1m = _read_partition_file(cont_p)
                    if not cont_1m.empty:
                        prev_close = float(cont_1m["close"].iloc[-1])
                continue

            fp = get_file_fingerprint(gz_path)
            try:
                ticks_df, stats = clean_raw_tick_file(
                    gz_path=gz_path,
                    ins_code=u_ins,
                    trade_date=trade_date,
                    symbol=u_ticker,
                    instrument_kind="UNDERLYING",
                    underlying_ticker=u_ticker,
                    contract_size=1,
                )
            except Exception as exc:
                logger.warning("Skipping corrupt/unreadable raw file %s: %s", gz_path, exc)
                continue
            any_day_updated = True
            store.write_ticks_partition(u_ins, trade_date, ticks_df)
            tick_partitions_written += 1
            total_clean_ticks += stats.clean_count

            underlying_ticks_cache[(u_ticker, trade_date)] = ticks_df

            cont_1m = build_continuous_1m_series(
                ticks_df=ticks_df,
                ins_code=u_ins,
                trade_date=trade_date,
                symbol=u_ticker,
                prev_close=prev_close,
                config=cfg,
            )
            store.write_continuous_partition(u_ins, trade_date, cont_1m)
            underlying_1m_cache[(u_ticker, trade_date)] = cont_1m

            if not cont_1m.empty and pd.notna(cont_1m["close"].iloc[-1]):
                prev_close = float(cont_1m["close"].iloc[-1])

            exp_trades = expected_map.get(trade_date, stats.raw_count)
            dq = evaluate_instrument_day_quality(
                ins_code=u_ins,
                symbol=u_ticker,
                underlying_ticker=u_ticker,
                instrument_kind="UNDERLYING",
                trade_date=trade_date,
                expected_trades=exp_trades,
                cleaned_ticks=stats.clean_count,
                canceled_ticks=stats.canceled_count,
                duplicate_ticks=stats.duplicate_count,
                target_match_pct=cfg.target_match_pct,
            )
            quality_records.append(dq)
            etl_state["partitions"][part_key] = fp
            q_entry = asdict(dq)
            q_entry["last_close"] = prev_close
            etl_state["quality"][part_key] = q_entry
            if tick_partitions_written % 500 == 0:
                _save_etl_state(cfg.parquet_data_dir, etl_state)
                logger.info(
                    "ETL checkpoint (underlyings): processed=%s written=%s cached=%s candles=%s",
                    underlyings_processed,
                    tick_partitions_written,
                    tick_partitions_cached,
                    candle_partitions,
                )

        if any_day_updated or not _candles_exist_for_all_timeframes(store, u_ins, cfg.candle_timeframes):
            cont_files = sorted((store.continuous_root / f"ins_code={u_ins}").glob("trade_date=*/*.parquet"))
            if cont_files:
                non_empty_frames = [f for f in (_read_partition_file(p) for p in cont_files) if not f.empty]
                if non_empty_frames:
                    full_u_1m = pd.concat(non_empty_frames, ignore_index=True)
                    for tf in cfg.candle_timeframes:
                        candles_df = resample_ohlcv_candles(full_u_1m, timeframe=tf)
                        store.write_candles_partition(tf, u_ins, candles_df)
                        candle_partitions += 1

    _save_etl_state(cfg.parquet_data_dir, etl_state)
    logger.info(
        "ETL underlyings phase complete: underlyings=%s written=%s cached=%s candles=%s",
        underlyings_processed,
        tick_partitions_written,
        tick_partitions_cached,
        candle_partitions,
    )

    contracts_processed = 0
    underlying_by_ticker = {str(u["ticker"]): u for u in underlyings}
    underlying_spot_map = {str(u["ticker"]): float(u.get("last_price") or 0.0) for u in underlyings}

    for c in contracts:
        c_ins = str(c["ins_code"])
        c_symbol = str(c["symbol"])
        u_ticker = str(c["underlying_ticker"])
        opt_type = str(c["option_type"])
        strike = float(c["strike_price"])
        c_size = int(c.get("contract_size") or 1000)
        c_dir = cfg.raw_data_dir / c_ins

        if not c_dir.exists():
            continue

        day_files = sorted(
            p
            for p in c_dir.glob("20*.json.gz")
            if p.stem.replace(".json", "").isdigit()
            and (not cfg.min_trade_date or p.name.split(".")[0] >= cfg.min_trade_date)
        )
        if not day_files:
            continue

        contracts_processed += 1
        expected_map = load_daily_expected_counts(cfg.raw_data_dir, c_ins)
        prev_opt_close = float(c.get("prev_close") or 0.0)
        any_day_updated = False
        u_meta = underlying_by_ticker.get(u_ticker)

        for gz_path in day_files:
            trade_date = gz_path.name.split(".")[0]
            fast_stat = _get_fast_file_stat(gz_path)
            part_key = f"{c_ins}/{trade_date}"

            if _is_partition_cached(store, etl_state, c_ins, trade_date, fast_stat, gz_path):
                tick_partitions_cached += 1
                q_dict = dict(etl_state["quality"][part_key])
                cached_close = q_dict.pop("last_close", None)
                quality_records.append(InstrumentDayQuality(**q_dict))
                total_clean_ticks += int(q_dict.get("cleaned_ticks", 0))
                if cached_close is not None:
                    prev_opt_close = float(cached_close)
                else:
                    cont_p = store.continuous_root / f"ins_code={c_ins}" / f"trade_date={trade_date}" / "part-0.parquet"
                    cont_1m = _read_partition_file(cont_p)
                    if not cont_1m.empty:
                        prev_opt_close = float(cont_1m["close"].iloc[-1])
                continue

            fp = get_file_fingerprint(gz_path)
            try:
                raw_ticks_df, stats = clean_raw_tick_file(
                    gz_path=gz_path,
                    ins_code=c_ins,
                    trade_date=trade_date,
                    symbol=c_symbol,
                    instrument_kind="OPTION",
                    underlying_ticker=u_ticker,
                    contract_size=c_size,
                )
            except Exception as exc:
                logger.warning("Skipping corrupt/unreadable raw file %s: %s", gz_path, exc)
                continue
            any_day_updated = True

            u_ticks = underlying_ticks_cache.get((u_ticker, trade_date))
            if u_ticks is None and u_meta:
                u_ticks_p = (
                    store.ticks_root
                    / f"ins_code={u_meta['ins_code']}"
                    / f"trade_date={trade_date}"
                    / "part-0.parquet"
                )
                if u_ticks_p.is_file():
                    u_ticks = _read_partition_file(u_ticks_p)
                    underlying_ticks_cache[(u_ticker, trade_date)] = u_ticks

            enriched_ticks_df = align_option_ticks_with_underlying(
                option_ticks=raw_ticks_df,
                underlying_ticks=u_ticks,
                option_type=opt_type,
                strike_price=strike,
                fallback_spot=underlying_spot_map.get(u_ticker, 0.0),
            )

            store.write_ticks_partition(c_ins, trade_date, enriched_ticks_df)
            tick_partitions_written += 1
            total_clean_ticks += stats.clean_count

            u_1m = underlying_1m_cache.get((u_ticker, trade_date))
            if u_1m is None and u_meta:
                u_cont_p = (
                    store.continuous_root
                    / f"ins_code={u_meta['ins_code']}"
                    / f"trade_date={trade_date}"
                    / "part-0.parquet"
                )
                if u_cont_p.is_file():
                    u_1m = _read_partition_file(u_cont_p)
                    underlying_1m_cache[(u_ticker, trade_date)] = u_1m

            cont_1m = build_continuous_1m_series(
                ticks_df=enriched_ticks_df,
                ins_code=c_ins,
                trade_date=trade_date,
                symbol=c_symbol,
                prev_close=prev_opt_close,
                underlying_1m_df=u_1m,
                config=cfg,
            )
            store.write_continuous_partition(c_ins, trade_date, cont_1m)

            if not cont_1m.empty and pd.notna(cont_1m["close"].iloc[-1]):
                prev_opt_close = float(cont_1m["close"].iloc[-1])

            exp_trades = expected_map.get(trade_date, stats.raw_count)
            dq = evaluate_instrument_day_quality(
                ins_code=c_ins,
                symbol=c_symbol,
                underlying_ticker=u_ticker,
                instrument_kind="OPTION",
                trade_date=trade_date,
                expected_trades=exp_trades,
                cleaned_ticks=stats.clean_count,
                canceled_ticks=stats.canceled_count,
                duplicate_ticks=stats.duplicate_count,
                target_match_pct=cfg.target_match_pct,
            )
            quality_records.append(dq)
            etl_state["partitions"][part_key] = fp
            q_entry = asdict(dq)
            q_entry["last_close"] = prev_opt_close
            etl_state["quality"][part_key] = q_entry
            if tick_partitions_written % 500 == 0:
                _save_etl_state(cfg.parquet_data_dir, etl_state)
                logger.info(
                    "ETL checkpoint (options): contracts=%s written=%s cached=%s candles=%s",
                    contracts_processed,
                    tick_partitions_written,
                    tick_partitions_cached,
                    candle_partitions,
                )

        if any_day_updated or not _candles_exist_for_all_timeframes(store, c_ins, cfg.candle_timeframes):
            cont_files = sorted((store.continuous_root / f"ins_code={c_ins}").glob("trade_date=*/*.parquet"))
            if cont_files:
                non_empty_frames = [f for f in (_read_partition_file(p) for p in cont_files) if not f.empty]
                if non_empty_frames:
                    full_c_1m = pd.concat(non_empty_frames, ignore_index=True)
                    for tf in cfg.candle_timeframes:
                        candles_df = resample_ohlcv_candles(full_c_1m, timeframe=tf)
                        store.write_candles_partition(tf, c_ins, candles_df)
                        candle_partitions += 1

    _save_etl_state(cfg.parquet_data_dir, etl_state)

    report_path = cfg.quality_reports_dir / "quality_report.json"
    db_url_for_sync = None if (not sync_db or _is_django_sqlite_active()) else cfg.database_url
    q_summary = build_and_save_quality_report(
        records=quality_records,
        report_path=report_path,
        target_match_pct=cfg.target_match_pct,
        database_url=db_url_for_sync,
    )

    if sync_db:
        _rollup_instrument_summaries_to_postgres(
            cfg=cfg,
            underlyings=underlyings,
            contracts=contracts,
            store=store,
        )

    try:
        from market.duckdb_service import clear_replay_dates_cache
        clear_replay_dates_cache()
    except Exception:
        pass

    summary = EtlRunSummary(
        underlyings_processed=underlyings_processed,
        contracts_processed=contracts_processed,
        tick_partitions_written=tick_partitions_written,
        tick_partitions_skipped_cached=tick_partitions_cached,
        candle_partitions_written=candle_partitions,
        total_clean_ticks=total_clean_ticks,
        overall_match_pct=q_summary.overall_match_pct,
        meets_acceptance_criteria=q_summary.meets_acceptance_criteria,
        quality_report_path=str(report_path),
    )
    logger.info("ETL pipeline completed: %s", summary)
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run TSETMC Tick Cleaning & Parquet ETL Pipeline")
    parser.add_argument("--no-db-sync", action="store_true", help="Skip PostgreSQL quality table sync")
    args = parser.parse_args(argv)
    res = run_etl_pipeline(sync_db=not args.no_db_sync)
    print(json.dumps(asdict(res), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
