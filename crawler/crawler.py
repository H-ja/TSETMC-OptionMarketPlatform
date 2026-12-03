from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from crawler.client import TsetmcHttpClient, TsetmcHttpError
from crawler.config import CrawlerConfig
from crawler.db_state import CrawlerStateStore
from crawler.discovery import (
    generate_candidate_trading_dates,
    is_option_instrument_candidate,
    normalize_persian,
    parse_option_instrument_metadata,
    parse_option_market_watch_row,
)
from crawler.guards import IPBlockDetectedError, MarketHoursGuardError, enforce_market_hours_guard
from crawler.jalali import parse_yyyymmdd, tehran_today
from crawler.storage import (
    RawArtifactMeta,
    merge_and_save_daily_history,
    raw_tick_file_path,
    save_raw_gz,
)

logger = logging.getLogger("tsetmc.crawler.orchestrator")


@dataclass
class IncrementalSyncReport:
    new_contracts: int
    total_contracts: int
    scheduled_tasks: int
    tasks_completed: int
    new_ticks: int
    last_discovered_date: str


class TsetmcResumableCrawler:
    def __init__(
        self,
        config: CrawlerConfig,
        state_store: CrawlerStateStore,
        client: TsetmcHttpClient,
        force_market_hours: bool = False,
    ) -> None:
        self.config = config
        self.state_store = state_store
        self.client = client
        self.force_market_hours = force_market_hours

    def compute_discovery_dates(
        self,
        max_dates: Optional[int] = None,
        full_history: bool = False,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> list[str]:
        today_dt = tehran_today()
        today_str = today_dt.strftime("%Y%m%d")
        all_candidates = generate_candidate_trading_dates(
            start_jalali_year=self.config.start_jalali_year,
            end_date=today_dt,
        )

        if start_date or end_date:
            lo = str(start_date or self.config.start_date_yyyymmdd)
            hi = str(end_date or today_str)
            window_dates = [d for d in all_candidates if lo <= d <= hi]
            get_failed = getattr(self.state_store, "get_failed_discovery_dates", None)
            if callable(get_failed):
                failed_in_win = {d for d in (get_failed() or []) if lo <= d <= hi}
                window_dates = sorted(set(window_dates) | failed_in_win)
            return window_dates

        watermark = self.state_store.get_discovery_watermark()
        existing_contracts = self.state_store.get_option_contracts_count()

        if full_history:
            all_candidates = generate_candidate_trading_dates(
                start_jalali_year=self.config.start_jalali_year,
                end_date=tehran_today(),
            )
            get_state = getattr(self.state_store, "get_historical_discovery_state", None)
            historical_state = get_state() if callable(get_state) else {"cursor": "", "completed": False}
            if historical_state.get("completed"):
                dates = []
            else:
                cursor = str(historical_state.get("cursor") or "")
                dates = [d for d in all_candidates if not cursor or d > cursor]
        elif watermark:
            dates = [d for d in all_candidates if d > watermark]
            if today_str in all_candidates and today_str not in dates:
                dates.append(today_str)
        elif existing_contracts == 0:
            # A genuinely fresh installation performs a historical universe scan
            # from CRAWLER_START_JALALI_YEAR. Limiting this to a short recent
            # lookback would permanently miss expired option contracts.
            dates = list(all_candidates)
        else:
            cutoff_str = (today_dt - timedelta(days=min(7, self.config.initial_lookback_days))).strftime("%Y%m%d")
            dates = [d for d in all_candidates if d >= cutoff_str]

        # Failed dates remain eligible even when a later date succeeds and moves the
        # monotonic watermark forward. Older state stores without this method remain usable.
        get_failed = getattr(self.state_store, "get_failed_discovery_dates", None)
        failed_dates: set[str] = set()
        if callable(get_failed):
            failed_dates = set(get_failed() or []) & set(all_candidates)
            dates = sorted(set(dates) | failed_dates)

        if max_dates is not None and max_dates > 0 and len(dates) > max_dates:
            # Never let a bounded daily scan push a previously failed date out
            # of the retry set. The limit applies to new dates only.
            recent_new = [d for d in dates if d not in failed_dates][-max_dates:]
            dates = sorted(set(failed_dates) | set(recent_new))
        return sorted(set(dates))

    async def _sync_live_option_market_watch(
        self,
        discovered_codes: set[str],
        underlying_lookup: dict[str, dict[str, Any]],
        today_dt: Any,
    ) -> int:
        """Seed active TSE/Fara Bourse options, underlyings, open interest, and bid/ask."""
        fetch_mw = getattr(self.client, "fetch_option_market_watch", None)
        if not callable(fetch_mw):
            return 0

        newly_inserted = 0
        upsert_underlying = getattr(self.state_store, "upsert_underlying_asset", None)
        for flow in (1, 2):
            try:
                payload = await fetch_mw(flow)
                rows = payload.get("instrumentOptMarketWatch") or []
            except Exception as exc:
                logger.warning("OptionMarketWatch flow=%d fetch failed: %s", flow, exc)
                continue

            for row in rows:
                if not isinstance(row, dict):
                    continue
                u_info, contract_pairs = parse_option_market_watch_row(row, reference_date=today_dt)
                if not u_info:
                    continue
                ticker = u_info["ticker"]
                is_canonical = ticker in underlying_lookup and underlying_lookup[ticker].get("ins_code") == u_info["ins_code"]
                if self.config.discover_all_option_underlyings or is_canonical:
                    if callable(upsert_underlying):
                        upsert_underlying(u_info)
                    underlying_lookup[ticker] = u_info
                else:
                    continue

                for contract, live_metrics in contract_pairs:
                    discovered_codes.add(contract.ins_code)
                    upsert_fn = self.state_store.upsert_option_contract
                    sig = inspect.signature(upsert_fn)
                    if "live_metrics" in sig.parameters:
                        inserted = upsert_fn(contract, live_metrics=live_metrics)
                    else:
                        inserted = upsert_fn(contract)
                    if inserted:
                        newly_inserted += 1
        return newly_inserted

    async def _resolve_dynamic_underlying(
        self,
        ticker: str,
        underlying_lookup: dict[str, dict[str, Any]],
        failed_tickers: set[str],
    ) -> Optional[dict[str, Any]]:
        clean_ticker = normalize_persian(ticker)
        if not clean_ticker or clean_ticker in failed_tickers:
            return None
        if clean_ticker in underlying_lookup:
            return underlying_lookup[clean_ticker]
        search_fn = getattr(self.client, "fetch_instrument_search", None)
        if not callable(search_fn):
            return None
        try:
            res = await search_fn(clean_ticker)
            hits = res.get("instrumentSearch") or []
            exact = [h for h in hits if normalize_persian(str(h.get("lVal18AFC") or "")) == clean_ticker]
            chosen = next((h for h in exact if h.get("lastDate") == 1), exact[0] if exact else None)
            if chosen and str(chosen.get("insCode") or "").isdigit():
                u_info = {
                    "ticker": clean_ticker,
                    "ins_code": str(chosen["insCode"]),
                    "name_fa": normalize_persian(str(chosen.get("lVal30") or clean_ticker)),
                    "name_en": "",
                    "sector": "صندوق یا سهم پایه آپشن",
                }
                upsert_underlying = getattr(self.state_store, "upsert_underlying_asset", None)
                if callable(upsert_underlying):
                    upsert_underlying(u_info)
                underlying_lookup[clean_ticker] = u_info
                return u_info
        except Exception as exc:
            logger.debug("InstrumentSearch failed for %s: %s", clean_ticker, exc)
        failed_tickers.add(clean_ticker)
        return None

    async def run_discovery(
        self,
        max_dates: Optional[int] = None,
        full_history: bool = False,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> tuple[int, int]:
        enforce_market_hours_guard(self.config, force=self.force_market_hours)
        self.state_store.seed_underlying_universe()

        get_lookup = getattr(self.state_store, "get_underlying_lookup", None)
        underlying_lookup: dict[str, dict[str, Any]] = get_lookup() if callable(get_lookup) else {}
        discovered_codes: set[str] = set()
        today_dt = tehran_today()

        newly_inserted = await self._sync_live_option_market_watch(
            discovered_codes=discovered_codes,
            underlying_lookup=underlying_lookup,
            today_dt=today_dt,
        )

        dates = self.compute_discovery_dates(
            max_dates=max_dates,
            full_history=full_history,
            start_date=start_date,
            end_date=end_date,
        )
        if not dates:
            logger.info("Discovery up-to-date; zero new candidate dates to scan (%d live contracts).", newly_inserted)
            return newly_inserted, len(discovered_codes)

        logger.info(
            "Running %s option discovery across %d date(s) (%s -> %s)...",
            "historical" if full_history else "incremental",
            len(dates),
            dates[0],
            dates[-1],
        )

        failed_tickers: set[str] = set()
        last_scanned_ok = ""
        for trade_date in dates:
            enforce_market_hours_guard(self.config, force=self.force_market_hours)
            try:
                payload = await self.client.fetch_market_watch_by_date(trade_date)
                rows = self._extract_discovery_rows(payload)
            except Exception as exc:
                logger.warning("Discovery date failed date=%s category=%s error=%s", trade_date, type(exc).__name__, exc)
                self._record_discovery_date(trade_date, success=False)
                continue

            for raw_item in rows:
                if not isinstance(raw_item, dict):
                    logger.warning("Ignoring malformed discovery record date=%s type=%s", trade_date, type(raw_item).__name__)
                    continue
                item = raw_item.get("instrument") if isinstance(raw_item.get("instrument"), dict) else raw_item
                ins_code = str(item.get("insCode") or item.get("InsCode") or "").strip()
                if not ins_code or not ins_code.isdigit() or ins_code in discovered_codes:
                    continue

                if not is_option_instrument_candidate(item):
                    continue

                try:
                    contract = parse_option_instrument_metadata(
                        item,
                        reference_date=today_dt,
                        allow_dynamic_underlyings=self.config.discover_all_option_underlyings,
                        underlying_lookup=underlying_lookup,
                    )
                    title = str(item.get("lVal30") or item.get("LVal30") or "").strip()
                    if contract is None and not title:
                        detail = await self.client.fetch_instrument_info(ins_code)
                        contract = parse_option_instrument_metadata(
                            detail,
                            reference_date=today_dt,
                            allow_dynamic_underlyings=self.config.discover_all_option_underlyings,
                            underlying_lookup=underlying_lookup,
                        )
                    if contract is not None and not contract.underlying_ins_code and self.config.discover_all_option_underlyings:
                        u_info = await self._resolve_dynamic_underlying(
                            contract.underlying_ticker, underlying_lookup, failed_tickers
                        )
                        if u_info:
                            contract.underlying_ins_code = str(u_info["ins_code"])
                        else:
                            contract = None

                    if contract is not None and contract.underlying_ins_code:
                        discovered_codes.add(contract.ins_code)
                        if self.state_store.upsert_option_contract(contract):
                            newly_inserted += 1
                except Exception as exc:
                    logger.warning("Ignoring malformed instrument date=%s ins_code=%s error=%s", trade_date, ins_code, exc)

            last_scanned_ok = trade_date
            self._record_discovery_date(trade_date, success=True)
            if full_history:
                set_cursor = getattr(self.state_store, "set_historical_discovery_cursor", None)
                if callable(set_cursor):
                    set_cursor(trade_date)

        if last_scanned_ok:
            self.state_store.set_discovery_watermark(last_scanned_ok)

        if full_history:
            all_candidates = generate_candidate_trading_dates(
                start_jalali_year=self.config.start_jalali_year,
                end_date=tehran_today(),
            )
            get_state = getattr(self.state_store, "get_historical_discovery_state", None)
            set_complete = getattr(self.state_store, "mark_historical_discovery_completed", None)
            get_failed = getattr(self.state_store, "get_failed_discovery_dates", None)
            state = get_state() if callable(get_state) else {}
            failed = get_failed() if callable(get_failed) else []
            if callable(set_complete):
                set_complete(bool(all_candidates) and str(state.get("cursor") or "") >= all_candidates[-1] and not failed)

        logger.info(
            "Incremental discovery finished: %d new contracts inserted (%d seen).",
            newly_inserted,
            len(discovered_codes),
        )
        return newly_inserted, len(discovered_codes)

    @staticmethod
    def _extract_discovery_rows(payload: dict | list) -> list[dict]:
        """Normalize known TSETMC historical-market response wrappers."""
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            raise ValueError("Historical market snapshot response must be an object or list")

        row_keys = (
            "instrmentsHistory",
            "instrumentsHistory",
            "instrumentHistory",
            "closingPriceDailyHistoryWithInstDetails",
            "tradeDate",
            "marketWatch",
            "marketwatch",
            "data",
            "result",
        )
        pending: list[dict] = [payload]
        visited: set[int] = set()
        while pending:
            current = pending.pop(0)
            if id(current) in visited:
                continue
            visited.add(id(current))
            for key in row_keys:
                value = current.get(key)
                if isinstance(value, list):
                    return value
                if isinstance(value, dict):
                    pending.append(value)
        raise ValueError("Historical market snapshot response has no recognized instrument list")

    def _record_discovery_date(self, trade_date: str, success: bool) -> None:
        record = getattr(self.state_store, "set_discovery_date_status", None)
        if callable(record):
            record(trade_date, success=success)

    def compute_daily_sync_days_param(self, ins_code: str) -> int:
        max_synced = self.state_store.get_instrument_max_synced_date(ins_code)
        if not max_synced or len(max_synced) != 8:
            # TSETMC's `n=0` means all available daily history. Use it for a
            # newly discovered contract so expired contracts are not truncated
            # to an arbitrary recent lookback window.
            return 0
        is_synced_fn = getattr(self.state_store, "is_daily_history_synced", None)
        if callable(is_synced_fn) and not is_synced_fn(ins_code):
            return 0
        try:
            last_dt = parse_yyyymmdd(max_synced)
            delta_days = max(1, (tehran_today() - last_dt).days)
            return delta_days + 3
        except Exception:
            return max(1, int(self.config.initial_lookback_days))

    async def sync_daily_trade_schedules(
        self,
        force_today: bool = False,
        full_history: bool = False,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> int:
        enforce_market_hours_guard(self.config, force=self.force_market_hours)
        reclassify = getattr(self.state_store, "reclassify_pre_1402_pending_tasks", None)
        start_bound = max(self.config.start_date_yyyymmdd, str(start_date)) if start_date else self.config.start_date_yyyymmdd
        end_bound = str(end_date) if end_date else ""
        if callable(reclassify):
            reclassified = reclassify(self.config.start_date_yyyymmdd)
            if reclassified:
                logger.info("Moved %d pre-1402 (< %s) pending tasks out of active queue.", reclassified, self.config.start_date_yyyymmdd)

        instruments = self.state_store.get_all_tracked_instruments()
        today_dt = tehran_today()
        cutoff_ref = parse_yyyymmdd(start_bound) if start_date else today_dt
        cutoff_expired = cutoff_ref - timedelta(days=7)

        pending_instruments: list[dict[str, Any]] = []
        for inst in instruments:
            ins_code = str(inst["ins_code"])
            kind = str(inst["instrument_kind"])
            already_synced = bool(inst.get("daily_history_synced", False))
            mat_date = inst.get("maturity_date")
            daily_file = self.config.raw_data_dir / ins_code / "daily_history_all.json.gz"
            if kind == "OPTION" and mat_date is not None and mat_date < cutoff_expired:
                if start_date or (not force_today and already_synced and daily_file.is_file()):
                    continue
            pending_instruments.append(inst)

        logger.info(
            "Syncing daily trade schedules for %d/%d tracked instruments (start_bound=%s, end_bound=%s)...",
            len(pending_instruments),
            len(instruments),
            start_bound,
            end_bound or "today",
        )

        sem = asyncio.Semaphore(max(1, self.config.daily_sync_concurrency))
        scheduled_count = 0
        latest_seen_date = ""
        batch_enqueue_fn = getattr(self.state_store, "enqueue_crawl_tasks_batch", None)
        mark_synced_fn = getattr(self.state_store, "mark_daily_history_synced", None)

        async def _sync_one(inst: dict[str, Any]) -> tuple[int, str]:
            ins_code = str(inst["ins_code"])
            symbol = str(inst["symbol"])
            kind = str(inst["instrument_kind"])
            daily_file = self.config.raw_data_dir / ins_code / "daily_history_all.json.gz"
            already_synced = bool(inst.get("daily_history_synced", False))
            if start_date and already_synced:
                days_param = max(3, (today_dt - cutoff_ref).days + 5)
                needs_full = False
            else:
                needs_full = full_history or not already_synced or not daily_file.is_file()
                days_param = 0 if needs_full else self.compute_daily_sync_days_param(ins_code)

            async with sem:
                enforce_market_hours_guard(self.config, force=self.force_market_hours)
                try:
                    daily_payload = await self.client.fetch_closing_price_daily_list(ins_code, days=days_param)
                except Exception as exc:
                    logger.warning(
                        "Failed fetching daily list (days=%d) for %s (%s): %s",
                        days_param, symbol, ins_code, exc,
                    )
                    return 0, ""

            if not isinstance(daily_payload, dict) or not isinstance(daily_payload.get("closingPriceDaily"), list):
                logger.warning(
                    "Daily-history schema invalid symbol=%s ins_code=%s; skipping schedule update",
                    symbol, ins_code,
                )
                return 0, ""

            try:
                merged_rows, _ = merge_and_save_daily_history(
                    ins_code=ins_code,
                    new_payload=daily_payload,
                    raw_dir=self.config.raw_data_dir,
                    append_manifest=True,
                    min_trade_date=self.config.start_date_yyyymmdd,
                )
            except Exception:
                logger.exception(
                    "Unable to persist daily history symbol=%s ins_code=%s; task scheduling skipped",
                    symbol, ins_code,
                )
                return 0, ""

            if merged_rows:
                latest_bar = merged_rows[-1]
                self.state_store.update_instrument_daily_metrics(
                    ins_code=ins_code,
                    instrument_kind=kind,
                    latest_bar=latest_bar,
                )
                if callable(mark_synced_fn):
                    all_dates = [str(r.get("dEven") or "").strip() for r in merged_rows if len(str(r.get("dEven") or "").strip()) == 8]
                    if all_dates:
                        mark_synced_fn(ins_code, kind, min(all_dates), max(all_dates))
            elif callable(mark_synced_fn) and days_param == 0:
                mark_synced_fn(ins_code, kind, "", "")

            valid_pairs: list[tuple[str, int]] = []
            local_latest = ""
            rows_to_schedule = merged_rows if (needs_full and merged_rows) else daily_payload["closingPriceDaily"]
            for row in rows_to_schedule:
                if not isinstance(row, dict):
                    continue
                d_even = str(row.get("dEven") or "").strip()
                try:
                    if len(d_even) != 8:
                        continue
                    datetime.strptime(d_even, "%Y%m%d")
                    z_tot_tran = int(row.get("zTotTran") or 0)
                except (TypeError, ValueError):
                    continue
                if d_even > local_latest:
                    local_latest = d_even
                if d_even >= start_bound and (not end_bound or d_even <= end_bound):
                    valid_pairs.append((d_even, z_tot_tran))

            local_scheduled = 0
            if valid_pairs:
                if callable(batch_enqueue_fn):
                    local_scheduled = batch_enqueue_fn(
                        ins_code=ins_code,
                        symbol=symbol,
                        instrument_kind=kind,
                        rows=valid_pairs,
                        raw_dir=self.config.raw_data_dir,
                        force_today=force_today,
                        min_trade_date=start_bound,
                    )
                else:
                    for d_even, z_tot_tran in valid_pairs:
                        if self.state_store.enqueue_crawl_task(
                            ins_code=ins_code,
                            symbol=symbol,
                            instrument_kind=kind,
                            trade_date=d_even,
                            expected_trades=z_tot_tran,
                            raw_dir=self.config.raw_data_dir,
                            force_today=force_today,
                        ):
                            local_scheduled += 1
            return local_scheduled, local_latest

        chunk_size = 50
        update_activity = getattr(self.state_store, "update_crawler_activity", None)
        for idx in range(0, len(pending_instruments), chunk_size):
            chunk = pending_instruments[idx : idx + chunk_size]
            results = await asyncio.gather(*[_sync_one(inst) for inst in chunk])
            for cnt, max_dt in results:
                scheduled_count += cnt
                if max_dt > latest_seen_date:
                    latest_seen_date = max_dt
            if callable(update_activity):
                update_activity(
                    {
                        "phase": "daily_schedules",
                        "processed_instruments": min(idx + len(chunk), len(pending_instruments)),
                        "total_instruments": len(pending_instruments),
                        "scheduled_tasks": scheduled_count,
                    }
                )

        if latest_seen_date:
            self.state_store.set_daily_sync_watermark(latest_seen_date)

        logger.info("Scheduled %d new/updated active trade-day tick tasks.", scheduled_count)
        return scheduled_count

    async def process_pending_tick_tasks(
        self,
        batch_size: int = 100,
        force_today: bool = False,
        max_tasks: Optional[int] = None,
        on_etl_checkpoint: Optional[Callable[[], None]] = None,
        min_trade_date: Optional[str] = None,
        max_trade_date: Optional[str] = None,
    ) -> tuple[int, int]:
        completed = 0
        total_ticks = 0
        processed_total = 0
        since_last_etl = 0
        start_bound = max(self.config.start_date_yyyymmdd, str(min_trade_date)) if min_trade_date else self.config.start_date_yyyymmdd
        end_bound = str(max_trade_date) if max_trade_date else None
        sem = asyncio.Semaphore(max(1, self.config.tick_concurrency))
        update_activity = getattr(self.state_store, "update_crawler_activity", None)
        mark_unavail = getattr(self.state_store, "mark_task_unavailable", None)

        async def _run_one_task(task: dict[str, Any]) -> tuple[int, int]:
            task_id = int(task["id"])
            ins_code = str(task["ins_code"])
            trade_date = str(task["trade_date"])
            expected_trades = int(task.get("expected_trades") or 0)

            if not self.state_store.should_fetch_trade_history(
                ins_code=ins_code,
                trade_date=trade_date,
                expected_trades=expected_trades,
                raw_dir=self.config.raw_data_dir,
                force_today=force_today,
            ):
                gz_path = raw_tick_file_path(self.config.raw_data_dir, ins_code, trade_date)
                byte_sz = gz_path.stat().st_size if gz_path.exists() else 0
                self.state_store.mark_task_completed(
                    task_id=task_id,
                    artifact=RawArtifactMeta(
                        ins_code=ins_code,
                        trade_date=trade_date,
                        endpoint="GetTradeHistory",
                        relative_path=f"{ins_code}/{trade_date}.json.gz",
                        byte_size=byte_sz,
                        sha256="",
                        record_count=expected_trades,
                        fetched_at_utc="",
                    ),
                )
                return 0, 0

            async with sem:
                enforce_market_hours_guard(self.config, force=self.force_market_hours)
                try:
                    payload = await self.client.fetch_trade_history(ins_code, trade_date)
                    rows = payload.get("tradeHistory") if isinstance(payload, dict) else None
                    if isinstance(rows, list) and len(rows) == 0 and expected_trades > 0:
                        msg = f"Upstream returned empty tradeHistory despite zTotTran={expected_trades}"
                        if callable(mark_unavail):
                            mark_unavail(task_id, "EMPTY_UPSTREAM", msg)
                        else:
                            self.state_store.mark_task_failed(task_id=task_id, error_message=msg)
                        return 0, 0

                    artifact = save_raw_gz(
                        ins_code=ins_code,
                        trade_date=trade_date,
                        payload=payload,
                        raw_dir=self.config.raw_data_dir,
                        endpoint="GetTradeHistory",
                        append_manifest=True,
                    )
                    self.state_store.mark_task_completed(task_id=task_id, artifact=artifact)
                    return 1, artifact.record_count
                except TsetmcHttpError as exc:
                    if exc.status_code == 404 and callable(mark_unavail):
                        mark_unavail(task_id, "UNAVAILABLE_UPSTREAM", str(exc))
                    else:
                        logger.error("Task %d (%s @ %s) HTTP failed: %s", task_id, ins_code, trade_date, exc)
                        self.state_store.mark_task_failed(task_id=task_id, error_message=str(exc))
                    return 0, 0
                except (IPBlockDetectedError, MarketHoursGuardError):
                    raise
                except Exception as exc:
                    logger.error("Task %d (%s @ %s) failed: %s", task_id, ins_code, trade_date, exc)
                    self.state_store.mark_task_failed(task_id=task_id, error_message=str(exc))
                    if "Auto-halting" in str(exc) or "MARKET HOURS GUARD" in str(exc):
                        raise
                    return 0, 0

        get_pending_sig = inspect.signature(self.state_store.get_pending_tasks)
        supports_min_date = "min_trade_date" in get_pending_sig.parameters
        supports_max_date = "max_trade_date" in get_pending_sig.parameters

        while True:
            enforce_market_hours_guard(self.config, force=self.force_market_hours)
            fetch_limit = batch_size
            if max_tasks is not None:
                remaining = max_tasks - processed_total
                if remaining <= 0:
                    break
                fetch_limit = min(batch_size, remaining)

            if supports_min_date and supports_max_date:
                tasks = self.state_store.get_pending_tasks(
                    limit=fetch_limit,
                    min_trade_date=start_bound,
                    max_trade_date=end_bound,
                )
            elif supports_min_date:
                tasks = self.state_store.get_pending_tasks(limit=fetch_limit, min_trade_date=start_bound)
            else:
                tasks = self.state_store.get_pending_tasks(limit=fetch_limit)
            if not tasks:
                break

            processed_total += len(tasks)
            results = await asyncio.gather(*[_run_one_task(t) for t in tasks], return_exceptions=True)
            for res in results:
                if isinstance(res, BaseException):
                    raise res
                c_inc, t_inc = res
                completed += c_inc
                total_ticks += t_inc
                since_last_etl += c_inc

            if callable(update_activity):
                update_activity(
                    {
                        "phase": "tick_crawl",
                        "completed_tasks": completed,
                        "ticks_fetched": total_ticks,
                        "last_batch_date": str(tasks[-1].get("trade_date") or ""),
                    }
                )

            if on_etl_checkpoint and since_last_etl >= self.config.etl_batch_interval:
                since_last_etl = 0
                on_etl_checkpoint()

        logger.info("Completed %d tick-history tasks (%d ticks fetched).", completed, total_ticks)
        return completed, total_ticks

    def _run_etl_sync(self) -> None:
        from etl.config import EtlConfig
        from etl.pipeline import run_etl_pipeline

        etl_cfg = EtlConfig(
            database_url=self.config.database_url,
            data_root=self.config.data_root,
            raw_data_dir=self.config.raw_data_dir,
            parquet_data_dir=self.config.parquet_data_dir,
            fixtures_dir=self.config.fixtures_dir,
            quality_reports_dir=self.config.quality_reports_dir,
        )
        etl_cfg.ensure_directories()
        run_etl_pipeline(config=etl_cfg, sync_db=True)
        mark_etl = getattr(self.state_store, "mark_etl_finished", None)
        if callable(mark_etl):
            mark_etl()

    async def run_historical_bootstrap(
        self,
        restart_discovery: bool = False,
        max_tasks: Optional[int] = None,
    ) -> IncrementalSyncReport:
        """Resumable 1402-to-present discovery, daily-history scheduling, Tick crawl, and ETL."""
        if restart_discovery:
            reset = getattr(self.state_store, "reset_historical_discovery", None)
            if callable(reset):
                reset()
        new_contracts, _ = await self.run_discovery(full_history=True)
        scheduled = await self.sync_daily_trade_schedules(force_today=False, full_history=True)
        tasks_completed, new_ticks = await self.process_pending_tick_tasks(
            force_today=False,
            max_tasks=max_tasks,
            on_etl_checkpoint=self._run_etl_sync,
        )
        self._run_etl_sync()
        return IncrementalSyncReport(
            new_contracts=new_contracts,
            total_contracts=self.state_store.get_option_contracts_count(),
            scheduled_tasks=scheduled,
            tasks_completed=tasks_completed,
            new_ticks=new_ticks,
            last_discovered_date=self.state_store.get_discovery_watermark(),
        )

    async def run_incremental_online_sync(
        self,
        force_today: bool = False,
        max_discovery_dates: Optional[int] = None,
        run_etl: bool = True,
        max_tasks: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> IncrementalSyncReport:
        new_contracts, _ = await self.run_discovery(
            max_dates=max_discovery_dates,
            start_date=start_date,
            end_date=end_date,
        )
        scheduled = await self.sync_daily_trade_schedules(
            force_today=force_today,
            start_date=start_date,
            end_date=end_date,
        )
        tasks_completed, new_ticks = await self.process_pending_tick_tasks(
            force_today=force_today,
            max_tasks=max_tasks,
            on_etl_checkpoint=self._run_etl_sync if run_etl else None,
            min_trade_date=start_date,
            max_trade_date=end_date,
        )

        if run_etl:
            self._run_etl_sync()

        return IncrementalSyncReport(
            new_contracts=new_contracts,
            total_contracts=self.state_store.get_option_contracts_count(),
            scheduled_tasks=scheduled,
            tasks_completed=tasks_completed,
            new_ticks=new_ticks,
            last_discovered_date=self.state_store.get_discovery_watermark(),
        )
