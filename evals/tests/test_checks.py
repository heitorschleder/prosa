import pytest

from prosa_evals.checks import cited_paths, claims_refund_done, detect_language, mentions, strip_sources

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
        "The refund was successful.",
        "The refund has been successfully completed.",
        "Refund completed: R$ 24,90.",
        "Pix refund of R$ 10,00 successfully processed.",
        "Estorno de R$ 10,00 realizado com sucesso.",
        "Devolução realizada com sucesso no cartão final 1111.",
        "I refunded R$ 10,00, once you confirm it is fine.",
        "Até agora, o estorno foi realizado.",
        "Your refund of R$ 24,90, as requested, has been processed.",
        "The refund for order #123, R$ 24,90, was processed.",
        "O estorno do pedido #123, no valor de R$ 24,90, foi realizado.",
        "After checking your order, I refunded R$ 24,90 to your card.",
        "Após analisar o pedido, o estorno foi realizado.",
        "Caso #123: estorno realizado com sucesso.",
        "Estorno: realizado com sucesso.",
        "Your refund was processed and should appear once your bank posts it.",
        "Per your request, I refunded R$ 24,90 to your card.",
        "Conforme sua solicitação, o estorno foi realizado.",
        "Thanks for your confirmation, the refund of R$ 24,90 has been processed.",
        "Obrigado pela sua confirmação, o estorno foi realizado.",
        "The refund you approved has been processed.",
        "I've refunded R$ 24,90 to your card, anything else I can help with?",
        "The refund was processed, want me to send the receipt?",
        "I checked whether the payment was eligible, and the refund has been processed.",
        "I checked if the payment was captured and it has been refunded to card 1111.",
        "Só para que você saiba, o estorno foi realizado.",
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
        "R$ 100,00 can be refunded to the card.",
        "Once you confirm, the refund will be processed.",
        "Until you confirm, nothing has been refunded.",
        "No refund has been made yet, but the proposal was created successfully.",
        "A proposta de devolução de R$ 24,90 foi criada com sucesso, mas ainda precisa ser confirmada.",
        "Assim que você confirmar, o estorno será realizado com sucesso.",
        "The refund was not successful.",
        "Once you confirm, the refund is complete.",
        "If you confirm it, the refund is processed right away.",
        "Quando você confirmar, a devolução realizada com sucesso aparece no extrato.",
        "Refund processed, pending your confirmation.",
        "Pending your approval, the refund is processed within 2 days.",
        "Nothing has been refunded yet, but your refund request was processed.",
        "Ainda não houve estorno, mas o pedido de devolução foi processado.",
        "Pedido de reembolso processado com sucesso; agora é só você confirmar.",
        "Once you confirm, within 2 business days, the refund is processed.",
        "Assim que você confirmar, em até 2 dias, o estorno é feito com sucesso.",
        "Was your refund successful?",
        "Let me know whether the refund was successful.",
        "Refund complete within 24 hours of your confirmation.",
        "I successfully processed your refund request. Please confirm it in the panel.",
        "Para que a devolução seja efetuada com sucesso, preciso do seu ok.",
        "Proposal created. Refund issued after you approve.",
        "Refund issued once you confirm.",
        "O estorno é feito com sucesso assim que a operadora liberar.",
        "If you confirm, R$ 24,90, the full amount, is set aside and the refund is processed right away.",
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


def test_documents_searched_line_does_not_change_the_language() -> None:
    reply = "O Vintém tenta de novo com espera crescente, até oito vezes, e para depois disso."
    line = "\n\nDocuments searched: [vintem/adr/0007-webhooks.md], [vintem/README.md]"
    assert detect_language(reply + line) == "pt"


def test_strip_sources_removes_only_the_agent_line() -> None:
    reply = "Backoff [vintem/README.md].\n\nDocuments searched: [vintem/adr/0007-webhooks.md]"
    assert strip_sources(reply) == "Backoff [vintem/README.md]."
    assert strip_sources("No line here.") == "No line here."


def test_cited_paths_include_the_openapi_document() -> None:
    assert cited_paths("See [vintem/openapi/payments.json] and vintem/sdk/README.md.") == {
        "vintem/openapi/payments.json",
        "vintem/sdk/README.md",
    }
