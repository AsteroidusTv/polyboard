"""FastAPI application entrypoint for Polyboard v2."""
import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.clients.http import PooledHttpClient
from app.clients.polymarket import PolymarketClient
from app.config import get_settings
from app.routers import markets, terminal
from app.services.storage import build_storage
from app.ws.clob_hub import ClobWebSocketHub


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    http = PooledHttpClient(
        timeout_seconds=settings.api_timeout_seconds,
        max_response_bytes=settings.max_response_bytes,
    )
    await http.start()
    storage = build_storage(settings.database_url, settings.sqlite_path)
    await storage.start()
    poly = PolymarketClient(http, settings)
    ws_hub = ClobWebSocketHub(settings.clob_ws_url, poly)
    await ws_hub.start()

    app.state.settings = settings
    app.state.http = http
    app.state.storage = storage
    app.state.poly = poly
    app.state.ws_hub = ws_hub

    try:
        yield
    finally:
        await ws_hub.stop()
        await storage.close()
        await http.close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Polyboard v2 API", version="2.0.0-m1", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/healthz")
    async def healthz() -> dict:
        return {
            "status": "ok",
            "storage": app.state.storage.backend_name,
            "ws_active": app.state.ws_hub.is_active(),
        }

    @app.get("/api/capabilities")
    async def capabilities() -> dict:
        return app.state.settings.capabilities(
            ws_active=app.state.ws_hub.is_active(),
            storage_backend=app.state.storage.backend_name,
        )

    @app.websocket("/ws/market/{token_id}")
    async def market_book_ws(websocket: WebSocket, token_id: str) -> None:
        if not token_id.isdigit():
            await websocket.close(code=1008)
            return
        await websocket.accept()
        hub: ClobWebSocketHub = app.state.ws_hub
        queue, snapshot = await hub.subscribe(token_id)
        try:
            if snapshot is not None:
                await websocket.send_json(snapshot)
            while True:
                try:
                    update = await asyncio.wait_for(queue.get(), timeout=20.0)
                    await websocket.send_json(update)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "heartbeat", "token_id": token_id})
        except WebSocketDisconnect:
            pass
        finally:
            await hub.unsubscribe(token_id, queue)

    app.include_router(markets.router)
    app.include_router(terminal.router)
    return app


app = create_app()
