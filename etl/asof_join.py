"""Point-in-time backward as-of alignment; never backfill from a future print."""
from __future__ import annotations

import pandas as pd


def align_option_ticks_with_underlying(
    option_ticks: pd.DataFrame,
    underlying_ticks: pd.DataFrame,
    option_type: str,
    strike_price: float,
    fallback_spot: float | None = None,
    max_staleness: str | pd.Timedelta | None = "5min",
) -> pd.DataFrame:
    """Align option prints to the latest underlying print at or before each option print.

    No backfill is performed before the first underlying print. `max_staleness` bounds
    reuse of an old spot; set it to None only when the caller explicitly accepts unbounded
    staleness. Missing spot values remain NaN and receive `UNAVAILABLE` moneyness.
    """
    if option_ticks is None or option_ticks.empty:
        return option_ticks.copy() if option_ticks is not None else pd.DataFrame()
    if option_type.upper() not in {"CALL", "PUT"}:
        raise ValueError("option_type must be CALL or PUT")
    if strike_price <= 0:
        raise ValueError("strike_price must be positive")

    opt_df = option_ticks.copy()
    opt_df["ts_utc"] = pd.to_datetime(opt_df["ts_utc"], utc=True)
    opt_df = opt_df.sort_values("ts_utc").reset_index(drop=True)

    if underlying_ticks is not None and not underlying_ticks.empty:
        required = {"ts_utc", "price"}
        missing = required - set(underlying_ticks.columns)
        if missing:
            raise ValueError(f"underlying_ticks missing columns: {sorted(missing)}")
        und_df = underlying_ticks.copy()
        und_df["ts_utc"] = pd.to_datetime(und_df["ts_utc"], utc=True)
        if "time_tehran" not in und_df.columns:
            und_df["time_tehran"] = ""
        und_df = (
            und_df[["ts_utc", "price", "time_tehran"]]
            .dropna(subset=["ts_utc", "price"])
            .sort_values("ts_utc")
            .rename(columns={"price": "underlying_price", "time_tehran": "underlying_time_tehran"})
            .reset_index(drop=True)
        )
        tolerance = pd.Timedelta(max_staleness) if isinstance(max_staleness, str) else max_staleness
        if tolerance is not None and tolerance <= pd.Timedelta(0):
            raise ValueError("max_staleness must be positive or None")
        merged = pd.merge_asof(
            opt_df, und_df, on="ts_utc", direction="backward",
            allow_exact_matches=True, tolerance=tolerance,
        )
    else:
        merged = opt_df.copy()
        merged["underlying_price"] = float(fallback_spot) if fallback_spot is not None and fallback_spot > 0 else float("nan")
        merged["underlying_time_tehran"] = ""

    spot = pd.to_numeric(merged["underlying_price"], errors="coerce")
    strike = float(strike_price)
    is_call = option_type.upper() == "CALL"
    raw_intrinsic = (spot - strike) if is_call else (strike - spot)
    intrinsic = raw_intrinsic.clip(lower=0.0)
    signed_moneyness = (raw_intrinsic / strike) * 100.0

    merged["intrinsic_value"] = intrinsic.round(2)
    option_price = pd.to_numeric(merged["price"], errors="coerce")
    merged["time_value"] = (option_price - intrinsic).clip(lower=0.0).round(2)
    merged["moneyness_pct"] = signed_moneyness.round(3)

    def classify(value: float) -> str:
        if pd.isna(value):
            return "UNAVAILABLE"
        if abs(value) <= 1.5:
            return "ATM"
        return "ITM" if value > 0 else "OTM"

    merged["moneyness_status"] = merged["moneyness_pct"].apply(classify)
    return merged
