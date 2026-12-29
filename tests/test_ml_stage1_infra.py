"""
Unit tests for Phase 2 ML Stage 1 infrastructure:
  - ML dependency imports
  - MLConfig strict TSE cutoff & snapshot grid
  - Non-overlapping chronological day-level split preview
  - MarketCatalog & run_data_audit on an isolated fixture
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from etl.parquet_store import PartitionedParquetStore
from etl.timestamps import parse_tsetmc_timestamp
from ml.audit import compute_chronological_split_preview, run_data_audit
from ml.catalog import MarketCatalog
from ml.config import MLConfig


def test_ml_dependencies_importable() -> None:
    import joblib
    import lightgbm
    import scipy
    import sklearn

    assert sklearn.__version__
    assert lightgbm.__version__
    assert scipy.__version__
    assert joblib.__version__


def test_ml_config_strict_cutoff_and_snapshot_grid() -> None:
    cfg = MLConfig()
    assert cfg.session_duration_minutes == 210
    assert (cfg.cutoff_hour, cfg.cutoff_minute) == (12, 0)
    assert cfg.cutoff_total_minutes == 720

    offsets = cfg.snapshot_offsets_from_open
    assert len(offsets) == 36
    assert offsets[0] == 5
    assert offsets[-1] == 180
    assert list(offsets) == list(range(5, 181, 5))

    for offset in offsets:
        snapshot_end = cfg.session_start_total_minutes + offset + cfg.horizon_minutes
        assert snapshot_end <= cfg.session_end_total_minutes


@pytest.mark.parametrize("day_count", [5, 15, 31])
def test_chronological_split_preview_non_overlapping(day_count: int) -> None:
    dates = [f"202601{day:02d}" for day in range(1, day_count + 1)]
    split = compute_chronological_split_preview(dates, train_ratio=0.60, calibration_ratio=0.20)

    assert split["valid"] is True
    assert split["total_days"] == day_count
    assert (
        split["train"]["day_count"]
        + split["calibration"]["day_count"]
        + split["test"]["day_count"]
        == day_count
    )
    assert split["train"]["day_count"] >= 1
    assert split["calibration"]["day_count"] >= 1
    assert split["test"]["day_count"] >= 1
    assert split["train"]["end_date"] < split["calibration"]["start_date"]
    assert split["calibration"]["end_date"] < split["test"]["start_date"]


def test_chronological_split_preview_insufficient_days() -> None:
    split = compute_chronological_split_preview(["20260101", "20260102"])
    assert split["valid"] is False
    assert split["total_days"] == 2
    assert split["train"]["day_count"] == 0
    assert split["calibration"]["day_count"] == 0
    assert split["test"]["day_count"] == 0


def test_catalog_and_audit_fixture(tmp_path: Path) -> None:
    trade_date = "20260510"
    parquet_dir = tmp_path / "parquet"
    snapshot_dir = tmp_path / "snapshot"
    ml_dir = tmp_path / "ml"
    raw_dir = tmp_path / "raw"
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    snapshot_payload = {
        "schema_version": 1,
        "underlyings": [
            {
                "ins_code": "1000001",
                "ticker": "فولاد",
                "name_fa": "فولاد مبارکه",
                "sector": "فلزات",
            }
        ],
        "contracts": [
            {
                "ins_code": "2000001",
                "symbol": "ضفول101",
                "underlying_ins_code": "1000001",
                "option_type": "CALL",
                "strike_price": 4000.0,
                "maturity_jalali": "1405/03/20",
                "maturity_date": "2026-06-10",
                "contract_size": 1000,
                "is_active": True,
            },
            {
                "ins_code": "2000002",
                "symbol": "ضفول102",
                "underlying_ins_code": "1000001",
                "option_type": "CALL",
                "strike_price": 4200.0,
                "maturity_jalali": "1405/02/20",
                "maturity_date": "2026-05-10",
                "contract_size": 1000,
                "is_active": True,
            },
            {
                "ins_code": "2000003",
                "symbol": "ضفول103",
                "underlying_ins_code": "1000001",
                "option_type": "PUT",
                "strike_price": 3800.0,
                "maturity_jalali": "1405/02/19",
                "maturity_date": "2026-05-09",
                "contract_size": 1000,
                "is_active": False,
            },
        ],
        "crawl_tasks": [
            {
                "ins_code": "2000001",
                "symbol": "ضفول101",
                "instrument_kind": "OPTION",
                "trade_date": trade_date,
                "expected_trades": 3,
                "status": "COMPLETED",
            },
            {
                "ins_code": "2000002",
                "symbol": "ضفول102",
                "instrument_kind": "OPTION",
                "trade_date": trade_date,
                "expected_trades": 0,
                "status": "SKIPPED_NO_TRADES",
            },
            {
                "ins_code": "2000003",
                "symbol": "ضفول103",
                "instrument_kind": "OPTION",
                "trade_date": trade_date,
                "expected_trades": 0,
                "status": "SKIPPED_NO_TRADES",
            },
        ],
    }
    with gzip.open(snapshot_dir / "market_snapshot.json.gz", "wt", encoding="utf-8") as stream:
        json.dump(snapshot_payload, stream, ensure_ascii=False)

    # Deliberately write unsorted ticks including 1 canceled print and 1 annulled print.
    # Valid prints at 09:10:00, 09:20:00, 10:05:00 yield gaps of 10m and 45m -> 50.0% > 30m.
    raw_rows = [
        (5, 100500, 0, 0, 210.0),
        (4, 94500, 0, 1, 999.0),  # annulled -> must be dropped
        (3, 93000, 1, 0, 888.0),  # canceled -> must be dropped
        (2, 92000, 0, 0, 200.0),
        (1, 91000, 0, 0, 190.0),
    ]
    records = []
    for n_tran, h_even, canceled, i_anu_tran, price in raw_rows:
        ts_tehran, ts_utc, epoch_sec = parse_tsetmc_timestamp(trade_date, h_even)
        records.append(
            {
                "ins_code": "2000001",
                "symbol": "ضفول101",
                "instrument_kind": "OPTION",
                "underlying_ticker": "فولاد",
                "trade_date": trade_date,
                "d_even": int(trade_date),
                "n_tran": n_tran,
                "h_even": h_even,
                "time_tehran": ts_tehran.strftime("%H:%M:%S"),
                "ts_tehran_iso": ts_tehran.isoformat(),
                "ts_utc": pd.Timestamp(ts_utc),
                "epoch_sec": epoch_sec,
                "price": price,
                "volume": 10,
                "trade_value": price * 10 * 1000,
                "canceled": canceled,
                "i_anu_tran": i_anu_tran,
            }
        )

    store = PartitionedParquetStore(parquet_dir)
    store.write_ticks_partition("2000001", trade_date, pd.DataFrame.from_records(records))

    cfg = MLConfig(
        data_root=tmp_path,
        raw_data_dir=raw_dir,
        parquet_data_dir=parquet_dir,
        snapshot_dir=snapshot_dir,
        ml_artifacts_dir=ml_dir,
    )

    catalog = MarketCatalog(config=cfg, prefer_db=False)
    assert catalog.metadata_source == "snapshot"
    assert catalog.has_ticks("2000001", trade_date) is True
    assert catalog.has_ticks("2000002", trade_date) is False

    clean_df = catalog.load_clean_ticks("2000001", trade_date)
    assert list(clean_df["n_tran"]) == [1, 2, 5]
    assert str(clean_df["ts_utc"].dtype).endswith("UTC]") or "UTC" in str(clean_df["ts_utc"].dtype)
    assert clean_df["ts_utc"].is_monotonic_increasing

    active_days = catalog.get_active_contract_days(trade_dates=[trade_date], include_zero_trade=True)
    assert [(e.ins_code, e.is_zero_trade_day) for e in active_days] == [
        ("2000001", False),
        ("2000002", True),
    ]

    report = run_data_audit(config=cfg, prefer_db=False, save_report=True, max_sample_files=50)
    assert report["readiness_status"] == "INSUFFICIENT_DAYS"
    assert report["universe_summary"]["traded_contract_days"] == 1
    assert report["universe_summary"]["zero_trade_contract_days"] == 1
    assert report["universe_summary"]["total_active_contract_days"] == 2
    assert report["universe_summary"]["zero_trade_share_pct"] == 50.0
    assert report["universe_summary"]["estimated_stage2_snapshot_rows"] == 72
    assert report["tick_microstructure_sample"]["total_clean_ticks_sampled"] == 3
    assert report["tick_microstructure_sample"]["total_inter_trade_gaps"] == 2
    assert report["tick_microstructure_sample"]["pct_gaps_over_30m"] == 50.0

    report_path = ml_dir / "data_audit_report.json"
    assert report_path.is_file()
    persisted = json.loads(report_path.read_text(encoding="utf-8"))
    assert persisted["universe_summary"]["zero_trade_share_pct"] == 50.0
    assert persisted["tick_microstructure_sample"]["pct_gaps_over_30m"] == 50.0


def test_catalog_and_audit_raw_only_fallback(tmp_path: Path) -> None:
    trade_date = "20260512"
    parquet_dir = tmp_path / "parquet"
    snapshot_dir = tmp_path / "snapshot"
    ml_dir = tmp_path / "ml"
    raw_dir = tmp_path / "raw"
    opt_raw_dir = raw_dir / "2000010"
    opt_both_dir = raw_dir / "2000011"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    opt_raw_dir.mkdir(parents=True, exist_ok=True)
    opt_both_dir.mkdir(parents=True, exist_ok=True)

    snapshot_payload = {
        "schema_version": 1,
        "underlyings": [
            {
                "ins_code": "1000001",
                "ticker": "فولاد",
                "name_fa": "فولاد مبارکه",
                "sector": "فلزات",
            }
        ],
        "contracts": [
            {
                "ins_code": "2000010",
                "symbol": "ضفول210",
                "underlying_ins_code": "1000001",
                "option_type": "CALL",
                "strike_price": 4500.0,
                "maturity_jalali": "1405/03/20",
                "maturity_date": "2026-06-10",
                "contract_size": 1000,
                "is_active": True,
            },
            {
                "ins_code": "2000011",
                "symbol": "ضفول211",
                "underlying_ins_code": "1000001",
                "option_type": "PUT",
                "strike_price": 4000.0,
                "maturity_jalali": "1405/03/20",
                "maturity_date": "2026-06-10",
                "contract_size": 1000,
                "is_active": True,
            },
        ],
        "crawl_tasks": [
            {
                "ins_code": "2000010",
                "symbol": "ضفول210",
                "instrument_kind": "OPTION",
                "trade_date": trade_date,
                "expected_trades": 3,
                "status": "COMPLETED",
            },
            {
                "ins_code": "2000011",
                "symbol": "ضفول211",
                "instrument_kind": "OPTION",
                "trade_date": trade_date,
                "expected_trades": 1,
                "status": "COMPLETED",
            },
        ],
    }
    with gzip.open(snapshot_dir / "market_snapshot.json.gz", "wt", encoding="utf-8") as stream:
        json.dump(snapshot_payload, stream, ensure_ascii=False)

    # Raw-only contract: unsorted valid prints (09:10, 09:30, 10:15 -> gaps 20m & 45m -> 50% > 30m),
    # plus canceled, annulled, and duplicate rows that clean_raw_tick_file must exclude.
    raw_trade_payload = {
        "tradeHistory": [
            {"dEven": 20260512, "nTran": 3, "hEven": 101500, "pTran": 300, "qTitTran": 2, "canceled": 0},
            {"dEven": 20260512, "nTran": 99, "hEven": 95000, "pTran": 999, "qTitTran": 5, "canceled": 1},
            {"dEven": 20260512, "nTran": 98, "hEven": 94500, "pTran": 888, "qTitTran": 5, "iAnuTran": 1},
            {"dEven": 20260512, "nTran": 2, "hEven": 93000, "pTran": 250, "qTitTran": 4, "canceled": 0},
            {"dEven": 20260512, "nTran": 1, "hEven": 91000, "pTran": 200, "qTitTran": 3, "canceled": 0},
            {"dEven": 20260512, "nTran": 1, "hEven": 91000, "pTran": 200, "qTitTran": 3, "canceled": 0},
        ]
    }
    with gzip.open(opt_raw_dir / f"{trade_date}.json.gz", "wt", encoding="utf-8") as stream:
        json.dump(raw_trade_payload, stream)

    # Non-date raw endpoint file must be ignored by catalog scanning.
    with gzip.open(opt_raw_dir / "daily_history_all.json.gz", "wt", encoding="utf-8") as stream:
        json.dump({"closingPriceDaily": [{"dEven": 20260512}]}, stream)

    # Dual-source contract: BOTH Parquet and raw exist -> Parquet must take precedence.
    both_raw_payload = {
        "tradeHistory": [
            {"dEven": 20260512, "nTran": 1, "hEven": 90500, "pTran": 111, "qTitTran": 1, "canceled": 0},
        ]
    }
    with gzip.open(opt_both_dir / f"{trade_date}.json.gz", "wt", encoding="utf-8") as stream:
        json.dump(both_raw_payload, stream)

    ts_tehran, ts_utc, epoch_sec = parse_tsetmc_timestamp(trade_date, 90500)
    store = PartitionedParquetStore(parquet_dir)
    store.write_ticks_partition(
        "2000011",
        trade_date,
        pd.DataFrame.from_records(
            [
                {
                    "ins_code": "2000011",
                    "symbol": "ضفول211",
                    "instrument_kind": "OPTION",
                    "underlying_ticker": "فولاد",
                    "trade_date": trade_date,
                    "d_even": int(trade_date),
                    "n_tran": 7,
                    "h_even": 90500,
                    "time_tehran": ts_tehran.strftime("%H:%M:%S"),
                    "ts_tehran_iso": ts_tehran.isoformat(),
                    "ts_utc": pd.Timestamp(ts_utc),
                    "epoch_sec": epoch_sec,
                    "price": 555.0,
                    "volume": 2,
                    "trade_value": 1_110_000.0,
                    "canceled": 0,
                    "i_anu_tran": 0,
                }
            ]
        ),
    )

    cfg = MLConfig(
        data_root=tmp_path,
        raw_data_dir=raw_dir,
        parquet_data_dir=parquet_dir,
        snapshot_dir=snapshot_dir,
        ml_artifacts_dir=ml_dir,
    )

    catalog = MarketCatalog(config=cfg, prefer_db=False)
    assert catalog.has_ticks("2000010", trade_date) is True
    assert catalog.get_tick_source("2000010", trade_date) == "raw"
    assert catalog.get_tick_source("2000011", trade_date) == "parquet"
    assert ("2000010", trade_date) in catalog.tick_partitions
    assert ("2000011", trade_date) in catalog.tick_partitions
    assert catalog.parquet_option_tick_count == 1
    assert catalog.raw_only_option_tick_count == 1
    assert catalog.total_option_tick_count == 2
    assert len(catalog.get_option_tick_partitions()) == 2

    raw_df = catalog.load_clean_ticks("2000010", trade_date)
    assert list(raw_df["n_tran"]) == [1, 2, 3]
    assert list(raw_df["trade_value"]) == [600_000.0, 1_000_000.0, 600_000.0]
    assert "UTC" in str(raw_df["ts_utc"].dtype)
    assert raw_df["ts_utc"].is_monotonic_increasing

    # Verify Parquet precedence over raw
    pq_df = catalog.load_clean_ticks("2000011", trade_date)
    assert list(pq_df["n_tran"]) == [7]
    assert list(pq_df["price"]) == [555.0]

    active_days = catalog.get_active_contract_days(trade_dates=[trade_date], include_zero_trade=True)
    assert [
        (e.ins_code, e.has_tick_file, e.has_tick_partition, e.tick_source, e.is_zero_trade_day)
        for e in active_days
    ] == [
        ("2000010", True, True, "raw", False),
        ("2000011", True, True, "parquet", False),
    ]

    report = run_data_audit(config=cfg, prefer_db=False, save_report=True, max_sample_files=50)
    cat = report["catalog_summary"]
    assert cat["parquet_tick_count"] == 1
    assert cat["raw_only_tick_count"] == 1
    assert cat["total_tick_sources_count"] == 2
    assert cat["option_parquet_tick_count"] == 1
    assert cat["option_raw_only_tick_count"] == 1
    assert cat["option_total_tick_count"] == 2
    assert report["universe_summary"]["traded_contract_days"] == 2
    assert report["universe_summary"]["zero_trade_contract_days"] == 0
    assert report["tick_microstructure_sample"]["sampled_parquet_partitions"] == 1
    assert report["tick_microstructure_sample"]["sampled_raw_partitions"] == 1
    assert report["tick_microstructure_sample"]["total_clean_ticks_sampled"] == 4
    assert report["tick_microstructure_sample"]["pct_gaps_over_30m"] == 50.0
