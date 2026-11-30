"""Text embeddings through Ollama's /api/embed endpoint."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import httpx

from prosa_knowledge.db import EMBEDDING_DIM


class EmbeddingUnavailable(Exception):
    """The embedding service could not produce vectors (down, slow, model missing, wrong size)."""


class Embedder(Protocol):
    model: str

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    """Embeds with a local Ollama model.

    nomic-embed-text was trained with task prefixes, so documents and queries get
    ``search_document:`` and ``search_query:`` respectively; other models get the raw text.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float,
        batch_size: int = 32,
        client: httpx.Client | None = None,
    ) -> None:
        self.model = model
        self._base_url = base_url.rstrip("/")
        self._batch_size = batch_size
        self._client = client or httpx.Client(base_url=self._base_url, timeout=timeout_s)
        prefixed = model.startswith("nomic-embed")
        self._doc_prefix = "search_document: " if prefixed else ""
        self._query_prefix = "search_query: " if prefixed else ""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors.extend(self._embed([self._doc_prefix + t for t in batch]))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._query_prefix + text])[0]

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        where = f"Ollama at {self._base_url} (model {self.model})"
        try:
            response = self._client.post("/api/embed", json={"model": self.model, "input": inputs})
        except httpx.TimeoutException as e:
            raise EmbeddingUnavailable(f"{where} timed out: {e}") from e
        except httpx.HTTPError as e:
            raise EmbeddingUnavailable(f"{where} is unreachable: {e}") from e
        if response.status_code == 404:
            raise EmbeddingUnavailable(f"{where}: model not pulled, run `ollama pull {self.model}`")
        if response.is_error:
            raise EmbeddingUnavailable(f"{where} answered {response.status_code}: {response.text[:200]}")
        vectors: list[list[float]] = response.json()["embeddings"]
        if len(vectors) != len(inputs):
            raise EmbeddingUnavailable(f"{where} returned {len(vectors)} vectors for {len(inputs)} inputs")
        for vector in vectors:
            if len(vector) != EMBEDDING_DIM:
                raise EmbeddingUnavailable(
                    f"{where} returned {len(vector)}-dimension vectors; the index expects {EMBEDDING_DIM}"
                )
        return vectors
