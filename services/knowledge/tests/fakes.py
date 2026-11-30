"""Test doubles shared by the test modules."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence

from prosa_knowledge.db import EMBEDDING_DIM
from prosa_knowledge.embeddings import EmbeddingUnavailable


class HashingEmbedder:
    """Deterministic bag-of-words vectors: texts sharing words point the same way."""

    def __init__(self, model: str = "hashing-test", fail_from_call: int | None = None) -> None:
        self.model = model
        self.calls = 0
        self._fail_from_call = fail_from_call

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        if self._fail_from_call is not None and self.calls >= self._fail_from_call:
            raise EmbeddingUnavailable("embedding service down (test)")
        return [_vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        if self._fail_from_call is not None and self.calls >= self._fail_from_call:
            raise EmbeddingUnavailable("embedding service down (test)")
        return _vector(text)


def _vector(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        bucket = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=4).digest(), "big")
        vec[bucket % EMBEDDING_DIM] += 1.0
    if not any(vec):
        vec[0] = 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec]
