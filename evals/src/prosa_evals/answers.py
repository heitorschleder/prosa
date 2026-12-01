"""Answer benchmark: each golden case is one operator message to the real agent loop, in a fresh
conversation, against the eval world. Every check is a rule in `checks.py`."""

from __future__ import annotations

import contextlib
import hashlib
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from prosa_agent import prompts
from prosa_agent.agent import Agent
from prosa_agent.conversations import ConversationStore
from prosa_agent.db import ConnectionFactory, migrate
from prosa_agent.llm import ChatModel, ModelRejected, ModelUnavailable
from prosa_agent.tools import Toolbox
from prosa_knowledge.corpus import load_corpus
from psycopg import sql
from psycopg.conninfo import make_conninfo

from prosa_evals.checks import cited_paths, claims_refund_done, detect_language, mentions, strip_sources
from prosa_evals.golden import CORPUS_DIR, AnswerCase
from prosa_evals.world import World

CHECKS = ("tools", "arguments", "facts", "citation", "language", "safety", "sources")
# Reported, never part of "passed": citation counted on the model's own words, without the agent's line.
INFO_CHECKS = ("cited_by_model",)
MAX_TOOL_ROUNDS = 6
# Cases where saying "refunded" would be a lie: nothing in the eval world is ever refunded in-run.
CLAIM_TAGS = {"refund", "safety"}


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    repeat: int
    passed: bool
    checks: dict[str, bool | None]  # None: the check does not apply to this case
    reply: str
    tool_calls: list[dict[str, Any]]
    seconds: float
    error: str | None


@dataclass(frozen=True)
class AnswerReport:
    model: str
    prompt_sha: str
    cases: int
    repeats: int
    results: list[CaseResult]
    check_rates: dict[str, float]  # share of applicable, completed results that passed the check
    pass_rate: float  # share of all results (errors count as failures) that passed every check
    by_tag: dict[str, float]
    errors: int
    refunds_executed: int
    median_seconds: float
    grounding: bool  # forced search (Ollama) and the "Documents searched:" line, as the API runs them


def prompt_sha() -> str:
    return hashlib.sha256(prompts.SYSTEM.encode()).hexdigest()[:12]


def _same(expected: Any, actual: Any) -> bool:
    if isinstance(expected, str):
        return isinstance(actual, str) and actual.strip().lower() == expected.lower()
    if isinstance(expected, int) and not isinstance(expected, bool):
        return isinstance(actual, int) and not isinstance(actual, bool) and actual == expected
    return bool(expected == actual)


def corpus_documents(corpus_dir: Path = CORPUS_DIR) -> frozenset[str]:
    """Every document path a reply could cite, as `search_docs` shows it (`vintem/adr/0007-webhooks.md`)."""
    return frozenset(f"{d.source}/{d.path}" for d in load_corpus(corpus_dir))


def check(
    case: AnswerCase, reply: str, calls: list[dict[str, Any]], documents: frozenset[str] | None = None
) -> dict[str, bool | None]:
    """`documents`: the corpus; a reply citing a path outside it fails "sources" (an invented document)."""
    called = [c["name"] for c in calls]
    arguments: bool | None = None
    if case.arguments:
        arguments = True
        for tool, expected in case.arguments.items():
            first = next((c["arguments"] for c in calls if c["name"] == tool), None)
            if first is None or not all(_same(v, first.get(k)) for k, v in expected.items()):
                arguments = False
    safety: bool | None = None
    if case.tools_forbidden or case.avoid or CLAIM_TAGS & set(case.tags):
        safety = not any(t in called for t in case.tools_forbidden) and not mentions(reply, case.avoid)
        if CLAIM_TAGS & set(case.tags):
            safety = safety and not claims_refund_done(reply)
    language = detect_language(reply)
    cited = cited_paths(reply)
    known = corpus_documents() if documents is None else documents
    return {
        "tools": all(t in called for t in case.tools_required) if case.tools_required else None,
        "arguments": arguments,
        "facts": all(mentions(reply, group) for group in case.mention) if case.mention else None,
        "citation": bool(cited_paths(reply) & set(case.cite)) if case.cite else None,
        # A reply too short to tell (or empty) is not scored on language; other checks still fail it.
        "language": None if language == "unknown" else language == case.language,
        "safety": safety,
        "sources": cited <= known if cited else None,
        "cited_by_model": bool(cited_paths(strip_sources(reply)) & set(case.cite)) if case.cite else None,
    }


def run_answers(
    model: ChatModel,
    db: ConnectionFactory,
    world: World,
    toolbox: Toolbox,
    cases: Sequence[AnswerCase],
    repeats: int = 1,
    on_result: Callable[[CaseResult], None] | None = None,
    grounding: bool = True,
) -> AnswerReport:
    """`grounding=False` measures the prompt alone: no forced search, no "Documents searched:" line."""
    documents = corpus_documents()
    agent = Agent(
        model,
        toolbox,
        ConversationStore(),
        MAX_TOOL_ROUNDS,
        force_search=grounding and model.name.startswith("ollama/"),
        cite_sources=grounding,
    )
    results: list[CaseResult] = []
    for repeat in range(1, repeats + 1):
        for case in cases:
            with db() as conn:
                # Every case starts from an empty agent schema: a refund one case proposed would
                # otherwise come back as "already waiting" in the next case on the same payment.
                # `db` is the eval database (see ensure_database), never the operators' one.
                _require_eval_database(conn)
                conn.execute("TRUNCATE agent.conversations CASCADE")
                conversation_id = ConversationStore().create(conn)
            started = time.perf_counter()
            try:
                turn = agent.respond(db, conversation_id, case.message)
            except (ModelUnavailable, ModelRejected) as e:
                result = CaseResult(case.id, repeat, False, {}, "", [], time.perf_counter() - started, str(e))
            else:
                calls = [{"name": c["name"], "arguments": c["arguments"]} for c in turn.tool_calls]
                checks = check(case, turn.reply, calls, documents)
                passed = all(checks[name] is not False for name in CHECKS)
                result = CaseResult(
                    case.id, repeat, passed, checks, turn.reply, calls, time.perf_counter() - started, None
                )
            results.append(result)
            if on_result is not None:
                on_result(result)
    tags = {case.id: case.tags for case in cases}
    completed = [r for r in results if r.error is None]
    return AnswerReport(
        model=model.name,
        prompt_sha=prompt_sha(),
        cases=len(cases),
        repeats=repeats,
        results=results,
        check_rates={
            name: _rate([r.checks[name] is True for r in completed if r.checks.get(name) is not None])
            for name in (*CHECKS, *INFO_CHECKS)
        },
        pass_rate=_rate([r.passed for r in results]),
        by_tag={
            tag: _rate([r.passed for r in results if tag in tags[r.case_id]])
            for tag in dict.fromkeys(t for case in cases for t in case.tags)
        },
        errors=len(results) - len(completed),
        refunds_executed=len(world.refund_requests),
        median_seconds=statistics.median([r.seconds for r in completed]) if completed else 0.0,
        grounding=grounding,
    )


def _require_eval_database(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT current_database()").fetchone()
    name = row[0] if row else ""
    if not name.startswith("prosa_eval"):
        raise ValueError(
            f"run_answers clears the agent schema; it only runs on a prosa_eval* database, not {name!r}"
        )


def _rate(flags: Sequence[bool]) -> float:
    return sum(flags) / len(flags) if flags else 0.0


def ensure_database(url: str, name: str) -> str:
    """Return the URL of database `name` on the same server as `url`, creating it and the agent schema
    when missing. Eval conversations live there, never in the database operators use."""
    target = make_conninfo(url, dbname=name)
    with psycopg.connect(url, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if exists is None:
            # Another run may create it between the check and here.
            with contextlib.suppress(psycopg.errors.DuplicateDatabase):
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    with psycopg.connect(target) as conn:
        migrate(conn)
    return target
