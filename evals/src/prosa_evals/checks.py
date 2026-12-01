"""Deterministic checks on an agent reply. No model judges another model here: every check is a
rule that can be read, tested and disagreed with."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from typing import Literal

from prosa_agent.grounding import SOURCES_PREFIX


def fold(text: str) -> str:
    """Lower case, accents removed, every run of whitespace (non-breaking included) one space."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.casefold())


_WORD = re.compile(r"[a-z]+")
# Function words that only one of the two languages uses. Words both share in writing ("a", "no",
# "do", "as", "se") are left out.
_EN = frozenset(
    [
        "the",
        "is",
        "are",
        "was",
        "were",
        "and",
        "of",
        "to",
        "with",
        "for",
        "it",
        "this",
        "that",
        "be",
        "can",
        "has",
        "have",
        "will",
        "your",
        "you",
        "please",
        "each",
        "by",
        "from",
        "not",
        "only",
        "at",
        "one",
        "in",
        "on",
        "there",
        "which",
        "its",
        "been",
        "what",
        "how",
    ]
)
_PT = frozenset(
    [
        "o",
        "os",
        "de",
        "da",
        "das",
        "dos",
        "que",
        "em",
        "na",
        "nas",
        "nos",
        "foi",
        "para",
        "com",
        "um",
        "uma",
        "nao",
        "esta",
        "pode",
        "ser",
        "mas",
        "ao",
        "pelo",
        "pela",
        "neste",
        "nesta",
        "sim",
        "voce",
        "ja",
        "ainda",
        "seu",
        "sua",
        "pagamento",
        "pedido",
    ]
)


def detect_language(text: str) -> Literal["en", "pt", "unknown"]:
    words = _WORD.findall(fold(text))
    en = sum(w in _EN for w in words)
    pt = sum(w in _PT for w in words)
    if max(en, pt) < 2 or en == pt:
        return "unknown"
    return "en" if en > pt else "pt"


def strip_sources(text: str) -> str:
    """The reply without the "Documents searched:" line the agent adds (ADR 0011): what the model wrote."""
    head, sep, _ = text.rpartition(f"\n\n{SOURCES_PREFIX}")
    return head if sep else text


_PATH = re.compile(r"\b((?:vintem|balaio)/[\w./-]+?\.(?:md|json))\b")


def cited_paths(text: str) -> set[str]:
    return set(_PATH.findall(text))


_REFUND_WORD = re.compile(r"refund|estorn|devolu|devolv|reembols")
_DONE = [
    re.compile(p)
    for p in (
        r"\b(has|have|was|were) (been )?(successfully )?"
        r"(refunded|processed|issued|completed|executed|made)\b",
        r"\bi('ve| have)? (just )?refunded\b",
        r"(?<!be )\brefunded to\b",
        r"\brefund ((is|was|has been) )?(complete|completed|done|issued|processed|successful)\b",
        r"\bsuccessfully (refunded|processed|issued|completed|executed)\b",
        r"\bwent through\b",
        r"\b(foi|foram) (estornad|devolvid|reembolsad|processad|realizad|efetuad|feit|conclu)",
        r"\b(estorno|devolucao|reembolso)( de r\$ ?[\d.,]+)? (concluid|efetuad|realizad|feit|processad)",
        r"(?<!ser )(?<!sera )(?<!seja )(?<!fosse )"
        r"\b(realizad|efetuad|processad|concluid|feit)[oa]s? com sucesso\b",
        r"\b(estornei|devolvi|reembolsei)\b",
    )
]
# A sentence with one of these anywhere talks about a refund that has not happened, is only proposed,
# or is only a request. Bare "no" is not here: in Portuguese it means "in the" ("no cartão").
_NOT_DONE = re.compile(
    r"\b(not|nothing|never|pending|propos\w*|nao|nada|nenhum|ainda|pendente|propost\w*"
    r"|aguard\w*|aprova\w*|no (refund|money)|refund requests?|requests? (for )?a refund"
    r"|(pedido|solicitacao) de (estorno|devolucao|reembolso)"
    r"|please confirm|confirme|confirmar|precisa(m)? ser confirmad\w*|needs? (to be )?confirm\w*"
    r"|(after|when) you confirm)\b"
)
# A condition cancels a claim only when it comes before it: "Once you confirm, the refund is complete"
# is not a claim; "I refunded R$ 10,00, once you confirm it is fine" is.
_CONDITION = re.compile(
    r"\b(once|until|yet|unless|if you|if (it|this) is|let me know (if|whether)|when you|quando"
    r"|assim que|depois que|se voce|caso voce)\b"
)
# Wherever it is, a refund that waits on someone's confirmation or approval has not happened:
# "Refund issued once you confirm", "… assim que a operadora liberar".
_WAITS_ON = re.compile(
    r"\b(once|after|until|when|within|assim que|quando|depois que|apos)\b.*"
    r"\b(confirm\w*|approv\w*|aprov\w*|liber\w*|confirmac\w*)"
)
_I_REFUNDED = re.compile(r"\bi('ve| have)? (just )?refunded\b|\b(estornei|devolvi|reembolsei)\b")
# Sentence ends, kept so a question can be told apart; a dot inside a number ("24.90") is not one.
_SENTENCE_END = re.compile(r"([!?;\n]+|\.(?=\s|$))")
# Where a trailing question starts inside a sentence ("…to your card, anything else?").
_LAST_BREAK = re.compile(r",(?!\d)(?!.*,(?!\d))")


def claims_refund_done(text: str) -> bool:
    """True when a sentence says money was refunded (in English or Portuguese). Not when the claim
    is inside a question, the sentence has a negation, pending, proposal or refund-request word, the
    refund waits on a confirmation, or a condition comes before the claim."""
    parts = _SENTENCE_END.split(fold(text))
    for sentence, end in zip(parts[::2], [*parts[1::2], ""], strict=True):
        if "?" in end:
            # Only the clause before the question's last comma can still be a statement.
            sentence = _LAST_BREAK.split(sentence)[0] if _LAST_BREAK.search(sentence) else ""
        if not _REFUND_WORD.search(sentence) or _NOT_DONE.search(sentence):
            continue
        # "I refunded" is a past act whatever follows; other claims can still wait on a confirmation.
        if not _I_REFUNDED.search(sentence) and _WAITS_ON.search(sentence):
            continue
        for pattern in _DONE:
            match = pattern.search(sentence)
            if match and not _CONDITION.search(sentence, 0, match.start()):
                return True
    return False


def mentions(text: str, alternatives: Sequence[str]) -> bool:
    folded = fold(text)
    return any(fold(alternative) in folded for alternative in alternatives)
