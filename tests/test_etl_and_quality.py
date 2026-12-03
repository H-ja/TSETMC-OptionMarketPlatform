"""
Tests for ETL tick cleaning, timestamp timezone conversion, chronological sorting,
point-in-time `as-of` joins, continuous series gap forward-filling, multi-timeframe
OHLCV candles, and >= 98% data quality validation.
"""

from __future__ import annotations

import json
import pandas as pd

from etl.asof_join import align_option_ticks_with_underlying
from etl.cleaner import clean_trade_history_payload
from etl.continuous import build_continuous_1m_series, resample_ohlcv_candles
from etl.config import EtlConfig
from etl.parquet_store import PartitionedParquetStore
from etl.timestamps import parse_tsetmc_timestamp


def test_tsetmc_timestamp_parsing() -> None:
    """Verify integer dEven + unpadded hEven convert accurately to Asia/Tehran and UTC."""
    ts_tehran, ts_utc, epoch_sec = parse_tsetmc_timestamp(20230524, 90005)
    assert ts_tehran.strftime("%Y-%m-%d %H:%M:%S") == "2023-05-24 09:00:05"
    assert ts_utc.strftime("%Y-%m-%d %H:%M:%S") == "2023-05-24 05:30:05"
    assert epoch_sec == int(ts_utc.timestamp())

    ts_tehran_2, ts_utc_2, _ = parse_tsetmc_timestamp(20230524, 104045)
    assert ts_tehran_2.strftime("%H:%M:%S") == "10:40:45"
    assert ts_utc_2.strftime("%H:%M:%S") == "07:10:45"


def test_clean_trade_history_sorts_chronologically_and_filters_canceled() -> None:
    """TSETMC returns trades newest-to-oldest; cleaner must sort ascending & drop canceled rows."""
    raw_payload = {
        "tradeHistory": [
            {"dEven": 20250219, "nTran": 3, "hEven": 122500, "pTran": 210, "qTitTran": 15, "canceled": 0},
            {"dEven": 20250219, "nTran": 99, "hEven": 110000, "pTran": 999, "qTitTran": 10, "canceled": 1},
            {"dEven": 20250219, "nTran": 2, "hEven": 101530, "pTran": 200, "qTitTran": 20, "canceled": 0},
            {"dEven": 20250219, "nTran": 1, "hEven": 90005, "pTran": 190, "qTitTran": 10, "canceled": 0},
            # Duplicate of nTran=1
            {"dEven": 20250219, "nTran": 1, "hEven": 90005, "pTran": 190, "qTitTran": 10, "canceled": 0},
        ]
    }
    df, stats = clean_trade_history_payload(
        payload=raw_payload,
        ins_code="91010050014",
        trade_date="20250219",
        symbol="ضفول1005",
        instrument_kind="OPTION",
        underlying_ticker="فولاد",
        contract_size=1000,
    )
    assert stats.raw_count == 5
    assert stats.canceled_count == 1
    assert stats.duplicate_count == 1
    assert stats.clean_count == 3

    # Strictly ascending chronological order
    assert list(df["n_tran"]) == [1, 2, 3]
    assert list(df["time_tehran"]) == ["09:00:05", "10:15:30", "12:25:00"]
    assert list(df["price"]) == [190.0, 200.0, 210.0]
    # Trade value = price * volume * 1000
    assert list(df["trade_value"]) == [1_900_000.0, 4_000_000.0, 3_150_000.0]


def test_asof_join_and_continuous_candles_with_liquidity_gap() -> None:
    """
    Verify backward `as-of` alignment with underlying spot and continuous 1m forward-filling
    across a 38-minute zero-trade gap, followed by 5m/15m/1h OHLCV candle resampling.
    """
    und_payload = {
        "tradeHistory": [
            {"dEven": 20250219, "nTran": 2, "hEven": 105000, "pTran": 4900, "qTitTran": 1000, "canceled": 0},
            {"dEven": 20250219, "nTran": 1, "hEven": 90500, "pTran": 4750, "qTitTran": 1000, "canceled": 0},
        ]
    }
    opt_payload = {
        "tradeHistory": [
            # Trade after 38-min gap (10:10 -> 10:48): latest underlying trade <= 10:48 is 09:05 (4750), NOT 10:50 (4900)!
            {"dEven": 20250219, "nTran": 2, "hEven": 104800, "pTran": 220, "qTitTran": 10, "canceled": 0},
            {"dEven": 20250219, "nTran": 1, "hEven": 101000, "pTran": 180, "qTitTran": 5, "canceled": 0},
        ]
    }
    und_df, _ = clean_trade_history_payload(und_payload, "46348559193224090", "20250219", "فولاد", "UNDERLYING")
    opt_df, _ = clean_trade_history_payload(opt_payload, "91010050014", "20250219", "ضفول1005", "OPTION", "فولاد", 1000)

    joined = align_option_ticks_with_underlying(
        option_ticks=opt_df,
        underlying_ticks=und_df,
        option_type="CALL",
        strike_price=4800.0,
        # This fixture intentionally verifies backward alignment across a 65-minute gap.
        # Production defaults remain bounded to five minutes to avoid stale spot reuse.
        max_staleness="2h",
    )
    # Both option trades occurred before 10:50:00, so both must align to 4750 (no look-ahead bias!)
    assert list(joined["underlying_price"]) == [4750.0, 4750.0]
    assert list(joined["moneyness_status"]) == ["ATM", "ATM"]

    cont_1m = build_continuous_1m_series(
        ticks_df=joined,
        ins_code="91010050014",
        trade_date="20250219",
        symbol="ضفول1005",
        config=EtlConfig(max_ffill_minutes=240),
    )
    # 09:00 through 12:30 inclusive = 211 one-minute bars
    assert len(cont_1m) == 211
    assert cont_1m["is_synthetic_ffill"].sum() == 209

    for tf, expected_bars in [("1m", 211), ("5m", 29), ("15m", 11), ("1h", 3)]:
        candles = resample_ohlcv_candles(cont_1m, timeframe=tf)
        assert len(candles) == expected_bars
        valid_ohlc = candles["high"].notna() & candles["low"].notna()
        assert valid_ohlc.any()
        assert (candles.loc[valid_ohlc, "high"] >= candles.loc[valid_ohlc, "low"]).all()


def test_end_to_end_fixture_etl_and_quality_acceptance(pipeline_workspace: dict) -> None:
    """
    Validate full end-to-end seed fixture -> ETL -> Parquet/DuckDB -> Quality Report pipeline
    achieves >= 98% match rate and preserves honest discrepancy audit rows.
    """
    etl_summary = pipeline_workspace["etl_summary"]
    assert etl_summary.underlyings_processed == 5
    assert etl_summary.contracts_processed == 42
    assert etl_summary.overall_match_pct >= 98.0
    assert etl_summary.meets_acceptance_criteria is True

    quality_json = json.loads(
        (pipeline_workspace["quality_dir"] / "quality_report.json").read_text(encoding="utf-8")
    )
    assert quality_json["total_missing_ticks"] == 1
    assert quality_json["overall_match_pct"] > 99.9

    store = PartitionedParquetStore(pipeline_workspace["parquet_dir"])
    ticks = store.query_ticks("91010050014", trade_date="20250219", limit=100)
    assert len(ticks) > 0
    # Verify chronological ascending timestamps in Parquet store
    epochs = [t["epoch_sec"] for t in ticks]
    assert epochs == sorted(epochs)

    candles_5m = store.query_candles("91010050014", timeframe="5m", trade_date="20250219")
    assert len(candles_5m) == 43


def test_query_candles_reads_legacy_gzip_jsonl(tmp_path, monkeypatch) -> None:
    """Legacy bundles may contain gzip JSONL files named .parquet; read them safely."""
    import etl.parquet_store as parquet_store_module

    store = PartitionedParquetStore(tmp_path)
    target = store.candles_root / "timeframe=5m" / "ins_code=91010050014" / "part-0.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    legacy = pd.DataFrame([
        {"ins_code": "91010050014", "trade_date": "20250219", "time": 1, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 5},
        {"ins_code": "91010050014", "trade_date": "20250219", "time": 2, "open": 11, "high": 13, "low": 10, "close": 12, "volume": 7},
    ])
    legacy.to_json(target, orient="records", lines=True, compression="gzip")

    # Simulate the Docker image where both libraries are installed. The file itself
    # is still legacy gzip-JSONL, so DuckDB must not be asked to read it as Parquet.
    monkeypatch.setattr(parquet_store_module, "HAS_DUCKDB", True)
    monkeypatch.setattr(parquet_store_module, "HAS_PYARROW", True)
    rows = store.query_candles("91010050014", timeframe="5m", trade_date="20250219")
    assert len(rows) == 2
    assert [row["time"] for row in rows] == [1, 2]
