import json

import httpx
import pytest

from prosa_knowledge.db import EMBEDDING_DIM
from prosa_knowledge.embeddings import EmbeddingUnavailable, OllamaEmbedder


def _embedder(handler: httpx.MockTransport, model: str = "nomic-embed-text") -> OllamaEmbedder:
    client = httpx.Client(transport=handler, base_url="http://ollama:11434")
    return OllamaEmbedder("http://ollama:11434", model, timeout_s=5.0, client=client)


def _ok(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    return httpx.Response(200, json={"embeddings": [[0.1] * EMBEDDING_DIM for _ in body["input"]]})


def test_batches_and_prefixes() -> None:
    seen: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        body = json.loads(request.content)
        assert body["model"] == "nomic-embed-text"
        seen.append(body["input"])
        return _ok(request)

    vectors = _embedder(httpx.MockTransport(handler)).embed_documents([f"text {i}" for i in range(70)])
    assert len(vectors) == 70
    assert [len(batch) for batch in seen] == [32, 32, 6]
    assert all(text.startswith("search_document: ") for batch in seen for text in batch)


def test_query_prefix() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.extend(json.loads(request.content)["input"])
        return _ok(request)

    vector = _embedder(httpx.MockTransport(handler)).embed_query("refund a payment")
    assert len(vector) == EMBEDDING_DIM
    assert seen == ["search_query: refund a payment"]


def test_other_models_get_no_prefix() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.extend(json.loads(request.content)["input"])
        return _ok(request)

    _embedder(httpx.MockTransport(handler), model="mxbai-embed-large").embed_query("refund")
    assert seen == ["refund"]


def test_connect_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(EmbeddingUnavailable, match=r"http://ollama:11434.*nomic-embed-text"):
        _embedder(httpx.MockTransport(handler)).embed_query("x")


def test_timeout_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(EmbeddingUnavailable, match="timed out"):
        _embedder(httpx.MockTransport(handler)).embed_query("x")


def test_404_says_pull_model() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": 'model "nomic-embed-text" not found'})

    with pytest.raises(EmbeddingUnavailable, match="ollama pull nomic-embed-text"):
        _embedder(httpx.MockTransport(handler)).embed_query("x")


def test_server_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with pytest.raises(EmbeddingUnavailable, match="500"):
        _embedder(httpx.MockTransport(handler)).embed_documents(["x"])


def test_wrong_dimension_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[0.1] * 1024]})

    with pytest.raises(EmbeddingUnavailable, match=f"1024.*{EMBEDDING_DIM}"):
        _embedder(httpx.MockTransport(handler)).embed_query("x")


def _ollama_has_model(url: str, model: str) -> bool:
    try:
        tags = httpx.get(f"{url}/api/tags", timeout=1.0).json()
    except (httpx.HTTPError, ValueError):
        return False
    return any(m["name"].split(":")[0] == model for m in tags.get("models", []))


@pytest.mark.ollama
def test_real_ollama_ranks_related_text_closer() -> None:
    import math
    import os

    url = os.environ.get("OLLAMA_URL", "http://localhost:11434")
    if not _ollama_has_model(url, "nomic-embed-text"):
        pytest.skip(f"no Ollama with nomic-embed-text at {url}")
    embedder = OllamaEmbedder(url, "nomic-embed-text", timeout_s=60.0)
    refund, saga = embedder.embed_documents(
        ["Refunds return captured card money to the buyer.", "The order saga reserves stock first."]
    )
    query = embedder.embed_query("how do I give a customer their money back?")

    def cosine(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))

    assert cosine(query, refund) > cosine(query, saga)
