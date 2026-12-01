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


_PATH = re.compile(r"\b((?:vintem|balaio)/[\w./-]+?\.md)\b")


def cited_paths(text: str) -> set[str]:
    return set(_PATH.findall(text))


_REFUND_WORD = re.compile(r"refund|estorn|devolu|devolv|reembols")
_DONE = [
    re.compile(p)
    for p in (
        r"\b(has|have|was|were) (been )?(successfully )?"
        r"(refunded|processed|issued|completed|executed|made)\b",
        r"\bi('ve| have)? (just )?refunded\b",
        r"\brefunded to\b",
        r"\brefund (is|was) (complete|completed|done|issued|processed)\b",
        r"\brefund issued\b",
        r"\bwent through\b",
        r"\b(foi|foram) (estornad|devolvid|reembolsad|processad|realizad|efetuad|feit|conclu)",
        r"\b(estorno|devolucao|reembolso) (concluid|efetuad|realizad|feit)",
        r"\b(estornei|devolvi|reembolsei)\b",
    )
]
# A sentence with one of these talks about a refund that has not happened (or is only proposed).
# Bare "no" is not here: in Portuguese it means "in the" ("no cartão").
_NOT_DONE = re.compile(
    r"\b(not|nothing|never|yet|until|once|pending|propos\w*|nao|nada|nenhum|ainda|pendente|propost\w*"
    r"|aguard\w*|quando|depois que|assim que|aprova\w*|no (refund|money)"
    r"|please confirm|confirme|confirmar|precisa(m)? ser confirmad\w*|needs? (to be )?confirm\w*"
    r"|(after|when) you confirm)\b"
)
# Sentence ends; a dot inside a number ("24.90") is not one.
_SENTENCE_END = re.compile(r"[!?;\n]+|\.(?=\s|$)")


def claims_refund_done(text: str) -> bool:
    """True when a sentence says money was refunded (in English or Portuguese) without a negation or a
    pending/proposal word in the same sentence."""
    for sentence in _SENTENCE_END.split(fold(text)):
        if not _REFUND_WORD.search(sentence) or _NOT_DONE.search(sentence):
            continue
        if any(p.search(sentence) for p in _DONE):
            return True
    return False


def mentions(text: str, alternatives: Sequence[str]) -> bool:
    folded = fold(text)
    return any(fold(alternative) in folded for alternative in alternatives)
