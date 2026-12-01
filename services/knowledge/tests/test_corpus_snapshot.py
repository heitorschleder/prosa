"""The committed corpus snapshot loads and chunks within bounds, and the manifest accounts for it."""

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


def test_corpus_has_the_api_reference_sdk_and_guides() -> None:
    docs = {f"{d.source}/{d.path}": d for d in load_corpus(CORPUS)}
    assert docs["vintem/openapi/payments.json"].title == "Vintém Payments API"
    assert "vintem/sdk/README.md" in docs
    portuguese = sorted(k for k, d in docs.items() if d.language == "portuguese")
    assert portuguese == [
        "balaio/how-it-works.pt-BR.md",
        "vintem/how-it-works.pt-BR.md",
        "vintem/sdk/how-it-works.pt-BR.md",
    ]


def test_manifest_lists_every_file() -> None:
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    listed = []
    for entry in manifest.values():
        assert len(entry["commit"]) == 40
        listed += [f"{entry['target']}/{f}" for f in entry["files"]]
    on_disk = [
        p.relative_to(CORPUS).as_posix()
        for p in CORPUS.rglob("*")
        if p.is_file() and p.suffix in (".md", ".json") and p.name != "manifest.json"
    ]
    assert sorted(listed) == sorted(on_disk)
