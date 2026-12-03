from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if not (BACKEND_DIR / "market" / "analytics.py").is_file():
    pytest.skip("backend/market/analytics.py is not mounted in this container", allow_module_level=True)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from market.analytics import (
    STRATEGY_PRESETS,
    build_strategy_preset_legs,
    compute_black_scholes,
    compute_historical_volatility,
    evaluate_strategy_payoff,
    solve_implied_volatility,
)


def test_black_scholes_textbook_reference_and_put_call_parity():
    """Verify BSM Call/Put prices, Greeks signs, and Put-Call Parity identity."""
    # Classic benchmark: S=100, K=100, T=1.0yr (365d), r=0.05, q=0.0, sigma=0.20
    # Exact analytical BSM: Call ~ 10.45058357, Put ~ 5.57352602
    call = compute_black_scholes(
        spot_price=100.0,
        strike_price=100.0,
        days_to_expiry=365.0,
        volatility=0.20,
        option_type="CALL",
        risk_free_rate=0.05,
        dividend_yield=0.0,
    )
    put = compute_black_scholes(
        spot_price=100.0,
        strike_price=100.0,
        days_to_expiry=365.0,
        volatility=0.20,
        option_type="PUT",
        risk_free_rate=0.05,
        dividend_yield=0.0,
    )

    assert call.theoretical_price == pytest.approx(10.45058357, abs=1e-5)
    assert put.theoretical_price == pytest.approx(5.57352602, abs=1e-5)
    # Put-Call Parity: C - P = S*exp(-qT) - K*exp(-rT)
    rhs = 100.0 - 100.0 * math.exp(-0.05)
    assert (call.theoretical_price - put.theoretical_price) == pytest.approx(rhs, abs=1e-7)

    # Greek identities
    assert (call.delta - put.delta) == pytest.approx(1.0, abs=1e-9)
    assert call.gamma == pytest.approx(put.gamma, abs=1e-9)
    assert call.gamma > 0.0
    assert call.vega_per_1pct == pytest.approx(put.vega_per_1pct, abs=1e-9)
    assert call.vega_per_1pct > 0.0
    assert call.theta_daily < 0.0
    assert call.rho_per_1pct > 0.0
    assert put.rho_per_1pct < 0.0


def test_black_scholes_with_dividend_yield_parity():
    """Put-call parity holds with nonzero dividend yield q and high Iranian risk-free rate."""
    s, k, dte, r, q, sigma = 12500.0, 12000.0, 45.0, 0.25, 0.08, 0.55
    t = dte / 365.0
    call = compute_black_scholes(s, k, dte, sigma, "CALL", risk_free_rate=r, dividend_yield=q)
    put = compute_black_scholes(s, k, dte, sigma, "PUT", risk_free_rate=r, dividend_yield=q)
    rhs = s * math.exp(-q * t) - k * math.exp(-r * t)
    assert (call.theoretical_price - put.theoretical_price) == pytest.approx(rhs, abs=1e-6)


def test_black_scholes_at_expiration():
    """At DTE=0, price collapses strictly to intrinsic value."""
    itm_call = compute_black_scholes(11000, 10000, 0, 0.45, "CALL")
    otm_call = compute_black_scholes(9000, 10000, 0, 0.45, "CALL")
    itm_put = compute_black_scholes(9000, 10000, 0, 0.45, "PUT")
    assert itm_call.theoretical_price == pytest.approx(1000.0)
    assert otm_call.theoretical_price == pytest.approx(0.0)
    assert itm_put.theoretical_price == pytest.approx(1000.0)


def test_implied_volatility_roundtrip_and_arbitrage_rejection():
    """IV solver recovers exact sigma on valid prices and refuses arbitrage violations."""
    target_sigma = 0.62
    bs = compute_black_scholes(10000.0, 10500.0, 40.0, target_sigma, "CALL", risk_free_rate=0.25)
    solved = solve_implied_volatility(
        market_price=bs.theoretical_price,
        spot_price=10000.0,
        strike_price=10500.0,
        days_to_expiry=40.0,
        option_type="CALL",
        risk_free_rate=0.25,
    )
    assert solved["converged"] is True
    assert solved["status"] == "CONVERGED"
    assert solved["implied_volatility"] == pytest.approx(target_sigma, abs=1e-4)

    # Put IV roundtrip
    put_bs = compute_black_scholes(10000.0, 9500.0, 60.0, 0.48, "PUT", risk_free_rate=0.25)
    put_iv = solve_implied_volatility(
        market_price=put_bs.theoretical_price,
        spot_price=10000.0,
        strike_price=9500.0,
        days_to_expiry=60.0,
        option_type="PUT",
        risk_free_rate=0.25,
    )
    assert put_iv["converged"] is True
    assert put_iv["implied_volatility"] == pytest.approx(0.48, abs=1e-4)

    # Deep ITM Call priced strictly below S - K*exp(-rT): must fail honestly, never fabricate IV
    bad_low = solve_implied_volatility(
        market_price=100.0,
        spot_price=10000.0,
        strike_price=5000.0,
        days_to_expiry=60.0,
        option_type="CALL",
        risk_free_rate=0.25,
    )
    assert bad_low["converged"] is False
    assert bad_low["implied_volatility"] is None
    assert bad_low["status"] == "BELOW_ARBITRAGE_BOUND"


def test_historical_volatility_calculation():
    """Verify annualized log-return HV matches constant alternating return series."""
    # Alternating +1% and -1% daily log steps -> sample variance of daily log returns
    from datetime import date, timedelta

    bars = []
    price = 10000.0
    step = 0.01
    start_dt = date(2026, 1, 1)
    for i in range(65):
        if i > 0:
            price = price * math.exp(step if i % 2 == 1 else -step)
        bars.append(
            {
                "trade_date": (start_dt + timedelta(days=i)).strftime("%Y%m%d"),
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
            }
        )
    hv = compute_historical_volatility(bars, trading_days_per_year=245, windows=(20, 60))
    assert hv["observations"] == 65
    assert hv["latest"]["hv_20"] is not None
    assert hv["latest"]["hv_60"] is not None
    # Each log return is +0.01 or -0.01 -> mean ~ 0 -> std ~ 0.01 -> annualized ~ 0.01*sqrt(245) ~ 0.1565
    assert hv["latest"]["hv_60"] == pytest.approx(0.01 * math.sqrt(245), abs=0.01)
    assert len(hv["series"]) > 0


def test_all_16_strategy_presets_and_known_payoffs():
    """Ensure all 16 presets build valid legs and evaluate payoffs with known shape."""
    assert len(STRATEGY_PRESETS) == 16
    spot = 10000.0

    for preset_id, meta in STRATEGY_PRESETS.items():
        legs = build_strategy_preset_legs(
            strategy_id=preset_id,
            spot_price=spot,
            volatility=0.45,
            days_to_expiry=30.0,
            contract_size=1000,
        )
        assert len(legs) == meta["legs_count"]
        res = evaluate_strategy_payoff(spot_price=spot, legs=legs, include_fees=False)
        assert len(res["curve"]) >= 21
        summary = res["summary"]
        assert "break_evens" in summary
        assert "portfolio_greeks" in summary

    # Specific algebraic payoff checks:
    # 1. Bull Call Spread: Buy K1=9500 Call @ 800, Sell K2=10500 Call @ 300 (contract_size=1)
    bcs = evaluate_strategy_payoff(
        spot_price=10000.0,
        legs=[
            {"instrument_type": "CALL", "side": "LONG", "strike": 9500, "premium": 800, "quantity": 1, "contract_size": 1},
            {"instrument_type": "CALL", "side": "SHORT", "strike": 10500, "premium": 300, "quantity": 1, "contract_size": 1},
        ],
    )
    assert bcs["summary"]["max_profit_unlimited"] is False
    assert bcs["summary"]["max_loss_unlimited"] is False
    assert bcs["summary"]["max_loss"] == pytest.approx(-500.0)
    assert bcs["summary"]["max_profit"] == pytest.approx(500.0)
    assert bcs["summary"]["break_evens"] == [pytest.approx(10000.0)]

    # 2. Long Call has unlimited upside and max loss = -premium * qty * contract_size
    lc = evaluate_strategy_payoff(
        spot_price=10000.0,
        legs=[
            {"instrument_type": "CALL", "side": "LONG", "strike": 10000, "premium": 500, "quantity": 2, "contract_size": 1000},
        ],
    )
    assert lc["summary"]["max_profit_unlimited"] is True
    assert lc["summary"]["max_loss"] == pytest.approx(-1_000_000.0)
    assert lc["summary"]["break_evens"] == [pytest.approx(10500.0)]

    # 3. Covered Call has capped upside and bounded downside (at S=0)
    cc = evaluate_strategy_payoff(
        spot_price=10000.0,
        legs=[
            {"instrument_type": "UNDERLYING", "side": "LONG", "premium": 10000, "quantity": 1000, "contract_size": 1},
            {"instrument_type": "CALL", "side": "SHORT", "strike": 11000, "premium": 400, "quantity": 1, "contract_size": 1000},
        ],
    )
    assert cc["summary"]["max_profit_unlimited"] is False
    assert cc["summary"]["max_profit"] == pytest.approx(1_400_000.0)
    assert cc["summary"]["max_loss"] == pytest.approx(-9_600_000.0)
    assert cc["summary"]["break_evens"] == [pytest.approx(9600.0)]
