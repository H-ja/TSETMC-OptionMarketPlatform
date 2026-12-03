"""
Unit tests for TSETMC contract discovery, Persian metadata parsing, Jalali calendar
generation, Tehran Market Hours Guard, IP-block Circuit Breaker, and atomic .json.gz storage.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator, Type
import pytz

from crawler.config import CrawlerConfig
from crawler.discovery import (
    UNDERLYING_UNIVERSE_25,
    generate_candidate_trading_dates,
    is_option_instrument_candidate,
    parse_option_instrument_metadata,
)
from crawler.guards import (
    BlockCircuitBreaker,
    IPBlockDetectedError,
    MarketHoursGuardError,
    enforce_market_hours_guard,
    is_tehran_market_open,
)
from crawler.jalali import format_jalali, gregorian_to_jalali, jalali_to_gregorian, parse_jalali_str
from crawler.storage import load_raw_gz, save_raw_gz


@contextmanager
def raises(expected_exc: Type[BaseException]) -> Iterator[None]:
    """Assert that the wrapped block raises `expected_exc`."""
    try:
        yield
    except expected_exc:
        return
    raise AssertionError(f"Expected exception {expected_exc.__name__} was not raised.")


def test_jalali_gregorian_roundtrip() -> None:
    """Verify exact Solar Hijri <-> Gregorian calendar conversion for 1402/01/01."""
    g_nowruz_1402 = jalali_to_gregorian(1402, 1, 1)
    assert g_nowruz_1402 == date(2023, 3, 21)
    assert gregorian_to_jalali(g_nowruz_1402) == (1402, 1, 1)
    assert format_jalali(g_nowruz_1402) == "1402/01/01"


def test_candidate_trading_dates_generation() -> None:
    """Ensure candidate trading dates since 1402 skip Thursdays, Fridays, and Nowruz."""
    dates = generate_candidate_trading_dates(start_jalali_year=1402, end_date=date(2026, 3, 20))
    assert 700 <= len(dates) <= 820
    # 2023-03-21..24 are Nowruz holidays; first valid trading day is Saturday 2023-03-25
    assert dates[0] == "20230325"
    for d_str in dates:
        d_obj = date(int(d_str[:4]), int(d_str[4:6]), int(d_str[6:8]))
        assert d_obj.weekday() not in (3, 4), f"Weekend date leaked: {d_str}"


def test_underlying_universe_has_25_stocks() -> None:
    """Confirm canonical 25 TSE optionable underlying assets are registered."""
    assert len(UNDERLYING_UNIVERSE_25) == 25
    tickers = {u["ticker"] for u in UNDERLYING_UNIVERSE_25}
    assert {"فولاد", "خودرو", "شستا", "فملی", "وبملت"}.issubset(tickers)


def test_parse_call_and_put_option_metadata() -> None:
    """Verify Persian lVal30 & symbol parsing for active Calls, expired Puts, and non-options."""
    ref_date = date(2025, 2, 19)

    call_raw = {
        "insCode": "91010050014",
        "lVal18AFC": "ضفول1005",
        "lVal30": "اختیارخ فولاد-4800-1403/12/22",
        "yVal": "305",
        "cSize": 1000,
    }
    call_meta = parse_option_instrument_metadata(call_raw, reference_date=ref_date)
    assert call_meta is not None
    assert call_meta.ins_code == "91010050014"
    assert call_meta.underlying_ticker == "فولاد"
    assert call_meta.option_type == "CALL"
    assert call_meta.strike_price == 4800.0
    assert call_meta.maturity_jalali == "1403/12/22"
    assert call_meta.is_active is True

    expired_put_raw = {
        "insCode": "91010220031",
        "lVal18AFC": "طخودر022",
        "lVal30": "اختیارف خودرو-3400-1403/10/26",
        "yVal": "306",
        "cSize": 1000,
    }
    put_meta = parse_option_instrument_metadata(expired_put_raw, reference_date=ref_date)
    assert put_meta is not None
    assert put_meta.underlying_ticker == "خودرو"
    assert put_meta.option_type == "PUT"
    assert put_meta.strike_price == 3400.0
    assert put_meta.is_active is False

    # Regular equity stock must be ignored by option parser
    stock_raw = {
        "insCode": "46348559193224090",
        "lVal18AFC": "فولاد",
        "lVal30": "فولاد مبارکه اصفهان",
        "yVal": "300",
    }
    assert parse_option_instrument_metadata(stock_raw, reference_date=ref_date) is None


def test_tehran_market_hours_guard() -> None:
    """Ensure heavy crawls are blocked during 09:00-12:30 Asia/Tehran (Sat-Wed) unless overridden."""
    tehran = pytz.timezone("Asia/Tehran")
    cfg = CrawlerConfig(enforce_market_hours_guard=True)

    # Monday 2025-02-17 at 10:15 Tehran time -> Market OPEN
    open_dt = tehran.localize(datetime(2025, 2, 17, 10, 15, 0)).astimezone(pytz.UTC)
    is_open, _ = is_tehran_market_open(now_utc=open_dt, config=cfg)
    assert is_open is True

    with raises(MarketHoursGuardError):
        enforce_market_hours_guard(cfg, force=False, now_utc=open_dt)

    # Override succeeds
    enforce_market_hours_guard(cfg, force=True, now_utc=open_dt)

    # Monday 2025-02-17 at 16:00 Tehran time -> Market CLOSED
    closed_dt = tehran.localize(datetime(2025, 2, 17, 16, 0, 0)).astimezone(pytz.UTC)
    is_open_after, _ = is_tehran_market_open(now_utc=closed_dt, config=cfg)
    assert is_open_after is False
    enforce_market_hours_guard(cfg, force=False, now_utc=closed_dt)

    # Friday 2025-02-21 at 10:15 Tehran time -> Weekend (CLOSED)
    friday_dt = tehran.localize(datetime(2025, 2, 21, 10, 15, 0)).astimezone(pytz.UTC)
    is_open_fri, _ = is_tehran_market_open(now_utc=friday_dt, config=cfg)
    assert is_open_fri is False


def test_block_circuit_breaker() -> None:
    """Verify circuit breaker trips IPBlockDetectedError after consecutive blocks."""
    cb = BlockCircuitBreaker(threshold=3)
    cb.record_block(429, "https://cdn.tsetmc.com/test", "Too Many Requests")
    cb.record_block(403, "https://cdn.tsetmc.com/test", "Forbidden")
    # A valid response resets the consecutive counter
    cb.record_success()
    assert cb.consecutive_blocks == 0

    cb.record_block(429, "https://cdn.tsetmc.com/test", "Rate limit")
    cb.record_block(429, "https://cdn.tsetmc.com/test", "Rate limit")
    with raises(IPBlockDetectedError):
        cb.record_block(403, "https://cdn.tsetmc.com/test", "IP blocked")


def test_atomic_raw_gz_storage(tmp_path: Path) -> None:
    """Verify raw TSETMC responses round-trip cleanly via .json.gz and update manifest.jsonl."""
    payload = {"tradeHistory": [{"dEven": 20250219, "hEven": 90005, "pTran": 195, "qTitTran": 10}]}
    meta = save_raw_gz(
        ins_code="91010050014",
        trade_date="20250219",
        payload=payload,
        raw_dir=tmp_path,
        endpoint="GetTradeHistory",
    )
    assert meta.record_count == 1
    assert len(meta.sha256) == 64

    loaded = load_raw_gz(tmp_path / meta.relative_path)
    assert loaded == payload
    assert (tmp_path / "manifest.jsonl").exists()



def test_compact_jalali_date_and_compact_option_title_are_supported() -> None:
    """TSETMC compact maturity strings such as 14050726 are parsed and normalized."""
    assert parse_jalali_str("14050726") == date(2026, 10, 18)
    assert parse_jalali_str("۱۴۰۵۰۷۲۶") == date(2026, 10, 18)

    raw = {
        "insCode": "91010050014",
        "lVal18AFC": "ضفول1005",
        "lVal30": "اختیارخ فولاد-4800-14050726",
        "yVal": "305",
        "cSize": 1000,
    }
    contract = parse_option_instrument_metadata(raw, reference_date=date(2026, 9, 1))
    assert contract is not None
    assert contract.underlying_ticker == "فولاد"
    assert contract.maturity_jalali == "1405/07/26"
    assert contract.maturity_date == date(2026, 10, 18)


def test_event_date_is_not_used_as_option_maturity() -> None:
    """A market event/trading date must never be silently interpreted as expiry."""
    raw = {
        "insCode": "91010050014",
        "lVal18AFC": "ضفول1005",
        "yVal": "305",
        "strikePrice": 4800,
        "dEven": 20261018,
    }
    assert parse_option_instrument_metadata(raw, reference_date=date(2026, 9, 1)) is None


def test_option_candidate_filter_skips_regular_equities() -> None:
    stock = {
        "insCode": "46348559193224090",
        "lVal18AFC": "فولاد",
        "lVal30": "فولاد مبارکه اصفهان",
        "yVal": "300",
    }
    option = {
        "insCode": "91010050014",
        "lVal18AFC": "ضفول1005",
        "lVal30": "اختیارخ فولاد-4800-14050726",
        "yVal": "305",
    }
    assert not is_option_instrument_candidate(stock)
    assert is_option_instrument_candidate(option)



def test_compact_contract_outside_canonical_universe_is_not_added_implicitly() -> None:
    raw = {
        "insCode": "29009098342299294",
        "lVal18AFC": "ضبساما727",
        "lVal30": "اختیارخ بساما-9500-14050726",
        "yVal": "305",
    }
    # The release scope remains the explicit 25-underlying universe.
    assert parse_option_instrument_metadata(raw, reference_date=date(2026, 9, 1)) is None
