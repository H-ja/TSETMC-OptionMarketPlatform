"""
Raw TSETMC tick parser, validator, deduplicator, and chronological sorter.

Key domain transformations:
  1. Unpacks raw `.json.gz` `tradeHistory` arrays.
  2. Preserves all TSETMC trade attributes (`nTran`, `hEven`, `pTran`, `qTitTran`,
     `qTitNgJ`, `iSensVarP`, `pPhNm`, `pPbNm`, `iAnuTran`, `xqVarDJ`, `canceled`).
  3. Excludes canceled/annulled trades (`canceled == 1` or `iAnuTran != 0`).
  4. Converts `(dEven, hEven)` to `Asia/Tehran` and `UTC` (`ts_utc`, `epoch_sec`).
  5. Deduplicates by `(dEven, nTran, hEven)` and sorts chronologically ascending
     (TSETMC delivers trades newest-to-oldest).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from crawler.storage import load_raw_gz
from etl.timestamps import parse_tsetmc_timestamp

logger = logging.getLogger("tsetmc.etl.cleaner")

CLEAN_TICK_COLUMNS = [
    "ins_code",
    "symbol",
    "instrument_kind",
    "underlying_ticker",
    "trade_date",
    "d_even",
    "n_tran",
    "h_even",
    "time_tehran",
    "ts_tehran_iso",
    "ts_utc",
    "epoch_sec",
    "price",
    "volume",
    "trade_value",
    "q_tit_ng_j",
    "i_sens_var_p",
    "p_ph_nm",
    "p_pb_nm",
    "i_anu_tran",
    "xq_var_dj",
    "canceled",
]


@dataclass
class TickCleanStats:
    raw_count: int
    canceled_count: int
    duplicate_count: int
    clean_count: int


def clean_trade_history_payload(
    payload: dict[str, Any],
    ins_code: str,
    trade_date: str,
    symbol: str = "",
    instrument_kind: str = "OPTION",
    underlying_ticker: str = "",
    contract_size: int = 1,
) -> tuple[pd.DataFrame, TickCleanStats]:
    """
    Parse and clean a single TSETMC `GetTradeHistory` JSON dictionary into a
    chronologically sorted `pandas.DataFrame`.
    """
    raw_rows = payload.get("tradeHistory") or []
    raw_count = len(raw_rows)

    if raw_count == 0:
        empty_df = pd.DataFrame(columns=CLEAN_TICK_COLUMNS)
        return empty_df, TickCleanStats(0, 0, 0, 0)

    records: list[dict[str, Any]] = []
    canceled_count = 0

    for row in raw_rows:
        canceled = int(row.get("canceled") or 0)
        i_anu_tran = int(row.get("iAnuTran") or 0)
        if canceled == 1 or i_anu_tran != 0:
            canceled_count += 1
            continue

        d_even = int(row.get("dEven") or trade_date)
        h_even = int(row.get("hEven") or 0)
        n_tran = int(row.get("nTran") or 0)
        price = float(row.get("pTran") or 0.0)
        volume = int(row.get("qTitTran") or 0)

        if price <= 0 or volume <= 0:
            continue

        try:
            ts_tehran, ts_utc, epoch_sec = parse_tsetmc_timestamp(d_even, h_even)
        except ValueError as exc:
            logger.warning("Skipping malformed timestamp (%s, %s) for %s: %s", d_even, h_even, ins_code, exc)
            continue

        multiplier = contract_size if instrument_kind == "OPTION" else 1
        trade_value = float(price * volume * multiplier)

        records.append(
            {
                "ins_code": str(ins_code),
                "symbol": str(symbol),
                "instrument_kind": str(instrument_kind),
                "underlying_ticker": str(underlying_ticker),
                "trade_date": str(d_even),
                "d_even": d_even,
                "n_tran": n_tran,
                "h_even": h_even,
                "time_tehran": ts_tehran.strftime("%H:%M:%S"),
                "ts_tehran_iso": ts_tehran.isoformat(),
                "ts_utc": pd.Timestamp(ts_utc),
                "epoch_sec": epoch_sec,
                "price": price,
                "volume": volume,
                "trade_value": trade_value,
                "q_tit_ng_j": int(row.get("qTitNgJ") or 0),
                "i_sens_var_p": str(row.get("iSensVarP") or "").replace("\x00", "").strip(),
                "p_ph_nm": float(row.get("pPhNm") if row.get("pPhNm") is not None else (row.get("pPhSeaCotJ") or 0.0)),
                "p_pb_nm": float(row.get("pPbNm") if row.get("pPbNm") is not None else (row.get("pPbSeaCotJ") or 0.0)),
                "i_anu_tran": i_anu_tran,
                "xq_var_dj": float(row.get("xqVarDJ") if row.get("xqVarDJ") is not None else (row.get("xqVarPJDrPRf") or 0.0)),
                "canceled": canceled,
            }
        )

    if not records:
        empty_df = pd.DataFrame(columns=CLEAN_TICK_COLUMNS)
        return empty_df, TickCleanStats(raw_count, canceled_count, 0, 0)

    df = pd.DataFrame.from_records(records)
    before_dedup = len(df)
    df = df.drop_duplicates(subset=["d_even", "n_tran", "h_even"], keep="last")
    duplicate_count = before_dedup - len(df)

    # TSETMC returns trades newest-to-oldest; sort strictly ascending chronologically
    df = df.sort_values(by=["ts_utc", "n_tran"], ascending=[True, True]).reset_index(drop=True)

    return df, TickCleanStats(
        raw_count=raw_count,
        canceled_count=canceled_count,
        duplicate_count=duplicate_count,
        clean_count=len(df),
    )


def clean_raw_tick_file(
    gz_path: Path,
    ins_code: str,
    trade_date: str,
    symbol: str = "",
    instrument_kind: str = "OPTION",
    underlying_ticker: str = "",
    contract_size: int = 1,
) -> tuple[pd.DataFrame, TickCleanStats]:
    """Load a `.json.gz` file and return cleaned chronological ticks."""
    payload = load_raw_gz(gz_path)
    return clean_trade_history_payload(
        payload=payload,
        ins_code=ins_code,
        trade_date=trade_date,
        symbol=symbol,
        instrument_kind=instrument_kind,
        underlying_ticker=underlying_ticker,
        contract_size=contract_size,
    )
