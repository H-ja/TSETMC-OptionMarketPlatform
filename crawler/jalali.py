from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

try:
    import jdatetime as _jdatetime  # type: ignore
except ImportError:
    _jdatetime = None

TEHRAN_ZONE = ZoneInfo("Asia/Tehran")


def tehran_now() -> datetime:
    return datetime.now(tz=TEHRAN_ZONE)


def tehran_today() -> date:
    return tehran_now().date()


def tehran_today_yyyymmdd() -> str:
    return tehran_today().strftime("%Y%m%d")


def parse_yyyymmdd(date_str: str) -> date:
    clean = date_str.strip()[:8]
    return date(int(clean[:4]), int(clean[4:6]), int(clean[6:8]))


def gregorian_to_jalali(g_date: date) -> tuple[int, int, int]:
    if _jdatetime is not None:
        jd_obj = _jdatetime.date.fromgregorian(date=g_date)
        return jd_obj.year, jd_obj.month, jd_obj.day

    gy, gm, gd = g_date.year, g_date.month, g_date.day
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    if _jdatetime is not None:
        return _jdatetime.date(jy, jm, jd).togregorian()

    if not (1 <= jm <= 12 and 1 <= jd <= 31):
        raise ValueError(f"Invalid Jalali date: {jy}/{jm}/{jd}")
    if jm > 6 and jd > 30:
        raise ValueError(f"Invalid Jalali day for second half of year: {jy}/{jm}/{jd}")

    jy += 1595
    days = (
        -355668
        + (365 * jy)
        + ((jy // 33) * 8)
        + (((jy % 33) + 3) // 4)
        + jd
        + ((jm - 1) * 31 if jm < 7 else ((jm - 7) * 30) + 186)
    )
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = max(1, days + 1)
    sal_a = [
        0,
        31,
        29 if ((gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0)) else 28,
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ]
    gm = 1
    while gm < 12 and gd > sal_a[gm]:
        gd -= sal_a[gm]
        gm += 1
    gd = min(gd, sal_a[gm])
    return date(gy, gm, gd)


def format_jalali(g_date: date) -> str:
    jy, jm, jd = gregorian_to_jalali(g_date)
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def parse_jalali_str(jalali_str: str) -> Optional[date]:
    """Parse Jalali dates in YYYY/MM/DD, YY/MM/DD, YYYY-MM-DD, or compact YYYYMMDD form."""
    if not isinstance(jalali_str, str):
        return None
    cleaned = jalali_str.strip()
    digit_map = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    cleaned = cleaned.translate(digit_map).replace("-", "/")
    if len(cleaned) == 8 and cleaned.isdigit():
        parts = (cleaned[:4], cleaned[4:6], cleaned[6:8])
    elif len(cleaned) == 6 and cleaned.isdigit():
        parts = (cleaned[:2], cleaned[2:4], cleaned[4:6])
    else:
        parts = tuple(cleaned.split("/"))
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    try:
        jy, jm, jd = (int(part) for part in parts)
        if len(parts[0]) == 2:
            jy = (1400 + jy) if jy < 50 else (1300 + jy)
        if not (1 <= jm <= 12):
            return None
        max_day = 31 if jm <= 6 else 30
        if not (1 <= jd <= max_day):
            return None
        return jalali_to_gregorian(jy, jm, jd)
    except (ValueError, OverflowError):
        return None
