import httpx
import pytest
from fakes import FakeBalaio, FakeKnowledge, FakeVintem, payment

from prosa_agent.clients import (
    BalaioClient,
    DownstreamError,
    DownstreamUnavailable,
    KnowledgeClient,
    NotFound,
    VintemClient,
)


def vintem_client(fake: FakeVintem) -> VintemClient:
    return VintemClient("http://vintem", fake.api_key, 5, transport=fake.transport())


def test_refund_sends_key_and_idempotency_key() -> None:
    fake = FakeVintem()
    p = fake.add(payment(amount=12_000))
    result = vintem_client(fake).refund(p["id"], 2_500, "prosa-action-1")
    assert result["refundedMinor"] == 2_500
    assert fake.refund_requests == [(p["id"], 2_500, "prosa-action-1")]


def test_problem_code_is_read_from_type() -> None:
    fake = FakeVintem()
    p = fake.add(payment(amount=1_000))
    with pytest.raises(DownstreamError) as caught:
        vintem_client(fake).refund(p["id"], 5_000, "k")
    assert caught.value.status == 422
    assert caught.value.code == "amount-exceeds-available"
    assert "available 1000" in caught.value.detail


def test_not_found() -> None:
    with pytest.raises(NotFound):
        vintem_client(FakeVintem()).get_payment("00000000-0000-4000-a000-0000000000ff")


def test_connection_failure_and_5xx_are_unavailable() -> None:
    fake = FakeVintem()
    p = fake.add(payment())
    fake.unavailable = True
    with pytest.raises(DownstreamUnavailable, match="Vintém"):
        vintem_client(fake).get_payment(p["id"])
    fake.unavailable = False
    fake.unavailable_after_refund = 1
    with pytest.raises(DownstreamUnavailable):
        vintem_client(fake).refund(p["id"], 100, "k")


def test_list_payments_pages() -> None:
    fake = FakeVintem()
    ids = [fake.add(payment())["id"] for _ in range(3)]
    client = vintem_client(fake)
    first = client.list_payments(limit=2)
    assert [p["id"] for p in first["data"]] == ids[::-1][:2]
    assert first["hasMore"] is True
    second = client.list_payments(limit=2, starting_after=first["data"][-1]["id"])
    assert [p["id"] for p in second["data"]] == [ids[0]]


def test_balaio_order_shipments_and_tracking() -> None:
    fake = FakeBalaio()
    fake.orders["o1"] = {"id": "o1", "status": "CONFIRMED"}
    fake.shipments["o1"] = [{"trackingCode": "BL1", "sellerName": "Casa", "status": "IN_TRANSIT"}]
    fake.tracking["BL1"] = {"trackingCode": "BL1", "status": "IN_TRANSIT"}
    client = BalaioClient("http://orders", "http://shipping", 5, transport=fake.transport())
    assert client.get_order("o1")["status"] == "CONFIRMED"
    assert client.order_shipments("o1")[0]["trackingCode"] == "BL1"
    assert client.tracking("BL1")["status"] == "IN_TRANSIT"
    with pytest.raises(NotFound):
        client.get_order("missing")


def test_knowledge_search_passes_parameters_and_maps_503() -> None:
    fake = FakeKnowledge(hits=[{"path": "README.md"}])
    client = KnowledgeClient("http://knowledge", 5, transport=fake.transport())
    assert client.search("webhooks", k=3, source="vintem") == [{"path": "README.md"}]
    assert fake.queries == [{"q": "webhooks", "k": "3", "source": "vintem"}]
    fake.unavailable = True
    with pytest.raises(DownstreamUnavailable, match="Ollama is down"):
        client.search("webhooks", k=3)


def test_timeout_is_unavailable() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = KnowledgeClient("http://knowledge", 5, transport=httpx.MockTransport(slow))
    with pytest.raises(DownstreamUnavailable, match="timed out"):
        client.search("x", k=1)
