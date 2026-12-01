"""Keeping operator answers tied to the documentation (ADR 0011).

Two small rules the agent applies around the model: a message without an id that the model answers
from memory gets a documentation search anyway, and a reply that used a search but names none of the
documents it got gets a line saying which documents were searched.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
SOURCES_PREFIX = "Documents searched:"


def has_id(text: str) -> bool:
    """True when the operator's message names a payment or an order (every id here is a UUID)."""
    return _UUID.search(text) is not None


def searched_paths(results: Iterable[dict[str, Any]]) -> list[str]:
    """Document paths from `search_docs` results, best-ranked first, each once."""
    paths: dict[str, None] = {}
    for result in results:
        for passage in result.get("passages") or []:
            path = passage.get("path")
            if isinstance(path, str):
                paths.setdefault(path)
    return list(paths)


def sources_line(reply: str, paths: list[str], limit: int = 3) -> str | None:
    """The line to append when the reply names none of the searched documents; None otherwise.

    It says "searched", not "sources": the agent knows what the search returned, not which passage
    the model drew on."""
    if not paths or any(path in reply for path in paths):
        return None
    return f"{SOURCES_PREFIX} " + ", ".join(f"[{path}]" for path in paths[:limit])


_CITATION = re.compile(r"\s*\[((?:vintem|balaio)/[^\]\s]+?\.md)\]")


def drop_unsearched_citations(reply: str, paths: Iterable[str]) -> str:
    """The reply without bracketed citations of documents no search returned. A 7B model, asked to
    cite, also cites documents it made up ([vintem/api/refund.md] after a payment lookup); a source the
    operator cannot open is worse than none."""
    known = set(paths)
    return _CITATION.sub(lambda m: m.group(0) if m.group(1) in known else "", reply)
