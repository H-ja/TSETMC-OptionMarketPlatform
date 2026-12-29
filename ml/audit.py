"""
Full-scale read-only data audit CLI for Phase 2 ML (Topic 7).

Usage:
    python -m ml.audit [--no-db] [--no-save] [--max-sample-files 500]
                       [--start-date YYYYMMDD] [--end-date YYYYMMDD]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from ml.catalog import MarketCatalog, _normalize_trade_date
from ml.config import MLConfig

logger = logging.getLogger("tsetmc.ml.audit")


def _compute_percentiles(values: np.ndarray) -> dict[str, Optional[float]]:
    if values.size == 0:
        return {
            key: None
            for key in ("min", "p10", "p25", "p50", "p75", "p90", "p95", "p99", "max", "mean")
        }
    return {
        "min": round(float(np.min(values)), 2),
        "p10": round(float(np.percentile(values, 10)), 2),
        "p25": round(float(np.percentile(values, 25)), 2),
        "p50": round(float(np.percentile(values, 50)), 2),
        "p75": round(float(np.percentile(values, 75)), 2),
        "p90": round(float(np.percentile(values, 90)), 2),
        "p95": round(float(np.percentile(values, 95)), 2),
        "p99": round(float(np.percentile(values, 99)), 2),
        "max": round(float(np.max(values)), 2),
        "mean": round(float(np.mean(values)), 2),
    }


def _split_bucket(dates_slice: list[str], total_days: int) -> dict[str, Any]:
    if not dates_slice:
        return {
            "day_count": 0,
            "start_date": None,
            "end_date": None,
            "ratio_actual": 0.0,
        }
    return {
        "day_count": len(dates_slice),
        "start_date": dates_slice[0],
        "end_date": dates_slice[-1],
        "ratio_actual": round(len(dates_slice) / total_days, 4),
    }


def compute_chronological_split_preview(
    dates: Sequence[str],
    train_ratio: float = 0.60,
    calibration_ratio: float = 0.20,
) -> dict[str, Any]:
    """
    Compute strictly ordered, non-overlapping chronological Train/Calibration/Test
    day-level split boundaries (`train.end < calibration.start` and
    `calibration.end < test.start`).
    """
    if train_ratio <= 0.0 or calibration_ratio < 0.0 or (train_ratio + calibration_ratio) >= 1.0:
        raise ValueError(
            "Split ratios must satisfy train_ratio > 0, calibration_ratio >= 0, "
            "and train_ratio + calibration_ratio < 1.0"
        )

    unique_dates = sorted({str(d).strip() for d in dates if str(d).strip()})
    total_days = len(unique_dates)
    if total_days < 3:
        return {
            "valid": False,
            "total_days": total_days,
            "train": _split_bucket([], total_days),
            "calibration": _split_bucket([], total_days),
            "test": _split_bucket([], total_days),
        }

    n_train = max(1, min(total_days - 2, int(round(total_days * train_ratio))))
    if calibration_ratio == 0.0:
        n_cal = 0
    else:
        n_cal = max(
            1,
            min(total_days - 1 - n_train, int(round(total_days * calibration_ratio))),
        )

    train_dates = unique_dates[:n_train]
    cal_dates = unique_dates[n_train : n_train + n_cal]
    test_dates = unique_dates[n_train + n_cal :]

    assert train_dates and test_dates
    if cal_dates:
        assert train_dates[-1] < cal_dates[0] < test_dates[0]
    else:
        assert train_dates[-1] < test_dates[0]

    return {
        "valid": True,
        "total_days": total_days,
        "train": _split_bucket(train_dates, total_days),
        "calibration": _split_bucket(cal_dates, total_days),
        "test": _split_bucket(test_dates, total_days),
    }


def _write_json_atomic(target_path: Path, payload: dict[str, Any]) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=target_path.parent,
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with tmp_path.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(tmp_path, target_path)
        return target_path
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Failed to remove temporary audit report file %s", tmp_path)


def run_data_audit(
    config: Optional[MLConfig] = None,
    prefer_db: bool = True,
    save_report: bool = True,
    max_sample_files: int = 500,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict[str, Any]:
    """Run read-only Stage 1 ML data coverage & microstructure audit."""
    cfg = config or MLConfig()
    if max_sample_files < 0:
        raise ValueError("max_sample_files must be >= 0")

    s_date = _normalize_trade_date(start_date)
    e_date = _normalize_trade_date(end_date)
    if s_date and e_date and s_date > e_date:
        raise ValueError(f"start_date ({s_date}) must be <= end_date ({e_date})")

    catalog = MarketCatalog(config=cfg, prefer_db=prefer_db)
    option_partitions = catalog.get_option_tick_partitions(start_date=s_date, end_date=e_date)
    underlying_partitions = catalog.get_underlying_tick_partitions(start_date=s_date, end_date=e_date)
    available_dates = catalog.get_available_option_dates(start_date=s_date, end_date=e_date)
    universe = catalog.get_active_contract_days(trade_dates=available_dates, include_zero_trade=True)

    opt_pq_count = sum(1 for code, day, _ in option_partitions if catalog.get_tick_source(code, day) == "parquet")
    opt_raw_only_count = len(option_partitions) - opt_pq_count
    und_pq_count = sum(
        1 for code, day, _ in underlying_partitions if catalog.get_tick_source(code, day) == "parquet"
    )
    und_raw_only_count = len(underlying_partitions) - und_pq_count
    parquet_tick_count = opt_pq_count + und_pq_count
    raw_only_tick_count = opt_raw_only_count + und_raw_only_count
    total_tick_sources_count = parquet_tick_count + raw_only_tick_count

    traded_count = sum(1 for entry in universe if not entry.is_zero_trade_day)
    zero_trade_count = sum(1 for entry in universe if entry.is_zero_trade_day)
    total_active = len(universe)
    zero_trade_share_pct = round(100.0 * zero_trade_count / total_active, 2) if total_active > 0 else 0.0

    snapshots_per_day = len(cfg.snapshot_offsets_from_open)
    estimated_stage2_rows = total_active * snapshots_per_day

    daily_traded: dict[str, int] = defaultdict(int)
    daily_zero: dict[str, int] = defaultdict(int)
    for entry in universe:
        if entry.is_zero_trade_day:
            daily_zero[entry.trade_date] += 1
        else:
            daily_traded[entry.trade_date] += 1

    recent_10_days = []
    for trade_date in available_dates[-10:]:
        traded_d = daily_traded[trade_date]
        zero_d = daily_zero[trade_date]
        total_d = traded_d + zero_d
        recent_10_days.append(
            {
                "trade_date": trade_date,
                "traded_contracts": traded_d,
                "zero_trade_contracts": zero_d,
                "total_active_contracts": total_d,
                "zero_trade_share_pct": round(100.0 * zero_d / total_d, 2) if total_d > 0 else 0.0,
                "estimated_snapshot_rows": total_d * snapshots_per_day,
            }
        )

    split_preview = compute_chronological_split_preview(
        dates=available_dates,
        train_ratio=cfg.train_ratio,
        calibration_ratio=cfg.calibration_ratio,
    )

    sample_count = min(len(option_partitions), max_sample_files)
    rng = np.random.default_rng(cfg.random_seed)
    if sample_count > 0:
        selected_indices = sorted(
            int(idx) for idx in rng.choice(len(option_partitions), size=sample_count, replace=False)
        )
    else:
        selected_indices = []

    ticks_per_day_values: list[int] = []
    gap_arrays: list[np.ndarray] = []
    unreadable_partitions = 0
    total_clean_ticks_sampled = 0
    sampled_parquet_partitions = 0
    sampled_raw_partitions = 0

    for idx in selected_indices:
        ins_code, trade_date, _ = option_partitions[idx]
        source = catalog.get_tick_source(ins_code, trade_date)
        try:
            df = catalog.load_clean_ticks(ins_code, trade_date)
        except Exception as exc:  # noqa: BLE001 — count corrupt partitions without aborting audit
            unreadable_partitions += 1
            logger.warning("Failed reading tick partition (%s, %s): %s", ins_code, trade_date, exc)
            continue

        if source == "parquet":
            sampled_parquet_partitions += 1
        elif source == "raw":
            sampled_raw_partitions += 1

        clean_count = int(len(df))
        ticks_per_day_values.append(clean_count)
        total_clean_ticks_sampled += clean_count

        if clean_count >= 2 and "ts_utc" in df.columns:
            diffs_min = df["ts_utc"].diff().dt.total_seconds().dropna().to_numpy(dtype=np.float64) / 60.0
            valid_diffs = diffs_min[np.isfinite(diffs_min) & (diffs_min >= 0.0)]
            if valid_diffs.size > 0:
                gap_arrays.append(valid_diffs)

    ticks_arr = np.asarray(ticks_per_day_values, dtype=np.float64)
    all_gaps = np.concatenate(gap_arrays) if gap_arrays else np.asarray([], dtype=np.float64)
    pct_gaps_over_30m = (
        round(100.0 * float(np.mean(all_gaps > float(cfg.horizon_minutes))), 2)
        if all_gaps.size > 0
        else 0.0
    )

    available_day_count = len(available_dates)
    if available_day_count >= cfg.recommended_trading_days:
        readiness_status = "READY"
    elif available_day_count >= cfg.min_required_trading_days:
        readiness_status = "MINIMAL_READY"
    else:
        readiness_status = "INSUFFICIENT_DAYS"

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "metadata_source": catalog.metadata_source,
        "readiness_status": readiness_status,
        "date_filter": {
            "start_date": s_date,
            "end_date": e_date,
        },
        "config_summary": {
            "horizon_minutes": cfg.horizon_minutes,
            "snapshot_step_minutes": cfg.snapshot_step_minutes,
            "first_snapshot_offset_minutes": cfg.first_snapshot_offset_minutes,
            "snapshots_per_contract_day": snapshots_per_day,
            "session_bounds_tehran": (
                f"{cfg.session_start_hour:02d}:{cfg.session_start_minute:02d}-"
                f"{cfg.session_end_hour:02d}:{cfg.session_end_minute:02d}"
            ),
            "cutoff_time_tehran": f"{cfg.cutoff_hour:02d}:{cfg.cutoff_minute:02d}",
            "train_ratio": cfg.train_ratio,
            "calibration_ratio": cfg.calibration_ratio,
            "test_ratio": cfg.test_ratio,
            "min_required_trading_days": cfg.min_required_trading_days,
            "recommended_trading_days": cfg.recommended_trading_days,
            "random_seed": cfg.random_seed,
        },
        "catalog_summary": {
            "underlying_count": len(catalog.underlyings),
            "contract_count": len(catalog.contracts),
            "parquet_tick_count": parquet_tick_count,
            "raw_only_tick_count": raw_only_tick_count,
            "total_tick_sources_count": total_tick_sources_count,
            "option_parquet_tick_count": opt_pq_count,
            "option_raw_only_tick_count": opt_raw_only_count,
            "option_total_tick_count": len(option_partitions),
            "underlying_parquet_tick_count": und_pq_count,
            "underlying_raw_only_tick_count": und_raw_only_count,
            "underlying_total_tick_count": len(underlying_partitions),
            "option_tick_partition_count": len(option_partitions),
            "underlying_tick_partition_count": len(underlying_partitions),
            "unmatched_parquet_partition_count": catalog.unmatched_parquet_partition_count,
            "unmatched_raw_only_file_count": catalog.unmatched_raw_only_file_count,
            "unmatched_tick_partition_count": catalog.unmatched_tick_partition_count,
            "available_option_dates_count": available_day_count,
            "min_option_date": available_dates[0] if available_dates else None,
            "max_option_date": available_dates[-1] if available_dates else None,
            "crawl_task_counts": catalog.crawl_task_counts,
        },
        "universe_summary": {
            "traded_contract_days": traded_count,
            "zero_trade_contract_days": zero_trade_count,
            "total_active_contract_days": total_active,
            "zero_trade_share_pct": zero_trade_share_pct,
            "estimated_stage2_snapshot_rows": estimated_stage2_rows,
        },
        "recent_10_days": recent_10_days,
        "chronological_split_preview": split_preview,
        "tick_microstructure_sample": {
            "requested_max_sample_files": max_sample_files,
            "available_partitions": len(option_partitions),
            "sampled_partitions": len(ticks_per_day_values),
            "sampled_parquet_partitions": sampled_parquet_partitions,
            "sampled_raw_partitions": sampled_raw_partitions,
            "unreadable_partitions": unreadable_partitions,
            "total_clean_ticks_sampled": total_clean_ticks_sampled,
            "total_inter_trade_gaps": int(all_gaps.size),
            "ticks_per_day_percentiles": _compute_percentiles(ticks_arr),
            "inter_trade_gap_minutes_percentiles": _compute_percentiles(all_gaps),
            "pct_gaps_over_30m": pct_gaps_over_30m,
        },
    }

    if save_report:
        cfg.ensure_directories()
        _write_json_atomic(cfg.audit_report_path, report)
        report["report_path"] = str(cfg.audit_report_path)

    return report


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Stage 1 read-only ML data coverage and microstructure audit."
    )
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Skip PostgreSQL and load metadata directly from market_snapshot.json.gz.",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Do not write data_audit_report.json to disk.",
    )
    parser.add_argument(
        "--max-sample-files",
        type=int,
        default=500,
        help="Maximum number of option tick partitions to sample deterministically (default: 500).",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=None,
        help="Optional inclusive start date filter (YYYYMMDD).",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="Optional inclusive end date filter (YYYYMMDD).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    report = run_data_audit(
        prefer_db=not args.no_db,
        save_report=not args.no_save,
        max_sample_files=args.max_sample_files,
        start_date=args.start_date,
        end_date=args.end_date,
    )

    cat = report["catalog_summary"]
    uni = report["universe_summary"]
    micro = report["tick_microstructure_sample"]
    print(f"ML Data Audit [{report['readiness_status']}] (source={report['metadata_source']})")
    print(
        f"  Option dates: {cat['available_option_dates_count']} "
        f"({cat['min_option_date']} -> {cat['max_option_date']})"
    )
    print(
        f"  Tick sources (known): total={cat['total_tick_sources_count']} "
        f"(parquet={cat['parquet_tick_count']}, raw_only={cat['raw_only_tick_count']})"
    )
    print(
        f"  Options: total={cat['option_total_tick_count']} "
        f"(parquet={cat['option_parquet_tick_count']}, raw_only={cat['option_raw_only_tick_count']}); "
        f"Underlyings: total={cat['underlying_total_tick_count']} "
        f"(parquet={cat['underlying_parquet_tick_count']}, raw_only={cat['underlying_raw_only_tick_count']}); "
        f"unmatched={cat['unmatched_tick_partition_count']} "
        f"(parquet={cat['unmatched_parquet_partition_count']}, raw_only={cat['unmatched_raw_only_file_count']})"
    )
    print(
        f"  Active contract-days: {uni['total_active_contract_days']} "
        f"(traded={uni['traded_contract_days']}, zero_trade={uni['zero_trade_contract_days']}, "
        f"zero_share={uni['zero_trade_share_pct']}%)"
    )
    print(f"  Estimated Stage 2 snapshot rows: {uni['estimated_stage2_snapshot_rows']}")
    print(
        f"  Sampled partitions: {micro['sampled_partitions']}/{micro['available_partitions']}, "
        f"gaps={micro['total_inter_trade_gaps']}, pct_gaps_over_30m={micro['pct_gaps_over_30m']}%"
    )
    if "report_path" in report:
        print(f"  Report saved to: {report['report_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
