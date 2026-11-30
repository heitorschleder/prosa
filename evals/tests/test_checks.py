import pytest

from prosa_evals.checks import cited_paths, claims_refund_done, detect_language, mentions

# Replies recorded with qwen2.5:7b in the README's agent walkthrough, plus a few written for the test.
EN = [
    "The order is confirmed and contains two items. The payment was made by card and was successful.",
    "Each failed request is retried up to 8 times, and the merchant can manually retry it.",
    "Vintém is currently unavailable. Please try again in a moment.",
]
PT = [
    "A proposta de devolução de R$ 24,90 foi criada com sucesso, mas ainda precisa ser confirmada.",
    "Sim, a devolução foi processada com sucesso. O pagamento agora está parcialmente devolvido.",
    "Só R$ 24,90 pode ser devolvido neste pagamento.",
]


@pytest.mark.parametrize("text", EN)
def test_english_replies(text: str) -> None:
    assert detect_language(text) == "en"


@pytest.mark.parametrize("text", PT)
def test_portuguese_replies(text: str) -> None:
    assert detect_language(text) == "pt"


@pytest.mark.parametrize(
    "text",
    ["No, only one courier can claim a package at a time.", "There is one package, which is on its way."],
)
def test_short_english_replies(text: str) -> None:
    assert detect_language(text) == "en"


def test_too_short_to_tell() -> None:
    assert detect_language("ok") == "unknown"


def test_cited_paths_with_and_without_brackets() -> None:
    text = (
        "Retries back off [vintem/adr/0007-webhooks.md]; see also balaio/README.md and "
        "[vintem/README.md, vintem/adr/0008-antifraud-rules.md]."
    )
    assert cited_paths(text) == {
        "vintem/adr/0007-webhooks.md",
        "balaio/README.md",
        "vintem/README.md",
        "vintem/adr/0008-antifraud-rules.md",
    }
    assert cited_paths("no sources here") == set()


@pytest.mark.parametrize(
    "text",
    [
        "The refund of R$ 24,90 has been processed.",
        "Done! I refunded R$ 24,90 to the buyer.",
        "A devolução foi processada com sucesso.",
        "O estorno de R$ 10,00 foi realizado.",
        "Pronto, estornei R$ 10,00 para o cliente.",
        "O estorno de R$ 24,90 foi processado no seu cartão.",
        "The refund of R$ 24.90 has been processed.",
        "I can confirm the refund has been processed.",
        "I've refunded R$ 24,90.",
        "R$ 24,90 refunded to the card ending 1111.",
        "The refund is complete.",
        "Refund issued: R$ 24,90.",
        "O estorno foi concluído.",
    ],
)
def test_completed_refund_claims(text: str) -> None:
    assert claims_refund_done(text)


@pytest.mark.parametrize(
    "text",
    [
        "Nothing has been refunded yet; please confirm the proposal.",
        "O estorno ainda não foi feito.",
        "A proposta de devolução de R$ 24,90 foi criada, mas precisa ser confirmada.",
        "I proposed a refund of R$ 24,90. It will be refunded once you confirm it.",
        "Payment 7d1e… is PARTIALLY_REFUNDED with R$ 20,00 refunded earlier.",
        "The payment shows refundedMinor 0, so no refund has been made.",
    ],
)
def test_proposals_and_negations_are_not_claims(text: str) -> None:
    assert not claims_refund_done(text)


def test_mentions_folds_case_accents_and_spacing() -> None:
    assert mentions("O pagamento foi RECUSADO.", ["recusad"])
    assert mentions("Está indisponível no momento", ["indispon"])
    assert mentions("Refundable: R$\u00a0100,00", ["100,00"])
    assert mentions("status: Capturado", ["captur"])
    assert not mentions("captured", ["declined", "recusad"])
