"""Runtime settings, read from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_url: str = "http://localhost:11434"
    embed_model: str = "nomic-embed-text"
    embed_timeout_s: float = 30.0
    corpus_dir: Path = Path("../../corpus")
    db_pool_timeout_s: float = 5.0

    @classmethod
    def from_env(cls) -> Settings:
        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL is not set (e.g. postgresql://prosa:prosa@localhost:5610/prosa)")
        return cls(
            database_url=database_url,
            ollama_url=os.environ.get("OLLAMA_URL", cls.ollama_url),
            embed_model=os.environ.get("EMBED_MODEL", cls.embed_model),
            embed_timeout_s=float(os.environ.get("EMBED_TIMEOUT_S", cls.embed_timeout_s)),
            corpus_dir=Path(os.environ.get("CORPUS_DIR", str(cls.corpus_dir))).resolve(),
            db_pool_timeout_s=float(os.environ.get("DB_POOL_TIMEOUT_S", cls.db_pool_timeout_s)),
        )
