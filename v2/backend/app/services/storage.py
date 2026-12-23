"""Unified persistence layer: PostgreSQL (prod) with automatic SQLite WAL fallback (local dev & tests)."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator
from uuid import uuid4


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqliteStorage:
    """Thread-safe SQLite WAL repository that always closes connections cleanly (zero ResourceWarning leaks)."""

    backend_name = "sqlite"

    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS thesis_journal (
                    id TEXT PRIMARY KEY,
                    market_slug TEXT NOT NULL,
                    market_question TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    fair_prob REAL NOT NULL,
                    market_price REAL NOT NULL,
                    edge_pp REAL NOT NULL,
                    stake_usdc REAL,
                    invalidation_rule TEXT,
                    notes TEXT,
                    resolved_outcome REAL,
                    brier_score REAL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    market_slug TEXT NOT NULL,
                    market_question TEXT NOT NULL,
                    token_id TEXT,
                    outcome TEXT NOT NULL,
                    condition TEXT NOT NULL,
                    target_price REAL NOT NULL,
                    source TEXT NOT NULL DEFAULT 'ask',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rule_caveat_cache (
                    rules_hash TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    caveats_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS saved_wallets (
                    address TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def list_journal(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM thesis_journal ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    async def create_journal(self, item: dict[str, Any]) -> dict[str, Any]:
        entry_id = uuid4().hex[:12]
        created_at = _utc_iso()
        fair = float(item["fair_prob"])
        mkt = float(item["market_price"])
        edge_pp = round((fair - mkt) * 100.0, 2)
        resolved = item.get("resolved_outcome")
        brier = round((fair - float(resolved)) ** 2, 4) if resolved is not None else None
        record = {
            "id": entry_id,
            "market_slug": str(item["market_slug"]),
            "market_question": str(item["market_question"]),
            "outcome": str(item.get("outcome") or "Yes"),
            "fair_prob": fair,
            "market_price": mkt,
            "edge_pp": edge_pp,
            "stake_usdc": float(item["stake_usdc"]) if item.get("stake_usdc") is not None else None,
            "invalidation_rule": str(item.get("invalidation_rule") or ""),
            "notes": str(item.get("notes") or ""),
            "resolved_outcome": float(resolved) if resolved is not None else None,
            "brier_score": brier,
            "created_at": created_at,
        }
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO thesis_journal
                (id, market_slug, market_question, outcome, fair_prob, market_price, edge_pp,
                 stake_usdc, invalidation_rule, notes, resolved_outcome, brier_score, created_at)
                VALUES (:id, :market_slug, :market_question, :outcome, :fair_prob, :market_price, :edge_pp,
                        :stake_usdc, :invalidation_rule, :notes, :resolved_outcome, :brier_score, :created_at)
                """,
                record,
            )
        return record

    async def delete_journal(self, entry_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM thesis_journal WHERE id = ?", (entry_id,))
            return cur.rowcount > 0

    async def list_alerts(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM alerts ORDER BY created_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["enabled"] = bool(d["enabled"])
                out.append(d)
            return out

    async def create_alert(self, item: dict[str, Any]) -> dict[str, Any]:
        record = {
            "id": uuid4().hex[:12],
            "market_slug": str(item["market_slug"]),
            "market_question": str(item["market_question"]),
            "token_id": str(item.get("token_id") or ""),
            "outcome": str(item.get("outcome") or "Yes"),
            "condition": str(item["condition"]),
            "target_price": float(item["target_price"]),
            "source": str(item.get("source") or "ask"),
            "enabled": True,
            "created_at": _utc_iso(),
        }
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO alerts
                (id, market_slug, market_question, token_id, outcome, condition, target_price, source, enabled, created_at)
                VALUES (:id, :market_slug, :market_question, :token_id, :outcome, :condition, :target_price, :source, 1, :created_at)
                """,
                record,
            )
        return record

    async def delete_alert(self, alert_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM alerts WHERE id = ?", (alert_id,))
            return cur.rowcount > 0

    async def get_rule_caveat(self, rules_hash: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT provider, model, caveats_json, created_at FROM rule_caveat_cache WHERE rules_hash = ?",
                (rules_hash,),
            ).fetchone()
            if not row:
                return None
            return {
                "provider": row["provider"],
                "model": row["model"],
                "caveats": json.loads(row["caveats_json"]),
                "created_at": row["created_at"],
            }

    async def save_rule_caveat(self, rules_hash: str, provider: str, model: str, caveats: list[dict[str, str]]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO rule_caveat_cache (rules_hash, provider, model, caveats_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rules_hash, provider, model, json.dumps(caveats), _utc_iso()),
            )

    async def list_wallets(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM saved_wallets ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    async def save_wallet(self, address: str, label: str) -> dict[str, Any]:
        record = {"address": address.strip(), "label": label.strip()[:48], "created_at": _utc_iso()}
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO saved_wallets (address, label, created_at)
                VALUES (:address, :label, :created_at)
                """,
                record,
            )
        return record

    async def delete_wallet(self, address: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM saved_wallets WHERE lower(address) = lower(?)", (address.strip(),))
            return cur.rowcount > 0


class PostgresStorage:
    """Async PostgreSQL/TimescaleDB repository used in Docker Compose production."""

    backend_name = "postgres"

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._conn_mod: Any = None

    async def start(self) -> None:
        import psycopg  # lazy import so SQLite dev needs zero running Postgres
        self._conn_mod = psycopg

    async def close(self) -> None:
        return None

    async def _connect(self) -> Any:
        if self._conn_mod is None:
            import psycopg
            self._conn_mod = psycopg
        return await self._conn_mod.AsyncConnection.connect(self.database_url, autocommit=True)

    async def list_journal(self) -> list[dict[str, Any]]:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, market_slug, market_question, outcome, fair_prob, market_price, edge_pp, "
                    "stake_usdc, invalidation_rule, notes, resolved_outcome, brier_score, created_at "
                    "FROM thesis_journal ORDER BY created_at DESC"
                )
                cols = [d[0] for d in cur.description]
                rows = await cur.fetchall()
                return [
                    {c: (v.isoformat() if hasattr(v, "isoformat") else v) for c, v in zip(cols, r)}
                    for r in rows
                ]

    async def create_journal(self, item: dict[str, Any]) -> dict[str, Any]:
        entry_id = uuid4().hex[:12]
        fair = float(item["fair_prob"])
        mkt = float(item["market_price"])
        edge_pp = round((fair - mkt) * 100.0, 2)
        resolved = item.get("resolved_outcome")
        brier = round((fair - float(resolved)) ** 2, 4) if resolved is not None else None
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO thesis_journal
                    (id, market_slug, market_question, outcome, fair_prob, market_price, edge_pp,
                     stake_usdc, invalidation_rule, notes, resolved_outcome, brier_score)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING created_at
                    """,
                    (
                        entry_id,
                        item["market_slug"],
                        item["market_question"],
                        item.get("outcome") or "Yes",
                        fair,
                        mkt,
                        edge_pp,
                        float(item["stake_usdc"]) if item.get("stake_usdc") is not None else None,
                        item.get("invalidation_rule") or "",
                        item.get("notes") or "",
                        float(resolved) if resolved is not None else None,
                        brier,
                    ),
                )
                created_at = (await cur.fetchone())[0].isoformat()
        return {
            "id": entry_id,
            "market_slug": item["market_slug"],
            "market_question": item["market_question"],
            "outcome": item.get("outcome") or "Yes",
            "fair_prob": fair,
            "market_price": mkt,
            "edge_pp": edge_pp,
            "stake_usdc": float(item["stake_usdc"]) if item.get("stake_usdc") is not None else None,
            "invalidation_rule": item.get("invalidation_rule") or "",
            "notes": item.get("notes") or "",
            "resolved_outcome": float(resolved) if resolved is not None else None,
            "brier_score": brier,
            "created_at": created_at,
        }

    async def delete_journal(self, entry_id: str) -> bool:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM thesis_journal WHERE id = %s", (entry_id,))
                return cur.rowcount > 0

    async def list_alerts(self) -> list[dict[str, Any]]:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, market_slug, market_question, token_id, outcome, condition, target_price, source, enabled, created_at "
                    "FROM alerts ORDER BY created_at DESC"
                )
                cols = [d[0] for d in cur.description]
                rows = await cur.fetchall()
                return [
                    {c: (v.isoformat() if hasattr(v, "isoformat") else v) for c, v in zip(cols, r)}
                    for r in rows
                ]

    async def create_alert(self, item: dict[str, Any]) -> dict[str, Any]:
        alert_id = uuid4().hex[:12]
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO alerts (id, market_slug, market_question, token_id, outcome, condition, target_price, source, enabled)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                    RETURNING created_at
                    """,
                    (
                        alert_id,
                        item["market_slug"],
                        item["market_question"],
                        item.get("token_id") or "",
                        item.get("outcome") or "Yes",
                        item["condition"],
                        float(item["target_price"]),
                        item.get("source") or "ask",
                    ),
                )
                created_at = (await cur.fetchone())[0].isoformat()
        return {
            "id": alert_id,
            "market_slug": item["market_slug"],
            "market_question": item["market_question"],
            "token_id": item.get("token_id") or "",
            "outcome": item.get("outcome") or "Yes",
            "condition": item["condition"],
            "target_price": float(item["target_price"]),
            "source": item.get("source") or "ask",
            "enabled": True,
            "created_at": created_at,
        }

    async def delete_alert(self, alert_id: str) -> bool:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM alerts WHERE id = %s", (alert_id,))
                return cur.rowcount > 0

    async def get_rule_caveat(self, rules_hash: str) -> dict[str, Any] | None:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT provider, model, caveats, created_at FROM rule_caveat_cache WHERE rules_hash = %s",
                    (rules_hash,),
                )
                row = await cur.fetchone()
                if not row:
                    return None
                return {
                    "provider": row[0],
                    "model": row[1],
                    "caveats": row[2],
                    "created_at": row[3].isoformat(),
                }

    async def save_rule_caveat(self, rules_hash: str, provider: str, model: str, caveats: list[dict[str, str]]) -> None:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO rule_caveat_cache (rules_hash, provider, model, caveats)
                    VALUES (%s, %s, %s, %s::jsonb)
                    ON CONFLICT (rules_hash) DO UPDATE
                    SET provider = EXCLUDED.provider, model = EXCLUDED.model, caveats = EXCLUDED.caveats, created_at = NOW()
                    """,
                    (rules_hash, provider, model, json.dumps(caveats)),
                )

    async def list_wallets(self) -> list[dict[str, Any]]:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT wallet, label, updated_at FROM smart_wallets ORDER BY updated_at DESC")
                rows = await cur.fetchall()
                return [{"address": r[0], "label": r[1] or r[0][:8], "created_at": r[2].isoformat()} for r in rows]

    async def save_wallet(self, address: str, label: str) -> dict[str, Any]:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO smart_wallets (wallet, label) VALUES (%s, %s)
                    ON CONFLICT (wallet) DO UPDATE SET label = EXCLUDED.label, updated_at = NOW()
                    RETURNING updated_at
                    """,
                    (address.strip(), label.strip()[:48]),
                )
                ts = (await cur.fetchone())[0].isoformat()
        return {"address": address.strip(), "label": label.strip()[:48], "created_at": ts}

    async def delete_wallet(self, address: str) -> bool:
        async with await self._connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM smart_wallets WHERE lower(wallet) = lower(%s)", (address.strip(),))
                return cur.rowcount > 0


def build_storage(database_url: str, sqlite_path: str) -> SqliteStorage | PostgresStorage:
    if database_url.strip():
        return PostgresStorage(database_url.strip())
    return SqliteStorage(sqlite_path)
