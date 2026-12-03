from __future__ import annotations

import gzip
import json
import math
import tempfile
from datetime import date, timedelta
from pathlib import Path

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from market.analytics import (
    STRATEGY_PRESETS,
    build_strategy_preset_legs,
    compute_black_scholes,
    compute_historical_volatility,
    evaluate_strategy_payoff,
    solve_implied_volatility,
)
from market.models import OptionContract, UnderlyingAsset


class AnalyticsMathTestCase(TestCase):
    def test_black_scholes_reference_and_parity(self) -> None:
        call = compute_black_scholes(100.0, 100.0, 365.0, 0.20, "CALL", risk_free_rate=0.05, dividend_yield=0.0)
        put = compute_black_scholes(100.0, 100.0, 365.0, 0.20, "PUT", risk_free_rate=0.05, dividend_yield=0.0)

        self.assertAlmostEqual(call.theoretical_price, 10.45058357, places=4)
        self.assertAlmostEqual(put.theoretical_price, 5.57352602, places=4)
        rhs = 100.0 - 100.0 * math.exp(-0.05)
        self.assertAlmostEqual(call.theoretical_price - put.theoretical_price, rhs, places=6)
        self.assertAlmostEqual(call.delta - put.delta, 1.0, places=7)
        self.assertAlmostEqual(call.gamma, put.gamma, places=7)
        self.assertLess(call.theta_daily, 0.0)
        self.assertGreater(call.vega_per_1pct, 0.0)

    def test_implied_volatility_and_arbitrage_bounds(self) -> None:
        bs = compute_black_scholes(10000.0, 10500.0, 40.0, 0.62, "CALL", risk_free_rate=0.25)
        solved = solve_implied_volatility(bs.theoretical_price, 10000.0, 10500.0, 40.0, "CALL", risk_free_rate=0.25)
        self.assertTrue(solved["converged"])
        self.assertAlmostEqual(solved["implied_volatility"], 0.62, places=3)

        bad = solve_implied_volatility(100.0, 10000.0, 5000.0, 60.0, "CALL", risk_free_rate=0.25)
        self.assertFalse(bad["converged"])
        self.assertIsNone(bad["implied_volatility"])
        self.assertEqual(bad["status"], "BELOW_ARBITRAGE_BOUND")

    def test_historical_volatility_calculation(self) -> None:
        bars = []
        price = 10000.0
        start_dt = date(2026, 1, 1)
        for i in range(65):
            if i > 0:
                price *= math.exp(0.01 if i % 2 == 1 else -0.01)
            bars.append({"trade_date": (start_dt + timedelta(days=i)).strftime("%Y%m%d"), "open": price, "high": price * 1.01, "low": price * 0.99, "close": price})
        hv = compute_historical_volatility(bars, trading_days_per_year=245, windows=(20, 60))
        self.assertEqual(hv["observations"], 65)
        self.assertIsNotNone(hv["latest"]["hv_60"])
        self.assertAlmostEqual(hv["latest"]["hv_60"], 0.01 * math.sqrt(245), delta=0.002)

    def test_all_16_strategies_and_exact_payoffs(self) -> None:
        self.assertEqual(len(STRATEGY_PRESETS), 16)
        for pid, meta in STRATEGY_PRESETS.items():
            legs = build_strategy_preset_legs(pid, spot_price=10000.0, volatility=0.45, days_to_expiry=30.0)
            self.assertEqual(len(legs), meta["legs_count"])
            res = evaluate_strategy_payoff(spot_price=10000.0, legs=legs)
            self.assertGreaterEqual(len(res["curve"]), 21)

        bcs = evaluate_strategy_payoff(
            spot_price=10000.0,
            legs=[
                {"instrument_type": "CALL", "side": "LONG", "strike": 9500, "premium": 800, "quantity": 1, "contract_size": 1},
                {"instrument_type": "CALL", "side": "SHORT", "strike": 10500, "premium": 300, "quantity": 1, "contract_size": 1},
            ],
        )
        self.assertAlmostEqual(bcs["summary"]["max_loss"], -500.0)
        self.assertAlmostEqual(bcs["summary"]["max_profit"], 500.0)
        self.assertEqual(bcs["summary"]["break_evens"], [10000.0])


class DrfAndAnalyticsEndpointsTestCase(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.underlying = UnderlyingAsset.objects.create(
            ticker="فولاد",
            name_fa="فولاد مبارکه اصفهان",
            ins_code="46348559193224090",
            last_price=10000.0,
            prev_close=9800.0,
            daily_volume=5000000,
            daily_value=50000000000.0,
            daily_history_synced=True,
        )
        self.contract = OptionContract.objects.create(
            ins_code="999000111222",
            symbol="ضفول3001",
            title_fa="اختیارخ فولاد-10000-1405/09/30",
            underlying=self.underlying,
            option_type="CALL",
            strike_price=10000.0,
            maturity_jalali="1405/09/30",
            maturity_date=date.today() + timedelta(days=30),
            contract_size=1000,
            is_active=True,
            last_price=850.0,
            close_price=840.0,
            prev_close=800.0,
            daily_volume=1200,
            daily_value=1020000000.0,
            open_interest=5000,
        )

    def test_drf_browsable_api_html_json_and_docs(self) -> None:
        r_html = self.client.get("/api/", HTTP_ACCEPT="text/html,application/xhtml+xml")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("text/html", r_html["Content-Type"])

        r_json = self.client.get("/api/", HTTP_ACCEPT="application/json")
        self.assertEqual(r_json.status_code, 200)
        self.assertIn("analytics-black-scholes", r_json.json())

        r_schema = self.client.get("/api/schema/", HTTP_ACCEPT="application/json")
        self.assertEqual(r_schema.status_code, 200)
        self.assertIn("/api/analytics/strategy-payoff/", r_schema.json().get("paths", {}))

        r_docs = self.client.get("/api/docs/", HTTP_ACCEPT="text/html")
        self.assertEqual(r_docs.status_code, 200)

    def test_quantitative_endpoints(self) -> None:
        r_bs = self.client.post(
            "/api/analytics/black-scholes/",
            {"option_type": "CALL", "spot_price": 10000, "strike_price": 10000, "days_to_expiry": 30, "volatility": 0.45},
            format="json",
        )
        self.assertEqual(r_bs.status_code, 200)
        theo = r_bs.json()["result"]["theoretical_price"]

        r_iv = self.client.post(
            "/api/analytics/implied-volatility/",
            {"option_type": "CALL", "market_price": theo, "spot_price": 10000, "strike_price": 10000, "days_to_expiry": 30},
            format="json",
        )
        self.assertEqual(r_iv.status_code, 200)
        self.assertTrue(r_iv.json()["result"]["converged"])

        r_strat = self.client.post(
            "/api/analytics/strategy-payoff/",
            {"spot_price": 10000, "strategy_preset": "iron_condor", "include_fees": True},
            format="json",
        )
        self.assertEqual(r_strat.status_code, 200)
        self.assertEqual(len(r_strat.json()["legs"]), 4)
        self.assertEqual(len(r_strat.json()["presets"]), 16)

    def test_market_overview_daily_history_and_volatility(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_dir = Path(tmpdir) / "raw"
            inst_dir = raw_dir / self.underlying.ins_code
            inst_dir.mkdir(parents=True)
            rows = []
            px = 9200.0
            for i in range(30):
                px *= 1.012 if i % 2 == 0 else 0.994
                rows.append({"dEven": f"202610{i + 1:02d}" if i < 28 else f"202611{i - 27:02d}", "pClosing": round(px, 1), "qTotTran5J": 100000})
            with gzip.open(inst_dir / "daily_history_all.json.gz", "wt", encoding="utf-8") as fh:
                json.dump({"closingPriceDaily": rows}, fh)

            with override_settings(RAW_DATA_DIR=str(raw_dir), PARQUET_DATA_DIR=str(Path(tmpdir) / "parquet")):
                r_ov = self.client.get("/api/market-overview/")
                self.assertEqual(r_ov.status_code, 200)
                self.assertEqual(r_ov.json()["summary"]["active_contracts"], 1)

                r_hist = self.client.get(f"/api/instruments/{self.underlying.ins_code}/daily-history/?days=20")
                self.assertEqual(r_hist.status_code, 200)
                self.assertEqual(r_hist.json()["returned_days"], 20)
                self.assertIsNotNone(r_hist.json()["historical_volatility"]["latest"]["hv_20"])

                r_csv = self.client.get(f"/api/instruments/{self.underlying.ins_code}/daily-history/?download=csv", HTTP_ACCEPT="text/csv")
                self.assertEqual(r_csv.status_code, 200)
                self.assertIn("text/csv", r_csv["Content-Type"])
                self.assertIn("trade_date,open,high,low,close", r_csv.content.decode("utf-8"))

                r_vol = self.client.get(f"/api/analytics/volatility/{self.underlying.ins_code}/")
                self.assertEqual(r_vol.status_code, 200)
                self.assertEqual(len(r_vol.json()["iv_smile"]), 1)

                r_chain = self.client.get("/api/options/chain/?underlying=فولاد&include_greeks=1")
                self.assertEqual(r_chain.status_code, 200)
                self.assertTrue(r_chain.json()["rows"][0]["call"]["greeks_theoretical"])

                r_und = self.client.get("/api/underlyings/")
                self.assertEqual(r_und.status_code, 200)
                self.assertGreaterEqual(r_und.json()["count"], 1)

                import pandas as pd
                from market.duckdb_service import DuckDBMarketService
                from etl.parquet_store import PartitionedParquetStore

                pq_dir = Path(tmpdir) / "parquet"
                store = PartitionedParquetStore(pq_dir)
                sample_df = pd.DataFrame([{"ins_code": self.underlying.ins_code, "trade_date": "20261130", "price": 10000.0, "volume": 10}])
                store.write_ticks_partition(self.underlying.ins_code, "20210808", sample_df.assign(trade_date="20210808"))
                store.write_ticks_partition(self.underlying.ins_code, "20261130", sample_df)
                self.assertEqual(DuckDBMarketService(pq_dir).get_available_replay_dates(use_cache=False), ["20261130"])

    def test_snapshot_export_restore_and_gap_catchup_api(self) -> None:
        from market.management.commands.market_snapshot import export_market_snapshot, restore_market_snapshot
        from market.models import CrawlTask

        old_date = "20230524"
        recent_date = (date.today() - timedelta(days=3)).strftime("%Y%m%d")
        t_old = CrawlTask.objects.create(
            ins_code=self.contract.ins_code,
            symbol=self.contract.symbol,
            instrument_kind="OPTION",
            trade_date=old_date,
            expected_trades=15,
            status="COMPLETED",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            snap_file = Path(tmpdir) / "snapshot.json.gz"
            exp = export_market_snapshot(snap_file)
            self.assertEqual(exp["status"], "exported")
            self.assertEqual(exp["contracts"], 1)
            self.assertEqual(exp["latest_collected_date"], old_date)

            # Non-empty DB must be skipped when if_empty=True
            skip_res = restore_market_snapshot(snap_file, if_empty=True)
            self.assertEqual(skip_res["status"], "skipped_non_empty")

            # Wipe test SQLite DB and verify restore rebuilds all rows
            CrawlTask.objects.all().delete()
            OptionContract.objects.all().delete()
            UnderlyingAsset.objects.all().delete()
            restored = restore_market_snapshot(snap_file, if_empty=True)
            self.assertEqual(restored["status"], "restored")
            self.assertEqual(restored["contracts"], 1)
            self.assertEqual(restored["crawl_tasks"], 1)

            from market.duckdb_service import clear_replay_dates_cache

            clear_replay_dates_cache()
            pq_empty = Path(tmpdir) / "parquet_empty"
            pq_empty.mkdir(parents=True, exist_ok=True)
            with override_settings(PARQUET_DATA_DIR=str(pq_empty), AUTO_CATCHUP_ON_VISIT=False):
                r_dis = self.client.post("/api/sync/auto-catchup/", {}, format="json")
                self.assertEqual(r_dis.status_code, 200)
                self.assertEqual(r_dis.json()["status"], "disabled")
                self.assertEqual(r_dis.json()["last_collected_date"], old_date)
                self.assertTrue(r_dis.json()["has_gap"])
                self.assertTrue(r_dis.json()["exceeds_max_days"])

            # Gap > AUTO_CATCHUP_MAX_DAYS must refuse auto-catchup on page visit
            with override_settings(PARQUET_DATA_DIR=str(pq_empty), AUTO_CATCHUP_ON_VISIT=True, AUTO_CATCHUP_MAX_DAYS=14):
                r_large = self.client.post("/api/sync/auto-catchup/", {}, format="json")
                self.assertEqual(r_large.status_code, 200)
                self.assertEqual(r_large.json()["status"], "gap_too_large")

            # Recent gap within AUTO_CATCHUP_MAX_DAYS queues cleanly
            CrawlTask.objects.update_or_create(
                ins_code=self.contract.ins_code,
                trade_date=recent_date,
                defaults={
                    "symbol": self.contract.symbol,
                    "instrument_kind": "OPTION",
                    "expected_trades": 10,
                    "status": "COMPLETED",
                },
            )
            with override_settings(
                PARQUET_DATA_DIR=str(pq_empty),
                AUTO_CATCHUP_ON_VISIT=True,
                AUTO_CATCHUP_COOLDOWN_SECONDS=300,
                AUTO_CATCHUP_MAX_DAYS=14,
            ):
                r_q = self.client.post("/api/sync/auto-catchup/", {}, format="json")
                self.assertEqual(r_q.status_code, 202)
                self.assertEqual(r_q.json()["status"], "queued")
                self.assertEqual(r_q.json()["from_date"], recent_date)
                self.assertGreaterEqual(len(r_q.json()["missing_dates"]), 1)

                # Second immediate refresh does not enqueue duplicate job
                r_dup = self.client.post("/api/sync/auto-catchup/", {}, format="json")
                self.assertEqual(r_dup.status_code, 202)
                self.assertEqual(r_dup.json()["status"], "already_running")

    def test_crawler_compute_discovery_dates_window(self) -> None:
        from unittest.mock import MagicMock
        from crawler.config import CrawlerConfig
        from crawler.crawler import TsetmcResumableCrawler

        store = MagicMock()
        store.get_failed_discovery_dates.return_value = []
        crawler = TsetmcResumableCrawler(config=CrawlerConfig(), state_store=store, client=MagicMock())
        # Window 2025-08-13 (1404/05/22 Wed) -> 2025-08-17 (1404/05/26 Sun): skips Thu/Fri, keeps Sat/Sun + Wed
        dates = crawler.compute_discovery_dates(start_date="20250813", end_date="20250817")
        self.assertGreaterEqual(len(dates), 2)
        self.assertTrue(all("20250813" <= d <= "20250817" for d in dates))
        self.assertIn("20250813", dates)
        self.assertIn("20250817", dates)


class AuthSessionFlowTestCase(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()

    def test_direct_register_profile_logout_login_flow(self) -> None:
        r_reg = self.client.post(
            "/api/auth/register/",
            {
                "first_name": "Ali",
                "last_name": "Rezaei",
                "username": "ali_trader",
                "password": "StrongOptionPass!2026",
            },
            format="json",
        )
        self.assertEqual(r_reg.status_code, 201)
        body = r_reg.json()
        self.assertTrue(body["authenticated"])
        user_data = body["user"]
        self.assertEqual(user_data["username"], "ali_trader")
        self.assertEqual(user_data["first_name"], "Ali")
        self.assertEqual(user_data["last_name"], "Rezaei")
        self.assertEqual(user_data["initials"], "AR")
        self.assertNotIn("email", user_data)
        self.assertNotIn("is_email_verified", user_data)

        # Profile GET and PATCH work immediately under session auth
        r_me = self.client.get("/api/auth/me/")
        self.assertTrue(r_me.json()["authenticated"])

        r_patch = self.client.patch(
            "/api/auth/me/",
            {"first_name": "Mohammad", "last_name": "Karimi"},
            format="json",
        )
        self.assertEqual(r_patch.status_code, 200)
        self.assertEqual(r_patch.json()["user"]["full_name"], "Mohammad Karimi")
        self.assertEqual(r_patch.json()["user"]["initials"], "MK")

        # Duplicate signup for same username (case-insensitive) returns 409
        r_dup = self.client.post(
            "/api/auth/register/",
            {
                "first_name": "Other",
                "last_name": "User",
                "username": "ALI_Trader",
                "password": "StrongOptionPass!2026",
            },
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409)

        # Logout and log back in with username + password
        r_out = self.client.post("/api/auth/logout/", {}, format="json")
        self.assertEqual(r_out.status_code, 200)
        self.assertFalse(r_out.json()["authenticated"])

        r_bad_pw = self.client.post(
            "/api/auth/login/",
            {"username": "ali_trader", "password": "WrongPassword123!"},
            format="json",
        )
        self.assertEqual(r_bad_pw.status_code, 401)

        r_in = self.client.post(
            "/api/auth/login/",
            {"username": "ali_trader", "password": "StrongOptionPass!2026"},
            format="json",
        )
        self.assertEqual(r_in.status_code, 200)
        self.assertTrue(r_in.json()["authenticated"])
        self.assertEqual(r_in.json()["user"]["full_name"], "Mohammad Karimi")

    def test_register_validation_rejects_short_username(self) -> None:
        res = self.client.post(
            "/api/auth/register/",
            {
                "first_name": "Sara",
                "last_name": "Ahmadi",
                "username": "ab",
                "password": "StrongOptionPass!2026",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400)


class LazyEtlEndpointTestCase(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.underlying = UnderlyingAsset.objects.create(
            ticker="شستا",
            name_fa="تامین اجتماعی",
            ins_code="46348559193224090",
            last_price=3700.0,
            prev_close=3650.0,
        )
        self.contract = OptionContract.objects.create(
            ins_code="20328060081343955",
            symbol="ضستا9055",
            title_fa="اختیارخ شستا",
            underlying=self.underlying,
            option_type="CALL",
            strike_price=3290.0,
            maturity_jalali="1405/09/11",
            maturity_date=date(2026, 12, 2),
            contract_size=1000,
            is_active=True,
            last_price=549.0,
            close_price=549.0,
            prev_close=356.0,
        )

    def test_candles_and_ticks_build_parquet_on_demand_from_raw(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            raw_dir = tmp / "raw"
            pq_dir = tmp / "parquet"
            (raw_dir / self.contract.ins_code).mkdir(parents=True, exist_ok=True)
            pq_dir.mkdir(parents=True, exist_ok=True)

            sample_payload = {
                "tradeHistory": [
                    {"insCode": None, "dEven": 20261129, "nTran": 2, "hEven": 100500, "qTitTran": 10, "pTran": 549.0, "iAnuTran": 0, "canceled": 0},
                    {"insCode": None, "dEven": 20261129, "nTran": 1, "hEven": 93000, "qTitTran": 5, "pTran": 520.0, "iAnuTran": 0, "canceled": 0},
                ]
            }
            gz_path = raw_dir / self.contract.ins_code / "20261129.json.gz"
            with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
                json.dump(sample_payload, fh)

            with override_settings(
                DATA_ROOT=str(tmp),
                RAW_DATA_DIR=str(raw_dir),
                PARQUET_DATA_DIR=str(pq_dir),
                FIXTURES_DIR=str(tmp / "fixtures"),
                QUALITY_REPORTS_DIR=str(tmp / "quality"),
            ):
                r_cand = self.client.get(f"/api/options/{self.contract.ins_code}/candles/?timeframe=5m&trade_date=20261129")
                self.assertEqual(r_cand.status_code, 200)
                cand_body = r_cand.json()
                self.assertGreater(cand_body["count"], 0)
                self.assertIn("20261129", cand_body["available_dates"])

                # Parquet files must now be persisted on disk in PAR1 format
                tick_pq = pq_dir / "ticks" / f"ins_code={self.contract.ins_code}" / "trade_date=20261129" / "part-0.parquet"
                self.assertTrue(tick_pq.is_file())
                self.assertEqual(tick_pq.read_bytes()[:4], b"PAR1")

                r_ticks = self.client.get(f"/api/options/{self.contract.ins_code}/ticks/?trade_date=20261129")
                self.assertEqual(r_ticks.status_code, 200)
                self.assertEqual(r_ticks.json()["count"], 2)
