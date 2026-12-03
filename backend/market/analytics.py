from __future__ import annotations

import gzip
import json
import math
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

DEFAULT_RISK_FREE_RATE = 0.25
DEFAULT_DIVIDEND_YIELD = 0.0
DEFAULT_TRADING_DAYS_PER_YEAR = 245
DEFAULT_CALENDAR_DAYS_PER_YEAR = 365.0

IRANIAN_MARKET_ASSUMPTIONS = {
    "pricing_model": "Black-Scholes-Merton (European exercise, continuous r and q)",
    "default_risk_free_rate": DEFAULT_RISK_FREE_RATE,
    "default_trading_days_per_year": DEFAULT_TRADING_DAYS_PER_YEAR,
    "caveats": [
        "Most TSE equity options are European-style and cash/physical settlement rules vary by contract specification.",
        "Theoretical BSM outputs assume continuous frictionless hedging and unrestricted short-selling, whereas short-selling of TSE equities is restricted.",
        "Price-limit bands, base-volume rules, and discrete tick sizes can cause market premiums to diverge from theoretical BSM prices.",
        "Theoretical Greeks and Implied Volatility are derived model quantities, not direct exchange fields.",
    ],
}

SQRT_2PI = math.sqrt(2.0 * math.pi)
SQRT_2 = math.sqrt(2.0)


def norm_pdf(x: float) -> float:
    """Standard normal probability density function."""
    if x < -40.0 or x > 40.0:
        return 0.0
    return math.exp(-0.5 * x * x) / SQRT_2PI


def norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function."""
    return 0.5 * (1.0 + math.erf(x / SQRT_2))


def _normalize_option_type(option_type: str) -> str:
    opt = str(option_type or "").strip().upper()
    if opt not in {"CALL", "PUT"}:
        raise ValueError("option_type must be CALL or PUT")
    return opt


def _normalize_side(side: str) -> str:
    s = str(side or "").strip().upper()
    if s not in {"LONG", "SHORT"}:
        raise ValueError("side must be LONG or SHORT")
    return s


@dataclass(frozen=True)
class BlackScholesResult:
    option_type: str
    spot_price: float
    strike_price: float
    days_to_expiry: float
    time_to_expiry_years: float
    volatility: float
    risk_free_rate: float
    dividend_yield: float
    theoretical_price: float
    intrinsic_value: float
    time_value: float
    break_even_price: float
    delta: float
    gamma: float
    theta_annual: float
    theta_daily: float
    vega_annual: float
    vega_per_1pct: float
    rho_annual: float
    rho_per_1pct: float
    d1: Optional[float]
    d2: Optional[float]
    prob_itm_risk_neutral: float
    leverage: Optional[float]
    moneyness_label: str
    theoretical: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_black_scholes(
    spot_price: float,
    strike_price: float,
    days_to_expiry: float,
    volatility: float,
    option_type: str = "CALL",
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
) -> BlackScholesResult:
    """Compute theoretical European Black-Scholes-Merton price and Greeks."""
    opt = _normalize_option_type(option_type)
    s = float(spot_price)
    k = float(strike_price)
    dte = float(days_to_expiry)
    sigma = float(volatility)
    r = float(risk_free_rate)
    q = float(dividend_yield)

    if s <= 0.0:
        raise ValueError("spot_price must be positive")
    if k <= 0.0:
        raise ValueError("strike_price must be positive")
    if sigma <= 0.0:
        raise ValueError("volatility must be positive")

    intrinsic = max(0.0, s - k) if opt == "CALL" else max(0.0, k - s)
    moneyness_ratio = abs(s - k) / k
    if moneyness_ratio <= 0.02:
        m_label = "ATM"
    elif (opt == "CALL" and s > k) or (opt == "PUT" and k > s):
        m_label = "ITM"
    else:
        m_label = "OTM"

    if dte <= 0.0:
        if opt == "CALL":
            delta = 1.0 if s > k else (0.5 if abs(s - k) <= 1e-12 else 0.0)
            prob_itm = 1.0 if s > k else 0.0
            be = k + intrinsic
        else:
            delta = -1.0 if k > s else (-0.5 if abs(s - k) <= 1e-12 else 0.0)
            prob_itm = 1.0 if k > s else 0.0
            be = k - intrinsic
        return BlackScholesResult(
            option_type=opt,
            spot_price=s,
            strike_price=k,
            days_to_expiry=0.0,
            time_to_expiry_years=0.0,
            volatility=sigma,
            risk_free_rate=r,
            dividend_yield=q,
            theoretical_price=intrinsic,
            intrinsic_value=intrinsic,
            time_value=0.0,
            break_even_price=be,
            delta=delta,
            gamma=0.0,
            theta_annual=0.0,
            theta_daily=0.0,
            vega_annual=0.0,
            vega_per_1pct=0.0,
            rho_annual=0.0,
            rho_per_1pct=0.0,
            d1=None,
            d2=None,
            prob_itm_risk_neutral=prob_itm,
            leverage=None,
            moneyness_label=m_label,
        )

    t = dte / DEFAULT_CALENDAR_DAYS_PER_YEAR
    sqrt_t = math.sqrt(t)
    vol_sqrt_t = sigma * sqrt_t
    d1 = (math.log(s / k) + (r - q + 0.5 * sigma * sigma) * t) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t

    disc_q = math.exp(-q * t)
    disc_r = math.exp(-r * t)
    pdf_d1 = norm_pdf(d1)
    cdf_d1 = norm_cdf(d1)
    cdf_d2 = norm_cdf(d2)

    if opt == "CALL":
        price = s * disc_q * cdf_d1 - k * disc_r * cdf_d2
        delta = disc_q * cdf_d1
        theta_annual = (
            -(s * disc_q * pdf_d1 * sigma) / (2.0 * sqrt_t)
            - r * k * disc_r * cdf_d2
            + q * s * disc_q * cdf_d1
        )
        rho_annual = k * t * disc_r * cdf_d2
        prob_itm = cdf_d2
        break_even = k + price
    else:
        cdf_neg_d1 = norm_cdf(-d1)
        cdf_neg_d2 = norm_cdf(-d2)
        price = k * disc_r * cdf_neg_d2 - s * disc_q * cdf_neg_d1
        delta = disc_q * (cdf_d1 - 1.0)
        theta_annual = (
            -(s * disc_q * pdf_d1 * sigma) / (2.0 * sqrt_t)
            + r * k * disc_r * cdf_neg_d2
            - q * s * disc_q * cdf_neg_d1
        )
        rho_annual = -k * t * disc_r * cdf_neg_d2
        prob_itm = cdf_neg_d2
        break_even = k - price

    gamma = (disc_q * pdf_d1) / (s * vol_sqrt_t)
    vega_annual = s * disc_q * pdf_d1 * sqrt_t
    leverage = (abs(delta) * s / price) if price > 1e-9 else None

    return BlackScholesResult(
        option_type=opt,
        spot_price=s,
        strike_price=k,
        days_to_expiry=dte,
        time_to_expiry_years=t,
        volatility=sigma,
        risk_free_rate=r,
        dividend_yield=q,
        theoretical_price=price,
        intrinsic_value=intrinsic,
        time_value=price - intrinsic,
        break_even_price=break_even,
        delta=delta,
        gamma=gamma,
        theta_annual=theta_annual,
        theta_daily=theta_annual / DEFAULT_CALENDAR_DAYS_PER_YEAR,
        vega_annual=vega_annual,
        vega_per_1pct=vega_annual / 100.0,
        rho_annual=rho_annual,
        rho_per_1pct=rho_annual / 100.0,
        d1=d1,
        d2=d2,
        prob_itm_risk_neutral=prob_itm,
        leverage=leverage,
        moneyness_label=m_label,
    )


def arbitrage_bounds(
    spot_price: float,
    strike_price: float,
    days_to_expiry: float,
    option_type: str = "CALL",
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
) -> tuple[float, float]:
    """Return European BSM (lower_bound, upper_bound) for no-arbitrage price checks."""
    opt = _normalize_option_type(option_type)
    t = max(0.0, float(days_to_expiry)) / DEFAULT_CALENDAR_DAYS_PER_YEAR
    disc_q = math.exp(-float(dividend_yield) * t)
    disc_r = math.exp(-float(risk_free_rate) * t)
    s_adj = float(spot_price) * disc_q
    k_adj = float(strike_price) * disc_r
    if opt == "CALL":
        return max(0.0, s_adj - k_adj), s_adj
    return max(0.0, k_adj - s_adj), k_adj


def solve_implied_volatility(
    market_price: float,
    spot_price: float,
    strike_price: float,
    days_to_expiry: float,
    option_type: str = "CALL",
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
    tol: float = 1e-6,
    max_iter: int = 80,
) -> dict[str, Any]:
    """Solve Black-Scholes implied volatility with strict arbitrage-bound checks.

    Never fabricates IV if the option price lies outside theoretical European bounds.
    Uses safeguarded Newton-Raphson + bisection bracketing.
    """
    try:
        opt = _normalize_option_type(option_type)
        p_mkt = float(market_price)
        s = float(spot_price)
        k = float(strike_price)
        dte = float(days_to_expiry)
        r = float(risk_free_rate)
        q = float(dividend_yield)
    except (TypeError, ValueError) as exc:
        return {
            "implied_volatility": None,
            "implied_volatility_pct": None,
            "converged": False,
            "status": "INVALID_INPUT",
            "reason": str(exc),
        }

    if s <= 0.0 or k <= 0.0 or p_mkt <= 0.0 or dte <= 0.0:
        return {
            "implied_volatility": None,
            "implied_volatility_pct": None,
            "converged": False,
            "status": "INVALID_INPUT",
            "reason": "Spot, strike, market_price, and days_to_expiry must all be strictly positive.",
        }

    lower, upper = arbitrage_bounds(s, k, dte, opt, r, q)
    if p_mkt < lower - 1e-6:
        return {
            "implied_volatility": None,
            "implied_volatility_pct": None,
            "converged": False,
            "status": "BELOW_ARBITRAGE_BOUND",
            "reason": "Market price is below European theoretical lower bound.",
            "lower_bound": round(lower, 4),
            "upper_bound": round(upper, 4),
        }
    if p_mkt >= upper - 1e-6:
        return {
            "implied_volatility": None,
            "implied_volatility_pct": None,
            "converged": False,
            "status": "ABOVE_ARBITRAGE_BOUND",
            "reason": "Market price meets or exceeds European theoretical upper bound.",
            "lower_bound": round(lower, 4),
            "upper_bound": round(upper, 4),
        }

    vol_low = 1e-4
    vol_high = 10.0

    def _f(vol: float) -> BlackScholesResult:
        return compute_black_scholes(s, k, dte, vol, opt, r, q)

    res_low = _f(vol_low)
    res_high = _f(vol_high)
    f_low = res_low.theoretical_price - p_mkt
    f_high = res_high.theoretical_price - p_mkt

    if abs(f_low) <= tol:
        return {
            "implied_volatility": round(vol_low, 6),
            "implied_volatility_pct": round(vol_low * 100.0, 2),
            "converged": True,
            "status": "CONVERGED",
            "iterations": 0,
            "pricing_error": round(f_low, 6),
            "greeks": res_low.to_dict(),
        }
    if f_low > 0.0 or f_high < 0.0:
        return {
            "implied_volatility": None,
            "implied_volatility_pct": None,
            "converged": False,
            "status": "UNSOLVABLE_IN_RANGE",
            "reason": "Price is outside solvable volatility range [0.01%, 1000%].",
            "lower_bound": round(lower, 4),
            "upper_bound": round(upper, 4),
        }

    # Safeguarded Newton-Raphson with fallback bisection inside [vol_low, vol_high]
    sigma = min(max(0.40, vol_low * 2.0), vol_high * 0.5)
    for it in range(1, max_iter + 1):
        res = _f(sigma)
        diff = res.theoretical_price - p_mkt
        if abs(diff) <= tol:
            return {
                "implied_volatility": round(sigma, 6),
                "implied_volatility_pct": round(sigma * 100.0, 2),
                "converged": True,
                "status": "CONVERGED",
                "iterations": it,
                "pricing_error": round(diff, 6),
                "greeks": res.to_dict(),
            }
        if diff < 0.0:
            vol_low = sigma
        else:
            vol_high = sigma

        vega = res.vega_annual
        next_sigma = sigma - diff / vega if vega > 1e-8 else 0.5 * (vol_low + vol_high)
        if not (vol_low < next_sigma < vol_high):
            next_sigma = 0.5 * (vol_low + vol_high)
        if abs(vol_high - vol_low) <= 1e-7:
            mid = 0.5 * (vol_low + vol_high)
            mid_res = _f(mid)
            return {
                "implied_volatility": round(mid, 6),
                "implied_volatility_pct": round(mid * 100.0, 2),
                "converged": True,
                "status": "CONVERGED",
                "iterations": it,
                "pricing_error": round(mid_res.theoretical_price - p_mkt, 6),
                "greeks": mid_res.to_dict(),
            }
        sigma = next_sigma

    final_res = _f(sigma)
    final_diff = final_res.theoretical_price - p_mkt
    converged = abs(final_diff) <= max(tol * 10.0, 1e-3)
    return {
        "implied_volatility": round(sigma, 6) if converged else None,
        "implied_volatility_pct": round(sigma * 100.0, 2) if converged else None,
        "converged": converged,
        "status": "CONVERGED" if converged else "MAX_ITERATIONS_REACHED",
        "iterations": max_iter,
        "pricing_error": round(final_diff, 6),
        "greeks": final_res.to_dict() if converged else None,
    }


def load_daily_history_rows(raw_data_dir: Path, ins_code: str, start_date: str = "") -> list[dict[str, Any]]:
    """Read locally archived TSETMC ClosingPriceDaily rows sorted oldest->newest."""
    path = raw_data_dir / str(ins_code) / "daily_history_all.json.gz"
    if not path.is_file():
        return []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            payload = json.load(fh)
    except Exception:
        return []
    rows = payload.get("closingPriceDaily") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []

    by_date: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        d_even = str(row.get("dEven") or "").strip()
        if len(d_even) != 8 or not d_even.isdigit():
            continue
        if start_date and d_even < start_date:
            continue
        close_p = float(row.get("pClosing") or row.get("pDrCotVal") or 0.0)
        if close_p <= 0.0:
            continue
        by_date[d_even] = {
            "trade_date": d_even,
            "open": float(row.get("priceFirst") or row.get("pDrCotVal") or close_p),
            "high": float(row.get("priceMax") or close_p),
            "low": float(row.get("priceMin") or close_p),
            "close": float(row.get("pClosing") or close_p),
            "last": float(row.get("pDrCotVal") or close_p),
            "prev_close": float(row.get("priceYesterday") or close_p),
            "volume": int(row.get("qTotTran5J") or 0),
            "value": float(row.get("qTotCap") or 0.0),
            "trades_count": int(row.get("zTotTran") or 0),
        }

    return [by_date[d] for d in sorted(by_date.keys())]


def compute_historical_volatility(
    daily_rows: list[dict[str, Any]],
    trading_days_per_year: int = DEFAULT_TRADING_DAYS_PER_YEAR,
    windows: tuple[int, ...] = (20, 60, 90, 120),
) -> dict[str, Any]:
    """Compute close-to-close log-return HV and Parkinson range HV from daily bars."""
    ordered = sorted(
        (r for r in daily_rows if float(r.get("close") or 0.0) > 0.0),
        key=lambda r: str(r.get("trade_date") or ""),
    )
    if len(ordered) < 3:
        return {
            "observations": len(ordered),
            "trading_days_per_year": trading_days_per_year,
            "latest": {},
            "parkinson": {},
            "series": [],
        }

    log_returns: list[tuple[str, float, float, float]] = []
    for idx in range(1, len(ordered)):
        c_prev = float(ordered[idx - 1]["close"])
        c_curr = float(ordered[idx]["close"])
        hi = float(ordered[idx].get("high") or c_curr)
        lo = float(ordered[idx].get("low") or c_curr)
        if c_prev > 0.0 and c_curr > 0.0:
            lr = math.log(c_curr / c_prev)
            hl_sq = (math.log(hi / lo) ** 2) if (hi >= lo > 0.0) else 0.0
            log_returns.append((str(ordered[idx]["trade_date"]), lr, c_curr, hl_sq))

    ann_factor = math.sqrt(float(trading_days_per_year))

    def _window_std(vals: list[float]) -> Optional[float]:
        n = len(vals)
        if n < 2:
            return None
        mean = sum(vals) / n
        var = sum((x - mean) ** 2 for x in vals) / (n - 1)
        return math.sqrt(var) * ann_factor

    def _parkinson(hl_sqs: list[float]) -> Optional[float]:
        n = len(hl_sqs)
        if n < 2:
            return None
        positive = [x for x in hl_sqs if x >= 0.0]
        if len(positive) < 2:
            return None
        sigma_daily = math.sqrt(sum(positive) / (4.0 * len(positive) * math.log(2.0)))
        return sigma_daily * ann_factor

    latest_hv: dict[str, Optional[float]] = {}
    latest_parkinson: dict[str, Optional[float]] = {}
    ret_only = [r[1] for r in log_returns]
    hl_only = [r[3] for r in log_returns]

    for w in windows:
        key = f"hv_{w}"
        if len(ret_only) >= w:
            hv_val = _window_std(ret_only[-w:])
            pk_val = _parkinson(hl_only[-w:])
            latest_hv[key] = round(hv_val, 6) if hv_val is not None else None
            latest_parkinson[key] = round(pk_val, 6) if pk_val is not None else None
        else:
            latest_hv[key] = None
            latest_parkinson[key] = None

    if len(ret_only) >= 2:
        hv_all = _window_std(ret_only)
        latest_hv["hv_all"] = round(hv_all, 6) if hv_all is not None else None

    # Build rolling time-series for HV20 and HV60 (cap at last 500 trading days for chart payload efficiency)
    series: list[dict[str, Any]] = []
    start_idx = max(0, len(log_returns) - 500)
    for idx in range(start_idx, len(log_returns)):
        dt, _, close_p, _ = log_returns[idx]
        hv20 = _window_std(ret_only[idx - 19 : idx + 1]) if idx >= 19 else None
        hv60 = _window_std(ret_only[idx - 59 : idx + 1]) if idx >= 59 else None
        series.append(
            {
                "trade_date": dt,
                "close": close_p,
                "hv_20": round(hv20, 6) if hv20 is not None else None,
                "hv_60": round(hv60, 6) if hv60 is not None else None,
            }
        )

    return {
        "observations": len(ordered),
        "returns_count": len(log_returns),
        "trading_days_per_year": trading_days_per_year,
        "latest": latest_hv,
        "parkinson": latest_parkinson,
        "series": series,
    }


STRATEGY_PRESETS: dict[str, dict[str, Any]] = {
    "long_call": {"name_en": "Long Call", "name_fa": "خرید اختیار خرید (Long Call)", "outlook": "صعودی", "legs_count": 1},
    "short_call": {"name_en": "Short Call", "name_fa": "فروش اختیار خرید (Short Call)", "outlook": "نزولی / خنثی", "legs_count": 1},
    "long_put": {"name_en": "Long Put", "name_fa": "خرید اختیار فروش (Long Put)", "outlook": "نزولی", "legs_count": 1},
    "short_put": {"name_en": "Short Put", "name_fa": "فروش اختیار فروش (Short Put)", "outlook": "صعودی / خنثی", "legs_count": 1},
    "covered_call": {"name_en": "Covered Call", "name_fa": "کاورد کال (Covered Call)", "outlook": "صعودی ملایم", "legs_count": 2},
    "protective_put": {"name_en": "Protective Put", "name_fa": "پروتکتیو پوت (Protective Put)", "outlook": "صعودی با بیمه", "legs_count": 2},
    "bull_call_spread": {"name_en": "Bull Call Spread", "name_fa": "اسپرد صعودی کال (Bull Call Spread)", "outlook": "صعودی محدود", "legs_count": 2},
    "bear_call_spread": {"name_en": "Bear Call Spread", "name_fa": "اسپرد نزولی کال (Bear Call Spread)", "outlook": "نزولی محدود", "legs_count": 2},
    "bull_put_spread": {"name_en": "Bull Put Spread", "name_fa": "اسپرد صعودی پوت (Bull Put Spread)", "outlook": "صعودی محدود", "legs_count": 2},
    "bear_put_spread": {"name_en": "Bear Put Spread", "name_fa": "اسپرد نزولی پوت (Bear Put Spread)", "outlook": "نزولی محدود", "legs_count": 2},
    "long_straddle": {"name_en": "Long Straddle", "name_fa": "استرادل خرید (Long Straddle)", "outlook": "نوسان شدید", "legs_count": 2},
    "short_straddle": {"name_en": "Short Straddle", "name_fa": "استرادل فروش (Short Straddle)", "outlook": "رنج / کم‌نوسان", "legs_count": 2},
    "long_strangle": {"name_en": "Long Strangle", "name_fa": "استرانگل خرید (Long Strangle)", "outlook": "نوسان شدید", "legs_count": 2},
    "short_strangle": {"name_en": "Short Strangle", "name_fa": "استرانگل فروش (Short Strangle)", "outlook": "رنج / کم‌نوسان", "legs_count": 2},
    "iron_condor": {"name_en": "Iron Condor", "name_fa": "آیرون کندور (Iron Condor)", "outlook": "خنثی / محدوده", "legs_count": 4},
    "long_butterfly": {"name_en": "Long Butterfly Spread", "name_fa": "پروانه خرید (Butterfly Spread)", "outlook": "خنثی / هدف دقیق", "legs_count": 3},
}


def build_strategy_preset_legs(
    strategy_id: str,
    spot_price: float,
    volatility: float = 0.45,
    days_to_expiry: float = 30.0,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    contract_size: int = 1000,
    step_pct: float = 0.05,
) -> list[dict[str, Any]]:
    """Construct theoretical legs for any of the 16 built-in option strategies."""
    if strategy_id not in STRATEGY_PRESETS:
        raise ValueError(f"Unknown strategy_id: {strategy_id}")
    s = float(spot_price)
    if s <= 0.0:
        raise ValueError("spot_price must be positive")
    c_size = max(1, int(contract_size))

    # Round grid strikes cleanly around Spot
    step = max(10.0, round((s * step_pct) / 10.0) * 10.0)
    k_atm = round(s / 10.0) * 10.0
    k_low = max(10.0, k_atm - step)
    k_low2 = max(10.0, k_atm - 2.0 * step)
    k_high = k_atm + step
    k_high2 = k_atm + 2.0 * step

    def _opt_leg(opt_type: str, side: str, strike: float, qty: int = 1) -> dict[str, Any]:
        bs = compute_black_scholes(
            spot_price=s,
            strike_price=strike,
            days_to_expiry=days_to_expiry,
            volatility=volatility,
            option_type=opt_type,
            risk_free_rate=risk_free_rate,
        )
        return {
            "instrument_type": opt_type,
            "side": side,
            "strike": strike,
            "premium": round(bs.theoretical_price, 2),
            "quantity": qty,
            "contract_size": c_size,
            "days_to_expiry": days_to_expiry,
            "volatility": volatility,
        }

    def _stock_leg(side: str = "LONG", qty: int | None = None) -> dict[str, Any]:
        return {
            "instrument_type": "UNDERLYING",
            "side": side,
            "strike": None,
            "premium": s,
            "quantity": qty if qty is not None else c_size,
            "contract_size": 1,
            "days_to_expiry": None,
            "volatility": None,
        }

    presets: dict[str, list[dict[str, Any]]] = {
        "long_call": [_opt_leg("CALL", "LONG", k_atm)],
        "short_call": [_opt_leg("CALL", "SHORT", k_atm)],
        "long_put": [_opt_leg("PUT", "LONG", k_atm)],
        "short_put": [_opt_leg("PUT", "SHORT", k_atm)],
        "covered_call": [_stock_leg("LONG"), _opt_leg("CALL", "SHORT", k_high)],
        "protective_put": [_stock_leg("LONG"), _opt_leg("PUT", "LONG", k_low)],
        "bull_call_spread": [_opt_leg("CALL", "LONG", k_low), _opt_leg("CALL", "SHORT", k_high)],
        "bear_call_spread": [_opt_leg("CALL", "SHORT", k_low), _opt_leg("CALL", "LONG", k_high)],
        "bull_put_spread": [_opt_leg("PUT", "SHORT", k_high), _opt_leg("PUT", "LONG", k_low)],
        "bear_put_spread": [_opt_leg("PUT", "LONG", k_high), _opt_leg("PUT", "SHORT", k_low)],
        "long_straddle": [_opt_leg("CALL", "LONG", k_atm), _opt_leg("PUT", "LONG", k_atm)],
        "short_straddle": [_opt_leg("CALL", "SHORT", k_atm), _opt_leg("PUT", "SHORT", k_atm)],
        "long_strangle": [_opt_leg("CALL", "LONG", k_high), _opt_leg("PUT", "LONG", k_low)],
        "short_strangle": [_opt_leg("CALL", "SHORT", k_high), _opt_leg("PUT", "SHORT", k_low)],
        "iron_condor": [
            _opt_leg("PUT", "LONG", k_low2),
            _opt_leg("PUT", "SHORT", k_low),
            _opt_leg("CALL", "SHORT", k_high),
            _opt_leg("CALL", "LONG", k_high2),
        ],
        "long_butterfly": [
            _opt_leg("CALL", "LONG", k_low, qty=1),
            _opt_leg("CALL", "SHORT", k_atm, qty=2),
            _opt_leg("CALL", "LONG", k_high, qty=1),
        ],
    }
    return presets[strategy_id]


def evaluate_strategy_payoff(
    spot_price: float,
    legs: list[dict[str, Any]],
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
    include_fees: bool = False,
    option_fee_rate: float = 0.00103,
    stock_buy_fee_rate: float = 0.003712,
    stock_sell_fee_rate: float = 0.0088,
    min_spot: Optional[float] = None,
    max_spot: Optional[float] = None,
    num_points: int = 81,
) -> dict[str, Any]:
    """Evaluate exact expiration payoff, break-evens, theoretical pre-expiry curve, and portfolio Greeks."""
    s_ref = float(spot_price)
    if s_ref <= 0.0:
        raise ValueError("spot_price must be positive")
    if not legs:
        raise ValueError("At least one strategy leg is required")

    normalized_legs: list[dict[str, Any]] = []
    strikes: list[float] = []
    net_cashflow = 0.0
    total_fees = 0.0

    for idx, raw_leg in enumerate(legs):
        inst_type = str(raw_leg.get("instrument_type") or "").strip().upper()
        if inst_type not in {"CALL", "PUT", "UNDERLYING"}:
            raise ValueError(f"Leg {idx + 1}: invalid instrument_type '{inst_type}'")
        side = _normalize_side(raw_leg.get("side") or "LONG")
        sign = 1.0 if side == "LONG" else -1.0
        qty = float(raw_leg.get("quantity") or 1)
        if qty <= 0:
            raise ValueError(f"Leg {idx + 1}: quantity must be positive")

        if inst_type == "UNDERLYING":
            c_size = int(raw_leg.get("contract_size") or 1)
            entry_price = float(raw_leg.get("premium") or raw_leg.get("entry_price") or s_ref)
            if entry_price <= 0.0:
                raise ValueError(f"Leg {idx + 1}: entry price must be positive")
            units = qty * max(1, c_size)
            leg_notional = units * entry_price
            fee_rate = stock_buy_fee_rate if side == "LONG" else stock_sell_fee_rate
            fee = leg_notional * float(fee_rate) if include_fees else 0.0
            net_cashflow += (-sign * leg_notional) - fee
            total_fees += fee
            normalized_legs.append(
                {
                    "instrument_type": "UNDERLYING",
                    "side": side,
                    "sign": sign,
                    "strike": None,
                    "premium": entry_price,
                    "quantity": qty,
                    "contract_size": max(1, c_size),
                    "units": units,
                    "fee": round(fee, 2),
                    "days_to_expiry": None,
                    "volatility": None,
                }
            )
        else:
            strike = float(raw_leg.get("strike") or 0.0)
            if strike <= 0.0:
                raise ValueError(f"Leg {idx + 1}: option strike must be positive")
            c_size = max(1, int(raw_leg.get("contract_size") or 1000))
            prem = float(raw_leg.get("premium") or 0.0)
            if prem < 0.0:
                raise ValueError(f"Leg {idx + 1}: premium cannot be negative")
            units = qty * c_size
            leg_notional = units * prem
            fee = leg_notional * float(option_fee_rate) if include_fees else 0.0
            net_cashflow += (-sign * leg_notional) - fee
            total_fees += fee
            strikes.append(strike)

            dte_val = raw_leg.get("days_to_expiry")
            vol_val = raw_leg.get("volatility")
            normalized_legs.append(
                {
                    "instrument_type": inst_type,
                    "side": side,
                    "sign": sign,
                    "strike": strike,
                    "premium": prem,
                    "quantity": qty,
                    "contract_size": c_size,
                    "units": units,
                    "fee": round(fee, 2),
                    "days_to_expiry": float(dte_val) if dte_val is not None else None,
                    "volatility": float(vol_val) if vol_val is not None else None,
                }
            )

    def _expiration_pnl(s_t: float) -> float:
        pnl = -total_fees
        for lg in normalized_legs:
            if lg["instrument_type"] == "UNDERLYING":
                pnl += lg["sign"] * (s_t - lg["premium"]) * lg["units"]
            elif lg["instrument_type"] == "CALL":
                payoff = max(0.0, s_t - lg["strike"])
                pnl += lg["sign"] * (payoff - lg["premium"]) * lg["units"]
            else:
                payoff = max(0.0, lg["strike"] - s_t)
                pnl += lg["sign"] * (payoff - lg["premium"]) * lg["units"]
        return pnl

    has_theoretical = any(
        lg["instrument_type"] != "UNDERLYING"
        and (lg["days_to_expiry"] or 0.0) > 0.0
        and (lg["volatility"] or 0.0) > 0.0
        for lg in normalized_legs
    )

    def _theoretical_pnl(s_t: float) -> Optional[float]:
        if not has_theoretical:
            return None
        pnl = -total_fees
        for lg in normalized_legs:
            if lg["instrument_type"] == "UNDERLYING":
                pnl += lg["sign"] * (s_t - lg["premium"]) * lg["units"]
            else:
                dte_l = lg["days_to_expiry"] if lg["days_to_expiry"] is not None else 0.0
                vol_l = lg["volatility"] if (lg["volatility"] and lg["volatility"] > 0.0) else 0.45
                bs = compute_black_scholes(
                    spot_price=max(s_t, 1e-6),
                    strike_price=lg["strike"],
                    days_to_expiry=max(0.0, dte_l),
                    volatility=vol_l,
                    option_type=lg["instrument_type"],
                    risk_free_rate=risk_free_rate,
                    dividend_yield=dividend_yield,
                )
                pnl += lg["sign"] * (bs.theoretical_price - lg["premium"]) * lg["units"]
        return pnl

    # Exact piecewise-linear break-evens and extrema at expiration
    all_anchors = [s_ref, *strikes]
    lo_anchor = min(all_anchors)
    hi_anchor = max(all_anchors)
    low_bound = max(0.0, float(min_spot)) if min_spot is not None else max(0.0, lo_anchor * 0.55)
    high_bound = float(max_spot) if max_spot is not None else max(hi_anchor * 1.45, low_bound + s_ref * 0.5)
    if high_bound <= low_bound:
        high_bound = low_bound + max(100.0, s_ref * 0.5)

    critical_points = sorted({0.0, low_bound, *strikes, s_ref, high_bound, hi_anchor * 3.0})
    critical_pnls = [(pt, _expiration_pnl(pt)) for pt in critical_points]

    # Upside slope S -> +inf: each LONG/SHORT UNDERLYING adds sign*units, each CALL adds sign*units
    upside_slope = sum(
        lg["sign"] * lg["units"]
        for lg in normalized_legs
        if lg["instrument_type"] in {"UNDERLYING", "CALL"}
    )
    max_profit_unlimited = upside_slope > 1e-9
    max_loss_unlimited = upside_slope < -1e-9

    break_evens: list[float] = []
    for i in range(len(critical_pnls) - 1):
        x0, y0 = critical_pnls[i]
        x1, y1 = critical_pnls[i + 1]
        if abs(y0) <= 1e-6:
            break_evens.append(round(x0, 2))
        if (y0 < -1e-6 and y1 > 1e-6) or (y0 > 1e-6 and y1 < -1e-6):
            frac = -y0 / (y1 - y0)
            be_x = x0 + frac * (x1 - x0)
            break_evens.append(round(be_x, 2))
    if abs(critical_pnls[-1][1]) <= 1e-6:
        break_evens.append(round(critical_pnls[-1][0], 2))
    break_evens = sorted(set(break_evens))

    interior_vals = [y for _, y in critical_pnls[:-1]]  # up to high_bound / actual kinks
    finite_kinks = [_expiration_pnl(pt) for pt in sorted({0.0, *strikes})]
    finite_max = max(interior_vals + finite_kinks)
    finite_min = min(interior_vals + finite_kinks)

    # Simplified capital / margin estimate for ROI reference (clearly labeled as indicative)
    est_capital = max(1.0, abs(net_cashflow))
    if not max_loss_unlimited and finite_min < 0.0:
        est_capital = max(est_capital, abs(finite_min))
    elif net_cashflow > 0.0:
        # Credit / uncovered short estimate using 20% of underlying notional
        short_notional = sum(
            (lg["strike"] or s_ref) * lg["units"] * 0.25
            for lg in normalized_legs
            if lg["sign"] < 0
        )
        est_capital = max(est_capital, short_notional)

    # Portfolio Greeks at current spot_price (if any leg specifies DTE/volatility, else use 0.45 fallback for options)
    port_delta = 0.0
    port_gamma = 0.0
    port_theta_daily = 0.0
    port_vega_1pct = 0.0
    for lg in normalized_legs:
        if lg["instrument_type"] == "UNDERLYING":
            port_delta += lg["sign"] * lg["units"]
        else:
            dte_l = lg["days_to_expiry"] if lg["days_to_expiry"] is not None else 30.0
            vol_l = lg["volatility"] if (lg["volatility"] and lg["volatility"] > 0.0) else 0.45
            bs = compute_black_scholes(
                spot_price=s_ref,
                strike_price=lg["strike"],
                days_to_expiry=max(0.0, dte_l),
                volatility=vol_l,
                option_type=lg["instrument_type"],
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
            )
            mult = lg["sign"] * lg["units"]
            port_delta += mult * bs.delta
            port_gamma += mult * bs.gamma
            port_theta_daily += mult * bs.theta_daily
            port_vega_1pct += mult * bs.vega_per_1pct

    points_n = max(21, min(201, int(num_points)))
    step_sz = (high_bound - low_bound) / (points_n - 1)
    curve_spots = sorted({
        round(low_bound + i * step_sz, 2) for i in range(points_n)
    } | {round(s_ref, 2), *(round(k, 2) for k in strikes if low_bound <= k <= high_bound)})

    curve: list[dict[str, Any]] = []
    for sp in curve_spots:
        exp_pnl = _expiration_pnl(sp)
        theo_pnl = _theoretical_pnl(sp)
        curve.append(
            {
                "spot": sp,
                "expiration_pnl": round(exp_pnl, 2),
                "theoretical_pnl": round(theo_pnl, 2) if theo_pnl is not None else None,
                "roi_pct": round((exp_pnl / est_capital) * 100.0, 2) if est_capital > 0 else None,
            }
        )

    return {
        "spot_price": s_ref,
        "legs": normalized_legs,
        "summary": {
            "net_initial_cashflow": round(net_cashflow, 2),
            "position_cashflow_type": "CREDIT" if net_cashflow > 0 else ("DEBIT" if net_cashflow < 0 else "NEUTRAL"),
            "total_estimated_fees": round(total_fees, 2),
            "estimated_capital_required": round(est_capital, 2),
            "max_profit": None if max_profit_unlimited else round(finite_max, 2),
            "max_profit_unlimited": max_profit_unlimited,
            "max_loss": None if max_loss_unlimited else round(finite_min, 2),
            "max_loss_unlimited": max_loss_unlimited,
            "break_evens": break_evens,
            "current_spot_expiration_pnl": round(_expiration_pnl(s_ref), 2),
            "portfolio_greeks": {
                "delta_shares_equiv": round(port_delta, 4),
                "gamma": round(port_gamma, 6),
                "theta_daily": round(port_theta_daily, 2),
                "vega_per_1pct": round(port_vega_1pct, 2),
                "theoretical": True,
            },
        },
        "curve": curve,
        "assumptions": {
            "risk_free_rate": risk_free_rate,
            "dividend_yield": dividend_yield,
            "include_fees": include_fees,
            "note": "Payoff reflects European expiration values; estimated_capital_required is indicative only and not official TSE clearing margin.",
        },
    }
