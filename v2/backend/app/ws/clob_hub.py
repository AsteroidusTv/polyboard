"""On-demand Polymarket CLOB WebSocket hub broadcasting live L2 books to browser clients."""
import asyncio
import json
import logging
import random
import time
from typing import Any

import websockets

from app.clients.polymarket import PolymarketClient, _normalize_book_levels

logger = logging.getLogger(__name__)


class ClobWebSocketHub:
    """Multiplexes upstream CLOB market WS subscriptions to local FastAPI WebSocket subscribers."""

    def __init__(self, ws_url: str, poly_client: PolymarketClient) -> None:
        self._ws_url = ws_url
        self._poly = poly_client
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._snapshots: dict[str, dict[str, Any]] = {}
        self._upstream_task: asyncio.Task[None] | None = None
        self._upstream_ws: Any = None
        self._lock = asyncio.Lock()
        self._stopped = False

    def is_active(self) -> bool:
        return not self._stopped

    async def start(self) -> None:
        self._stopped = False

    async def stop(self) -> None:
        self._stopped = True
        if self._upstream_task and not self._upstream_task.done():
            self._upstream_task.cancel()
            try:
                await self._upstream_task
            except asyncio.CancelledError:
                pass
        self._upstream_task = None
        self._upstream_ws = None

    async def subscribe(self, token_id: str) -> tuple[asyncio.Queue[dict[str, Any]], dict[str, Any] | None]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
        async with self._lock:
            is_new = token_id not in self._subscribers
            self._subscribers.setdefault(token_id, set()).add(queue)
            snapshot = self._snapshots.get(token_id)

        if snapshot is None:
            try:
                seeded = await self._poly.fetch_orderbook(token_id)
                seeded["received_at"] = time.time()
                self._snapshots[token_id] = seeded
                snapshot = seeded
            except Exception as exc:
                logger.debug("REST seed failed for %s: %s", token_id, exc)

        if is_new:
            await self._ensure_upstream()
            await self._send_subscribe([token_id])
        return queue, snapshot

    async def unsubscribe(self, token_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        async with self._lock:
            subs = self._subscribers.get(token_id)
            if subs:
                subs.discard(queue)
                if not subs:
                    self._subscribers.pop(token_id, None)

    async def _ensure_upstream(self) -> None:
        if self._upstream_task is None or self._upstream_task.done():
            self._upstream_task = asyncio.create_task(self._run_loop())

    async def _send_subscribe(self, token_ids: list[str]) -> None:
        ws = self._upstream_ws
        if ws is None or not token_ids:
            return
        try:
            await ws.send(json.dumps({"assets_ids": token_ids, "type": "market"}))
        except Exception as exc:
            logger.debug("Failed to send CLOB WS subscribe: %s", exc)

    def _broadcast(self, token_id: str, payload: dict[str, Any]) -> None:
        self._snapshots[token_id] = payload
        subs = list(self._subscribers.get(token_id, ()))
        for q in subs:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def _handle_message(self, raw_text: str) -> None:
        try:
            parsed = json.loads(raw_text)
        except ValueError:
            return
        events = parsed if isinstance(parsed, list) else [parsed]
        now = time.time()
        for ev in events:
            if not isinstance(ev, dict):
                continue
            token_id = str(ev.get("asset_id") or "")
            if not token_id or token_id not in self._subscribers:
                continue
            event_type = ev.get("event_type") or ""
            if event_type == "book" or ("bids" in ev and "asks" in ev):
                bids = _normalize_book_levels(ev.get("bids", []), descending=True)
                asks = _normalize_book_levels(ev.get("asks", []), descending=False)
                best_bid = bids[0]["price"] if bids else None
                best_ask = asks[0]["price"] if asks else None
                spread_bps = round((best_ask - best_bid) * 10_000.0, 1) if best_bid is not None and best_ask is not None else None
                self._broadcast(
                    token_id,
                    {
                        "token_id": token_id,
                        "bids": bids[:20],
                        "asks": asks[:20],
                        "best_bid": best_bid,
                        "best_ask": best_ask,
                        "mid_price": round((best_bid + best_ask) / 2.0, 6) if best_bid is not None and best_ask is not None else None,
                        "spread_bps": spread_bps,
                        "timestamp": ev.get("timestamp"),
                        "received_at": now,
                        "source": "clob-ws",
                    },
                )
            elif event_type == "price_change":
                snap = self._snapshots.get(token_id)
                if snap:
                    updated = dict(snap)
                    updated["received_at"] = now
                    updated["source"] = "clob-ws"
                    self._broadcast(token_id, updated)

    async def _run_loop(self) -> None:
        attempt = 0
        while not self._stopped and self._subscribers:
            try:
                async with websockets.connect(self._ws_url, ping_interval=20, ping_timeout=15) as ws:
                    self._upstream_ws = ws
                    attempt = 0
                    async with self._lock:
                        tokens = list(self._subscribers.keys())
                    if tokens:
                        await ws.send(json.dumps({"assets_ids": tokens, "type": "market"}))
                    async for message in ws:
                        if isinstance(message, str):
                            self._handle_message(message)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("CLOB WS disconnected (%s); reconnecting", exc)
            finally:
                self._upstream_ws = None
            if not self._stopped and self._subscribers:
                delay = min(15.0, (0.5 * (2**min(attempt, 5))) + random.uniform(0, 0.5))
                attempt += 1
                await asyncio.sleep(delay)
