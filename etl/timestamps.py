"""
Timezone-aware timestamp conversion utilities for TSETMC tick data.

TSETMC represents trade dates as integer `dEven` (e.g., `20230524`) and local Tehran
clock times as integer `hEven` without leading zeros (e.g., `90005` -> `09:00:05`,
`104045` -> `10:40:45`).

This module converts `(dEven, hEven)` pairs into:
  - `ts_tehran`: localized `Asia/Tehran` datetime (respecting historical DST rules)
  - `ts_utc`: UTC datetime
  - `epoch_sec`: integer Unix timestamp in UTC (for TradingView Lightweight Charts)
"""

from __future__ import annotations

from datetime import datetime
from typing import Tuple

import pytz

TEHRAN_TZ = pytz.timezone("Asia/Tehran")
UTC_TZ = pytz.UTC


def parse_tsetmc_timestamp(d_even: int | str, h_even: int | str) -> Tuple[datetime, datetime, int]:
    """
    Convert TSETMC `dEven` (YYYYMMDD) and `hEven` (HMMSS or HHMMSS) into
    `(ts_tehran, ts_utc, epoch_sec)`.

    Examples:
        parse_tsetmc_timestamp(20230524, 90005)
          -> 2023-05-24 09:00:05+03:30, 2023-05-24 05:30:05+00:00, 1684906205
        parse_tsetmc_timestamp(20230524, 104045)
          -> 2023-05-24 10:40:45+03:30, 2023-05-24 07:10:45+00:00, 1684912245
    """
    d_str = str(d_even).strip()
    if len(d_str) != 8 or not d_str.isdigit():
        raise ValueError(f"Invalid TSETMC dEven date: {d_even!r}")

    h_int = int(h_even)
    h_str = f"{h_int:06d}"
    if len(h_str) != 6:
        raise ValueError(f"Invalid TSETMC hEven time: {h_even!r}")

    year = int(d_str[0:4])
    month = int(d_str[4:6])
    day = int(d_str[6:8])

    hour = int(h_str[0:2])
    minute = int(h_str[2:4])
    second = int(h_str[4:6])

    naive_dt = datetime(year, month, day, hour, minute, second)
    ts_tehran = TEHRAN_TZ.localize(naive_dt, is_dst=None)
    ts_utc = ts_tehran.astimezone(UTC_TZ)
    epoch_sec = int(ts_utc.timestamp())
    return ts_tehran, ts_utc, epoch_sec


def format_tehran_time(ts_utc: datetime) -> str:
    """Format a UTC datetime as `HH:MM:SS` in `Asia/Tehran`."""
    if ts_utc.tzinfo is None:
        ts_utc = UTC_TZ.localize(ts_utc)
    return ts_utc.astimezone(TEHRAN_TZ).strftime("%H:%M:%S")
