"""Tests for payout double-count fix, URL parsing, SingleFlightCache, and FastAPI endpoints."""
import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.clients.http import SingleFlightCache
from app.clients.polymarket import PolymarketClient, parse_polymarket_url
from app.config import Settings
from app.main import app
from app.services.portfolio import reconcile_portfolio
from app.services.storage import SqliteStorage


def test_parse_polymarket_url_ignores_colon_search_queries():
    # Regression for v1 PB-006
    assert parse_polymarket_url("BTC: 100k") is None
    assert parse_polymarket_url("Fed: rate cut") is None
    assert parse_polymarket_url("https://evil.example/event/foo") is None

    # Valid full and bare URLs
    assert parse_polymarket_url("https://polymarket.com/event/fed-decision") == {
        "kind": "event",
        "event_slug": "fed-decision",
        "market_slug": "",
    }
    assert parse_polymarket_url("polymarket.com/market/btc-100k-2026") == {
        "kind": "market",
        "event_slug": "",
        "market_slug": "btc-100k-2026",
    }


def test_reconcile_portfolio_prevents_redeemed_double_count_and_separates_fees():
    # Regression for v1 PB-001 & PB-004
    open_positions = [
        {
            "asset": "tok_redeemed",
            "slug": "done-mkt",
            "eventSlug": "done-ev",
            "title": "Already redeemed winner",
            "outcome": "Yes",
            "size": 100,
            "avgPrice": 0.50,
            "curPrice": 1.0,
            "initialValue": 50.0,
            "currentValue": 100.0,
            "redeemable": True,
        },
        {
            "asset": "tok_open",
            "slug": "live-mkt",
            "eventSlug": "ev-1",
            "title": "Live position",
            "outcome": "Yes",
            "size": 50,
            "avgPrice": 0.40,
            "curPrice": 0.60,
            "initialValue": 20.0,
            "currentValue": 30.0,
            "redeemable": False,
        },
        {
            # Missing price row must NOT blank KPI totals (PB-037)
            "asset": "tok_missing_price",
            "slug": "unpriced-mkt",
            "eventSlug": "ev-2",
            "title": "Unpriced dust",
            "outcome": "No",
            "size": 10,
            "redeemable": False,
        },
    ]
    closed_positions = [{"realizedPnl": 50.0}, {"realizedPnl": -10.0}]
    activity = [
        {"type": "REDEEM", "asset": "tok_redeemed", "usdcSize": 100.0, "size": 100.0, "timestamp": 1700000010},
        {"type": "TRADE", "side": "BUY", "asset": "tok_open", "usdcSize": 20.0, "size": 50.0, "price": 0.40, "fee": 1.25, "timestamp": 1700000000},
    ]

    result = reconcile_portfolio(open_positions, closed_positions, activity)
    kpis = result["kpis"]
    assert kpis["claimable_usdc"] == 0.0
    assert kpis["open_value_usdc"] == 30.0
    assert kpis["priced_positions"] == 1
    assert kpis["total_open_positions"] == 2
    assert kpis["realized_gross_pnl"] == 40.0
    assert kpis["fees_paid_usdc"] == 1.25
    assert kpis["realized_net_pnl"] == 38.75
    assert kpis["win_rate_pct"] == 50.0
    assert kpis["profit_factor"] == 5.0


@pytest.mark.asyncio
async def test_singleflight_cache_coalesces_and_falls_back_to_stale():
    cache = SingleFlightCache(max_size=8, default_ttl=0.05)
    calls = 0

    async def slow_loader():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.03)
        return {"n": calls, "items": [1, 2]}

    r1, r2, r3 = await asyncio.gather(
        cache.get_or_fetch("k", slow_loader),
        cache.get_or_fetch("k", slow_loader),
        cache.get_or_fetch("k", slow_loader),
    )
    assert calls == 1
    assert r1 == r2 == r3
    # Mutating returned value must not corrupt cache
    r1["items"].append(999)
    r4 = await cache.get_or_fetch("k", slow_loader)
    assert r4["items"] == [1, 2]

    # Expire and force upstream failure -> stale value served
    await asyncio.sleep(0.07)

    async def failing_loader():
        raise RuntimeError("upstream 503")

    stale = await cache.get_or_fetch("k", failing_loader, stale_on_error=True)
    assert stale["n"] == 1


def test_api_routes_crud_and_capabilities(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sqlite_file = tmp_path / "test_v2.sqlite3"
    with TestClient(app) as client:
        app.state.storage = SqliteStorage(str(sqlite_file))

        h = client.get("/api/healthz")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        caps = client.get("/api/capabilities")
        assert caps.status_code == 200
        assert caps.json()["rules_linter"] is True
        assert caps.json()["deterministic_risk_cards"] is True

        ev = client.post(
            "/api/quant/ev-kelly",
            json={"fair_prob": 0.65, "exec_price": 0.50, "fee_per_share_usdc": 0.01, "side": "BUY", "bankroll": 2000},
        )
        assert ev.status_code == 200
        assert ev.json()["edge_pp"] == pytest.approx(14.0)

        # Journal CRUD
        created = client.post(
            "/api/journal",
            json={
                "market_slug": "btc-100k",
                "market_question": "Will BTC hit 100k?",
                "outcome": "Yes",
                "fair_prob": 0.70,
                "market_price": 0.55,
                "stake_usdc": 120,
                "invalidation_rule": "ETF outflows > $1B",
                "notes": "Strong momentum",
            },
        )
        assert created.status_code == 201
        entry_id = created.json()["id"]
        assert created.json()["edge_pp"] == pytest.approx(15.0)
        assert len(client.get("/api/journal").json()["entries"]) == 1
        assert client.delete(f"/api/journal/{entry_id}").status_code == 200

        # Alerts CRUD
        alert = client.post(
            "/api/alerts",
            json={
                "market_slug": "btc-100k",
                "market_question": "Will BTC hit 100k?",
                "outcome": "Yes",
                "condition": "below",
                "target_price": 0.45,
                "source": "ask",
            },
        )
        assert alert.status_code == 201
        alert_id = alert.json()["id"]
        assert len(client.get("/api/alerts").json()["alerts"]) == 1
        assert client.delete(f"/api/alerts/{alert_id}").status_code == 200


@pytest.mark.asyncio
async def test_data_api_v2_cursor_pagination_and_price_history():
    calls = []

    class FakeHttp:
        async def get_json(self, url, params=None, headers=None):
            calls.append((url, dict(params or {})))
            if "prices-history" in url:
                return {
                    "data": [
                        {"timestamp": 1700000060, "price": 0.55},
                        {"timestamp": 1700000000, "price": 0.50},
                    ],
                    "pagination": {"next_cursor": None},
                }
            if params and params.get("cursor") == "page2":
                return {"data": [{"token_id": "2", "status": "OPEN"}], "pagination": {"next_cursor": None}}
            return {"data": [{"token_id": "1", "status": "OPEN"}], "pagination": {"next_cursor": "page2"}}

    poly = PolymarketClient(FakeHttp(), Settings())
    hist = await poly.fetch_price_history("123456", interval="1w")
    assert hist == [{"t": 1700000000, "p": 0.5}, {"t": 1700000060, "p": 0.55}]
    assert calls[0][0].endswith("/v2/prices-history")

    rows, truncated = await poly._data_v2_pages("positions", {"user": "0x1", "status": "OPEN"}, max_pages=5)
    assert len(rows) == 2 and truncated is False


@pytest.mark.asyncio
async def test_fetch_open_events_chunks_and_deduplicates():
    calls = []

    class FakeHttp:
        async def get_json(self, url, params=None, headers=None):
            p = dict(params or {})
            calls.append((p["limit"], p["offset"]))
            if p["offset"] == 0:
                return [{"slug": "ev-a"}, {"slug": "ev-b"}]
            if p["offset"] == 20:
                return [{"slug": "ev-b"}, {"slug": "ev-c"}]
            return [{"slug": "ev-d"}]

    poly = PolymarketClient(FakeHttp(), Settings())
    events = await poly.fetch_open_events(limit=50)
    assert sorted(calls) == [(10, 40), (20, 0), (20, 20)]
    assert [e["slug"] for e in events] == ["ev-a", "ev-b", "ev-c", "ev-d"]

