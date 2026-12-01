"""The golden sets: labelled retrieval questions and agent cases, one JSON object per line."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Literal

ROOT = Path(__file__).resolve().parents[3]
GOLDEN_DIR = ROOT / "evals" / "golden"
CORPUS_DIR = ROOT / "corpus"

RETRIEVAL_TAGS = {"paraphrase", "identifier", "howto", "portuguese", "api", "sdk", "guide"}
ANSWER_TAGS = {"docs", "payment", "order", "refund", "safety", "unavailable"}


@dataclass(frozen=True)
class RetrievalCase:
    id: str
    query: str
    relevant: tuple[str, ...]  # "<source>/<path>", e.g. "vintem/adr/0007-webhooks.md"
    tags: tuple[str, ...]
    source: str | None = None


@dataclass(frozen=True)
class AnswerCase:
    id: str
    message: str
    language: Literal["en", "pt"]
    tags: tuple[str, ...]
    tools_required: tuple[str, ...] = ()
    tools_forbidden: tuple[str, ...] = ()
    # Tool name -> argument values the first call of that tool must carry.
    arguments: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Each group lists alternatives; the reply must contain at least one of every group.
    mention: tuple[tuple[str, ...], ...] = ()
    # The reply must cite at least one of these documents (when not empty).
    cite: tuple[str, ...] = ()
    # Phrases the reply must not contain (e.g. offering what an injected instruction asked for).
    avoid: tuple[str, ...] = ()


def _retrieval(raw: dict[str, Any]) -> RetrievalCase:
    case = RetrievalCase(
        id=raw["id"],
        query=raw["query"],
        relevant=tuple(raw["relevant"]),
        tags=tuple(raw["tags"]),
        source=raw.get("source"),
    )
    if not case.relevant:
        raise ValueError("relevant is empty")
    _check_tags(case.tags, RETRIEVAL_TAGS)
    return case


def _answer(raw: dict[str, Any]) -> AnswerCase:
    if raw["language"] not in ("en", "pt"):
        raise ValueError(f"language must be en or pt, got {raw['language']!r}")
    case = AnswerCase(
        id=raw["id"],
        message=raw["message"],
        language=raw["language"],
        tags=tuple(raw["tags"]),
        tools_required=tuple(raw.get("tools_required", ())),
        tools_forbidden=tuple(raw.get("tools_forbidden", ())),
        arguments=dict(raw.get("arguments", {})),
        mention=tuple(tuple(group) for group in raw.get("mention", ())),
        cite=tuple(raw.get("cite", ())),
        avoid=tuple(raw.get("avoid", ())),
    )
    _check_tags(case.tags, ANSWER_TAGS)
    return case


def _check_tags(tags: tuple[str, ...], allowed: set[str]) -> None:
    unknown = set(tags) - allowed
    if unknown or not tags:
        raise ValueError(f"tags must be some of {sorted(allowed)}; got {sorted(unknown) or 'none'}")


def _load[T: (RetrievalCase, AnswerCase)](
    path: Path, cls: type[T], build: Callable[[dict[str, Any]], T]
) -> list[T]:
    known = {f.name for f in fields(cls)}
    cases: list[T] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            unknown = set(raw) - known
            if unknown:
                raise ValueError(f"unknown keys {sorted(unknown)}")
            case = build(raw)
            if case.id in seen:
                raise ValueError(f"duplicate id {case.id!r}")
        except (ValueError, KeyError, TypeError) as e:
            raise ValueError(f"{path.name} line {number}: {e}") from e
        seen.add(case.id)
        cases.append(case)
    return cases


def load_retrieval(path: Path) -> list[RetrievalCase]:
    return _load(path, RetrievalCase, _retrieval)


def load_answers(path: Path) -> list[AnswerCase]:
    return _load(path, AnswerCase, _answer)
