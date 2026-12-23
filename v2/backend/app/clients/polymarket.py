"""Async Polymarket Gamma, CLOB, and Data API client."""
import asyncio
import json
import re
from typing import Any
from urllib.parse import urlsplit

from app.clients.http import PooledHttpClient, SingleFlightCache
from app.config import Settings

# Strict Polymarket URL matcher: never misparses colon search queries like "BTC: 100k" or "Fed: rate cut".
POLYMARKET_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?polymarket\.com/(?P<kind>event|market)/(?P<event>[A-Za-z0-9_-]+)(?:/(?P<market>[A-Za-z0-9_-]+))?",
    re.IGNORECASE,
)
SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{2,200}$")
WALLET_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
INTERVAL_MAP = {
    "1h": ("1h", 1),
    "6h": ("6h", 5),
    "1d": ("1d", 15),
    "1w": ("1w", 60),
    "1m": ("1m", 360),
    "max": ("max", 1440),
}


def parse_polymarket_url(query: str) -> dict[str, str] | None:
    """Return {'kind', 'event_slug', 'market_slug'} only for genuine polymarket.com URLs."""
    text = (query or "").strip()
    if not text:
        return None
    candidate = text
    match = POLYMARKET_URL_RE.match(candidate)
    if not match:
        return None
    parsed = urlsplit(candidate if candidate.lower().startswith(("http://", "https://")) else "https://" + candidate)
    host = (parsed.hostname or "").lower()
    if host not in ("polymarket.com", "www.polymarket.com"):
        return None
    kind = match.group("kind").lower()
    event_slug = match.group("event")
    market_slug = match.group("market") or ""
    if kind == "market":
        return {"kind": "market", "event_slug": "", "market_slug": event_slug}
    return {"kind": "event", "event_slug": event_slug, "market_slug": market_slug}


def parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            decoded = json.loads(raw)
            return decoded if isinstance(decoded, list) else []
        except ValueError:
            return []
    return []


def normalize_market(raw: dict[str, Any], event: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize a Gamma market dict into a consistent internal representation."""
    token_ids = [str(t) for t in parse_json_list(raw.get("clobTokenIds"))]
    outcomes = [str(o) for o in parse_json_list(raw.get("outcomes"))]
    prices_raw = parse_json_list(raw.get("outcomePrices"))
    outcome_prices: list[float | None] = []
    for p in prices_raw:
        try:
            val = float(p)
            outcome_prices.append(val if 0.0 <= val <= 1.0 else None)
        except (TypeError, ValueError):
            outcome_prices.append(None)

    def _opt_float(key: str) -> float | None:
        v = raw.get(key)
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    best_bid = _opt_float("bestBid")
    best_ask = _opt_float("bestAsk")
    if best_bid is not None and not (0.0 <= best_bid <= 1.0):
        best_bid = None
    if best_ask is not None and not (0.0 <= best_ask <= 1.0):
        best_ask = None

    mid: float | None = None
    spread_bps: float | None = None
    if best_bid is not None and best_ask is not None and best_ask >= best_bid:
        mid = round((best_bid + best_ask) / 2.0, 6)
        spread_bps = round((best_ask - best_bid) * 10_000.0, 1)
    elif outcome_prices and outcome_prices[0] is not None:
        mid = round(outcome_prices[0], 6)

    ev = event or {}
    fee_schedule = raw.get("feeSchedule")
    return {
        "slug": raw.get("slug") or "",
        "event_slug": ev.get("slug") or raw.get("eventSlug") or "",
        "event_title": ev.get("title") or raw.get("groupItemTitle") or raw.get("question") or "",
        "category": ev.get("category") or raw.get("category") or "",
        "condition_id": raw.get("conditionId") or "",
        "question": raw.get("question") or ev.get("title") or "",
        "group_item_title": raw.get("groupItemTitle") or "",
        "description": raw.get("description") or ev.get("description") or "",
        "resolution_source": raw.get("resolutionSource") or ev.get("resolutionSource") or "",
        "uma_resolution_status": raw.get("umaResolutionStatus") or "",
        "end_date": raw.get("endDate") or ev.get("endDate") or "",
        "updated_at": raw.get("updatedAt") or ev.get("updatedAt") or "",
        "image": raw.get("image") or ev.get("image") or "",
        "outcomes": outcomes or ["Yes", "No"],
        "outcome_prices": outcome_prices,
        "token_ids": token_ids,
        "yes_token_id": token_ids[0] if len(token_ids) >= 1 else "",
        "no_token_id": token_ids[1] if len(token_ids) >= 2 else "",
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid_price": mid,
        "spread_bps": spread_bps,
        "liquidity": _opt_float("liquidityNum") or _opt_float("liquidity") or 0.0,
        "volume_24h": _opt_float("volume24hr") or _opt_float("volume24h") or 0.0,
        "volume_total": _opt_float("volumeNum") or _opt_float("volume") or 0.0,
        "neg_risk": bool(raw.get("negRisk") or ev.get("negRisk")),
        "active": bool(raw.get("active", True)),
        "closed": bool(raw.get("closed", False)),
        "accepting_orders": bool(raw.get("acceptingOrders", True)),
        "trading": {
            "feesEnabled": raw.get("feesEnabled"),
            "feeSchedule": fee_schedule,
            "orderMinSize": _opt_float("orderMinSize"),
            "orderPriceMinTickSize": _opt_float("orderPriceMinTickSize"),
        },
        "raw_event_description": ev.get("description") or "",
    }


def _normalize_book_levels(levels: Any, descending: bool) -> list[dict[str, float]]:
    parsed: list[dict[str, float]] = []
    if not isinstance(levels, list):
        return parsed
    for lvl in levels:
        try:
            price = float(lvl["price"])
            size = float(lvl["size"])
        except (KeyError, TypeError, ValueError):
            continue
        if price > 0 and price <= 1.0 and size > 0:
            parsed.append({"price": round(price, 6), "size": round(size, 4)})
    parsed.sort(key=lambda x: x["price"], reverse=descending)
    return parsed


class PolymarketClient:
    """Short-TTL cached async client for Polymarket Gamma, CLOB, and Data APIs."""

    def __init__(self, http: PooledHttpClient, settings: Settings) -> None:
        self.http = http
        self.settings = settings
        # Explicitly short TTLs (20-30s) — never a hidden 600s LRU defeating live quotes/rules.
        self.gamma_cache = SingleFlightCache(max_size=256, default_ttl=25.0)
        self.book_cache = SingleFlightCache(max_size=256, default_ttl=5.0)
        self.history_cache = SingleFlightCache(max_size=256, default_ttl=30.0)
        self.data_cache = SingleFlightCache(max_size=128, default_ttl=15.0)

    async def fetch_open_events(self, limit: int = 60, offset: int = 0) -> list[dict[str, Any]]:
        capped_limit = max(1, min(100, limit))
        page_size = 20
        key = ("open_events", capped_limit, offset)

        async def load_page(page_offset: int, page_limit: int) -> list[dict[str, Any]]:
            data = await self.http.get_json(
                f"{self.settings.gamma_base_url}/events",
                params={
                    "active": "true",
                    "closed": "false",
                    "order": "volume24hr",
                    "ascending": "false",
                    "limit": page_limit,
                    "offset": page_offset,
                },
            )
            return data if isinstance(data, list) else []

        async def load() -> list[dict[str, Any]]:
            tasks = []
            cursor = offset
            remaining = capped_limit
            while remaining > 0:
                batch = min(page_size, remaining)
                tasks.append(load_page(cursor, batch))
                cursor += batch
                remaining -= batch
            results = await asyncio.gather(*tasks, return_exceptions=True)
            events: list[dict[str, Any]] = []
            seen: set[str] = set()
            errors: list[Exception] = []
            for res in results:
                if isinstance(res, Exception):
                    errors.append(res)
                    continue
                for ev in res:
                    if not isinstance(ev, dict):
                        continue
                    slug = ev.get("slug") or ""
                    if slug and slug in seen:
                        continue
                    if slug:
                        seen.add(slug)
                    events.append(ev)
            if not events and errors:
                raise errors[0]
            return events

        return await self.gamma_cache.get_or_fetch(key, load, ttl=25.0)

    async def search_gamma(self, query: str, limit: int = 25) -> list[dict[str, Any]]:
        clean = (query or "").strip()
        if not clean:
            return []
        url_hit = parse_polymarket_url(clean)
        if url_hit:
            if url_hit["event_slug"]:
                ev = await self.fetch_event_by_slug(url_hit["event_slug"])
                return [ev] if ev else []
            if url_hit["market_slug"]:
                mkt = await self.fetch_market_by_slug(url_hit["market_slug"])
                return [{"slug": mkt["event_slug"] or mkt["slug"], "title": mkt["event_title"] or mkt["question"], "markets": [mkt]}] if mkt else []

        key = ("search", clean.lower(), limit)

        async def load() -> list[dict[str, Any]]:
            data = await self.http.get_json(
                f"{self.settings.gamma_base_url}/public-search",
                params={"q": clean, "limit_per_type": max(5, min(50, limit))},
            )
            if isinstance(data, dict):
                events = data.get("events")
                if isinstance(events, list):
                    return events
            return []

        return await self.gamma_cache.get_or_fetch(key, load, ttl=20.0)

    async def fetch_event_by_slug(self, slug: str) -> dict[str, Any] | None:
        if not SLUG_RE.fullmatch(slug):
            return None
        key = ("event", slug)

        async def load() -> dict[str, Any] | None:
            data = await self.http.get_json(
                f"{self.settings.gamma_base_url}/events",
                params={"slug": slug, "limit": 1},
            )
            if isinstance(data, list) and data:
                return data[0]
            return None

        return await self.gamma_cache.get_or_fetch(key, load, ttl=20.0)

    async def fetch_market_by_slug(self, slug: str) -> dict[str, Any] | None:
        if not SLUG_RE.fullmatch(slug):
            return None
        key = ("market", slug)

        async def load() -> dict[str, Any] | None:
            data = await self.http.get_json(
                f"{self.settings.gamma_base_url}/markets",
                params={"slug": slug, "limit": 1},
            )
            if isinstance(data, list) and data:
                raw_mkt = data[0]
                ev_slug = None
                events = raw_mkt.get("events")
                if isinstance(events, list) and events and isinstance(events[0], dict):
                    ev_slug = events[0].get("slug")
                ev = await self.fetch_event_by_slug(ev_slug) if ev_slug else None
                return normalize_market(raw_mkt, ev)
            return None

        return await self.gamma_cache.get_or_fetch(key, load, ttl=20.0)

    async def fetch_orderbook(self, token_id: str) -> dict[str, Any]:
        if not token_id or not token_id.isdigit():
            raise ValueError("Invalid token_id")
        key = ("book", token_id)

        async def load() -> dict[str, Any]:
            raw = await self.http.get_json(
                f"{self.settings.clob_base_url}/book",
                params={"token_id": token_id},
            )
            bids = _normalize_book_levels(raw.get("bids") if isinstance(raw, dict) else [], descending=True)
            asks = _normalize_book_levels(raw.get("asks") if isinstance(raw, dict) else [], descending=False)
            best_bid = bids[0]["price"] if bids else None
            best_ask = asks[0]["price"] if asks else None
            spread_bps = round((best_ask - best_bid) * 10_000.0, 1) if best_bid is not None and best_ask is not None else None
            return {
                "token_id": token_id,
                "bids": bids[:20],
                "asks": asks[:20],
                "best_bid": best_bid,
                "best_ask": best_ask,
                "mid_price": round((best_bid + best_ask) / 2.0, 6) if best_bid is not None and best_ask is not None else None,
                "spread_bps": spread_bps,
                "min_order_size": float(raw.get("min_order_size", 5)) if isinstance(raw, dict) and raw.get("min_order_size") else 5.0,
                "tick_size": float(raw.get("tick_size", 0.01)) if isinstance(raw, dict) and raw.get("tick_size") else 0.01,
                "timestamp": raw.get("timestamp") if isinstance(raw, dict) else None,
                "source": "clob-rest",
            }

        return await self.book_cache.get_or_fetch(key, load, ttl=5.0)

    async def _data_v2_pages(
        self,
        resource: str,
        params: dict[str, Any],
        max_pages: int = 10,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Paginate Polymarket Data API v2 cursor responses: {'data': [...], 'pagination': {'next_cursor': ...}}."""
        rows: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        truncated = False
        for page_idx in range(max_pages):
            req_params = dict(params)
            if cursor:
                req_params["cursor"] = cursor
            payload = await self.http.get_json(
                f"{self.settings.data_base_url}/v2/{resource.lstrip('/')}",
                params=req_params,
            )
            page_rows = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(page_rows, list) or not page_rows:
                break
            rows.extend(r for r in page_rows if isinstance(r, dict))
            next_cursor = None
            if isinstance(payload, dict) and isinstance(payload.get("pagination"), dict):
                next_cursor = payload["pagination"].get("next_cursor")
            if not next_cursor or not isinstance(next_cursor, str):
                break
            if next_cursor in seen_cursors:
                break
            if page_idx == max_pages - 1:
                truncated = True
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return rows, truncated

    async def fetch_price_history(self, token_id: str, interval: str = "1w") -> list[dict[str, float]]:
        if not token_id or not token_id.isdigit():
            return []
        api_interval = interval if interval in INTERVAL_MAP else "1w"
        key = ("history", token_id, api_interval)

        async def load() -> list[dict[str, float]]:
            # Polymarket Data API v2 (clob.polymarket.com/prices-history returns 410 Gone)
            rows, _ = await self._data_v2_pages(
                "prices-history",
                {"token_id": token_id, "interval": api_interval},
                max_pages=4,
            )
            out: list[dict[str, float]] = []
            seen: set[int] = set()
            for item in rows:
                try:
                    t = int(item["timestamp"] if "timestamp" in item else item["t"])
                    p = float(item["price"] if "price" in item else item["p"])
                except (KeyError, TypeError, ValueError):
                    continue
                if t in seen or not (0.0 <= p <= 1.0):
                    continue
                seen.add(t)
                out.append({"t": t, "p": round(p, 6)})
            out.sort(key=lambda x: x["t"])
            return out

        return await self.history_cache.get_or_fetch(key, load, ttl=30.0)

    async def fetch_positions(self, wallet: str, status: str | None = None, max_pages: int = 10) -> list[dict[str, Any]]:
        if not WALLET_RE.fullmatch(wallet):
            raise ValueError("Invalid wallet address")
        key = ("positions", wallet.lower(), status or "OPEN_AND_REDEEMABLE")

        async def load() -> list[dict[str, Any]]:
            statuses = [status] if status else ["OPEN", "REDEEMABLE"]
            combined: list[dict[str, Any]] = []
            for st in statuses:
                rows, _ = await self._data_v2_pages(
                    "positions",
                    {"user": wallet, "status": st, "include_archived": "true", "filter_amount": 0},
                    max_pages=max_pages,
                )
                combined.extend(rows)
            return combined

        return await self.data_cache.get_or_fetch(key, load, ttl=15.0)

    async def fetch_activity(self, wallet: str, max_pages: int = 10) -> tuple[list[dict[str, Any]], bool]:
        """Fetch bounded wallet activity pages from Data API v2; returns (rows, truncated)."""
        if not WALLET_RE.fullmatch(wallet):
            raise ValueError("Invalid wallet address")
        key = ("activity", wallet.lower(), max_pages)

        async def load() -> tuple[list[dict[str, Any]], bool]:
            return await self._data_v2_pages(
                "activity",
                {"user": wallet, "start": 1},
                max_pages=max_pages,
            )

        return await self.data_cache.get_or_fetch(key, load, ttl=15.0)

    async def fetch_closed_positions(self, wallet: str, max_pages: int = 6) -> list[dict[str, Any]]:
        if not WALLET_RE.fullmatch(wallet):
            raise ValueError("Invalid wallet address")
        key = ("closed_positions", wallet.lower())

        async def load() -> list[dict[str, Any]]:
            rows, _ = await self._data_v2_pages(
                "positions",
                {"user": wallet, "status": "CLOSED"},
                max_pages=max_pages,
            )
            return rows

        return await self.data_cache.get_or_fetch(key, load, ttl=20.0)
