from prosa_agent.grounding import drop_unsearched_citations, has_id, searched_paths, sources_line

WEBHOOKS = "vintem/adr/0007-webhooks.md"


def test_has_id_finds_a_uuid() -> None:
    assert has_id("Status of payment 7d1e5c2a-0b4f-4e8a-9c3d-2f6a1b8e4c01?")
    assert has_id("PEDIDO E1C6F3B8-4A9D-4E7C-A2F5-7B0D8E6C9A17")


def test_has_id_is_false_for_a_question() -> None:
    assert not has_id("How does Vintém retry webhooks that fail?")
    assert not has_id("Refund R$ 30,00 on the buyer's last payment.")


def test_searched_paths_keeps_rank_order_and_drops_repeats() -> None:
    results = [
        {"passages": [{"path": WEBHOOKS}, {"path": "vintem/README.md"}, {"path": WEBHOOKS}]},
        {"passages": [{"path": "balaio/README.md"}]},
    ]
    assert searched_paths(results) == [WEBHOOKS, "vintem/README.md", "balaio/README.md"]


def test_searched_paths_ignores_results_without_passages() -> None:
    assert searched_paths([{"error": "knowledge is unavailable"}, {"passages": []}]) == []


def test_sources_line_lists_what_was_searched() -> None:
    assert sources_line("Retried with backoff.", [WEBHOOKS, "vintem/README.md"]) == (
        f"Documents searched: [{WEBHOOKS}], [vintem/README.md]"
    )


def test_sources_line_is_none_when_the_reply_cites_a_searched_document() -> None:
    assert sources_line(f"Retried with backoff [{WEBHOOKS}].", [WEBHOOKS]) is None
    assert sources_line(f"See {WEBHOOKS} for the schedule.", ["vintem/README.md", WEBHOOKS]) is None


def test_sources_line_is_none_without_paths() -> None:
    assert sources_line("Hello.", []) is None


def test_sources_line_stops_at_three_documents() -> None:
    paths = ["a/1.md", "a/2.md", "a/3.md", "a/4.md"]
    assert sources_line("x", paths) == "Documents searched: [a/1.md], [a/2.md], [a/3.md]"


def test_drop_unsearched_citations_removes_documents_no_search_returned() -> None:
    reply = "R$ 100,00 can still be refunded. [vintem/api/refund.md]"
    assert drop_unsearched_citations(reply, []) == "R$ 100,00 can still be refunded."


def test_drop_unsearched_citations_keeps_searched_documents() -> None:
    reply = f"Backoff [{WEBHOOKS}], see also [vintem/made-up.md]."
    assert drop_unsearched_citations(reply, [WEBHOOKS]) == f"Backoff [{WEBHOOKS}], see also."


def test_drop_unsearched_citations_leaves_other_brackets_alone() -> None:
    reply = "Status [CAPTURED] and [link](http://x)."
    assert drop_unsearched_citations(reply, []) == reply


def test_drop_unsearched_citations_catches_any_bracketed_markdown_path() -> None:
    reply = "Not refunded yet.\n\n[track_order/vintem/adr/0003-payment-status.md]"
    assert drop_unsearched_citations(reply, []) == "Not refunded yet."


def test_drop_unsearched_citations_covers_the_openapi_document() -> None:
    # The corpus holds one JSON document (Vintém's OpenAPI); an invented one is dropped too.
    api = "vintem/openapi/payments.json"
    reply = f"Use POST /payments/{{id}}/void [{api}] [vintem/openapi/refunds.json]."
    assert drop_unsearched_citations(reply, [api]) == f"Use POST /payments/{{id}}/void [{api}]."
