"""Command line: `prosa-knowledge migrate | ingest | search`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from prosa_knowledge.config import Settings
from prosa_knowledge.corpus import load_corpus
from prosa_knowledge.db import connect, migrate
from prosa_knowledge.embeddings import Embedder, EmbeddingUnavailable, OllamaEmbedder
from prosa_knowledge.ingest import ingest
from prosa_knowledge.search import search


def make_embedder(settings: Settings) -> Embedder:
    return OllamaEmbedder(settings.ollama_url, settings.embed_model, settings.embed_timeout_s)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prosa-knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="apply database migrations")
    ingest_cmd = commands.add_parser("ingest", help="index the corpus (only changed documents are embedded)")
    ingest_cmd.add_argument("--corpus", type=Path, help="corpus directory (default: $CORPUS_DIR)")
    search_cmd = commands.add_parser("search", help="hybrid search over the index")
    search_cmd.add_argument("query")
    search_cmd.add_argument("-k", type=int, default=5, choices=range(1, 21), metavar="1..20")
    search_cmd.add_argument("--source")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    with connect(settings.database_url) as conn:
        applied = migrate(conn)
        if args.command == "migrate":
            print(f"applied {len(applied)} migration(s): {', '.join(applied) or 'none pending'}")
            return 0
        try:
            if args.command == "ingest":
                report = ingest(
                    conn, make_embedder(settings), load_corpus(args.corpus or settings.corpus_dir)
                )
                print(
                    f"added {report.added}, updated {report.updated}, unchanged {report.unchanged},"
                    f" removed {report.removed} ({report.chunks_written} chunks written)"
                )
            else:
                for rank, hit in enumerate(
                    search(conn, make_embedder(settings), args.query, k=args.k, source=args.source), start=1
                ):
                    print(f"{rank:>2}. {hit.score:.4f}  {hit.source}/{hit.path}  {hit.heading}")
        except (EmbeddingUnavailable, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
