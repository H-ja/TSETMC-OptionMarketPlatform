"""
Continuous Intraday Price Series & Multi-Timeframe OHLCV Candle Builder.

Iranian options frequently experience multi-minute liquidity gaps (e.g., 30-45 minutes
with zero executed trades). To support quantitative backtesting and uninterrupted charting:
  1. `build_continuous_1m_series()` projects sparse tick trades onto a uniform 1-minute
     grid spanning the TSE session (`09:00` to `12:30` Asia/Tehran = 211 minute bars/day).
  2. Empty minutes forward-fill (`ffill`) the last discovered market price and set
     `is_synthetic_ffill = True`, `volume = 0`, `trade_count = 0`.
  3. Computes normalized price series (`norm_price = 100 * close / session_open`) and
     aligns the continuous underlying close (`underlying_close`) on every 1-minute bar.
  4. `resample_ohlcv_candles()` aggregates the continuous 1-minute grid into clean
     `1m`, `5m`, `15m`, and `1h` OHLCV bars formatted for TradingView `lightweight-charts`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd
import pytz

from etl.config import EtlConfig

TEHRAN_TZ = pytz.timezone("Asia/Tehran")
UTC_TZ = pytz.UTC

TIMEFRAME_TO_PANDAS_RULE: dict[str, str] = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "1h": "60min",
}


def _session_minute_index_utc(trade_date: str, cfg: EtlConfig) -> pd.DatetimeIndex:
    """Create a 1-minute UTC DatetimeIndex covering 09:00..12:30 Asia/Tehran for `trade_date`."""
    y, m, d = int(trade_date[:4]), int(trade_date[4:6]), int(trade_date[6:8])
    start_tehran = TEHRAN_TZ.localize(
        datetime(y, m, d, cfg.session_start_hour, cfg.session_start_minute, 0)
    )
    end_tehran = TEHRAN_TZ.localize(
        datetime(y, m, d, cfg.session_end_hour, cfg.session_end_minute, 0)
    )
    idx_tehran = pd.date_range(start=start_tehran, end=end_tehran, freq="1min")
    return idx_tehran.tz_convert(UTC_TZ)


def build_continuous_1m_series(
    ticks_df: pd.DataFrame,
    ins_code: str,
    trade_date: str,
    symbol: str = "",
    prev_close: Optional[float] = None,
    underlying_1m_df: Optional[pd.DataFrame] = None,
    config: Optional[EtlConfig] = None,
) -> pd.DataFrame:
    """
    Construct a continuous 1-minute price series across the entire TSE trading session,
    forward-filling sparse trading gaps and normalizing historical returns.
    """
    cfg = config or EtlConfig()
    grid_utc = _session_minute_index_utc(trade_date, cfg)
    grid_df = pd.DataFrame({"ts_utc": grid_utc})

    if ticks_df is not None and not ticks_df.empty:
        df = ticks_df.copy()
        df["ts_utc"] = pd.to_datetime(df["ts_utc"], utc=True)
        df["bar_ts"] = df["ts_utc"].dt.floor("1min")
        df["pv"] = df["price"].astype(float) * df["volume"].astype(float)

        agg = (
            df.groupby("bar_ts", as_index=False)
            .agg(
                open=("price", "first"),
                high=("price", "max"),
                low=("price", "min"),
                close=("price", "last"),
                volume=("volume", "sum"),
                trade_value=("trade_value", "sum"),
                trade_count=("price", "count"),
                pv_sum=("pv", "sum"),
            )
            .rename(columns={"bar_ts": "ts_utc"})
        )
        agg["vwap"] = (agg["pv_sum"] / agg["volume"].clip(lower=1)).round(2)
        agg = agg.drop(columns=["pv_sum"])
        merged = pd.merge(grid_df, agg, on="ts_utc", how="left")
    else:
        merged = grid_df.copy()
        for col in ("open", "high", "low", "close", "volume", "trade_value", "trade_count", "vwap"):
            merged[col] = float("nan")

    merged["is_synthetic_ffill"] = merged["close"].isna()

    # Use the official previous close only as the session-opening seed, then forward-fill
    # for a bounded number of minutes. Never backfill from a future trade or carry a price
    # indefinitely through long intraday liquidity gaps.
    seed_price = prev_close if (prev_close is not None and prev_close > 0) else None
    if seed_price is not None and len(merged) and pd.isna(merged.loc[0, "close"]):
        merged.loc[0, "close"] = float(seed_price)
        for price_col in ("open", "high", "low", "vwap"):
            if pd.isna(merged.loc[0, price_col]):
                merged.loc[0, price_col] = float(seed_price)
    max_fill = max(1, int(cfg.max_ffill_minutes))
    merged["close"] = merged["close"].ffill(limit=max_fill)

    # Synthetic OHLC values are populated only where a valid bounded close exists.
    for price_col in ("open", "high", "low", "vwap"):
        merged[price_col] = merged[price_col].fillna(merged["close"])

    merged["volume"] = merged["volume"].fillna(0).astype("int64")
    merged["trade_value"] = merged["trade_value"].fillna(0.0).astype("float64")
    merged["trade_count"] = merged["trade_count"].fillna(0).astype("int64")

    # Normalized price series (Base 100 at session open)
    first_open = float(merged["open"].iloc[0]) if len(merged) > 0 else 0.0
    if first_open > 0:
        merged["norm_price"] = ((merged["close"] / first_open) * 100.0).round(4)
    else:
        merged["norm_price"] = 100.0

    # Attach aligned continuous underlying close if provided
    if underlying_1m_df is not None and not underlying_1m_df.empty:
        u_sub = underlying_1m_df[["ts_utc", "close"]].rename(columns={"close": "underlying_close"})
        merged = pd.merge(merged, u_sub, on="ts_utc", how="left")
        merged["underlying_close"] = merged["underlying_close"].ffill(limit=max_fill)
    elif ticks_df is not None and "underlying_price" in ticks_df.columns and not ticks_df.empty:
        df_u = ticks_df.copy()
        df_u["ts_utc"] = pd.to_datetime(df_u["ts_utc"], utc=True).dt.floor("1min")
        u_bar = df_u.groupby("ts_utc", as_index=False)["underlying_price"].last().rename(
            columns={"underlying_price": "underlying_close"}
        )
        merged = pd.merge(merged, u_bar, on="ts_utc", how="left")
        merged["underlying_close"] = merged["underlying_close"].ffill(limit=max_fill)
    else:
        merged["underlying_close"] = 0.0

    merged["ins_code"] = str(ins_code)
    merged["symbol"] = str(symbol)
    merged["trade_date"] = str(trade_date)
    merged["epoch_sec"] = (merged["ts_utc"].astype("int64") // 10**9).astype("int64")
    merged["ts_tehran_iso"] = merged["ts_utc"].dt.tz_convert(TEHRAN_TZ).astype(str)

    ordered_cols = [
        "ins_code",
        "symbol",
        "trade_date",
        "ts_utc",
        "ts_tehran_iso",
        "epoch_sec",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "trade_value",
        "trade_count",
        "vwap",
        "norm_price",
        "underlying_close",
        "is_synthetic_ffill",
    ]
    return merged[ordered_cols]


def resample_ohlcv_candles(
    continuous_1m_df: pd.DataFrame,
    timeframe: str = "5m",
) -> pd.DataFrame:
    """
    Aggregate a continuous 1-minute series (spanning one or multiple days) into
    `1m`, `5m`, `15m`, or `1h` OHLCV candles without bridging across overnight gaps.
    """
    if timeframe not in TIMEFRAME_TO_PANDAS_RULE:
        raise ValueError(f"Unsupported timeframe {timeframe!r}. Choose from {list(TIMEFRAME_TO_PANDAS_RULE)}")

    if continuous_1m_df.empty:
        return pd.DataFrame(
            columns=[
                "ins_code",
                "symbol",
                "timeframe",
                "trade_date",
                "ts_utc",
                "ts_tehran_iso",
                "time",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "trade_value",
                "trade_count",
                "underlying_close",
                "synthetic_bars",
            ]
        )

    df = continuous_1m_df.copy()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], utc=True)
    df = df.sort_values("ts_utc").reset_index(drop=True)

    if timeframe == "1m":
        out = df.copy()
        out["timeframe"] = "1m"
        out["time"] = out["epoch_sec"]
        out["synthetic_bars"] = out["is_synthetic_ffill"].astype(int)
        return out[
            [
                "ins_code",
                "symbol",
                "timeframe",
                "trade_date",
                "ts_utc",
                "ts_tehran_iso",
                "time",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "trade_value",
                "trade_count",
                "underlying_close",
                "synthetic_bars",
            ]
        ]

    rule = TIMEFRAME_TO_PANDAS_RULE[timeframe]
    ins_code = str(df["ins_code"].iloc[0])
    symbol = str(df["symbol"].iloc[0])

    # Resample within each trading day independently so overnight gaps produce no empty bars
    candle_chunks: list[pd.DataFrame] = []
    for trade_date, day_df in df.groupby("trade_date", sort=True):
        day_indexed = day_df.set_index("ts_utc")
        # Anchor bins to 09:00 Asia/Tehran so 1h bars align cleanly to 09:00, 10:00, 11:00, 12:00
        day_tehran = day_indexed.tz_convert(TEHRAN_TZ)
        resampled = (
            day_tehran.resample(rule, origin="start_day")
            .agg(
                open=("open", "first"),
                high=("high", "max"),
                low=("low", "min"),
                close=("close", "last"),
                volume=("volume", "sum"),
                trade_value=("trade_value", "sum"),
                trade_count=("trade_count", "sum"),
                underlying_close=("underlying_close", "last"),
                synthetic_bars=("is_synthetic_ffill", "sum"),
            )
            .dropna(subset=["close"])
        )
        resampled = resampled.tz_convert(UTC_TZ).reset_index()
        resampled["ins_code"] = ins_code
        resampled["symbol"] = symbol
        resampled["timeframe"] = timeframe
        resampled["trade_date"] = str(trade_date)
        resampled["time"] = (resampled["ts_utc"].astype("int64") // 10**9).astype("int64")
        resampled["ts_tehran_iso"] = resampled["ts_utc"].dt.tz_convert(TEHRAN_TZ).astype(str)
        candle_chunks.append(resampled)

    if not candle_chunks:
        return pd.DataFrame()

    combined = pd.concat(candle_chunks, ignore_index=True)
    return combined[
        [
            "ins_code",
            "symbol",
            "timeframe",
            "trade_date",
            "ts_utc",
            "ts_tehran_iso",
            "time",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "trade_value",
            "trade_count",
            "underlying_close",
            "synthetic_bars",
        ]
    ]
