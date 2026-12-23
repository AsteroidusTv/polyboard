"""Quant, portfolio, journal, alerts, and saved-wallets routers."""
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.clients.polymarket import WALLET_RE
from app.services.portfolio import reconcile_portfolio
from app.services.quant import compute_ev_kelly, simulate_book_fill

router = APIRouter(prefix="/api", tags=["terminal"])


class EvKellyRequest(BaseModel):
    fair_prob: float = Field(gt=0.0, lt=1.0)
    exec_price: float = Field(gt=0.0, lt=1.0)
    fee_per_share_usdc: float = Field(default=0.0, ge=0.0)
    side: Literal["BUY", "SELL"] = "BUY"
    bankroll: float = Field(default=1000.0, ge=0.0)
    max_event_pct: float = Field(default=0.10, ge=0.0, le=1.0)
    existing_event_exposure: float = Field(default=0.0, ge=0.0)


class BookLevel(BaseModel):
    price: float
    size: float


class SlippageRequest(BaseModel):
    levels: list[BookLevel]
    side: Literal["BUY", "SELL"]
    amount: float = Field(gt=0.0)
    fee_rate: float | None = None
    fee_exponent: float | None = None
    fees_enabled: bool | None = None


class JournalCreateRequest(BaseModel):
    market_slug: str = Field(min_length=1, max_length=200)
    market_question: str = Field(min_length=1, max_length=400)
    outcome: str = Field(default="Yes", max_length=60)
    fair_prob: float = Field(ge=0.0, le=1.0)
    market_price: float = Field(ge=0.0, le=1.0)
    stake_usdc: float | None = Field(default=None, ge=0.0)
    invalidation_rule: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=2000)
    resolved_outcome: float | None = Field(default=None, ge=0.0, le=1.0)


class AlertCreateRequest(BaseModel):
    market_slug: str = Field(min_length=1, max_length=200)
    market_question: str = Field(min_length=1, max_length=400)
    token_id: str = Field(default="", max_length=100)
    outcome: str = Field(default="Yes", max_length=60)
    condition: Literal["above", "below"]
    target_price: float = Field(gt=0.0, lt=1.0)
    source: Literal["ask", "bid", "mid"] = "ask"


class WalletSaveRequest(BaseModel):
    address: str
    label: str = Field(min_length=1, max_length=48)


@router.post("/quant/ev-kelly")
async def calc_ev_kelly(payload: EvKellyRequest) -> dict[str, Any]:
    return compute_ev_kelly(**payload.model_dump())


@router.post("/quant/slippage")
async def calc_slippage(payload: SlippageRequest) -> dict[str, Any]:
    return simulate_book_fill(
        levels=[lvl.model_dump() for lvl in payload.levels],
        side=payload.side,
        amount=payload.amount,
        fee_rate=payload.fee_rate,
        fee_exponent=payload.fee_exponent,
        fees_enabled=payload.fees_enabled,
    )


@router.get("/portfolio")
async def get_portfolio(request: Request, wallet: str = Query(...)) -> dict[str, Any]:
    clean_wallet = wallet.strip()
    if not WALLET_RE.fullmatch(clean_wallet):
        raise HTTPException(status_code=400, detail="Invalid Ethereum wallet address")
    poly = request.app.state.poly
    try:
        open_pos = await poly.fetch_positions(clean_wallet)
        closed_pos = await poly.fetch_closed_positions(clean_wallet)
        activity, truncated = await poly.fetch_activity(clean_wallet)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Polymarket data fetch failed: {exc}") from exc
    return {"wallet": clean_wallet, **reconcile_portfolio(open_pos, closed_pos, activity, truncated)}


@router.get("/trades")
async def get_trades(request: Request, wallet: str = Query(...)) -> dict[str, Any]:
    data = await get_portfolio(request, wallet=wallet)
    return {
        "wallet": data["wallet"],
        "activity_truncated": data["kpis"]["activity_truncated"],
        "fees_paid_usdc": data["kpis"]["fees_paid_usdc"],
        "trades": data["recent_trades"],
    }


@router.get("/journal")
async def list_journal(request: Request) -> dict[str, Any]:
    items = await request.app.state.storage.list_journal()
    return {"entries": items}


@router.post("/journal", status_code=201)
async def create_journal(payload: JournalCreateRequest, request: Request) -> dict[str, Any]:
    return await request.app.state.storage.create_journal(payload.model_dump())


@router.delete("/journal/{entry_id}")
async def delete_journal(entry_id: str, request: Request) -> dict[str, Any]:
    removed = await request.app.state.storage.delete_journal(entry_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    return {"deleted": entry_id}


@router.get("/alerts")
async def list_alerts(request: Request) -> dict[str, Any]:
    items = await request.app.state.storage.list_alerts()
    return {"alerts": items}


@router.post("/alerts", status_code=201)
async def create_alert(payload: AlertCreateRequest, request: Request) -> dict[str, Any]:
    return await request.app.state.storage.create_alert(payload.model_dump())


@router.delete("/alerts/{alert_id}")
async def delete_alert(alert_id: str, request: Request) -> dict[str, Any]:
    removed = await request.app.state.storage.delete_alert(alert_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"deleted": alert_id}


@router.get("/wallets")
async def list_wallets(request: Request) -> dict[str, Any]:
    items = await request.app.state.storage.list_wallets()
    return {"wallets": items}


@router.post("/wallets", status_code=201)
async def save_wallet(payload: WalletSaveRequest, request: Request) -> dict[str, Any]:
    if not WALLET_RE.fullmatch(payload.address.strip()):
        raise HTTPException(status_code=400, detail="Invalid Ethereum wallet address")
    return await request.app.state.storage.save_wallet(payload.address, payload.label)


@router.delete("/wallets/{address}")
async def delete_wallet(address: str, request: Request) -> dict[str, Any]:
    removed = await request.app.state.storage.delete_wallet(address)
    if not removed:
        raise HTTPException(status_code=404, detail="Wallet not found")
    return {"deleted": address}
