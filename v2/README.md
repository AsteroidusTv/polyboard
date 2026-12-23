# Polyboard v2 — Pro Trading Terminal

Milestone 1 of **Option B (Pro Trading Terminal SPA)** lives cleanly inside `v2/` on branch `v2`, keeping v1 (`main`, port `4312`) untouched.

## Architecture

- **`v2/backend/`** — FastAPI (async) + pooled `httpx.AsyncClient` + single-flight TTL cache + on-demand Polymarket CLOB WebSocket hub (`wss://ws-subscriptions-clob.polymarket.com/ws/market`).
  - Always-on 0 ms **Deterministic Risk Cards + Resolution Rule-Trap Linter** (full trailing text preserved — never truncates appended UMA clarifications).
  - Optional pluggable LLM caveats (`openai` / `anthropic` / `gemini`) with global SHA-256 `(title + rules + source)` caching and strict isolation from private wallet holdings.
  - Hardened quant engine (`simulate_book_fill`, `compute_ev_kelly`, `compute_implied_apr`, `compute_negrisk_summary`, `wilson_ci`, true climatology `brier_skill_score`).
  - TimescaleDB + Redis in production (`docker-compose.yml`), automatic **SQLite WAL + in-memory cache fallback** for zero-Docker local dev and tests.
- **`v2/frontend/`** — React 19 + TypeScript + Vite SPA featuring:
  - Persistent dark trading-terminal shell with **`Cmd+K` / `Ctrl+K`** command palette and multi-wallet switcher (`?wallet=` synced).
  - **Screener** (`@tanstack/react-table`): live Bid/Ask, Spread (bps), Liquidity, 24h Vol, Vol/Liq, Implied Carry APR, NegRisk `Σ Yes%`, and named presets.
  - **Unified Market Dossier (`/m/:slug`)**: TradingView `lightweight-charts`, live WebSocket L2 top-10 depth ladder + VWAP slippage simulator, deterministic rules linter + UMA clarifications, unfiltered NegRisk sibling strip, and pinned right-rail combining Fair-Value / EV / Fractional Kelly sizing with hardened Maker/Taker order-ticket guards.
  - **Portfolio (`/portfolio`)**: Total Equity KPI strip with partial subtotal coverage, Correlated Event Exposure, Scenario Simulator sliders, and virtualized (`@tanstack/react-virtual`) fee-netted Trade History + CSV export.
  - **Journal & Alerts (`/journal`)**: Structured Thesis Journal (fair prob, edge, invalidation rule, Brier score) and conditional price alerts.

## Local Development (No Docker Required)

### Backend
```sh
python3.12 -m venv v2/backend/.venv
v2/backend/.venv/bin/pip install -e "v2/backend[dev]"
v2/backend/.venv/bin/uvicorn app.main:app --app-dir v2/backend --reload --port 8400
```

### Frontend
```sh
cd v2/frontend
npm install
npm run dev
```
Open `http://localhost:5173`. Vite proxies `/api` and `/ws` to `http://127.0.0.1:8400`.

## Running Tests
```sh
v2/backend/.venv/bin/pytest -v v2/backend/tests
cd v2/frontend && npx tsc --noEmit && npm test -- --run && npm run build
```

## Production Side-by-Side Deployment (`serv.theserver.life`)
```sh
cd v2
cp .env.example .env  # set POSTGRES_PASSWORD and optional LLM_* keys
docker compose up -d --build
```
The Nginx web container binds to `127.0.0.1:4320`, running cleanly side-by-side with v1 (`127.0.0.1:4312`).
