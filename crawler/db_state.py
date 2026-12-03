from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row

from crawler.discovery import DiscoveredOptionContract, UNDERLYING_UNIVERSE_25
from crawler.guards import is_before_tehran_session_close, is_current_tehran_trading_day
from crawler.storage import RawArtifactMeta, has_valid_raw_gz

logger = logging.getLogger("tsetmc.crawler.db_state")

SYNC_ADVISORY_LOCK_ID = 738291045


class CrawlerStateStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._lock_conn: Optional[psycopg.Connection] = None

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(
            self.database_url,
            row_factory=dict_row,
            connect_timeout=10,
            options="-c statement_timeout=30000",
        )

    def ensure_sync_state_row(self) -> None:
        sql = """
        INSERT INTO market_systemsyncstate (
            key,
            last_discovered_date,
            last_daily_sync_date,
            is_syncing,
            last_sync_trigger,
            last_sync_status,
            last_sync_summary,
            last_error,
            updated_at,
            discovery_failed_dates,
            last_sync_job_id,
            historical_discovery_cursor,
            historical_discovery_completed,
            crawler_activity
        )
        VALUES (
            'default',
            '',
            '',
            FALSE,
            '',
            'idle',
            '{}'::jsonb,
            '',
            NOW(),
            '[]'::jsonb,
            '',
            '',
            FALSE,
            '{}'::jsonb
        )
        ON CONFLICT (key) DO NOTHING;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
            conn.commit()

    def recover_stale_sync_state(self) -> bool:
        """Reset stale `is_syncing=TRUE` if no worker currently holds the advisory lock."""
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_lock(%s) AS acquired;", (SYNC_ADVISORY_LOCK_ID,))
                res = cur.fetchone()
                if not (res and res.get("acquired")):
                    return False
                try:
                    cur.execute(
                        """
                        UPDATE market_systemsyncstate
                        SET is_syncing = FALSE,
                            last_sync_status = CASE WHEN last_sync_status = 'running' THEN 'interrupted' ELSE last_sync_status END,
                            updated_at = NOW()
                        WHERE key = 'default' AND is_syncing = TRUE
                        RETURNING id;
                        """
                    )
                    changed = cur.fetchone() is not None
                    conn.commit()
                    return changed
                finally:
                    cur.execute("SELECT pg_advisory_unlock(%s);", (SYNC_ADVISORY_LOCK_ID,))
                    conn.commit()

    def update_crawler_activity(self, activity: dict[str, Any]) -> None:
        """Persist lightweight worker progress heartbeat to `SystemSyncState.crawler_activity`."""
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE market_systemsyncstate
                    SET crawler_activity = %(activity)s::jsonb,
                        updated_at = NOW()
                    WHERE key = 'default';
                    """,
                    {"activity": json.dumps(activity, ensure_ascii=False)},
                )
            conn.commit()

    def mark_etl_finished(self) -> None:
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE market_systemsyncstate SET last_etl_run_at = NOW(), updated_at = NOW() WHERE key = 'default';"
                )
            conn.commit()


    def get_sync_state(self) -> dict[str, Any]:
        self.ensure_sync_state_row()
        sql = "SELECT * FROM market_systemsyncstate WHERE key = 'default';"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                row = cur.fetchone()
                return dict(row) if row else {}

    def try_acquire_sync_lock(self, trigger: str = "manual") -> bool:
        self.ensure_sync_state_row()
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_lock(%s) AS acquired;", (SYNC_ADVISORY_LOCK_ID,))
                res = cur.fetchone()
                acquired = bool(res and res.get("acquired"))
                if not acquired:
                    conn.close()
                    return False

                cur.execute(
                    """
                    UPDATE market_systemsyncstate
                    SET is_syncing = TRUE,
                        last_sync_trigger = %(trigger)s,
                        last_sync_started_at = %(started_at)s,
                        last_sync_status = 'running',
                        last_error = '',
                        updated_at = NOW()
                    WHERE key = 'default';
                    """,
                    {
                        "trigger": trigger,
                        "started_at": datetime.now(timezone.utc),
                    },
                )
            conn.commit()
            self._lock_conn = conn
            return True
        except Exception:
            conn.close()
            raise

    def release_sync_lock(
        self,
        status: str = "completed",
        summary: Optional[dict[str, Any]] = None,
        error: str = "",
    ) -> None:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE market_systemsyncstate
                        SET is_syncing = FALSE,
                            last_sync_finished_at = %(finished_at)s,
                            last_sync_status = %(status)s,
                            last_sync_summary = %(summary)s::jsonb,
                            last_error = %(error)s,
                            updated_at = NOW()
                        WHERE key = 'default';
                        """,
                        {
                            "finished_at": datetime.now(timezone.utc),
                            "status": status,
                            "summary": json.dumps(summary or {}, ensure_ascii=False),
                            "error": (error or "")[:2000],
                        },
                    )
                conn.commit()
        finally:
            if self._lock_conn is not None:
                try:
                    with self._lock_conn.cursor() as cur:
                        cur.execute("SELECT pg_advisory_unlock(%s);", (SYNC_ADVISORY_LOCK_ID,))
                    self._lock_conn.commit()
                except Exception:
                    pass
                finally:
                    self._lock_conn.close()
                    self._lock_conn = None

    def get_discovery_watermark(self) -> str:
        state = self.get_sync_state()
        wm = str(state.get("last_discovered_date") or "").strip()
        if wm:
            return wm

        sql = """
        SELECT MAX(trade_date) AS max_date
        FROM market_crawltask
        WHERE status IN ('COMPLETED', 'SKIPPED_NO_TRADES');
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                row = cur.fetchone()
                return str((row or {}).get("max_date") or "").strip()

    def get_historical_discovery_state(self) -> dict[str, Any]:
        state = self.get_sync_state()
        return {"cursor": str(state.get("historical_discovery_cursor") or "").strip(), "completed": bool(state.get("historical_discovery_completed"))}

    def set_historical_discovery_cursor(self, trade_date: str) -> None:
        value = str(trade_date).strip()
        if len(value) != 8 or not value.isdigit():
            raise ValueError("trade_date must be YYYYMMDD")
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE market_systemsyncstate SET historical_discovery_cursor=GREATEST(COALESCE(historical_discovery_cursor,''), %s), updated_at=NOW() WHERE key='default';", (value,))
            conn.commit()

    def mark_historical_discovery_completed(self, completed: bool = True) -> None:
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE market_systemsyncstate SET historical_discovery_completed=%s, updated_at=NOW() WHERE key='default';", (bool(completed),))
            conn.commit()

    def reset_historical_discovery(self) -> None:
        """Reset only the historical discovery cursor; preserve contracts, tasks, and raw data."""
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE market_systemsyncstate SET historical_discovery_cursor='', historical_discovery_completed=FALSE, updated_at=NOW() WHERE key='default';")
            conn.commit()

    def get_failed_discovery_dates(self) -> list[str]:
        state = self.get_sync_state()
        values = state.get("discovery_failed_dates") or []
        return sorted({str(value) for value in values if len(str(value)) == 8 and str(value).isdigit()})

    def set_discovery_date_status(self, trade_date: str, success: bool) -> None:
        """Persist per-date discovery success/failure independently of the watermark."""
        value = str(trade_date).strip()
        if len(value) != 8 or not value.isdigit():
            raise ValueError("trade_date must be YYYYMMDD")
        self.ensure_sync_state_row()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT discovery_failed_dates FROM market_systemsyncstate WHERE key='default' FOR UPDATE"
                )
                row = cur.fetchone() or {}
                failed = {str(item) for item in (row.get("discovery_failed_dates") or [])}
                if success:
                    failed.discard(value)
                else:
                    failed.add(value)
                cur.execute(
                    "UPDATE market_systemsyncstate SET discovery_failed_dates=%(dates)s::jsonb, updated_at=NOW() WHERE key='default'",
                    {"dates": json.dumps(sorted(failed))},
                )
            conn.commit()

    def set_discovery_watermark(self, trade_date: str) -> None:
        if not trade_date or len(trade_date) != 8:
            return
        self.ensure_sync_state_row()
        sql = """
        UPDATE market_systemsyncstate
        SET last_discovered_date = GREATEST(COALESCE(last_discovered_date, ''), %(trade_date)s),
            updated_at = NOW()
        WHERE key = 'default';
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"trade_date": str(trade_date)})
            conn.commit()

    def set_daily_sync_watermark(self, trade_date: str) -> None:
        if not trade_date or len(trade_date) != 8:
            return
        self.ensure_sync_state_row()
        sql = """
        UPDATE market_systemsyncstate
        SET last_daily_sync_date = GREATEST(COALESCE(last_daily_sync_date, ''), %(trade_date)s),
            updated_at = NOW()
        WHERE key = 'default';
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"trade_date": str(trade_date)})
            conn.commit()

    def get_instrument_max_synced_date(self, ins_code: str) -> Optional[str]:
        sql = """
        SELECT MAX(trade_date) AS max_date
        FROM market_crawltask
        WHERE ins_code = %(ins_code)s
          AND status IN ('COMPLETED', 'SKIPPED_NO_TRADES');
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"ins_code": str(ins_code)})
                row = cur.fetchone()
                val = (row or {}).get("max_date")
                return str(val).strip() if val else None

    def get_option_contracts_count(self) -> int:
        sql = "SELECT COUNT(*) AS cnt FROM market_optioncontract;"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                row = cur.fetchone()
                return int((row or {}).get("cnt") or 0)

    def seed_underlying_universe(self) -> int:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, ticker, ins_code FROM market_underlyingasset FOR UPDATE;")
                existing_rows = list(cur.fetchall())
                by_ticker = {str(r["ticker"]): r for r in existing_rows}

                # Pass 1: vacate conflicting ins_codes safely when a canonical ticker's ins_code changed
                for idx, item in enumerate(UNDERLYING_UNIVERSE_25):
                    ticker = str(item["ticker"])
                    target_code = str(item["ins_code"])
                    row = by_ticker.get(ticker)
                    if row is not None and str(row["ins_code"]) != target_code:
                        tmp_code = f"__tmp_{row['id']}_{idx}"[:32]
                        cur.execute(
                            """
                            UPDATE market_underlyingasset
                            SET ins_code = %(tmp_code)s,
                                last_price = 0.0,
                                prev_close = 0.0,
                                daily_volume = 0,
                                daily_value = 0.0,
                                daily_history_synced = FALSE,
                                daily_min_date = '',
                                daily_max_date = '',
                                updated_at = NOW()
                            WHERE id = %(id)s;
                            """,
                            {"tmp_code": tmp_code, "id": row["id"]},
                        )

                target_map = {str(item["ins_code"]): str(item["ticker"]) for item in UNDERLYING_UNIVERSE_25}
                for row in existing_rows:
                    code = str(row["ins_code"])
                    if code in target_map and str(row["ticker"]) != target_map[code]:
                        cur.execute(
                            "UPDATE market_underlyingasset SET ins_code = %(tmp_code)s, updated_at = NOW() WHERE id = %(id)s;",
                            {"tmp_code": f"__tmp_other_{row['id']}"[:32], "id": row["id"]},
                        )

                # Pass 2: upsert canonical 25 by ticker
                sql = """
                INSERT INTO market_underlyingasset (
                    ticker, name_fa, name_en, ins_code, sector,
                    last_price, prev_close, daily_volume, daily_value,
                    daily_history_synced, daily_min_date, daily_max_date, updated_at
                )
                VALUES (
                    %(ticker)s, %(name_fa)s, %(name_en)s, %(ins_code)s, %(sector)s,
                    0.0, 0.0, 0, 0.0,
                    FALSE, '', '', NOW()
                )
                ON CONFLICT (ticker) DO UPDATE SET
                    ins_code = EXCLUDED.ins_code,
                    name_fa = EXCLUDED.name_fa,
                    name_en = EXCLUDED.name_en,
                    sector = EXCLUDED.sector,
                    updated_at = NOW();
                """
                for item in UNDERLYING_UNIVERSE_25:
                    cur.execute(sql, item)
            conn.commit()
        return len(UNDERLYING_UNIVERSE_25)

    def upsert_underlying_asset(self, item: dict[str, Any]) -> None:
        """Insert or update an underlying asset (canonical or dynamically discovered option underlying)."""
        ticker = str(item.get("ticker") or "").strip()
        ins_code = str(item.get("ins_code") or "").strip()
        if not ticker or not ins_code or not ins_code.isdigit():
            return
        name_fa = str(item.get("name_fa") or ticker)[:128]
        name_en = str(item.get("name_en") or "")[:128]
        sector = str(item.get("sector") or "")[:128]
        last_price = float(item.get("last_price") or 0.0)
        prev_close = float(item.get("prev_close") or 0.0)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, ticker, ins_code FROM market_underlyingasset WHERE ins_code = %(ins_code)s OR ticker = %(ticker)s FOR UPDATE;",
                    {"ins_code": ins_code, "ticker": ticker[:32]},
                )
                matches = list(cur.fetchall())
                if any(str(m["ins_code"]) == ins_code and str(m["ticker"]) != ticker[:32] for m in matches):
                    # Canonical/existing row already owns this ins_code under another ticker; skip duplicate insert
                    return
                cur.execute(
                    """
                    INSERT INTO market_underlyingasset (
                        ticker, name_fa, name_en, ins_code, sector,
                        last_price, prev_close, daily_volume, daily_value,
                        daily_history_synced, daily_min_date, daily_max_date, updated_at
                    )
                    VALUES (
                        %(ticker)s, %(name_fa)s, %(name_en)s, %(ins_code)s, %(sector)s,
                        %(last_price)s, %(prev_close)s, 0, 0.0,
                        FALSE, '', '', NOW()
                    )
                    ON CONFLICT (ticker) DO UPDATE SET
                        name_fa = CASE WHEN market_underlyingasset.name_fa = '' THEN EXCLUDED.name_fa ELSE market_underlyingasset.name_fa END,
                        sector = CASE WHEN market_underlyingasset.sector = '' THEN EXCLUDED.sector ELSE market_underlyingasset.sector END,
                        last_price = CASE WHEN EXCLUDED.last_price > 0 THEN EXCLUDED.last_price ELSE market_underlyingasset.last_price END,
                        prev_close = CASE WHEN EXCLUDED.prev_close > 0 THEN EXCLUDED.prev_close ELSE market_underlyingasset.prev_close END,
                        updated_at = NOW();
                    """,
                    {
                        "ticker": ticker[:32],
                        "name_fa": name_fa,
                        "name_en": name_en,
                        "ins_code": ins_code,
                        "sector": sector,
                        "last_price": last_price,
                        "prev_close": prev_close,
                    },
                )
            conn.commit()

    def get_underlying_lookup(self) -> dict[str, dict[str, Any]]:
        """Return `{ticker: {ticker, ins_code, name_fa, sector}}` for all registered underlyings."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT ticker, ins_code, name_fa, sector FROM market_underlyingasset;")
                return {str(r["ticker"]): dict(r) for r in cur.fetchall()}

    def upsert_option_contract(
        self,
        contract: DiscoveredOptionContract,
        live_metrics: Optional[dict[str, Any]] = None,
    ) -> bool:
        metrics = live_metrics or {}
        sql = """
        INSERT INTO market_optioncontract (
            ins_code, symbol, title_fa, underlying_id, option_type,
            strike_price, maturity_jalali, maturity_date, contract_size,
            is_active, last_price, close_price, prev_close, bid_price, ask_price,
            bid_volume, ask_volume,
            open_interest, daily_volume, daily_value, daily_trades, last_trade_date,
            daily_history_synced, daily_min_date, daily_max_date,
            created_at, updated_at
        )
        SELECT
            %(ins_code)s, %(symbol)s, %(title_fa)s, u.id, %(option_type)s,
            %(strike_price)s, %(maturity_jalali)s, %(maturity_date)s, %(contract_size)s,
            %(is_active)s, %(last_price)s, %(close_price)s, %(prev_close)s, %(bid_price)s, %(ask_price)s,
            %(bid_volume)s, %(ask_volume)s,
            %(open_interest)s, %(daily_volume)s, %(daily_value)s, %(daily_trades)s, '',
            FALSE, '', '',
            NOW(), NOW()
        FROM market_underlyingasset u
        WHERE u.ins_code = %(underlying_ins_code)s
        ON CONFLICT (ins_code) DO UPDATE SET
            symbol = EXCLUDED.symbol,
            title_fa = EXCLUDED.title_fa,
            underlying_id = EXCLUDED.underlying_id,
            option_type = EXCLUDED.option_type,
            strike_price = EXCLUDED.strike_price,
            maturity_jalali = EXCLUDED.maturity_jalali,
            maturity_date = EXCLUDED.maturity_date,
            contract_size = EXCLUDED.contract_size,
            is_active = EXCLUDED.is_active,
            last_price = CASE WHEN EXCLUDED.last_price > 0 THEN EXCLUDED.last_price ELSE market_optioncontract.last_price END,
            close_price = CASE WHEN EXCLUDED.close_price > 0 THEN EXCLUDED.close_price ELSE market_optioncontract.close_price END,
            prev_close = CASE WHEN EXCLUDED.prev_close > 0 THEN EXCLUDED.prev_close ELSE market_optioncontract.prev_close END,
            bid_price = CASE WHEN %(has_live)s THEN EXCLUDED.bid_price ELSE market_optioncontract.bid_price END,
            ask_price = CASE WHEN %(has_live)s THEN EXCLUDED.ask_price ELSE market_optioncontract.ask_price END,
            bid_volume = CASE WHEN %(has_live)s THEN EXCLUDED.bid_volume ELSE market_optioncontract.bid_volume END,
            ask_volume = CASE WHEN %(has_live)s THEN EXCLUDED.ask_volume ELSE market_optioncontract.ask_volume END,
            open_interest = CASE WHEN EXCLUDED.open_interest > 0 THEN EXCLUDED.open_interest ELSE market_optioncontract.open_interest END,
            daily_volume = CASE WHEN %(has_live)s AND EXCLUDED.daily_volume > 0 THEN EXCLUDED.daily_volume ELSE market_optioncontract.daily_volume END,
            daily_value = CASE WHEN %(has_live)s AND EXCLUDED.daily_value > 0 THEN EXCLUDED.daily_value ELSE market_optioncontract.daily_value END,
            daily_trades = CASE WHEN %(has_live)s AND EXCLUDED.daily_trades > 0 THEN EXCLUDED.daily_trades ELSE market_optioncontract.daily_trades END,
            updated_at = NOW()
        RETURNING (xmax = 0) AS inserted;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    {
                        "ins_code": contract.ins_code,
                        "symbol": contract.symbol[:32],
                        "title_fa": contract.title_fa[:160],
                        "underlying_ins_code": contract.underlying_ins_code,
                        "option_type": contract.option_type,
                        "strike_price": contract.strike_price,
                        "maturity_jalali": contract.maturity_jalali,
                        "maturity_date": contract.maturity_date,
                        "contract_size": contract.contract_size,
                        "is_active": contract.is_active,
                        "last_price": float(metrics.get("last_price") or 0.0),
                        "close_price": float(metrics.get("close_price") or 0.0),
                        "prev_close": float(metrics.get("prev_close") or 0.0),
                        "bid_price": float(metrics.get("bid_price") or 0.0),
                        "ask_price": float(metrics.get("ask_price") or 0.0),
                        "bid_volume": int(metrics.get("bid_volume") or 0),
                        "ask_volume": int(metrics.get("ask_volume") or 0),
                        "open_interest": int(metrics.get("open_interest") or 0),
                        "daily_volume": int(metrics.get("daily_volume") or 0),
                        "daily_value": float(metrics.get("daily_value") or 0.0),
                        "daily_trades": int(metrics.get("daily_trades") or 0),
                        "has_live": bool(live_metrics),
                    },
                )
                row = cur.fetchone()
            conn.commit()
        return bool(row and row.get("inserted"))

    def update_instrument_daily_metrics(
        self,
        ins_code: str,
        instrument_kind: str,
        latest_bar: dict[str, Any],
        is_active: Optional[bool] = None,
    ) -> None:
        if not latest_bar:
            return
        last_price = float(latest_bar.get("pDrCotVal") or latest_bar.get("pClosing") or 0.0)
        close_price = float(latest_bar.get("pClosing") or 0.0)
        prev_close = float(latest_bar.get("priceYesterday") or 0.0)
        daily_volume = int(latest_bar.get("qTotTran5J") or 0)
        daily_value = float(latest_bar.get("qTotCap") or 0.0)
        daily_trades = int(latest_bar.get("zTotTran") or 0)
        last_trade_date = str(latest_bar.get("dEven") or "")

        with self._connect() as conn:
            with conn.cursor() as cur:
                if instrument_kind == "UNDERLYING":
                    cur.execute(
                        """
                        UPDATE market_underlyingasset
                        SET last_price = CASE WHEN %(last_price)s > 0 THEN %(last_price)s ELSE last_price END,
                            prev_close = CASE WHEN %(prev_close)s > 0 THEN %(prev_close)s ELSE prev_close END,
                            daily_volume = %(daily_volume)s,
                            daily_value = %(daily_value)s,
                            updated_at = NOW()
                        WHERE ins_code = %(ins_code)s;
                        """,
                        {
                            "ins_code": str(ins_code),
                            "last_price": last_price,
                            "prev_close": prev_close,
                            "daily_volume": daily_volume,
                            "daily_value": daily_value,
                        },
                    )
                else:
                    cur.execute(
                        """
                        UPDATE market_optioncontract
                        SET last_price = CASE WHEN %(last_price)s > 0 THEN %(last_price)s ELSE last_price END,
                            close_price = CASE WHEN %(close_price)s > 0 THEN %(close_price)s ELSE close_price END,
                            prev_close = CASE WHEN %(prev_close)s > 0 THEN %(prev_close)s ELSE prev_close END,
                            daily_volume = %(daily_volume)s,
                            daily_value = %(daily_value)s,
                            daily_trades = %(daily_trades)s,
                            last_trade_date = CASE WHEN %(last_trade_date)s <> '' THEN %(last_trade_date)s ELSE last_trade_date END,
                            is_active = COALESCE(%(is_active)s, is_active),
                            updated_at = NOW()
                        WHERE ins_code = %(ins_code)s;
                        """,
                        {
                            "ins_code": str(ins_code),
                            "last_price": last_price,
                            "close_price": close_price,
                            "prev_close": prev_close,
                            "daily_volume": daily_volume,
                            "daily_value": daily_value,
                            "daily_trades": daily_trades,
                            "last_trade_date": last_trade_date,
                            "is_active": is_active,
                        },
                    )
            conn.commit()

    def should_fetch_trade_history(
        self,
        ins_code: str,
        trade_date: str,
        expected_trades: int = 0,
        raw_dir: Optional[Path] = None,
        force_today: bool = False,
        now_utc: Optional[datetime] = None,
    ) -> bool:
        ins_code = str(ins_code)
        trade_date = str(trade_date)
        is_today = is_current_tehran_trading_day(trade_date, now_utc=now_utc)
        file_ok = has_valid_raw_gz(raw_dir, ins_code, trade_date) if raw_dir is not None else False

        sql = """
        SELECT id, status, expected_trades, fetched_record_count
        FROM market_crawltask
        WHERE ins_code = %(ins_code)s AND trade_date = %(trade_date)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"ins_code": ins_code, "trade_date": trade_date})
                task = cur.fetchone()

        if task is None:
            if file_ok and not is_today:
                return False
            return True

        status = str(task.get("status") or "")
        fetched_count = int(task.get("fetched_record_count") or 0)

        if status == "SKIPPED_NO_TRADES" and expected_trades <= 0:
            return False

        if status in ("UNAVAILABLE_UPSTREAM", "EMPTY_UPSTREAM") and not is_today and not force_today:
            return False

        if status == "COMPLETED":
            if raw_dir is not None and not file_ok:
                return True
            if not is_today:
                return False
            if expected_trades > fetched_count:
                return True
            if force_today and is_before_tehran_session_close(now_utc=now_utc):
                return True
            return False

        return True

    def enqueue_crawl_task(
        self,
        ins_code: str,
        symbol: str,
        instrument_kind: str,
        trade_date: str,
        expected_trades: int,
        raw_dir: Optional[Path] = None,
        force_today: bool = False,
        now_utc: Optional[datetime] = None,
    ) -> bool:
        ins_code = str(ins_code)
        trade_date = str(trade_date)
        expected_trades = int(expected_trades or 0)

        if expected_trades <= 0:
            sql_skip = """
            INSERT INTO market_crawltask (
                ins_code, symbol, instrument_kind, trade_date, expected_trades, status,
                attempts, raw_file_path, raw_byte_size, raw_sha256, fetched_record_count,
                error_message, updated_at
            )
            VALUES (
                %(ins_code)s, %(symbol)s, %(instrument_kind)s, %(trade_date)s,
                0, 'SKIPPED_NO_TRADES', 0, '', 0, '', 0, '', NOW()
            )
            ON CONFLICT (ins_code, trade_date) DO UPDATE SET
                status = CASE
                    WHEN market_crawltask.status = 'COMPLETED' THEN 'COMPLETED'
                    ELSE 'SKIPPED_NO_TRADES'
                END,
                updated_at = NOW();
            """
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql_skip,
                        {
                            "ins_code": ins_code,
                            "symbol": symbol,
                            "instrument_kind": instrument_kind,
                            "trade_date": trade_date,
                        },
                    )
                conn.commit()
            return False

        if not self.should_fetch_trade_history(
            ins_code=ins_code,
            trade_date=trade_date,
            expected_trades=expected_trades,
            raw_dir=raw_dir,
            force_today=force_today,
            now_utc=now_utc,
        ):
            if raw_dir is not None and has_valid_raw_gz(raw_dir, ins_code, trade_date):
                rel_path = f"{ins_code}/{trade_date}.json.gz"
                gz_path = Path(raw_dir) / rel_path
                byte_sz = gz_path.stat().st_size if gz_path.exists() else 0
                sql_backfill = """
                INSERT INTO market_crawltask (
                    ins_code, symbol, instrument_kind, trade_date, expected_trades, status,
                    attempts, raw_file_path, raw_byte_size, raw_sha256, fetched_record_count,
                    error_message, updated_at
                )
                VALUES (
                    %(ins_code)s, %(symbol)s, %(instrument_kind)s, %(trade_date)s,
                    %(expected_trades)s, 'COMPLETED', 1, %(rel_path)s, %(byte_sz)s, '',
                    %(expected_trades)s, '', NOW()
                )
                ON CONFLICT (ins_code, trade_date) DO UPDATE SET
                    expected_trades = GREATEST(market_crawltask.expected_trades, EXCLUDED.expected_trades),
                    updated_at = NOW();
                """
                with self._connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            sql_backfill,
                            {
                                "ins_code": ins_code,
                                "symbol": symbol,
                                "instrument_kind": instrument_kind,
                                "trade_date": trade_date,
                                "expected_trades": expected_trades,
                                "rel_path": rel_path,
                                "byte_sz": byte_sz,
                            },
                        )
                    conn.commit()
            return False

        sql = """
        INSERT INTO market_crawltask (
            ins_code, symbol, instrument_kind, trade_date, expected_trades, status,
            attempts, raw_file_path, raw_byte_size, raw_sha256, fetched_record_count,
            error_message, updated_at
        )
        VALUES (
            %(ins_code)s, %(symbol)s, %(instrument_kind)s, %(trade_date)s,
            %(expected_trades)s, 'PENDING', 0, '', 0, '', 0, '', NOW()
        )
        ON CONFLICT (ins_code, trade_date) DO UPDATE SET
            expected_trades = GREATEST(market_crawltask.expected_trades, EXCLUDED.expected_trades),
            status = 'PENDING',
            error_message = '',
            updated_at = NOW();
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    {
                        "ins_code": ins_code,
                        "symbol": symbol,
                        "instrument_kind": instrument_kind,
                        "trade_date": trade_date,
                        "expected_trades": expected_trades,
                    },
                )
            conn.commit()
        return True

    def reclassify_pre_1402_pending_tasks(self, start_date_yyyymmdd: str) -> int:
        """Move pre-1402 PENDING/FAILED tasks out of the active queue without deleting any rows."""
        sql = """
        UPDATE market_crawltask
        SET status = 'OUT_OF_SCOPE_PRE_1402',
            updated_at = NOW()
        WHERE trade_date < %(start_date)s
          AND status IN ('PENDING', 'FAILED');
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"start_date": str(start_date_yyyymmdd)})
                count = cur.rowcount
            conn.commit()
        return int(count or 0)

    def mark_daily_history_synced(
        self,
        ins_code: str,
        instrument_kind: str,
        min_date: str = "",
        max_date: str = "",
    ) -> None:
        table = "market_underlyingasset" if instrument_kind == "UNDERLYING" else "market_optioncontract"
        sql = f"""
        UPDATE {table}
        SET daily_history_synced = TRUE,
            daily_min_date = CASE WHEN %(min_date)s <> '' THEN %(min_date)s ELSE daily_min_date END,
            daily_max_date = CASE WHEN %(max_date)s <> '' THEN GREATEST(COALESCE(daily_max_date, ''), %(max_date)s) ELSE daily_max_date END,
            updated_at = NOW()
        WHERE ins_code = %(ins_code)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"ins_code": str(ins_code), "min_date": str(min_date), "max_date": str(max_date)})
            conn.commit()

    def is_daily_history_synced(self, ins_code: str) -> bool:
        sql = """
        SELECT daily_history_synced FROM market_underlyingasset WHERE ins_code = %(ins_code)s
        UNION ALL
        SELECT daily_history_synced FROM market_optioncontract WHERE ins_code = %(ins_code)s
        LIMIT 1;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"ins_code": str(ins_code)})
                row = cur.fetchone()
                return bool(row and row.get("daily_history_synced"))

    def enqueue_crawl_tasks_batch(
        self,
        ins_code: str,
        symbol: str,
        instrument_kind: str,
        rows: list[tuple[str, int]],
        raw_dir: Optional[Path] = None,
        force_today: bool = False,
        min_trade_date: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> int:
        """Batch-enqueue or skip daily tick tasks for one instrument in a single DB transaction."""
        ins_code = str(ins_code)
        filtered = [
            (str(td), int(exp or 0))
            for td, exp in rows
            if not min_trade_date or str(td) >= str(min_trade_date)
        ]
        if not filtered:
            return 0

        existing_tasks: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT trade_date, status, expected_trades, fetched_record_count FROM market_crawltask WHERE ins_code = %(ins_code)s;",
                    {"ins_code": ins_code},
                )
                for r in cur.fetchall():
                    existing_tasks[str(r["trade_date"])] = dict(r)

                skip_params: list[dict[str, Any]] = []
                backfill_params: list[dict[str, Any]] = []
                pending_params: list[dict[str, Any]] = []

                for trade_date, expected_trades in filtered:
                    if expected_trades <= 0:
                        skip_params.append(
                            {
                                "ins_code": ins_code,
                                "symbol": symbol[:32],
                                "instrument_kind": instrument_kind,
                                "trade_date": trade_date,
                            }
                        )
                        continue

                    is_today = is_current_tehran_trading_day(trade_date, now_utc=now_utc)
                    task = existing_tasks.get(trade_date)

                    # Fast disk check only when needed
                    need_fetch = True
                    file_ok = False
                    if task is None:
                        if raw_dir is not None and not is_today:
                            file_ok = has_valid_raw_gz(raw_dir, ins_code, trade_date)
                            if file_ok:
                                need_fetch = False
                    else:
                        t_status = str(task.get("status") or "")
                        fetched_count = int(task.get("fetched_record_count") or 0)
                        if t_status == "COMPLETED":
                            file_ok = has_valid_raw_gz(raw_dir, ins_code, trade_date) if raw_dir is not None else True
                            if file_ok:
                                if not is_today:
                                    need_fetch = False
                                elif expected_trades <= fetched_count and not (
                                    force_today and is_before_tehran_session_close(now_utc=now_utc)
                                ):
                                    need_fetch = False
                        elif t_status in ("UNAVAILABLE_UPSTREAM", "EMPTY_UPSTREAM") and not is_today and not force_today:
                            need_fetch = False

                    if not need_fetch:
                        if task is None and file_ok and raw_dir is not None:
                            rel_path = f"{ins_code}/{trade_date}.json.gz"
                            gz_path = Path(raw_dir) / rel_path
                            byte_sz = gz_path.stat().st_size if gz_path.exists() else 0
                            backfill_params.append(
                                {
                                    "ins_code": ins_code,
                                    "symbol": symbol[:32],
                                    "instrument_kind": instrument_kind,
                                    "trade_date": trade_date,
                                    "expected_trades": expected_trades,
                                    "rel_path": rel_path,
                                    "byte_sz": byte_sz,
                                }
                            )
                        continue

                    pending_params.append(
                        {
                            "ins_code": ins_code,
                            "symbol": symbol[:32],
                            "instrument_kind": instrument_kind,
                            "trade_date": trade_date,
                            "expected_trades": expected_trades,
                        }
                    )

                if skip_params:
                    cur.executemany(
                        """
                        INSERT INTO market_crawltask (
                            ins_code, symbol, instrument_kind, trade_date, expected_trades, status,
                            attempts, raw_file_path, raw_byte_size, raw_sha256, fetched_record_count,
                            error_message, updated_at
                        )
                        VALUES (
                            %(ins_code)s, %(symbol)s, %(instrument_kind)s, %(trade_date)s,
                            0, 'SKIPPED_NO_TRADES', 0, '', 0, '', 0, '', NOW()
                        )
                        ON CONFLICT (ins_code, trade_date) DO UPDATE SET
                            symbol = EXCLUDED.symbol,
                            status = CASE
                                WHEN market_crawltask.status = 'COMPLETED' THEN 'COMPLETED'
                                ELSE 'SKIPPED_NO_TRADES'
                            END,
                            updated_at = NOW();
                        """,
                        skip_params,
                    )

                if backfill_params:
                    cur.executemany(
                        """
                        INSERT INTO market_crawltask (
                            ins_code, symbol, instrument_kind, trade_date, expected_trades, status,
                            attempts, raw_file_path, raw_byte_size, raw_sha256, fetched_record_count,
                            error_message, updated_at
                        )
                        VALUES (
                            %(ins_code)s, %(symbol)s, %(instrument_kind)s, %(trade_date)s,
                            %(expected_trades)s, 'COMPLETED', 1, %(rel_path)s, %(byte_sz)s, '',
                            %(expected_trades)s, '', NOW()
                        )
                        ON CONFLICT (ins_code, trade_date) DO UPDATE SET
                            symbol = EXCLUDED.symbol,
                            expected_trades = GREATEST(market_crawltask.expected_trades, EXCLUDED.expected_trades),
                            updated_at = NOW();
                        """,
                        backfill_params,
                    )

                if pending_params:
                    cur.executemany(
                        """
                        INSERT INTO market_crawltask (
                            ins_code, symbol, instrument_kind, trade_date, expected_trades, status,
                            attempts, raw_file_path, raw_byte_size, raw_sha256, fetched_record_count,
                            error_message, updated_at
                        )
                        VALUES (
                            %(ins_code)s, %(symbol)s, %(instrument_kind)s, %(trade_date)s,
                            %(expected_trades)s, 'PENDING', 0, '', 0, '', 0, '', NOW()
                        )
                        ON CONFLICT (ins_code, trade_date) DO UPDATE SET
                            symbol = EXCLUDED.symbol,
                            expected_trades = GREATEST(market_crawltask.expected_trades, EXCLUDED.expected_trades),
                            status = CASE
                                WHEN market_crawltask.status IN ('PENDING', 'FAILED', 'OUT_OF_SCOPE_PRE_1402') THEN 'PENDING'
                                ELSE market_crawltask.status
                            END,
                            error_message = '',
                            updated_at = NOW();
                        """,
                        pending_params,
                    )
            conn.commit()
        return len(pending_params)

    def get_latest_collected_date(self, min_trade_date: str = "20230321") -> str:
        """Return the latest completed trade date (>= min_trade_date), or discovery watermark."""
        sql = """
        SELECT MAX(trade_date) AS max_dt
        FROM market_crawltask
        WHERE status = 'COMPLETED' AND trade_date >= %(min_trade_date)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"min_trade_date": str(min_trade_date)})
                row = cur.fetchone()
                max_dt = str((row or {}).get("max_dt") or "").strip()
                if max_dt:
                    return max_dt
        wm = self.get_discovery_watermark()
        return wm if (wm and wm >= str(min_trade_date)) else ""

    def get_pending_tasks(
        self,
        limit: int = 100,
        min_trade_date: Optional[str] = None,
        max_trade_date: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        clauses = ["status IN ('PENDING', 'FAILED')", "attempts < 5"]
        params: dict[str, Any] = {"limit": limit}
        if min_trade_date:
            clauses.append("trade_date >= %(min_trade_date)s")
            params["min_trade_date"] = str(min_trade_date)
        if max_trade_date:
            clauses.append("trade_date <= %(max_trade_date)s")
            params["max_trade_date"] = str(max_trade_date)
        where_sql = " AND ".join(clauses)
        sql = f"""
        SELECT id, ins_code, symbol, instrument_kind, trade_date, expected_trades, attempts
        FROM market_crawltask
        WHERE {where_sql}
        ORDER BY attempts ASC, trade_date DESC, CASE WHEN instrument_kind = 'UNDERLYING' THEN 0 ELSE 1 END, id ASC
        LIMIT %(limit)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())

    def mark_task_completed(self, task_id: int, artifact: RawArtifactMeta) -> None:
        sql = """
        UPDATE market_crawltask
        SET status = 'COMPLETED',
            attempts = attempts + 1,
            raw_file_path = %(raw_file_path)s,
            raw_byte_size = %(raw_byte_size)s,
            raw_sha256 = %(raw_sha256)s,
            fetched_record_count = %(fetched_record_count)s,
            error_message = '',
            updated_at = %(updated_at)s
        WHERE id = %(task_id)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    {
                        "task_id": task_id,
                        "raw_file_path": artifact.relative_path,
                        "raw_byte_size": artifact.byte_size,
                        "raw_sha256": artifact.sha256,
                        "fetched_record_count": artifact.record_count,
                        "updated_at": datetime.now(timezone.utc),
                    },
                )
            conn.commit()

    def mark_task_unavailable(self, task_id: int, status_label: str, error_message: str) -> None:
        """Record an upstream-unavailable or empty tick response without marking it COMPLETED."""
        sql = """
        UPDATE market_crawltask
        SET status = %(status_label)s,
            attempts = attempts + 1,
            error_message = %(error_message)s,
            updated_at = NOW()
        WHERE id = %(task_id)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    {
                        "task_id": task_id,
                        "status_label": status_label[:24],
                        "error_message": error_message[:1000],
                    },
                )
            conn.commit()

    def mark_task_failed(self, task_id: int, error_message: str) -> None:
        sql = """
        UPDATE market_crawltask
        SET status = 'FAILED',
            attempts = attempts + 1,
            error_message = %(error_message)s,
            updated_at = NOW()
        WHERE id = %(task_id)s;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"task_id": task_id, "error_message": error_message[:1000]})
            conn.commit()

    def get_all_tracked_instruments(self) -> list[dict[str, Any]]:
        sql = """
        SELECT ins_code, ticker AS symbol, 'UNDERLYING' AS instrument_kind,
               daily_history_synced, daily_min_date, daily_max_date, TRUE AS is_active, NULL::date AS maturity_date
        FROM market_underlyingasset
        UNION ALL
        SELECT ins_code, symbol, 'OPTION' AS instrument_kind,
               daily_history_synced, daily_min_date, daily_max_date, is_active, maturity_date
        FROM market_optioncontract
        ORDER BY daily_history_synced ASC, instrument_kind DESC, is_active DESC, ins_code ASC;
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                return list(cur.fetchall())
