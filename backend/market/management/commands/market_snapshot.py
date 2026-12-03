from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.color import no_style
from django.db import connection, transaction

from market.duckdb_service import clear_replay_dates_cache
from market.models import (
    CrawlTask,
    DataQualityReport,
    OptionContract,
    SystemSyncState,
    UnderlyingAsset,
)


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)


def export_market_snapshot(output_path: Path) -> dict[str, Any]:
    """Export current relational market tables to a compressed portable JSON snapshot."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    underlyings = [
        {
            "ticker": u.ticker,
            "name_fa": u.name_fa,
            "name_en": u.name_en,
            "ins_code": u.ins_code,
            "sector": u.sector,
            "last_price": u.last_price,
            "prev_close": u.prev_close,
            "daily_volume": u.daily_volume,
            "daily_value": u.daily_value,
            "daily_history_synced": u.daily_history_synced,
            "daily_min_date": u.daily_min_date,
            "daily_max_date": u.daily_max_date,
        }
        for u in UnderlyingAsset.objects.order_by("ticker")
    ]

    contracts = [
        {
            "ins_code": c.ins_code,
            "symbol": c.symbol,
            "title_fa": c.title_fa,
            "underlying_ins_code": c.underlying.ins_code,
            "option_type": c.option_type,
            "strike_price": c.strike_price,
            "maturity_jalali": c.maturity_jalali,
            "maturity_date": c.maturity_date.isoformat(),
            "contract_size": c.contract_size,
            "is_active": c.is_active,
            "last_price": c.last_price,
            "close_price": c.close_price,
            "prev_close": c.prev_close,
            "bid_price": c.bid_price,
            "ask_price": c.ask_price,
            "bid_volume": c.bid_volume,
            "ask_volume": c.ask_volume,
            "open_interest": c.open_interest,
            "daily_volume": c.daily_volume,
            "daily_value": c.daily_value,
            "daily_trades": c.daily_trades,
            "last_trade_date": c.last_trade_date,
            "daily_history_synced": c.daily_history_synced,
            "daily_min_date": c.daily_min_date,
            "daily_max_date": c.daily_max_date,
        }
        for c in OptionContract.objects.select_related("underlying").order_by("ins_code")
    ]

    tasks = [
        {
            "ins_code": t.ins_code,
            "symbol": t.symbol,
            "instrument_kind": t.instrument_kind,
            "trade_date": t.trade_date,
            "expected_trades": t.expected_trades,
            "status": t.status,
            "attempts": t.attempts,
            "raw_file_path": t.raw_file_path,
            "raw_byte_size": t.raw_byte_size,
            "raw_sha256": t.raw_sha256,
            "fetched_record_count": t.fetched_record_count,
            "error_message": t.error_message,
        }
        for t in CrawlTask.objects.order_by("trade_date", "ins_code")
    ]

    quality_reports = [
        {
            "ins_code": q.ins_code,
            "symbol": q.symbol,
            "underlying_ticker": q.underlying_ticker,
            "instrument_kind": q.instrument_kind,
            "trade_date": q.trade_date,
            "expected_trades": q.expected_trades,
            "cleaned_ticks": q.cleaned_ticks,
            "canceled_ticks": q.canceled_ticks,
            "duplicate_ticks": q.duplicate_ticks,
            "missing_ticks": q.missing_ticks,
            "match_pct": q.match_pct,
            "status": q.status,
            "note": q.note,
        }
        for q in DataQualityReport.objects.order_by("trade_date", "ins_code")
    ]

    sync_row = SystemSyncState.objects.filter(key="default").first()
    sync_state = (
        {
            "last_discovered_date": sync_row.last_discovered_date,
            "last_daily_sync_date": sync_row.last_daily_sync_date,
            "historical_discovery_cursor": sync_row.historical_discovery_cursor,
            "historical_discovery_completed": sync_row.historical_discovery_completed,
            "last_etl_run_at": _iso_or_none(sync_row.last_etl_run_at),
            "last_sync_finished_at": _iso_or_none(sync_row.last_sync_finished_at),
            "last_sync_summary": sync_row.last_sync_summary or {},
        }
        if sync_row
        else {}
    )

    completed_dates = [t["trade_date"] for t in tasks if t["status"] == "COMPLETED" and t["trade_date"]]
    latest_collected = max(completed_dates) if completed_dates else (sync_state.get("last_discovered_date") or "")

    payload = {
        "schema_version": 1,
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "latest_collected_date": latest_collected,
        "counts": {
            "underlyings": len(underlyings),
            "contracts": len(contracts),
            "crawl_tasks": len(tasks),
            "quality_reports": len(quality_reports),
        },
        "sync_state": sync_state,
        "underlyings": underlyings,
        "contracts": contracts,
        "crawl_tasks": tasks,
        "quality_reports": quality_reports,
    }

    tmp_path = output_path.with_suffix(".tmp")
    with gzip.open(tmp_path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    tmp_path.replace(output_path)

    return {
        "status": "exported",
        "path": str(output_path),
        "byte_size": output_path.stat().st_size,
        "latest_collected_date": latest_collected,
        **payload["counts"],
    }


def restore_market_snapshot(input_path: Path, if_empty: bool = True) -> dict[str, Any]:
    """Restore relational market snapshot idempotently when database is empty (or always if if_empty=False)."""
    if not input_path.is_file():
        return {"status": "missing_snapshot", "path": str(input_path)}

    if if_empty and OptionContract.objects.exists():
        return {"status": "skipped_non_empty", "existing_contracts": OptionContract.objects.count()}

    with gzip.open(input_path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)

    underlyings_data = payload.get("underlyings") or []
    contracts_data = payload.get("contracts") or []
    tasks_data = payload.get("crawl_tasks") or []
    quality_data = payload.get("quality_reports") or []
    sync_data = payload.get("sync_state") or {}

    with transaction.atomic():
        for u in underlyings_data:
            UnderlyingAsset.objects.update_or_create(
                ins_code=str(u["ins_code"]),
                defaults={
                    "ticker": u["ticker"],
                    "name_fa": u.get("name_fa") or u["ticker"],
                    "name_en": u.get("name_en") or "",
                    "sector": u.get("sector") or "",
                    "last_price": float(u.get("last_price") or 0.0),
                    "prev_close": float(u.get("prev_close") or 0.0),
                    "daily_volume": int(u.get("daily_volume") or 0),
                    "daily_value": float(u.get("daily_value") or 0.0),
                    "daily_history_synced": bool(u.get("daily_history_synced", False)),
                    "daily_min_date": str(u.get("daily_min_date") or ""),
                    "daily_max_date": str(u.get("daily_max_date") or ""),
                },
            )

        u_by_code = {u.ins_code: u for u in UnderlyingAsset.objects.all()}
        contract_objs: list[OptionContract] = []
        for c in contracts_data:
            u_obj = u_by_code.get(str(c.get("underlying_ins_code") or ""))
            if u_obj is None:
                continue
            contract_objs.append(
                OptionContract(
                    ins_code=str(c["ins_code"]),
                    symbol=c["symbol"],
                    title_fa=c.get("title_fa") or c["symbol"],
                    underlying=u_obj,
                    option_type=c["option_type"],
                    strike_price=float(c["strike_price"]),
                    maturity_jalali=str(c.get("maturity_jalali") or ""),
                    maturity_date=date.fromisoformat(str(c["maturity_date"])),
                    contract_size=int(c.get("contract_size") or 1000),
                    is_active=bool(c.get("is_active", True)),
                    last_price=float(c.get("last_price") or 0.0),
                    close_price=float(c.get("close_price") or 0.0),
                    prev_close=float(c.get("prev_close") or 0.0),
                    bid_price=float(c.get("bid_price") or 0.0),
                    ask_price=float(c.get("ask_price") or 0.0),
                    bid_volume=int(c.get("bid_volume") or 0),
                    ask_volume=int(c.get("ask_volume") or 0),
                    open_interest=int(c.get("open_interest") or 0),
                    daily_volume=int(c.get("daily_volume") or 0),
                    daily_value=float(c.get("daily_value") or 0.0),
                    daily_trades=int(c.get("daily_trades") or 0),
                    last_trade_date=str(c.get("last_trade_date") or ""),
                    daily_history_synced=bool(c.get("daily_history_synced", False)),
                    daily_min_date=str(c.get("daily_min_date") or ""),
                    daily_max_date=str(c.get("daily_max_date") or ""),
                )
            )
        if contract_objs:
            OptionContract.objects.bulk_create(contract_objs, batch_size=1000, ignore_conflicts=True)

        task_objs = [
            CrawlTask(
                ins_code=str(t["ins_code"]),
                symbol=str(t.get("symbol") or ""),
                instrument_kind=str(t.get("instrument_kind") or "OPTION"),
                trade_date=str(t["trade_date"]),
                expected_trades=int(t.get("expected_trades") or 0),
                status=str(t.get("status") or "PENDING"),
                attempts=int(t.get("attempts") or 0),
                raw_file_path=str(t.get("raw_file_path") or ""),
                raw_byte_size=int(t.get("raw_byte_size") or 0),
                raw_sha256=str(t.get("raw_sha256") or ""),
                fetched_record_count=int(t.get("fetched_record_count") or 0),
                error_message=str(t.get("error_message") or ""),
            )
            for t in tasks_data
        ]
        if task_objs:
            CrawlTask.objects.bulk_create(task_objs, batch_size=2000, ignore_conflicts=True)

        dq_objs = [
            DataQualityReport(
                ins_code=str(q["ins_code"]),
                symbol=str(q.get("symbol") or ""),
                underlying_ticker=str(q.get("underlying_ticker") or ""),
                instrument_kind=str(q.get("instrument_kind") or "OPTION"),
                trade_date=str(q["trade_date"]),
                expected_trades=int(q.get("expected_trades") or 0),
                cleaned_ticks=int(q.get("cleaned_ticks") or 0),
                canceled_ticks=int(q.get("canceled_ticks") or 0),
                duplicate_ticks=int(q.get("duplicate_ticks") or 0),
                missing_ticks=int(q.get("missing_ticks") or 0),
                match_pct=float(q.get("match_pct") or 0.0),
                status=str(q.get("status") or "PASS"),
                note=str(q.get("note") or ""),
            )
            for q in quality_data
        ]
        if dq_objs:
            DataQualityReport.objects.bulk_create(dq_objs, batch_size=1000, ignore_conflicts=True)

        if sync_data:
            sync_obj, _ = SystemSyncState.objects.get_or_create(key="default")
            sync_obj.last_discovered_date = str(sync_data.get("last_discovered_date") or "")
            sync_obj.last_daily_sync_date = str(sync_data.get("last_daily_sync_date") or "")
            sync_obj.historical_discovery_cursor = str(sync_data.get("historical_discovery_cursor") or "")
            sync_obj.historical_discovery_completed = bool(sync_data.get("historical_discovery_completed", False))
            sync_obj.is_syncing = False
            sync_obj.last_sync_status = "idle"
            sync_obj.last_sync_summary = sync_data.get("last_sync_summary") or {}
            sync_obj.save()

    if connection.vendor == "postgresql":
        sql_list = connection.ops.sequence_reset_sql(
            no_style(),
            [UnderlyingAsset, OptionContract, CrawlTask, DataQualityReport, SystemSyncState],
        )
        if sql_list:
            with connection.cursor() as cur:
                for sql in sql_list:
                    cur.execute(sql)

    clear_replay_dates_cache()
    return {
        "status": "restored",
        "path": str(input_path),
        "underlyings": UnderlyingAsset.objects.count(),
        "contracts": OptionContract.objects.count(),
        "crawl_tasks": CrawlTask.objects.count(),
        "quality_reports": DataQualityReport.objects.count(),
    }


class Command(BaseCommand):
    help = "Export or restore the portable project market snapshot (PostgreSQL metadata)."

    def add_arguments(self, parser) -> None:
        parser.add_argument("action", choices=["export", "restore"], help="Operation to perform")
        parser.add_argument(
            "--path",
            default=str(Path(settings.SNAPSHOT_DIR) / "market_snapshot.json.gz"),
            help="Snapshot file path (default: data/snapshot/market_snapshot.json.gz)",
        )
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="For restore: only restore if OptionContract table is currently empty",
        )

    def handle(self, *args, **options) -> None:
        target = Path(options["path"])
        if options["action"] == "export":
            res = export_market_snapshot(target)
        else:
            res = restore_market_snapshot(target, if_empty=bool(options["if_empty"]))
        self.stdout.write(json.dumps(res, ensure_ascii=False, indent=2))
