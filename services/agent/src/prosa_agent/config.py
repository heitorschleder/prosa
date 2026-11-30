"""Runtime settings, read from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass

PROVIDERS = ("ollama", "claude")


@dataclass(frozen=True)
class Settings:
    database_url: str
    provider: str = "ollama"
    ollama_url: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:7b"
    claude_model: str = "claude-opus-5-5"
    chat_timeout_s: float = 120.0
    knowledge_url: str = "http://localhost:8610"
    vintem_url: str = "http://localhost:8411"
    # Balaio's merchant key in the Vintém sandbox: Prosa supports Balaio, so it sees Balaio's payments.
    vintem_api_key: str = "vk_test_SamplePadariaCentralSandbox00001"
    balaio_orders_url: str = "http://localhost:8421"
    balaio_shipping_url: str = "http://localhost:8422"
    operator_token: str = "sandbox-operator-token"
    refund_limit_minor: int = 50_000
    action_ttl_s: int = 600
    max_tool_rounds: int = 6
    http_timeout_s: float = 10.0
    db_pool_timeout_s: float = 5.0
    # Answers from the assistant per widget conversation; after that the buyer can only ask for a person.
    widget_max_bot_turns: int = 20
    # Built widget and console (apps/web/dist). Unset: the API serves no static files.
    static_dir: str | None = None

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ
        database_url = env.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL is not set (e.g. postgresql://prosa:prosa@localhost:5610/prosa)")
        provider = env.get("ASSIST_PROVIDER", cls.provider).strip().lower()
        if provider not in PROVIDERS:
            raise RuntimeError(f"ASSIST_PROVIDER must be one of {', '.join(PROVIDERS)}; got {provider!r}")
        return cls(
            database_url=database_url,
            provider=provider,
            ollama_url=env.get("OLLAMA_URL", cls.ollama_url),
            chat_model=env.get("CHAT_MODEL", cls.chat_model),
            claude_model=env.get("CLAUDE_MODEL", cls.claude_model),
            chat_timeout_s=float(env.get("CHAT_TIMEOUT_S", cls.chat_timeout_s)),
            knowledge_url=env.get("KNOWLEDGE_URL", cls.knowledge_url),
            vintem_url=env.get("VINTEM_URL", cls.vintem_url),
            vintem_api_key=env.get("VINTEM_API_KEY", cls.vintem_api_key),
            balaio_orders_url=env.get("BALAIO_ORDERS_URL", cls.balaio_orders_url),
            balaio_shipping_url=env.get("BALAIO_SHIPPING_URL", cls.balaio_shipping_url),
            operator_token=env.get("OPERATOR_TOKEN", cls.operator_token),
            refund_limit_minor=int(env.get("REFUND_LIMIT_MINOR", cls.refund_limit_minor)),
            action_ttl_s=int(env.get("ACTION_TTL_S", cls.action_ttl_s)),
            max_tool_rounds=int(env.get("MAX_TOOL_ROUNDS", cls.max_tool_rounds)),
            http_timeout_s=float(env.get("HTTP_TIMEOUT_S", cls.http_timeout_s)),
            db_pool_timeout_s=float(env.get("DB_POOL_TIMEOUT_S", cls.db_pool_timeout_s)),
            widget_max_bot_turns=int(env.get("WIDGET_MAX_BOT_TURNS", cls.widget_max_bot_turns)),
            static_dir=env.get("STATIC_DIR") or None,
        )
