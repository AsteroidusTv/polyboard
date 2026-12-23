"""Pooled async HTTP client with retry/backoff, byte caps, and single-flight TTL cache."""
import asyncio
from collections import OrderedDict
import copy
import json
import logging
import time
from typing import Any, Awaitable, Callable

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUSES = {429, 502, 503, 504}


class ResponseTooLargeError(ValueError):
    """Raised when an upstream response exceeds max_response_bytes."""


class SingleFlightCache:
    """Async bounded LRU TTL cache with single-flight coalescing, stale-on-error fallback, and deep copies."""

    def __init__(self, max_size: int = 256, default_ttl: float = 30.0) -> None:
        self._max_size = max_size
        self._default_ttl = default_ttl
        self._entries: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._inflight: dict[Any, asyncio.Future[Any]] = {}

    def _evict_if_needed(self) -> None:
        while len(self._entries) > self._max_size:
            self._entries.popitem(last=False)

    def invalidate(self, key: Any) -> None:
        self._entries.pop(key, None)

    def clear(self) -> None:
        self._entries.clear()

    async def get_or_fetch(
        self,
        key: Any,
        loader: Callable[[], Awaitable[Any]],
        ttl: float | None = None,
        stale_on_error: bool = True,
        force_refresh: bool = False,
    ) -> Any:
        now = time.monotonic()
        effective_ttl = self._default_ttl if ttl is None else ttl
        cached = self._entries.get(key)
        if cached is not None and not force_refresh:
            expires_at, value = cached
            if now < expires_at:
                self._entries.move_to_end(key)
                return copy.deepcopy(value)

        existing = self._inflight.get(key)
        if existing is not None:
            result = await asyncio.shield(existing)
            return copy.deepcopy(result)

        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        self._inflight[key] = future
        try:
            value = await loader()
            stored = copy.deepcopy(value)
            self._entries[key] = (time.monotonic() + effective_ttl, stored)
            self._entries.move_to_end(key)
            self._evict_if_needed()
            if not future.done():
                future.set_result(stored)
            return copy.deepcopy(stored)
        except Exception as exc:
            if stale_on_error and cached is not None:
                _, stale_value = cached
                logger.warning("Serving stale cache entry for %r after error: %s", key, exc)
                if not future.done():
                    future.set_result(stale_value)
                return copy.deepcopy(stale_value)
            if not future.done():
                future.set_exception(exc)
                # Prevent "Future exception was never retrieved" when there are no coalesced waiters.
                future.exception()
            raise
        finally:
            if self._inflight.get(key) is future:
                self._inflight.pop(key, None)


class PooledHttpClient:
    """Single shared httpx.AsyncClient with retry/backoff, Retry-After support, and strict byte cap."""

    def __init__(
        self,
        timeout_seconds: float = 12.0,
        max_response_bytes: int = 8_000_000,
        max_retries: int = 2,
    ) -> None:
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
        self._max_response_bytes = max_response_bytes
        self._max_retries = max_retries
        self._client: httpx.AsyncClient | None = None

    async def start(self) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
                headers={"User-Agent": "Polyboard/2.0"},
                follow_redirects=True,
            )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
                headers={"User-Agent": "Polyboard/2.0"},
                follow_redirects=True,
            )
        return self._client

    def _retry_delay(self, response: httpx.Response | None, attempt: int) -> float:
        if response is not None:
            header = response.headers.get("Retry-After")
            if header:
                try:
                    return min(5.0, max(0.1, float(header)))
                except ValueError:
                    pass
        return min(3.0, 0.25 * (2**attempt))

    async def get_json(self, url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
        client = self._ensure_client()
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                async with client.stream("GET", url, params=params, headers=headers) as resp:
                    if resp.status_code in RETRYABLE_STATUSES and attempt < self._max_retries:
                        delay = self._retry_delay(resp, attempt)
                        await asyncio.sleep(delay)
                        continue
                    resp.raise_for_status()
                    content_length = resp.headers.get("Content-Length")
                    if content_length and content_length.isdigit() and int(content_length) > self._max_response_bytes:
                        raise ResponseTooLargeError(f"Response Content-Length {content_length} exceeds cap")
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in resp.aiter_bytes():
                        total += len(chunk)
                        if total > self._max_response_bytes:
                            raise ResponseTooLargeError(f"Response exceeded {self._max_response_bytes} bytes")
                        chunks.append(chunk)
                    return json.loads(b"".join(chunks))
            except ResponseTooLargeError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay(None, attempt))
                    continue
                raise
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in RETRYABLE_STATUSES and attempt < self._max_retries:
                    last_exc = exc
                    await asyncio.sleep(self._retry_delay(exc.response, attempt))
                    continue
                raise
        if last_exc:
            raise last_exc
        raise RuntimeError(f"GET {url} failed unexpectedly")

    async def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        client = self._ensure_client()
        resp = await client.post(
            url,
            json=payload,
            headers=headers,
            timeout=timeout if timeout is not None else self._timeout,
        )
        resp.raise_for_status()
        if len(resp.content) > self._max_response_bytes:
            raise ResponseTooLargeError(f"POST response exceeded {self._max_response_bytes} bytes")
        return resp.json()
