"""Configuration and live capability reporting for Polyboard v2."""
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = ""
    redis_url: str = ""
    sqlite_path: str = "data/polyboard_v2.sqlite3"

    llm_provider: Literal["", "openai", "anthropic", "gemini"] = ""
    llm_api_key: str = ""
    llm_model: str = ""

    cors_origins: str = "http://127.0.0.1:4320,http://localhost:5173,http://127.0.0.1:5173"
    api_timeout_seconds: float = 12.0
    max_response_bytes: int = 25_000_000
    indexer_interval_seconds: int = 30

    gamma_base_url: str = "https://gamma-api.polymarket.com"
    clob_base_url: str = "https://clob.polymarket.com"
    data_base_url: str = "https://data-api.polymarket.com"
    clob_ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_provider and self.llm_api_key)

    def capabilities(self, ws_active: bool = True, storage_backend: str = "sqlite") -> dict:
        return {
            "version": "2.0.0-m1",
            "storage_backend": storage_backend,
            "redis_enabled": bool(self.redis_url),
            "ws_streaming": ws_active,
            "rules_linter": True,
            "deterministic_risk_cards": True,
            "llm_caveats_enabled": self.llm_enabled,
            "llm_provider": self.llm_provider if self.llm_enabled else None,
            "llm_model": self.llm_model or default_model(self.llm_provider) if self.llm_enabled else None,
        }


def default_model(provider: str) -> str:
    if provider == "openai":
        return "gpt-4.1-mini"
    if provider == "anthropic":
        return "claude-3-5-sonnet-latest"
    if provider == "gemini":
        return "gemini-2.5-flash"
    return ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
