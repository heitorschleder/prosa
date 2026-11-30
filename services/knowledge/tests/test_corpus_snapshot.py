"""The committed corpus snapshot loads and chunks within bounds."""

import json
from pathlib import Path

from prosa_knowledge.chunking import chunk_markdown
from prosa_knowledge.corpus import load_corpus

CORPUS = Path(__file__).resolve().parents[3] / "corpus"


def test_committed_corpus_loads() -> None:
    docs = load_corpus(CORPUS)
    by_source: dict[str, int] = {}
    for doc in docs:
        by_source[doc.source] = by_source.get(doc.source, 0) + 1
    assert set(by_source) == {"vintem", "balaio"}
    assert all(count >= 10 for count in by_source.values())
    for doc in docs:
        for chunk in chunk_markdown(doc.text, title=doc.title):
            assert len(chunk.text) <= 1500 or "```" in chunk.text, (doc.path, chunk.heading)


def test_manifest_lists_every_file() -> None:
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    for source, entry in manifest.items():
        assert len(entry["commit"]) == 40
        on_disk = sorted(p.relative_to(CORPUS / source).as_posix() for p in (CORPUS / source).rglob("*.md"))
        assert sorted(entry["files"]) == on_disk
