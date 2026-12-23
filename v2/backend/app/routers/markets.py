"""Market discovery, event overview, and unified dossier endpoints."""
import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.clients.polymarket import normalize_market
from app.services.llm_caveats import fetch_ai_caveats
from app.services.quant import (
    compute_implied_apr,
    compute_negrisk_summary,
    fee_per_share,
    parse_fee_schedule,
)
from app.services.rules_linter import lint_resolution_rules

router = APIRouter(prefix="/api", tags=["markets"])


def _enrich_market_row(mkt: dict[str, Any], negrisk_info: dict[str, Any] | None = None) -> dict[str, Any]:
    fee_info = parse_fee_schedule(mkt.get("trading"))
    ask = mkt.get("best_ask")
    fps = fee_per_share(ask, fee_info["rate"], fee_info["exponent"], fee_info["fees_enabled"]) if (ask is not None and fee_info["fee_known"]) else 0.0
    apr = compute_implied_apr(ask, mkt.get("end_date"), fps)
    liq = mkt.get("liquidity") or 0.0
    vol = mkt.get("volume_24h") or 0.0
    vol_liq = round(vol / liq, 2) if liq > 0 else None
    rule_preview = lint_resolution_rules(
        mkt.get("question") or "",
        mkt.get("description") or "",
        mkt.get("resolution_source") or "",
        mkt.get("end_date") or "",
        mkt.get("updated_at") or "",
    )
    return {
        "slug": mkt["slug"],
        "event_slug": mkt["event_slug"],
        "event_title": mkt["event_title"],
        "category": mkt["category"],
        "question": mkt["question"],
        "group_item_title": mkt["group_item_title"],
        "yes_token_id": mkt["yes_token_id"],
        "no_token_id": mkt["no_token_id"],
        "best_bid": mkt["best_bid"],
        "best_ask": mkt["best_ask"],
        "mid_price": mkt["mid_price"],
        "spread_bps": mkt["spread_bps"],
        "liquidity": round(liq, 2),
        "volume_24h": round(vol, 2),
        "vol_liq_ratio": vol_liq,
        "end_date": mkt["end_date"],
        "days_to_end": apr["days_to_end"],
        "implied_apr_pct": apr["implied_apr_pct"],
        "neg_risk": mkt["neg_risk"],
        "negrisk_sum_yes_ask": negrisk_info.get("sum_yes_ask") if negrisk_info else None,
        "negrisk_arb": bool(negrisk_info.get("arb_opportunity")) if negrisk_info else False,
        "negrisk_overround_bps": negrisk_info.get("overround_bps") if negrisk_info else None,
        "fee_known": fee_info["fee_known"],
        "fees_enabled": fee_info["fees_enabled"],
        "rule_risk_level": rule_preview["risk_level"],
        "rule_flag_count": rule_preview["flag_count"],
        "image": mkt["image"],
    }


def _flatten_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ev in events:
        raw_mkts = ev.get("markets") if isinstance(ev, dict) else None
        if not isinstance(raw_mkts, list):
            continue
        normalized = [normalize_market(m, ev) for m in raw_mkts if isinstance(m, dict) and not m.get("closed")]
        if not normalized:
            continue
        negrisk_info = compute_negrisk_summary(normalized) if len(normalized) >= 2 else None
        for m in normalized:
            if not m["slug"] or m["slug"] in seen:
                continue
            seen.add(m["slug"])
            rows.append(_enrich_market_row(m, negrisk_info))
    return rows


@router.get("/markets")
async def list_markets(
    request: Request,
    q: str = Query(default=""),
    preset: str = Query(default="all"),
    limit: int = Query(default=60, ge=1, le=200),
    min_liquidity: float = Query(default=0.0, ge=0.0),
    max_spread_bps: float | None = Query(default=None, ge=0.0),
) -> dict[str, Any]:
    poly = request.app.state.poly
    try:
        if q.strip():
            events = await poly.search_gamma(q.strip(), limit=40)
        else:
            events = await poly.fetch_open_events(limit=80)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket upstream unavailable: {exc}") from exc
    rows = _flatten_events(events)

    if min_liquidity > 0:
        rows = [r for r in rows if r["liquidity"] >= min_liquidity]
    if max_spread_bps is not None:
        rows = [r for r in rows if r["spread_bps"] is not None and r["spread_bps"] <= max_spread_bps]

    preset_key = preset.lower()
    if preset_key == "tight_spread":
        rows = [r for r in rows if r["liquidity"] >= 5000 and r["spread_bps"] is not None]
        rows.sort(key=lambda r: (r["spread_bps"], -r["volume_24h"]))
    elif preset_key == "high_turnover":
        rows = [r for r in rows if r["vol_liq_ratio"] is not None and r["liquidity"] >= 1000]
        rows.sort(key=lambda r: -(r["vol_liq_ratio"] or 0.0))
    elif preset_key == "carry":
        rows = [
            r for r in rows
            if r["best_ask"] is not None and 0.85 <= r["best_ask"] <= 0.995
            and r["implied_apr_pct"] is not None and r["liquidity"] >= 1000
        ]
        rows.sort(key=lambda r: -(r["implied_apr_pct"] or 0.0))
    elif preset_key == "negrisk_arb":
        rows = [r for r in rows if r["negrisk_sum_yes_ask"] is not None]
        rows.sort(key=lambda r: (r["negrisk_sum_yes_ask"] or 99.0))
    else:
        rows.sort(key=lambda r: -r["volume_24h"])

    return {"count": len(rows[:limit]), "total_matched": len(rows), "preset": preset_key, "markets": rows[:limit]}


@router.get("/events/{slug}")
async def get_event(slug: str, request: Request) -> dict[str, Any]:
    poly = request.app.state.poly
    try:
        ev = await poly.fetch_event_by_slug(slug)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket upstream unavailable: {exc}") from exc
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")
    raw_mkts = ev.get("markets") if isinstance(ev.get("markets"), list) else []
    normalized = [normalize_market(m, ev) for m in raw_mkts if isinstance(m, dict)]
    negrisk = compute_negrisk_summary(normalized)
    return {
        "slug": ev.get("slug") or slug,
        "title": ev.get("title") or "",
        "category": ev.get("category") or "",
        "description": ev.get("description") or "",
        "end_date": ev.get("endDate") or "",
        "neg_risk": bool(ev.get("negRisk")),
        "negrisk": negrisk,
        "markets": [_enrich_market_row(m, negrisk) for m in normalized],
    }


@router.get("/markets/{slug}/dossier")
async def get_market_dossier(slug: str, request: Request, interval: str = Query(default="1w")) -> dict[str, Any]:
    poly = request.app.state.poly
    try:
        mkt = await poly.fetch_market_by_slug(slug)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket upstream unavailable: {exc}") from exc
    if not mkt:
        raise HTTPException(status_code=404, detail="Market not found")

    event_task = poly.fetch_event_by_slug(mkt["event_slug"]) if mkt["event_slug"] else asyncio.sleep(0, result=None)
    yes_book_task = poly.fetch_orderbook(mkt["yes_token_id"]) if mkt["yes_token_id"] else asyncio.sleep(0, result=None)
    no_book_task = poly.fetch_orderbook(mkt["no_token_id"]) if mkt["no_token_id"] else asyncio.sleep(0, result=None)
    history_task = poly.fetch_price_history(mkt["yes_token_id"], interval=interval) if mkt["yes_token_id"] else asyncio.sleep(0, result=[])

    ev, yes_book, no_book, history = await asyncio.gather(
        event_task, yes_book_task, no_book_task, history_task, return_exceptions=True
    )
    if isinstance(ev, Exception):
        ev = None
    if isinstance(yes_book, Exception):
        yes_book = None
    if isinstance(no_book, Exception):
        no_book = None
    if isinstance(history, Exception):
        history = []

    siblings: list[dict[str, Any]] = []
    negrisk: dict[str, Any] = compute_negrisk_summary([])
    if isinstance(ev, dict) and isinstance(ev.get("markets"), list):
        norm_sibs = [normalize_market(m, ev) for m in ev["markets"] if isinstance(m, dict)]
        negrisk = compute_negrisk_summary(norm_sibs)
        siblings = [
            {
                "slug": s["slug"],
                "question": s["question"],
                "group_item_title": s["group_item_title"] or s["question"],
                "best_bid": s["best_bid"],
                "best_ask": s["best_ask"],
                "mid_price": s["mid_price"],
                "spread_bps": s["spread_bps"],
                "liquidity": round(s["liquidity"], 2),
                "volume_24h": round(s["volume_24h"], 2),
                "closed": s["closed"],
                "yes_token_id": s["yes_token_id"],
            }
            for s in norm_sibs
        ]

    fee_info = parse_fee_schedule(mkt.get("trading"))
    exec_ask = (yes_book or {}).get("best_ask") if yes_book else mkt["best_ask"]
    exec_bid = (yes_book or {}).get("best_bid") if yes_book else mkt["best_bid"]
    fps = fee_per_share(exec_ask, fee_info["rate"], fee_info["exponent"], fee_info["fees_enabled"]) if (exec_ask is not None and fee_info["fee_known"]) else 0.0
    apr = compute_implied_apr(exec_ask, mkt["end_date"], fps)
    rules_lint = lint_resolution_rules(
        mkt["question"],
        mkt["description"],
        mkt["resolution_source"],
        mkt["end_date"],
        mkt["updated_at"],
    )

    return {
        "market": {
            **mkt,
            "best_bid": exec_bid,
            "best_ask": exec_ask,
            "fee": fee_info,
            "days_to_end": apr["days_to_end"],
            "net_return_pct": apr["net_return_pct"],
            "implied_apr_pct": apr["implied_apr_pct"],
        },
        "orderbooks": {"yes": yes_book, "no": no_book},
        "history": history,
        "rules_lint": rules_lint,
        "negrisk": negrisk,
        "siblings": siblings,
    }


@router.get("/markets/{slug}/history")
async def get_market_history(slug: str, request: Request, interval: str = Query(default="1w"), outcome: str = Query(default="yes")) -> dict[str, Any]:
    poly = request.app.state.poly
    try:
        mkt = await poly.fetch_market_by_slug(slug)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket upstream unavailable: {exc}") from exc
    if not mkt:
        raise HTTPException(status_code=404, detail="Market not found")
    token_id = mkt["no_token_id"] if outcome.lower() == "no" else mkt["yes_token_id"]
    try:
        history = await poly.fetch_price_history(token_id, interval=interval)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket upstream unavailable: {exc}") from exc
    return {"slug": slug, "token_id": token_id, "interval": interval, "history": history}


@router.post("/markets/{slug}/ai-caveats")
async def get_ai_caveats(slug: str, request: Request) -> dict[str, Any]:
    poly = request.app.state.poly
    try:
        mkt = await poly.fetch_market_by_slug(slug)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket upstream unavailable: {exc}") from exc
    if not mkt:
        raise HTTPException(status_code=404, detail="Market not found")
    try:
        return await fetch_ai_caveats(
            title=mkt["question"],
            rules=mkt["description"],
            source=mkt["resolution_source"],
            settings=request.app.state.settings,
            http=request.app.state.http,
            storage=request.app.state.storage,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI caveat lookup failed: {exc}") from exc
