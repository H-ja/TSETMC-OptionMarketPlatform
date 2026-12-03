"""
Option contract discovery & Persian metadata parser for TSETMC.

Handles:
1. Generating valid TSE trading calendar dates from Jalali 1402/01/01 (2023-03-21) to present.
2. Identifying Iranian equity options (Call = اختیار خرید / 'ض', Put = اختیار فروش / 'ط').
3. Parsing Persian contract titles (lVal30) and TSETMC instrument info into structured metadata
   (underlying ticker, option_type CALL/PUT, strike_price, maturity_jalali, maturity_date,
   contract_size, is_active).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Optional

from crawler.jalali import format_jalali, gregorian_to_jalali, jalali_to_gregorian, parse_jalali_str

logger = logging.getLogger("tsetmc.crawler.discovery")

# Canonical 25 optionable underlying stocks on Tehran Stock Exchange (TSE)
# Verified against live TSETMC GetInstrumentSearch & GetInstrumentOptionMarketWatch
UNDERLYING_UNIVERSE_25: list[dict[str, Any]] = [
    {"ticker": "فولاد", "name_fa": "فولاد مبارکه اصفهان", "name_en": "Mobarakeh Steel", "ins_code": "46348559193224090", "sector": "فلزات اساسی"},
    {"ticker": "خودرو", "name_fa": "ایران خودرو", "name_en": "Iran Khodro", "ins_code": "65883838195688438", "sector": "خودرو و ساخت قطعات"},
    {"ticker": "شستا", "name_fa": "سرمایه گذاری تامین اجتماعی", "name_en": "Shasta Social Security Inv.", "ins_code": "2400322364771558", "sector": "شرکتهای چند رشته ای صنعتی"},
    {"ticker": "فملی", "name_fa": "ملی صنایع مس ایران", "name_en": "National Iranian Copper", "ins_code": "35425587644337450", "sector": "فلزات اساسی"},
    {"ticker": "خساپا", "name_fa": "سایپا", "name_en": "SAIPA", "ins_code": "44891482026867833", "sector": "خودرو و ساخت قطعات"},
    {"ticker": "وبملت", "name_fa": "بانک ملت", "name_en": "Bank Mellat", "ins_code": "778253364357513", "sector": "بانکها و موسسات اعتباری"},
    {"ticker": "وتجارت", "name_fa": "بانک تجارت", "name_en": "Tejarat Bank", "ins_code": "63917421733088077", "sector": "بانکها و موسسات اعتباری"},
    {"ticker": "وبصادر", "name_fa": "بانک صادرات ایران", "name_en": "Bank Saderat Iran", "ins_code": "28320293733348826", "sector": "بانکها و موسسات اعتباری"},
    {"ticker": "شپنا", "name_fa": "پالایش نفت اصفهان", "name_en": "Esfahan Oil Refining", "ins_code": "7745894403636165", "sector": "فرآورده های نفتی"},
    {"ticker": "شبندر", "name_fa": "پالایش نفت بندرعباس", "name_en": "Bandar Abbas Oil Refining", "ins_code": "35366681030756042", "sector": "فرآورده های نفتی"},
    {"ticker": "شتران", "name_fa": "پالایش نفت تهران", "name_en": "Tehran Oil Refining", "ins_code": "51617145873056483", "sector": "فرآورده های نفتی"},
    {"ticker": "فخوز", "name_fa": "فولاد خوزستان", "name_en": "Khuzestan Steel", "ins_code": "28864540805361867", "sector": "فلزات اساسی"},
    {"ticker": "ذوب", "name_fa": "ذوب آهن اصفهان", "name_en": "Esfahan Steel", "ins_code": "71483646978964608", "sector": "فلزات اساسی"},
    {"ticker": "کگل", "name_fa": "معدنی و صنعتی گل گهر", "name_en": "Golgohar Mining & Ind.", "ins_code": "35700344742885862", "sector": "استخراج کانه های فلزی"},
    {"ticker": "کچاد", "name_fa": "معدنی و صنعتی چادرملو", "name_en": "Chadormalu Mining & Ind.", "ins_code": "18027801615184692", "sector": "استخراج کانه های فلزی"},
    {"ticker": "تاپیکو", "name_fa": "سرمایه گذاری نفت و گاز و پتروشیمی تامین", "name_en": "Tamin Petroleum & Petrochem", "ins_code": "22560050433388046", "sector": "محصولات شیمیایی"},
    {"ticker": "پارسان", "name_fa": "نفت و گاز پارسیان", "name_en": "Parsian Oil & Gas", "ins_code": "23441366113375722", "sector": "محصولات شیمیایی"},
    {"ticker": "وغدیر", "name_fa": "سرمایه گذاری غدیر", "name_en": "Ghadir Investment", "ins_code": "26014913469567886", "sector": "شرکتهای چند رشته ای صنعتی"},
    {"ticker": "فارس", "name_fa": "صنایع پتروشیمی خلیج فارس", "name_en": "Persian Gulf Petrochemical", "ins_code": "25244329144808274", "sector": "محصولات شیمیایی"},
    {"ticker": "نوری", "name_fa": "پتروشیمی نوری", "name_en": "Nouri Petrochemical", "ins_code": "19040514831923530", "sector": "محصولات شیمیایی"},
    {"ticker": "زاگرس", "name_fa": "پتروشیمی زاگرس", "name_en": "Zagros Petrochemical", "ins_code": "13235547361447092", "sector": "محصولات شیمیایی"},
    {"ticker": "اخابر", "name_fa": "مخابرات ایران", "name_en": "Telecommunication Co. of Iran", "ins_code": "22811176775480091", "sector": "مخابرات"},
    {"ticker": "همراه", "name_fa": "ارتباطات سیار ایران", "name_en": "Mobile Telecom Co. of Iran", "ins_code": "68635710163497089", "sector": "مخابرات"},
    {"ticker": "تاصیکو", "name_fa": "سرمایه گذاری صدر تامین", "name_en": "Sadr Tamin Investment", "ins_code": "23293437377896568", "sector": "استخراج کانه های فلزی"},
    {"ticker": "حکشتی", "name_fa": "کشتیرانی جمهوری اسلامی ایران", "name_en": "IRISL Group", "ins_code": "60610861509165508", "sector": "حمل و نقل، انبارداری و ارتباطات"},
]

UNDERLYING_BY_TICKER: dict[str, dict[str, Any]] = {
    item["ticker"]: item for item in UNDERLYING_UNIVERSE_25
}

# Option symbol root prefixes mapped back to canonical underlying tickers
OPTION_ROOT_TO_TICKER: dict[str, str] = {
    "فول": "فولاد",
    "فولا": "فولاد",
    "خودر": "خودرو",
    "شستا": "شستا",
    "فملی": "فملی",
    "خساپ": "خساپا",
    "وبمل": "وبملت",
    "وتجا": "وتجارت",
    "وبصا": "وبصادر",
    "شپنا": "شپنا",
    "شبند": "شبندر",
    "شترا": "شتران",
    "فخوز": "فخوز",
    "ذوب": "ذوب",
    "کگل": "کگل",
    "کچاد": "کچاد",
    "تاپی": "تاپیکو",
    "پارس": "پارسان",
    "وغدی": "وغدیر",
    "فارس": "فارس",
    "نوری": "نوری",
    "زاگر": "زاگرس",
    "اخاب": "اخابر",
    "همرا": "همراه",
    "تاصی": "تاصیکو",
    "حکشت": "حکشتی",
    "هرم": "اهرم",
    "موج": "موج",
    "فزر": "فزر",
    "بسام": "بساما",
    "توان": "توان",
    "اطلس": "اطلس",
    "شتاب": "شتاب",
    "خبهم": "خبهمن",
    "تابا": "تابان",
    "دوای": "دوایکس",
    "کاری": "کاریس",
}

# Aliases appearing in lVal30 option titles -> canonical search ticker
OPTION_UNDERLYING_ALIASES: dict[str, str] = {
    "ص آگاه": "آگاس",
    "ت وپارس": "وپارس",
    "پالایش": "پالایش",
    "فیروزه": "فیروزه",
    "ملی مس": "فملی",
    "فولاد مبارکه": "فولاد",
    "ذوب آهن": "ذوب",
}

# TSETMC yVal codes corresponding to equity & ETF call & put options
OPTION_YVAL_CALL = {"305", "311", "600", "602"}
OPTION_YVAL_PUT = {"306", "312", "601", "603"}

# Fixed Nowruz / early Farvardin non-trading days in Jalali calendar
FIXED_JALALI_HOLIDAYS = {(1, 1), (1, 2), (1, 3), (1, 4), (1, 12), (1, 13)}

# Regex for TSETMC Persian option lVal30 titles, e.g.:
# "اختیارخ فولاد-4800-1403/12/22", "اختیارخ فولاد-4800-14050726", "اختیارخ ص آگاه-7000-02/04/14"
LVAL30_PATTERN = re.compile(
    r"اختیار\s*(?P<side>[خف])\s*(?P<underlying>.+?)\s*[\-\s]\s*"
    r"(?P<strike>\d+(?:[.,]\d+)?)\s*[\-\s]\s*"
    r"(?P<maturity>(?:\d{2,4}(?:/\d{2}/\d{2}|-\d{2}-\d{2})|\d{8}|\d{6}))"
)


def is_option_instrument_candidate(raw_info: dict[str, Any]) -> bool:
    """Identify likely option rows before issuing an expensive detail API request."""
    info = raw_info.get("instrument", raw_info)
    if not isinstance(info, dict):
        return False
    symbol = normalize_persian(str(info.get("lVal18AFC") or info.get("LVal18AFC") or ""))
    title = normalize_persian(str(info.get("lVal30") or info.get("LVal30") or ""))
    y_val = str(info.get("yVal") or info.get("YVal") or "").strip()
    if "صندوق" in title and "اختیار" not in title:
        return False
    return (
        y_val in OPTION_YVAL_CALL
        or y_val in OPTION_YVAL_PUT
        or "اختیارخ" in title
        or "اختیار خ" in title
        or "اختیارف" in title
        or "اختیار ف" in title
        or symbol.startswith(("ض", "ط"))
    )


def normalize_persian(text: str) -> str:
    """Normalize Arabic Yeh/Kaf, Persian digits, soft-hyphens, and whitespace."""
    if not text:
        return ""
    digit_map = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    cleaned = (
        text.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("ة", "ه")
        .replace("\xad", "")
        .replace("\u200c", " ")
        .replace("\u200f", "")
        .translate(digit_map)
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def generate_candidate_trading_dates(
    start_jalali_year: int = 1402,
    end_date: Optional[date] = None,
) -> list[str]:
    """
    Generate all candidate TSE Gregorian trading date strings (`YYYYMMDD`) starting from
    Jalali `{start_jalali_year}/01/01` up to `end_date` (default: today).
    Skips Thursdays, Fridays, and fixed Nowruz holidays (~700-800 trading days since 1402).
    """
    g_start = jalali_to_gregorian(start_jalali_year, 1, 1)
    g_end = end_date or date.today()

    dates: list[str] = []
    cur = g_start
    while cur <= g_end:
        # Skip Thursday (3) and Friday (4)
        if cur.weekday() not in (3, 4):
            _, j_month, j_day = gregorian_to_jalali(cur)
            if (j_month, j_day) not in FIXED_JALALI_HOLIDAYS:
                dates.append(cur.strftime("%Y%m%d"))
        cur += timedelta(days=1)
    return dates


def jalali_str_to_gregorian(jalali_date_str: str) -> Optional[date]:
    """Convert separated or compact Jalali date strings to Gregorian `date`."""
    return parse_jalali_str(jalali_date_str)


@dataclass
class DiscoveredOptionContract:
    """Normalized metadata for a single discovered TSETMC option contract."""

    ins_code: str
    symbol: str  # lVal18AFC e.g. ضفول1012
    title_fa: str  # lVal30 e.g. اختیارخ فولاد-4800-1403/12/22
    underlying_ticker: str
    underlying_ins_code: str
    option_type: str  # "CALL" or "PUT"
    strike_price: float
    maturity_jalali: str  # YYYY/MM/DD
    maturity_date: date
    contract_size: int = 1000
    is_active: bool = True


def _parse_strike_number(raw_val: Any) -> float:
    text = str(raw_val or "").strip()
    if not text:
        return 0.0
    text = re.sub(r",(?=\d{3}\b)", "", text).replace(",", ".")
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def parse_option_instrument_metadata(
    raw_info: dict[str, Any],
    reference_date: Optional[date] = None,
    allow_dynamic_underlyings: bool = False,
    underlying_lookup: Optional[dict[str, dict[str, Any]]] = None,
) -> Optional[DiscoveredOptionContract]:
    """
    Inspect a TSETMC instrument dictionary (from GetInstrumentInfo or MarketWatch)
    and return a structured `DiscoveredOptionContract` if it belongs to our
    options universe; otherwise return None.
    """
    ref_date = reference_date or date.today()
    info = raw_info.get("instrumentInfo", raw_info)

    ins_code = str(info.get("insCode") or info.get("InsCode") or "").strip()
    if not ins_code:
        return None

    symbol = normalize_persian(str(info.get("lVal18AFC") or info.get("LVal18AFC") or ""))
    title_fa = normalize_persian(str(info.get("lVal30") or info.get("LVal30") or ""))
    y_val = str(info.get("yVal") or info.get("YVal") or "").strip()

    if "صندوق" in title_fa and "اختیار" not in title_fa:
        return None

    # Determine CALL vs PUT
    option_type: Optional[str] = None
    if y_val in OPTION_YVAL_CALL or symbol.startswith("ض") or "اختیارخ" in title_fa or "اختیار خ" in title_fa:
        option_type = "CALL"
    elif y_val in OPTION_YVAL_PUT or symbol.startswith("ط") or "اختیارف" in title_fa or "اختیار ف" in title_fa:
        option_type = "PUT"

    if option_type is None:
        return None

    # Parse lVal30 pattern first
    match = LVAL30_PATTERN.search(title_fa)
    underlying_ticker = ""
    strike_price = _parse_strike_number(info.get("strikePrice"))
    # Only consume an explicitly Jalali field or the date encoded in lVal30.
    # Do not infer expiry from generic event/date fields such as dEven.
    maturity_jalali = str(info.get("maturityJalali") or "").strip()

    if match:
        raw_underlying = normalize_persian(match.group("underlying"))
        underlying_ticker = OPTION_UNDERLYING_ALIASES.get(raw_underlying, raw_underlying)
        if strike_price <= 0:
            strike_price = _parse_strike_number(match.group("strike"))
        if not maturity_jalali:
            maturity_jalali = match.group("maturity")

    known_underlyings = dict(UNDERLYING_BY_TICKER)
    if underlying_lookup:
        known_underlyings.update(underlying_lookup)

    # Fallback underlying resolution from option symbol root (e.g., ضفول1012 -> فولاد)
    if underlying_ticker not in known_underlyings and len(symbol) >= 4:
        root_4 = symbol[1:5]
        root_3 = symbol[1:4]
        mapped = OPTION_ROOT_TO_TICKER.get(root_4, OPTION_ROOT_TO_TICKER.get(root_3))
        if mapped:
            underlying_ticker = mapped

    if underlying_ticker not in known_underlyings:
        if not allow_dynamic_underlyings or not underlying_ticker:
            return None
        underlying_ins_code = str(info.get("uaInsCode") or "").strip()
    else:
        underlying_ins_code = str(known_underlyings[underlying_ticker].get("ins_code") or "")

    # Parse maturity date
    maturity_date: Optional[date] = None
    if maturity_jalali:
        maturity_date = jalali_str_to_gregorian(maturity_jalali)
    if maturity_date is None or strike_price <= 0:
        return None

    # Persist one canonical Jalali representation regardless of the upstream format.
    maturity_jalali = format_jalali(maturity_date)

    try:
        contract_size = int(info.get("cSize") or info.get("contractSize") or 1000)
    except (TypeError, ValueError):
        contract_size = 1000
    if contract_size <= 0:
        contract_size = 1000
    is_active = maturity_date >= ref_date

    return DiscoveredOptionContract(
        ins_code=ins_code,
        symbol=symbol,
        title_fa=title_fa,
        underlying_ticker=underlying_ticker,
        underlying_ins_code=underlying_ins_code,
        option_type=option_type,
        strike_price=strike_price,
        maturity_jalali=maturity_jalali,
        maturity_date=maturity_date,
        contract_size=contract_size,
        is_active=is_active,
    )


def parse_option_market_watch_row(
    row: dict[str, Any],
    reference_date: Optional[date] = None,
) -> tuple[Optional[dict[str, Any]], list[tuple[DiscoveredOptionContract, dict[str, Any]]]]:
    """Parse one Call/Put pair from GetInstrumentOptionMarketWatch/{1,2}."""
    ref_date = reference_date or date.today()
    ua_ins_code = str(row.get("uaInsCode") or "").strip()
    ua_ticker = normalize_persian(str(row.get("lval30_UA") or ""))
    if not ua_ins_code or not ua_ticker:
        return None, []

    ua_meta = UNDERLYING_BY_TICKER.get(ua_ticker)
    underlying_info = {
        "ticker": ua_ticker,
        "ins_code": ua_ins_code,
        "name_fa": ua_meta["name_fa"] if ua_meta else ua_ticker,
        "name_en": ua_meta.get("name_en", "") if ua_meta else "",
        "sector": ua_meta.get("sector", "صندوق یا سهم پایه آپشن") if ua_meta else "صندوق یا سهم پایه آپشن",
        "last_price": float(row.get("pDrCotVal_UA") or row.get("pClosing_UA") or 0.0),
        "prev_close": float(row.get("priceYesterday_UA") or 0.0),
    }
    lookup = {ua_ticker: underlying_info}
    parsed_contracts: list[tuple[DiscoveredOptionContract, dict[str, Any]]] = []
    contract_size = int(row.get("contractSize") or 1000) or 1000
    strike = float(row.get("strikePrice") or 0.0)

    for side_suffix, opt_type in (("C", "CALL"), ("P", "PUT")):
        ins_code = str(row.get(f"insCode_{side_suffix}") or "").strip()
        sym = normalize_persian(str(row.get(f"lVal18AFC_{side_suffix}") or ""))
        title = normalize_persian(str(row.get(f"lVal30_{side_suffix}") or ""))
        if not ins_code or not ins_code.isdigit() or not sym:
            continue

        contract = parse_option_instrument_metadata(
            {
                "insCode": ins_code,
                "lVal18AFC": sym,
                "lVal30": title,
                "strikePrice": strike,
                "contractSize": contract_size,
                "uaInsCode": ua_ins_code,
                "yVal": "305" if opt_type == "CALL" else "306",
            },
            reference_date=ref_date,
            allow_dynamic_underlyings=True,
            underlying_lookup=lookup,
        )
        if contract is None:
            # Fallback using Gregorian endDate if lVal30 didn't carry a parseable date
            end_str = str(row.get("endDate") or "").strip()[:10]
            mat_date: Optional[date] = None
            if len(end_str) == 8 and end_str.isdigit():
                mat_date = date(int(end_str[:4]), int(end_str[4:6]), int(end_str[6:8]))
            elif len(end_str) == 10 and "-" in end_str:
                try:
                    mat_date = date.fromisoformat(end_str)
                except ValueError:
                    mat_date = None
            if mat_date is not None and strike > 0:
                contract = DiscoveredOptionContract(
                    ins_code=ins_code,
                    symbol=sym,
                    title_fa=title or f"{sym}",
                    underlying_ticker=ua_ticker,
                    underlying_ins_code=ua_ins_code,
                    option_type=opt_type,
                    strike_price=strike,
                    maturity_jalali=format_jalali(mat_date),
                    maturity_date=mat_date,
                    contract_size=contract_size,
                    is_active=mat_date >= ref_date,
                )
        if contract is None:
            continue

        metrics = {
            "last_price": float(row.get(f"pDrCotVal_{side_suffix}") or row.get(f"pClosing_{side_suffix}") or 0.0),
            "close_price": float(row.get(f"pClosing_{side_suffix}") or 0.0),
            "prev_close": float(row.get(f"priceYesterday_{side_suffix}") or 0.0),
            "bid_price": float(row.get(f"pMeDem_{side_suffix}") or 0.0),
            "ask_price": float(row.get(f"pMeOf_{side_suffix}") or 0.0),
            "bid_volume": int(row.get(f"qTitMeDem_{side_suffix}") or 0),
            "ask_volume": int(row.get(f"qTitMeOf_{side_suffix}") or 0),
            "open_interest": int(row.get(f"oP_{side_suffix}") or 0),
            "daily_volume": int(row.get(f"qTotTran5J_{side_suffix}") or 0),
            "daily_value": float(row.get(f"qTotCap_{side_suffix}") or 0.0),
            "daily_trades": int(row.get(f"zTotTran_{side_suffix}") or 0),
        }
        parsed_contracts.append((contract, metrics))

    return underlying_info, parsed_contracts
