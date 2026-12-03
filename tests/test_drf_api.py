from __future__ import annotations

import gzip
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
pytest.importorskip("django")
from django.test import override_settings
from rest_framework.test import APIClient

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from market.models import OptionContract, UnderlyingAsset


@pytest.mark.django_db
def test_drf_browsable_api_json_and_openapi_docs():
    client = APIClient()

    # HTML browser navigation -> DRF Browsable API
    r_html = client.get("/api/", HTTP_ACCEPT="text/html,application/xhtml+xml")
    assert r_html.status_code == 200
    assert "text/html" in r_html["Content-Type"]
    body = r_html.content.decode("utf-8", errors="ignore")
    assert "Api Root" in body or "Django REST" in body

    # JSON API client -> JSON response preserved
    r_json = client.get("/api/", HTTP_ACCEPT="application/json")
    assert r_json.status_code == 200
    assert "application/json" in r_json["Content-Type"]
    data = r_json.json()
    for key in [
        "underlyings",
        "options-chain",
        "market-overview",
        "analytics-black-scholes",
        "analytics-implied-volatility",
        "analytics-strategy-payoff",
        "docs",
        "schema",
    ]:
        assert key in data

    # OpenAPI schema + Swagger UI
    r_schema = client.get("/api/schema/", HTTP_ACCEPT="application/json")
    assert r_schema.status_code == 200
    schema = r_schema.json()
    assert "/api/analytics/black-scholes/" in schema.get("paths", {})
    assert "/api/market-overview/" in schema.get("paths", {})

    r_docs = client.get("/api/docs/", HTTP_ACCEPT="text/html")
    assert r_docs.status_code == 200
    assert "text/html" in r_docs["Content-Type"]


@pytest.mark.django_db
def test_analytics_endpoints_bs_iv_and_strategy_payoff():
    client = APIClient()

    # Black-Scholes POST + HTML GET
    r_bs_html = client.get("/api/analytics/black-scholes/", HTTP_ACCEPT="text/html")
    assert r_bs_html.status_code == 200
    assert "text/html" in r_bs_html["Content-Type"]

    r_bs = client.post(
        "/api/analytics/black-scholes/",
        {
            "option_type": "CALL",
            "spot_price": 10000,
            "strike_price": 10000,
            "days_to_expiry": 30,
            "volatility": 0.45,
            "risk_free_rate": 0.25,
        },
        format="json",
    )
    assert r_bs.status_code == 200
    bs_res = r_bs.json()["result"]
    assert bs_res["theoretical"] is True
    assert bs_res["theoretical_price"] > 0
    assert 0.5 < bs_res["delta"] < 0.7

    # Implied Volatility roundtrip
    r_iv = client.post(
        "/api/analytics/implied-volatility/",
        {
            "option_type": "CALL",
            "market_price": bs_res["theoretical_price"],
            "spot_price": 10000,
            "strike_price": 10000,
            "days_to_expiry": 30,
            "risk_free_rate": 0.25,
        },
        format="json",
    )
    assert r_iv.status_code == 200
    iv_res = r_iv.json()["result"]
    assert iv_res["converged"] is True
    assert iv_res["implied_volatility"] == pytest.approx(0.45, abs=1e-3)

    # Arbitrage bound rejection
    r_iv_bad = client.post(
        "/api/analytics/implied-volatility/",
        {
            "option_type": "CALL",
            "market_price": 10,
            "spot_price": 10000,
            "strike_price": 5000,
            "days_to_expiry": 30,
            "risk_free_rate": 0.25,
        },
        format="json",
    )
    assert r_iv_bad.status_code == 200
    assert r_iv_bad.json()["result"]["converged"] is False
    assert r_iv_bad.json()["result"]["status"] == "BELOW_ARBITRAGE_BOUND"

    # Strategy Payoff presets & custom evaluation
    r_presets = client.get("/api/analytics/strategy-payoff/")
    assert r_presets.status_code == 200
    assert len(r_presets.json()["presets"]) == 16

    r_strat = client.post(
        "/api/analytics/strategy-payoff/",
        {
            "spot_price": 10000,
            "strategy_preset": "iron_condor",
            "volatility": 0.45,
            "days_to_expiry": 30,
            "contract_size": 1000,
            "include_fees": True,
        },
        format="json",
    )
    assert r_strat.status_code == 200
    strat_data = r_strat.json()
    assert len(strat_data["legs"]) == 4
    assert len(strat_data["curve"]) >= 21
    assert strat_data["summary"]["total_estimated_fees"] > 0


@pytest.mark.django_db
def test_market_overview_daily_history_volatility_and_chain_greeks(tmp_path):
    raw_dir = tmp_path / "raw"
    parquet_dir = tmp_path / "parquet"
    raw_dir.mkdir(parents=True)
    parquet_dir.mkdir(parents=True)

    u = UnderlyingAsset.objects.create(
        ticker="فولاد",
        name_fa="فولاد مبارکه اصفهان",
        ins_code="46348559193224090",
        last_price=10000.0,
        prev_close=9800.0,
        daily_volume=5000000,
        daily_value=50000000000.0,
        daily_history_synced=True,
    )
    mat_dt = date.today() + timedelta(days=30)
    OptionContract.objects.create(
        ins_code="999000111222",
        symbol="ضفول3001",
        title_fa="اختیارخ فولاد-10000-1405/09/30",
        underlying=u,
        option_type="CALL",
        strike_price=10000.0,
        maturity_jalali="1405/09/30",
        maturity_date=mat_dt,
        contract_size=1000,
        is_active=True,
        last_price=850.0,
        close_price=840.0,
        prev_close=800.0,
        daily_volume=1200,
        daily_value=1020000000.0,
        open_interest=5000,
    )

    # Create local daily_history_all.json.gz fixture for فولاد (30 trading days)
    inst_dir = raw_dir / u.ins_code
    inst_dir.mkdir(parents=True)
    daily_rows = []
    px = 9200.0
    for i in range(30):
        px = px * (1.012 if i % 2 == 0 else 0.994)
        daily_rows.append(
            {
                "dEven": f"202610{i + 1:02d}" if i < 28 else f"202611{i - 27:02d}",
                "priceFirst": round(px * 0.99, 1),
                "priceMax": round(px * 1.015, 1),
                "priceMin": round(px * 0.985, 1),
                "pClosing": round(px, 1),
                "pDrCotVal": round(px, 1),
                "priceYesterday": round(px * 0.995, 1),
                "qTotTran5J": 100000 + i * 1000,
                "qTotCap": round(px * (100000 + i * 1000), 1),
                "zTotTran": 400 + i,
            }
        )
    with gzip.open(inst_dir / "daily_history_all.json.gz", "wt", encoding="utf-8") as fh:
        json.dump({"closingPriceDaily": daily_rows}, fh)

    client = APIClient()
    with override_settings(RAW_DATA_DIR=str(raw_dir), PARQUET_DATA_DIR=str(parquet_dir)):
        r_ov = client.get("/api/market-overview/")
        assert r_ov.status_code == 200
        assert r_ov.json()["summary"]["active_contracts"] == 1
        assert len(r_ov.json()["top_calls"]) == 1

        r_chain = client.get("/api/options/chain/?underlying=فولاد&include_greeks=1")
        assert r_chain.status_code == 200
        chain_rows = r_chain.json()["rows"]
        assert len(chain_rows) == 1
        assert chain_rows[0]["call"]["greeks_theoretical"] is True
        assert chain_rows[0]["call"]["delta"] is not None

        r_hist = client.get(f"/api/instruments/{u.ins_code}/daily-history/?days=25")
        assert r_hist.status_code == 200
        hist = r_hist.json()
        assert hist["total_available_days"] == 30
        assert hist["returned_days"] == 25
        assert hist["historical_volatility"]["latest"]["hv_20"] is not None

        r_csv = client.get(f"/api/instruments/{u.ins_code}/daily-history/?download=csv")
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv["Content-Type"]
        assert "trade_date,open,high,low,close" in r_csv.content.decode("utf-8")

        r_vol = client.get(f"/api/analytics/volatility/{u.ins_code}/")
        assert r_vol.status_code == 200
        vol = r_vol.json()
        assert vol["historical_volatility"]["latest"]["hv_20"] is not None
        assert len(vol["iv_smile"]) == 1
