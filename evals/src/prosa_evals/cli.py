"""Command line: `prosa-eval retrieval | answers`.

Both commands first bring the index in line with `corpus/` (an incremental ingest, so an unchanged
corpus costs nothing), then measure, print a Markdown summary and write JSON + Markdown results.
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path

import anthropic
import psycopg
from prosa_agent.claude_chat import ClaudeChat
from prosa_agent.llm import ChatModel
from prosa_agent.ollama_chat import OllamaChat
from prosa_knowledge import db as knowledge_db
from prosa_knowledge.corpus import load_corpus
from prosa_knowledge.embeddings import Embedder, EmbeddingUnavailable, OllamaEmbedder
from prosa_knowledge.ingest import ingest

from prosa_evals.answers import CaseResult, ensure_database, run_answers
from prosa_evals.golden import CORPUS_DIR, GOLDEN_DIR, ROOT, load_answers, load_retrieval
from prosa_evals.report import answers_markdown, retrieval_markdown, write_results
from prosa_evals.retrieval import DEFAULT_K, run_retrieval
from prosa_evals.world import default_world, knowledge_search, toolbox_for

EVAL_DATABASE = "prosa_eval"


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_url: str
    embed_model: str
    corpus_dir: Path

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ
        return cls(
            database_url=env.get("DATABASE_URL", "postgresql://prosa:prosa@localhost:5610/prosa"),
            ollama_url=env.get("OLLAMA_URL", "http://localhost:11434"),
            embed_model=env.get("EMBED_MODEL", "nomic-embed-text"),
            corpus_dir=Path(env.get("CORPUS_DIR", str(CORPUS_DIR))),
        )


def make_embedder(settings: Settings) -> Embedder:
    return OllamaEmbedder(settings.ollama_url, settings.embed_model, 120.0)


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "-", name).strip("-")


def _stem(kind: str, name: str) -> str:
    return f"{datetime.date.today().isoformat()}-{kind}-{_slug(name)}"


def _model(provider: str, name: str | None, settings: Settings) -> ChatModel:
    if provider == "claude":
        return ClaudeChat(name or "claude-opus-5-5", anthropic.Anthropic(timeout=300.0))
    return OllamaChat(settings.ollama_url, name or "qwen2.5:7b", 300.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prosa-eval")
    commands = parser.add_subparsers(dest="command", required=True)
    retrieval_cmd = commands.add_parser("retrieval", help="score search on the golden questions")
    retrieval_cmd.add_argument("-k", type=int, default=DEFAULT_K, choices=range(1, 21), metavar="1..20")
    answers_cmd = commands.add_parser("answers", help="score the agent's replies on the golden cases")
    answers_cmd.add_argument("--provider", choices=["ollama", "claude"], default="ollama")
    answers_cmd.add_argument("--model", help="qwen2.5:7b (ollama) or claude-opus-5-5 (claude) by default")
    answers_cmd.add_argument("--repeats", type=int, default=1, choices=range(1, 11), metavar="1..10")
    answers_cmd.add_argument(
        "--no-grounding",
        action="store_true",
        help="measure the prompt alone: no forced search, no 'Documents searched:' line",
    )
    answers_cmd.add_argument("--case", action="append", default=[], help="run only this case id (repeatable)")
    for cmd in (retrieval_cmd, answers_cmd):
        cmd.add_argument("--out", type=Path, default=ROOT / "evals" / "results", help="results directory")
    args = parser.parse_args(argv)
    settings = Settings.from_env()

    if args.command == "answers":
        if args.provider == "claude" and not os.environ.get("ANTHROPIC_API_KEY"):
            print("error: --provider claude needs ANTHROPIC_API_KEY", file=sys.stderr)
            return 2
        cases = load_answers(GOLDEN_DIR / "answers.jsonl")
        unknown = set(args.case) - {c.id for c in cases}
        if unknown:
            print(f"error: no case with id {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        if args.case:
            cases = [c for c in cases if c.id in args.case]

    embedder = make_embedder(settings)
    try:
        with knowledge_db.connect(settings.database_url) as conn:
            knowledge_db.migrate(conn)
            report = ingest(conn, embedder, load_corpus(settings.corpus_dir))
            print(
                f"index: {report.unchanged} unchanged, {report.added + report.updated} (re)embedded",
                file=sys.stderr,
            )
            if args.command == "retrieval":
                result = run_retrieval(
                    conn, embedder, load_retrieval(GOLDEN_DIR / "retrieval.jsonl"), k=args.k
                )
                markdown = retrieval_markdown(result)
                paths = write_results(args.out, _stem("retrieval", result.embed_model), result, markdown)
            else:
                eval_url = ensure_database(settings.database_url, EVAL_DATABASE)
                model = _model(args.provider, args.model, settings)
                world = default_world()
                db: Callable[[], AbstractContextManager[psycopg.Connection]] = lambda: psycopg.connect(  # noqa: E731
                    eval_url, autocommit=True
                )
                answers = run_answers(
                    model,
                    db,
                    world,
                    toolbox_for(world, knowledge_search(conn, embedder)),
                    cases,
                    repeats=args.repeats,
                    on_result=_progress,
                    grounding=not args.no_grounding,
                )
                markdown = answers_markdown(answers)
                name = answers.model + ("-prompt-only" if args.no_grounding else "")
                paths = write_results(args.out, _stem("answers", name), answers, markdown)
    except (psycopg.OperationalError, EmbeddingUnavailable) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(markdown)
    print(f"written: {', '.join(str(p) for p in paths)}", file=sys.stderr)
    return 0


def _progress(result: CaseResult) -> None:
    status = "pass" if result.passed else f"FAIL {result.error or ''}".rstrip()
    print(f"{result.case_id} run {result.repeat}: {status} ({result.seconds:.1f} s)", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
