-- Polyboard v2 TimescaleDB / PostgreSQL schema

CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS events (
    slug            TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    category        TEXT,
    neg_risk        BOOLEAN NOT NULL DEFAULT FALSE,
    active          BOOLEAN NOT NULL DEFAULT TRUE,
    closed          BOOLEAN NOT NULL DEFAULT FALSE,
    end_date        TIMESTAMPTZ,
    liquidity       DOUBLE PRECISION NOT NULL DEFAULT 0,
    volume_24h      DOUBLE PRECISION NOT NULL DEFAULT 0,
    sum_yes_mid     DOUBLE PRECISION,
    sum_yes_ask     DOUBLE PRECISION,
    overround_bps   DOUBLE PRECISION,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS markets (
    slug                TEXT PRIMARY KEY,
    event_slug          TEXT REFERENCES events(slug) ON DELETE CASCADE,
    condition_id        TEXT,
    question            TEXT NOT NULL,
    group_item_title    TEXT,
    yes_token_id        TEXT,
    no_token_id         TEXT,
    best_bid            DOUBLE PRECISION,
    best_ask            DOUBLE PRECISION,
    mid_price           DOUBLE PRECISION,
    spread_bps          DOUBLE PRECISION,
    liquidity           DOUBLE PRECISION NOT NULL DEFAULT 0,
    volume_24h          DOUBLE PRECISION NOT NULL DEFAULT 0,
    end_date            TIMESTAMPTZ,
    neg_risk            BOOLEAN NOT NULL DEFAULT FALSE,
    fees_enabled        BOOLEAN,
    fee_rate            DOUBLE PRECISION,
    fee_exponent        DOUBLE PRECISION,
    rule_risk_level     TEXT,
    active              BOOLEAN NOT NULL DEFAULT TRUE,
    closed              BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_markets_event_slug ON markets(event_slug);
CREATE INDEX IF NOT EXISTS idx_markets_liquidity ON markets(liquidity DESC);
CREATE INDEX IF NOT EXISTS idx_markets_volume_24h ON markets(volume_24h DESC);

CREATE TABLE IF NOT EXISTS price_ticks (
    ts          TIMESTAMPTZ NOT NULL,
    token_id    TEXT NOT NULL,
    best_bid    DOUBLE PRECISION,
    best_ask    DOUBLE PRECISION,
    mid_price   DOUBLE PRECISION,
    volume_24h  DOUBLE PRECISION
);

SELECT create_hypertable('price_ticks', 'ts', if_not_exists => TRUE);
CREATE INDEX IF NOT EXISTS idx_price_ticks_token_ts ON price_ticks(token_id, ts DESC);

CREATE TABLE IF NOT EXISTS wallet_fills (
    id              TEXT PRIMARY KEY,
    wallet          TEXT NOT NULL,
    token_id        TEXT NOT NULL,
    condition_id    TEXT,
    slug            TEXT,
    side            TEXT NOT NULL,
    outcome         TEXT,
    price           DOUBLE PRECISION NOT NULL,
    size            DOUBLE PRECISION NOT NULL,
    usdc_size       DOUBLE PRECISION NOT NULL,
    fee_usdc        DOUBLE PRECISION,
    tx_hash         TEXT,
    ts              TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wallet_fills_wallet_ts ON wallet_fills(wallet, ts DESC);

CREATE TABLE IF NOT EXISTS thesis_journal (
    id                  TEXT PRIMARY KEY,
    market_slug         TEXT NOT NULL,
    market_question     TEXT NOT NULL,
    outcome             TEXT NOT NULL,
    fair_prob           DOUBLE PRECISION NOT NULL,
    market_price        DOUBLE PRECISION NOT NULL,
    edge_pp             DOUBLE PRECISION NOT NULL,
    stake_usdc          DOUBLE PRECISION,
    invalidation_rule   TEXT,
    notes               TEXT,
    resolved_outcome    DOUBLE PRECISION,
    brier_score         DOUBLE PRECISION,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS alerts (
    id              TEXT PRIMARY KEY,
    market_slug     TEXT NOT NULL,
    market_question TEXT NOT NULL,
    token_id        TEXT,
    outcome         TEXT NOT NULL,
    condition       TEXT NOT NULL,
    target_price    DOUBLE PRECISION NOT NULL,
    source          TEXT NOT NULL DEFAULT 'ask',
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rule_caveat_cache (
    rules_hash  TEXT PRIMARY KEY,
    provider    TEXT NOT NULL,
    model       TEXT NOT NULL,
    caveats     JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS smart_wallets (
    wallet          TEXT PRIMARY KEY,
    label           TEXT,
    category        TEXT,
    stake_roi       DOUBLE PRECISION,
    brier_skill     DOUBLE PRECISION,
    clv_bps         DOUBLE PRECISION,
    sample_markets  INTEGER NOT NULL DEFAULT 0,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
