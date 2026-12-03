"""
Data Quality & Completeness Validator.

Compares cleaned intraday tick counts per `(ins_code, trade_date)` against TSETMC's
authoritative daily summary trade count (`zTotTran` in `closingPriceDaily`).
Computes match percentages, flags discrepancies honestly (`PASS >= 98%`, `WARN 90-97.99%`,
`GAP < 90%`), persists a structured JSON report for `/data-quality`, and optionally
syncs quality rows into PostgreSQL.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from crawler.storage import load_raw_gz

logger = logging.getLogger("tsetmc.etl.quality")


@dataclass
class InstrumentDayQuality:
    ins_code: str
    symbol: str
    underlying_ticker: str
    instrument_kind: str
    trade_date: str
    expected_trades: int
    cleaned_ticks: int
    canceled_ticks: int
    duplicate_ticks: int
    missing_ticks: int
    match_pct: float
    status: str  # "PASS", "WARN", "GAP"
    note: str


@dataclass
class DatasetQualitySummary:
    generated_at_utc: str
    target_match_pct: float
    total_instrument_days: int
    passed_days: int
    warn_days: int
    gap_days: int
    total_expected_trades: int
    total_cleaned_ticks: int
    total_missing_ticks: int
    overall_match_pct: float
    meets_acceptance_criteria: bool
    records: list[dict[str, Any]]


def load_daily_expected_counts(raw_dir: Path, ins_code: str) -> dict[str, int]:
    """
    Read `{raw_dir}/{ins_code}/daily_history_all.json.gz` and return a mapping:
        `{trade_date_YYYYMMDD: zTotTran}`
    """
    daily_path = raw_dir / str(ins_code) / "daily_history_all.json.gz"
    if not daily_path.exists():
        return {}
    payload = load_raw_gz(daily_path)
    rows = payload.get("closingPriceDaily") or []
    result: dict[str, int] = {}
    for row in rows:
        d_even = str(row.get("dEven") or "").strip()
        if len(d_even) == 8:
            result[d_even] = int(row.get("zTotTran") or 0)
    return result


def evaluate_instrument_day_quality(
    ins_code: str,
    symbol: str,
    underlying_ticker: str,
    instrument_kind: str,
    trade_date: str,
    expected_trades: int,
    cleaned_ticks: int,
    canceled_ticks: int = 0,
    duplicate_ticks: int = 0,
    target_match_pct: float = 98.0,
) -> InstrumentDayQuality:
    """Compute exact tick-vs-daily match percentage and classification for one instrument-day."""
    if expected_trades <= 0:
        match_pct = 100.0 if cleaned_ticks == 0 else 100.0
        missing = 0
        status = "PASS"
        note = "Zero expected trades in daily summary"
    else:
        missing = max(0, expected_trades - cleaned_ticks)
        raw_ratio = (cleaned_ticks / expected_trades) * 100.0
        match_pct = round(min(100.0, raw_ratio), 4)
        if match_pct >= target_match_pct:
            status = "PASS"
            note = "Exact match" if missing == 0 else f"Within tolerance ({missing} tick delta)"
        elif match_pct >= 90.0:
            status = "WARN"
            note = f"Minor tick discrepancy: {missing} of {expected_trades} trades missing"
        else:
            status = "GAP"
            note = f"Significant tick gap: {missing} of {expected_trades} trades missing"

    return InstrumentDayQuality(
        ins_code=str(ins_code),
        symbol=str(symbol),
        underlying_ticker=str(underlying_ticker),
        instrument_kind=str(instrument_kind),
        trade_date=str(trade_date),
        expected_trades=int(expected_trades),
        cleaned_ticks=int(cleaned_ticks),
        canceled_ticks=int(canceled_ticks),
        duplicate_ticks=int(duplicate_ticks),
        missing_ticks=int(missing),
        match_pct=float(match_pct),
        status=status,
        note=note,
    )


def build_and_save_quality_report(
    records: list[InstrumentDayQuality],
    report_path: Path,
    target_match_pct: float = 98.0,
    database_url: Optional[str] = None,
) -> DatasetQualitySummary:
    """
    Aggregate all instrument-day quality records, write `quality_report.json`, and
    optionally persist records to PostgreSQL (`market_dataqualityreport`).
    """
    total_days = len(records)
    passed_days = sum(1 for r in records if r.status == "PASS")
    warn_days = sum(1 for r in records if r.status == "WARN")
    gap_days = sum(1 for r in records if r.status == "GAP")

    tot_expected = sum(r.expected_trades for r in records)
    tot_cleaned = sum(r.cleaned_ticks for r in records)
    tot_missing = sum(r.missing_ticks for r in records)

    overall_pct = round((tot_cleaned / max(1, tot_expected)) * 100.0, 4) if tot_expected > 0 else 100.0
    meets_criteria = overall_pct >= target_match_pct

    # Sort records so any discrepancies/gaps appear prominently first, followed by chronological order
    sorted_records = sorted(
        records,
        key=lambda r: (0 if r.missing_ticks > 0 else 1, r.trade_date, r.ins_code),
    )

    summary = DatasetQualitySummary(
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        target_match_pct=target_match_pct,
        total_instrument_days=total_days,
        passed_days=passed_days,
        warn_days=warn_days,
        gap_days=gap_days,
        total_expected_trades=tot_expected,
        total_cleaned_ticks=tot_cleaned,
        total_missing_ticks=tot_missing,
        overall_match_pct=overall_pct,
        meets_acceptance_criteria=meets_criteria,
        records=[asdict(r) for r in sorted_records],
    )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(asdict(summary), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if database_url:
        _sync_quality_to_postgres(database_url, sorted_records)

    return summary


def _sync_quality_to_postgres(database_url: str, records: list[InstrumentDayQuality]) -> None:
    """Upsert quality audit rows into PostgreSQL if database is reachable."""
    try:
        import psycopg
    except ImportError:
        return

    upsert_sql = """
    INSERT INTO market_dataqualityreport (
        ins_code, symbol, underlying_ticker, instrument_kind, trade_date,
        expected_trades, cleaned_ticks, canceled_ticks, duplicate_ticks,
        missing_ticks, match_pct, status, note, checked_at
    )
    VALUES (
        %(ins_code)s, %(symbol)s, %(underlying_ticker)s, %(instrument_kind)s, %(trade_date)s,
        %(expected_trades)s, %(cleaned_ticks)s, %(canceled_ticks)s, %(duplicate_ticks)s,
        %(missing_ticks)s, %(match_pct)s, %(status)s, %(note)s, NOW()
    )
    ON CONFLICT (ins_code, trade_date) DO UPDATE SET
        symbol = EXCLUDED.symbol,
        underlying_ticker = EXCLUDED.underlying_ticker,
        expected_trades = EXCLUDED.expected_trades,
        cleaned_ticks = EXCLUDED.cleaned_ticks,
        canceled_ticks = EXCLUDED.canceled_ticks,
        duplicate_ticks = EXCLUDED.duplicate_ticks,
        missing_ticks = EXCLUDED.missing_ticks,
        match_pct = EXCLUDED.match_pct,
        status = EXCLUDED.status,
        note = EXCLUDED.note,
        checked_at = NOW();
    """
    try:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                if records:
                    cur.executemany(upsert_sql, [asdict(rec) for rec in records])
            conn.commit()
    except Exception as exc:
        logger.warning("Skipping PostgreSQL quality sync (DB unavailable): %s", exc)
