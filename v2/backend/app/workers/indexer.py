"""Async market-catalog & NegRisk indexer writing snapshots to TimescaleDB and Redis.

Run via: python -m app.workers.indexer
"""
import asyncio
from datetime import datetime, timezone
import json
import logging
from typing import Any

import psycopg
import redis.asyncio as aioredis

from app.clients.http import PooledHttpClient
from app.clients.polymarket import PolymarketClient, normalize_market
from app.config import get_settings
from app.services.quant import compute_negrisk_summary, parse_fee_schedule
from app.services.rules_linter import lint_resolution_rules

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("polyboard.indexer")


def _parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


async def sync_once(poly: PolymarketClient, database_url: str, rds: Any | None) -> int:
    events = await poly.fetch_open_events(limit=100)
    now = datetime.now(timezone.utc)
    market_count = 0

    async with await psycopg.AsyncConnection.connect(database_url, autocommit=False) as conn:
        async with conn.cursor() as cur:
            for ev in events:
                if not isinstance(ev, dict) or not ev.get("slug"):
                    continue
                raw_mkts = ev.get("markets") if isinstance(ev.get("markets"), list) else []
                norm_mkts = [normalize_market(m, ev) for m in raw_mkts if isinstance(m, dict)]
                negrisk = compute_negrisk_summary(norm_mkts)
                total_liq = sum(m["liquidity"] for m in norm_mkts if not m["closed"])
                total_vol = sum(m["volume_24h"] for m in norm_mkts if not m["closed"])

                await cur.execute(
                    """
                    INSERT INTO events (slug, title, category, neg_risk, active, closed, end_date,
                                        liquidity, volume_24h, sum_yes_mid, sum_yes_ask, overround_bps, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET
                        title = EXCLUDED.title,
                        category = EXCLUDED.category,
                        neg_risk = EXCLUDED.neg_risk,
                        liquidity = EXCLUDED.liquidity,
                        volume_24h = EXCLUDED.volume_24h,
                        sum_yes_mid = EXCLUDED.sum_yes_mid,
                        sum_yes_ask = EXCLUDED.sum_yes_ask,
                        overround_bps = EXCLUDED.overround_bps,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        ev["slug"],
                        ev.get("title") or ev["slug"],
                        ev.get("category") or "",
                        bool(ev.get("negRisk")),
                        bool(ev.get("active", True)),
                        bool(ev.get("closed", False)),
                        _parse_ts(ev.get("endDate")),
                        total_liq,
                        total_vol,
                        negrisk.get("sum_yes_mid"),
                        negrisk.get("sum_yes_ask"),
                        negrisk.get("overround_bps"),
                        now,
                    ),
                )

                for m in norm_mkts:
                    if not m["slug"]:
                        continue
                    fee = parse_fee_schedule(m.get("trading"))
                    rule_info = lint_resolution_rules(
                        m["question"], m["description"], m["resolution_source"], m["end_date"], m["updated_at"]
                    )
                    await cur.execute(
                        """
                        INSERT INTO markets (slug, event_slug, condition_id, question, group_item_title,
                                             yes_token_id, no_token_id, best_bid, best_ask, mid_price,
                                             spread_bps, liquidity, volume_24h, end_date, neg_risk,
                                             fees_enabled, fee_rate, fee_exponent, rule_risk_level,
                                             active, closed, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (slug) DO UPDATE SET
                            best_bid = EXCLUDED.best_bid,
                            best_ask = EXCLUDED.best_ask,
                            mid_price = EXCLUDED.mid_price,
                            spread_bps = EXCLUDED.spread_bps,
                            liquidity = EXCLUDED.liquidity,
                            volume_24h = EXCLUDED.volume_24h,
                            fees_enabled = EXCLUDED.fees_enabled,
                            fee_rate = EXCLUDED.fee_rate,
                            fee_exponent = EXCLUDED.fee_exponent,
                            rule_risk_level = EXCLUDED.rule_risk_level,
                            closed = EXCLUDED.closed,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (
                            m["slug"],
                            ev["slug"],
                            m["condition_id"],
                            m["question"],
                            m["group_item_title"],
                            m["yes_token_id"],
                            m["no_token_id"],
                            m["best_bid"],
                            m["best_ask"],
                            m["mid_price"],
                            m["spread_bps"],
                            m["liquidity"],
                            m["volume_24h"],
                            _parse_ts(m["end_date"]),
                            m["neg_risk"],
                            fee["fees_enabled"],
                            fee["rate"],
                            fee["exponent"],
                            rule_info["risk_level"],
                            m["active"],
                            m["closed"],
                            now,
                        ),
                    )
                    if m["yes_token_id"] and m["mid_price"] is not None:
                        await cur.execute(
                            """
                            INSERT INTO price_ticks (ts, token_id, best_bid, best_ask, mid_price, volume_24h)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            """,
                            (now, m["yes_token_id"], m["best_bid"], m["best_ask"], m["mid_price"], m["volume_24h"]),
                        )
                    market_count += 1
        await conn.commit()

    if rds is not None:
        await rds.set("polyboard:indexer:last_sync", json.dumps({"ts": now.isoformat(), "markets": market_count}))
    return market_count


async def run() -> None:
    settings = get_settings()
    if not settings.database_url:
        logger.error("DATABASE_URL is required for the TimescaleDB indexer worker.")
        return
    http = PooledHttpClient(timeout_seconds=settings.api_timeout_seconds, max_response_bytes=settings.max_response_bytes)
    await http.start()
    poly = PolymarketClient(http, settings)
    rds = aioredis.from_url(settings.redis_url) if settings.redis_url else None
    try:
        while True:
            try:
                count = await sync_once(poly, settings.database_url, rds)
                logger.info("Indexed %d markets into TimescaleDB", count)
            except Exception as exc:
                logger.exception("Indexer cycle failed: %s", exc)
            await asyncio.sleep(max(10, settings.indexer_interval_seconds))
    finally:
        if rds is not None:
            await rds.aclose()
        await http.close()


if __name__ == "__main__":
    asyncio.run(run())
