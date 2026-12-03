"""Resilient, rate-limited HTTP client for TSETMC's CDN JSON API."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from typing import Any, Optional
from urllib.parse import quote

import httpx
from tenacity import AsyncRetrying, before_sleep_log, retry_if_exception_type, stop_after_attempt, wait_exponential, wait_random

from crawler.config import CrawlerConfig
from crawler.guards import BlockCircuitBreaker

logger = logging.getLogger("tsetmc.crawler.client")

_CODE_RE = re.compile(r"^\d{1,24}$")
_DATE_RE = re.compile(r"^\d{8}$")


class TsetmcHttpError(RuntimeError):
    """Non-retryable upstream/API error with safe diagnostic metadata."""

    def __init__(self, category: str, status_code: int | None, url: str, detail: str = "") -> None:
        self.category = category
        self.status_code = status_code
        self.url = url
        self.detail = detail[:240]
        super().__init__(f"TSETMC {category} (HTTP {status_code}) for {url}: {self.detail}")


class TransientHttpError(TsetmcHttpError):
    """Transient HTTP failure eligible for bounded retry."""


class AsyncRateLimiter:
    """Serialize calls to enforce an average request rate with a small jitter."""

    def __init__(self, rate_per_second: float = 1.0) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be positive")
        self.min_interval = 1.0 / rate_per_second
        self._lock = asyncio.Lock()
        self._last_request_ts = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            elapsed = time.monotonic() - self._last_request_ts
            wait_time = self.min_interval * (1.0 + random.uniform(0.0, 0.1)) - elapsed
            if wait_time > 0:
                await asyncio.sleep(wait_time)
            self._last_request_ts = time.monotonic()


class TsetmcHttpClient:
    """Async TSETMC API client with differentiated errors and bounded retries."""

    def __init__(
        self,
        config: Optional[CrawlerConfig] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.config = config or CrawlerConfig()
        self.rate_limiter = AsyncRateLimiter(rate_per_second=self.config.rate_limit_rps)
        self.circuit_breaker = BlockCircuitBreaker(threshold=self.config.block_threshold)
        self._transport = transport
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> "TsetmcHttpClient":
        timeout = httpx.Timeout(
            connect=min(10.0, self.config.timeout_seconds),
            read=self.config.timeout_seconds,
            write=self.config.timeout_seconds,
            pool=self.config.timeout_seconds,
        )
        self._client = httpx.AsyncClient(
            base_url=self.config.tsetmc_base_url,
            headers=self.config.default_headers(),
            timeout=timeout,
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20, keepalive_expiry=15.0),
            follow_redirects=True,
            http2=False,
            transport=self._transport,
        )
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    @staticmethod
    def _validate_code(ins_code: str) -> str:
        value = str(ins_code).strip()
        if not _CODE_RE.fullmatch(value):
            raise ValueError("ins_code must contain 1-24 digits")
        return value

    @staticmethod
    def _validate_date(date_yyyymmdd: str) -> str:
        value = str(date_yyyymmdd).strip()
        if not _DATE_RE.fullmatch(value):
            raise ValueError("trade date must be YYYYMMDD")
        from datetime import datetime
        datetime.strptime(value, "%Y%m%d")
        return value

    async def get_json(self, path: str) -> dict[str, Any]:
        if self._client is None:
            raise RuntimeError("TsetmcHttpClient must be used as an async context manager")

        retrying = AsyncRetrying(
            stop=stop_after_attempt(max(1, self.config.max_retries)),
            wait=wait_exponential(multiplier=1.0, min=1.0, max=32.0) + wait_random(0.0, 0.75),
            retry=retry_if_exception_type((TransientHttpError, httpx.TimeoutException, httpx.TransportError)),
            before_sleep=before_sleep_log(logger, logging.WARNING),
            reraise=True,
        )

        async for attempt in retrying:
            with attempt:
                await self.rate_limiter.acquire()
                try:
                    response = await self._client.get(path)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    logger.warning(
                        "TSETMC transport failure endpoint=%s retry=%s category=%s",
                        path, attempt.retry_state.attempt_number, type(exc).__name__,
                    )
                    raise

                status_code = response.status_code
                content_type = response.headers.get("content-type", "").lower()
                excerpt = response.text.strip()[:240]
                if status_code == 429 or status_code >= 500:
                    category = "rate_limited" if status_code == 429 else "upstream_server_error"
                    logger.warning(
                        "TSETMC request failure endpoint=%s status=%s retry=%s category=%s body=%r",
                        path, status_code, attempt.retry_state.attempt_number, category, excerpt,
                    )
                    if status_code == 429:
                        self.circuit_breaker.record_block(status_code=status_code, url=str(response.url), reason=category)
                    raise TransientHttpError(category, status_code, str(response.url), excerpt)
                if status_code in (401, 403):
                    self.circuit_breaker.record_block(status_code=status_code, url=str(response.url), reason="access_restricted")
                    raise TsetmcHttpError("access_restricted", status_code, str(response.url), excerpt)
                if status_code == 404:
                    raise TsetmcHttpError("endpoint_or_resource_not_found", status_code, str(response.url), excerpt)
                if 400 <= status_code < 500:
                    raise TsetmcHttpError("invalid_request", status_code, str(response.url), excerpt)

                if "text/html" in content_type or excerpt.startswith("<"):
                    self.circuit_breaker.record_block(status_code=status_code, url=str(response.url), reason="html_or_challenge_response")
                    raise TransientHttpError("unexpected_html_or_challenge", status_code, str(response.url), excerpt)

                try:
                    data = response.json()
                except (json.JSONDecodeError, ValueError) as exc:
                    raise TransientHttpError("invalid_json", status_code, str(response.url), excerpt) from exc

                if not isinstance(data, (dict, list)):
                    raise TsetmcHttpError("unexpected_json_shape", status_code, str(response.url), repr(data)[:240])
                self.circuit_breaker.record_success()
                return data if isinstance(data, dict) else {"data": data}

        raise RuntimeError(f"Retries exhausted for TSETMC endpoint {path}")

    async def fetch_trade_history(self, ins_code: str, date_yyyymmdd: str) -> dict[str, Any]:
        code = self._validate_code(ins_code)
        day = self._validate_date(date_yyyymmdd)
        return await self.get_json(f"/api/Trade/GetTradeHistory/{code}/{day}/false")

    async def fetch_closing_price_daily_list(self, ins_code: str, days: int = 0) -> dict[str, Any]:
        code = self._validate_code(ins_code)
        if isinstance(days, bool) or int(days) < 0:
            raise ValueError("days must be a non-negative integer")
        return await self.get_json(f"/api/ClosingPrice/GetClosingPriceDailyList/{code}/{int(days)}")

    async def fetch_instrument_info(self, ins_code: str) -> dict[str, Any]:
        code = self._validate_code(ins_code)
        return await self.get_json(f"/api/Instrument/GetInstrumentInfo/{code}")

    async def fetch_market_watch_by_date(self, date_yyyymmdd: str) -> dict[str, Any]:
        """Fetch the historical daily instrument snapshot from TSETMC.

        The observed response uses `closingPriceDailyHistoryWithInstDetails`;
        the crawler normalizes this wrapper and a few historical aliases.
        """
        day = self._validate_date(date_yyyymmdd)
        return await self.get_json(f"/api/ClosingPrice/GetInstrmentsHistoryInDay/{day}")

    async def fetch_option_market_watch(self, flow: int = 1) -> dict[str, Any]:
        """Fetch active options chain snapshot (with OI and best bid/ask) for TSE (1) or Fara Bourse (2)."""
        if int(flow) not in (1, 2):
            raise ValueError("flow must be 1 (TSE) or 2 (Fara Bourse)")
        return await self.get_json(f"/api/Instrument/GetInstrumentOptionMarketWatch/{int(flow)}")

    async def fetch_market_watch_live(self) -> dict[str, Any]:
        """Fetch live market watch for all paper types."""
        return await self.get_json(
            "/api/ClosingPrice/GetMarketWatch?market=0&industrialGroup="
            "&paperTypes%5B0%5D=1&paperTypes%5B1%5D=2&paperTypes%5B2%5D=3"
            "&paperTypes%5B3%5D=4&paperTypes%5B4%5D=5&paperTypes%5B5%5D=6"
            "&paperTypes%5B6%5D=7&paperTypes%5B7%5D=8&paperTypes%5B8%5D=9"
            "&showTraded=false&withBestLimits=true"
        )

    async def fetch_market_overview(self, flow: int = 1) -> dict[str, Any]:
        """Fetch market index & activity overview for TSE (1) or Fara Bourse (2)."""
        if int(flow) not in (1, 2):
            raise ValueError("flow must be 1 or 2")
        return await self.get_json(f"/api/MarketData/GetMarketOverview/{int(flow)}")

    async def fetch_best_limits(self, ins_code: str) -> dict[str, Any]:
        """Fetch 5-level order book for an instrument."""
        code = self._validate_code(ins_code)
        return await self.get_json(f"/api/BestLimits/{code}")

    async def fetch_closing_price_info(self, ins_code: str) -> dict[str, Any]:
        """Fetch latest closing price and trading state for an instrument."""
        code = self._validate_code(ins_code)
        return await self.get_json(f"/api/ClosingPrice/GetClosingPriceInfo/{code}")

    async def fetch_client_type(self, ins_code: str) -> dict[str, Any]:
        """Fetch real/legal (حقیقی/حقوقی) buyer/seller breakdown."""
        code = self._validate_code(ins_code)
        return await self.get_json(f"/api/ClientType/GetClientType/{code}/1/0")

    async def fetch_instrument_search(self, query: str) -> dict[str, Any]:
        """Search instruments by Persian ticker or title."""
        clean = str(query or "").strip()
        if not clean:
            return {"instrumentSearch": []}
        return await self.get_json(f"/api/Instrument/GetInstrumentSearch/{quote(clean)}")
