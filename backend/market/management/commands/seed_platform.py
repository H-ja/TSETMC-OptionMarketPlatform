from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from crawler.discovery import UNDERLYING_UNIVERSE_25
from crawler.seed_fixtures import generate_seed_fixtures
from etl.config import EtlConfig
from etl.parquet_store import _is_real_parquet_file
from etl.pipeline import run_etl_pipeline
from market.models import (
    CrawlTask,
    DataQualityReport,
    OptionContract,
    SystemSyncState,
    UnderlyingAsset,
)


def seed_canonical_25_underlyings() -> tuple[int, int]:
    created_count = 0
    updated_count = 0
    with transaction.atomic():
        existing_by_ticker = {u.ticker: u for u in UnderlyingAsset.objects.select_for_update().all()}
        # Pass 1: vacate conflicting ins_codes safely when a canonical ticker's ins_code changed
        for idx, item in enumerate(UNDERLYING_UNIVERSE_25):
            ticker = str(item["ticker"])
            target_code = str(item["ins_code"])
            obj = existing_by_ticker.get(ticker)
            if obj is not None and obj.ins_code != target_code:
                obj.ins_code = f"__tmp_{obj.id}_{idx}"[:32]
                obj.last_price = 0.0
                obj.prev_close = 0.0
                obj.daily_volume = 0
                obj.daily_value = 0.0
                obj.daily_history_synced = False
                obj.daily_min_date = ""
                obj.daily_max_date = ""
                obj.save(
                    update_fields=[
                        "ins_code",
                        "last_price",
                        "prev_close",
                        "daily_volume",
                        "daily_value",
                        "daily_history_synced",
                        "daily_min_date",
                        "daily_max_date",
                        "updated_at",
                    ]
                )

        target_codes = {str(item["ins_code"]): str(item["ticker"]) for item in UNDERLYING_UNIVERSE_25}
        for obj in UnderlyingAsset.objects.select_for_update().filter(ins_code__in=list(target_codes.keys())):
            if obj.ticker != target_codes[obj.ins_code]:
                obj.ins_code = f"__tmp_other_{obj.id}"[:32]
                obj.save(update_fields=["ins_code", "updated_at"])

        # Pass 2: assign verified canonical ins_codes by ticker
        for item in UNDERLYING_UNIVERSE_25:
            ticker = str(item["ticker"])
            _, created = UnderlyingAsset.objects.update_or_create(
                ticker=ticker,
                defaults={
                    "ins_code": str(item["ins_code"]),
                    "name_fa": str(item["name_fa"]),
                    "name_en": str(item.get("name_en", "")),
                    "sector": str(item.get("sector", "")),
                },
            )
            if created:
                created_count += 1
            else:
                updated_count += 1
        SystemSyncState.objects.get_or_create(key="default")
    return created_count, updated_count


class Command(BaseCommand):
    help = "Seed canonical 25 TSE underlyings and (optionally) offline fixture dataset."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--underlyings-only",
            action="store_true",
            default=False,
            help="Seed only the canonical 25 underlying stocks without offline fixture ticks.",
        )
        parser.add_argument(
            "--force-regenerate",
            action="store_true",
            help="Force regeneration of raw seed fixtures and Parquet partitions.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        created, updated = seed_canonical_25_underlyings()
        self.stdout.write(
            self.style.SUCCESS(
                f"[seed_platform] Canonical 25 underlyings synchronized "
                f"(created={created}, updated={updated}, total={UnderlyingAsset.objects.count()})."
            )
        )

        if options.get("underlyings_only"):
            return

        force = bool(options.get("force_regenerate", False))
        fixtures_dir = Path(settings.FIXTURES_DIR)
        raw_dir = Path(settings.RAW_DATA_DIR)
        parquet_dir = Path(settings.PARQUET_DATA_DIR)
        quality_dir = Path(settings.QUALITY_REPORTS_DIR)

        manifest_path = fixtures_dir / "seed_manifest.json"
        if force or not manifest_path.exists():
            self.stdout.write("[seed_platform] Generating deterministic TSETMC raw .json.gz fixtures...")
            summary = generate_seed_fixtures(fixtures_dir=fixtures_dir, raw_dir=raw_dir)
            self.stdout.write(
                f"[seed_platform] Generated {summary.raw_files_written} raw files "
                f"({summary.contracts_count} contracts, match={summary.overall_match_pct}%)."
            )

        quality_report_path = quality_dir / "quality_report.json"
        ticks_root = parquet_dir / "ticks"
        existing_partitions = list(parquet_dir.rglob("*.parquet")) if parquet_dir.exists() else []
        has_legacy_partitions = any(not _is_real_parquet_file(path) for path in existing_partitions)
        if (
            force
            or has_legacy_partitions
            or not quality_report_path.exists()
            or not ticks_root.exists()
            or not any(ticks_root.iterdir())
        ):
            self.stdout.write("[seed_platform] Running ETL cleaning, as-of join, and Parquet builder...")
            etl_cfg = EtlConfig(
                data_root=Path(settings.DATA_ROOT),
                raw_data_dir=raw_dir,
                parquet_data_dir=parquet_dir,
                fixtures_dir=fixtures_dir,
                quality_reports_dir=quality_dir,
            )
            etl_cfg.ensure_directories()
            etl_res = run_etl_pipeline(config=etl_cfg, sync_db=False)
            self.stdout.write(
                f"[seed_platform] Wrote {etl_res.tick_partitions_written} tick partitions & "
                f"{etl_res.candle_partitions_written} candle partitions "
                f"(overall match={etl_res.overall_match_pct}%)."
            )

        bundle = json.loads(manifest_path.read_text(encoding="utf-8"))
        q_bundle = json.loads(quality_report_path.read_text(encoding="utf-8"))

        with transaction.atomic():
            underlying_map: dict[str, UnderlyingAsset] = {}
            for u in bundle.get("underlyings", []):
                obj, _ = UnderlyingAsset.objects.update_or_create(
                    ins_code=str(u["ins_code"]),
                    defaults={
                        "ticker": str(u["ticker"]),
                        "name_fa": str(u["name_fa"]),
                        "name_en": str(u.get("name_en", "")),
                        "sector": str(u.get("sector", "")),
                        "last_price": float(u.get("last_price", 0.0)),
                        "prev_close": float(u.get("prev_close", 0.0)),
                        "daily_volume": int(u.get("daily_volume", 0)),
                        "daily_value": float(u.get("daily_value", 0.0)),
                    },
                )
                underlying_map[obj.ins_code] = obj

            for c in bundle.get("contracts", []):
                u_obj = underlying_map.get(str(c["underlying_ins_code"]))
                if u_obj is None:
                    continue
                mat_iso = str(c["maturity_date"])
                mat_date = date.fromisoformat(mat_iso)
                OptionContract.objects.update_or_create(
                    ins_code=str(c["ins_code"]),
                    defaults={
                        "symbol": str(c["symbol"]),
                        "title_fa": str(c["title_fa"]),
                        "underlying": u_obj,
                        "option_type": str(c["option_type"]),
                        "strike_price": float(c["strike_price"]),
                        "maturity_jalali": str(c["maturity_jalali"]),
                        "maturity_date": mat_date,
                        "contract_size": int(c.get("contract_size", 1000)),
                        "is_active": bool(c.get("is_active", True)),
                        "last_price": float(c.get("last_price", 0.0)),
                        "close_price": float(c.get("close_price", 0.0)),
                        "prev_close": float(c.get("prev_close", 0.0)),
                        "bid_price": float(c.get("bid_price", 0.0)),
                        "ask_price": float(c.get("ask_price", 0.0)),
                        "open_interest": int(c.get("open_interest", 0)),
                        "daily_volume": int(c.get("daily_volume", 0)),
                        "daily_value": float(c.get("daily_value", 0.0)),
                        "daily_trades": int(c.get("daily_trades", 0)),
                        "last_trade_date": str(c.get("last_trade_date", "")),
                    },
                )

            for rec in q_bundle.get("records", []):
                ins_c = str(rec["ins_code"])
                t_date = str(rec["trade_date"])
                rel_gz = f"{ins_c}/{t_date}.json.gz"
                gz_file = raw_dir / rel_gz
                byte_sz = gz_file.stat().st_size if gz_file.exists() else 0

                CrawlTask.objects.update_or_create(
                    ins_code=ins_c,
                    trade_date=t_date,
                    defaults={
                        "symbol": str(rec.get("symbol", "")),
                        "instrument_kind": str(rec.get("instrument_kind", "OPTION")),
                        "expected_trades": int(rec.get("expected_trades", 0)),
                        "status": "COMPLETED",
                        "attempts": 1,
                        "raw_file_path": rel_gz,
                        "raw_byte_size": byte_sz,
                        "fetched_record_count": int(rec.get("cleaned_ticks", 0)),
                        "error_message": "",
                    },
                )

                DataQualityReport.objects.update_or_create(
                    ins_code=ins_c,
                    trade_date=t_date,
                    defaults={
                        "symbol": str(rec.get("symbol", "")),
                        "underlying_ticker": str(rec.get("underlying_ticker", "")),
                        "instrument_kind": str(rec.get("instrument_kind", "OPTION")),
                        "expected_trades": int(rec.get("expected_trades", 0)),
                        "cleaned_ticks": int(rec.get("cleaned_ticks", 0)),
                        "canceled_ticks": int(rec.get("canceled_ticks", 0)),
                        "duplicate_ticks": int(rec.get("duplicate_ticks", 0)),
                        "missing_ticks": int(rec.get("missing_ticks", 0)),
                        "match_pct": float(rec.get("match_pct", 100.0)),
                        "status": str(rec.get("status", "PASS")),
                        "note": str(rec.get("note", "")),
                    },
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"[seed_platform] Database ready: {UnderlyingAsset.objects.count()} underlyings, "
                f"{OptionContract.objects.count()} option contracts, "
                f"{DataQualityReport.objects.count()} quality audit records."
            )
        )
