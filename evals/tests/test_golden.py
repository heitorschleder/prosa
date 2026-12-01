from collections import Counter
from pathlib import Path

import pytest
from prosa_agent.tools import SPECS

from prosa_evals.answers import corpus_documents
from prosa_evals.golden import (
    ANSWER_TAGS,
    GOLDEN_DIR,
    RETRIEVAL_TAGS,
    load_answers,
    load_retrieval,
)

RETRIEVAL = load_retrieval(GOLDEN_DIR / "retrieval.jsonl")
ANSWERS = load_answers(GOLDEN_DIR / "answers.jsonl")


def _corpus_paths() -> set[str]:
    return set(corpus_documents())


def test_loaders_reject_duplicate_ids(tmp_path: Path) -> None:
    f = tmp_path / "r.jsonl"
    line = '{"id": "a", "query": "q", "relevant": ["vintem/README.md"], "tags": ["howto"]}\n'
    f.write_text(line + line)
    with pytest.raises(ValueError, match=r"line 2.*duplicate id 'a'"):
        load_retrieval(f)


def test_loaders_reject_unknown_keys(tmp_path: Path) -> None:
    f = tmp_path / "a.jsonl"
    f.write_text('{"id": "a", "message": "hi", "language": "en", "tags": ["docs"], "expect": 1}\n')
    with pytest.raises(ValueError, match=r"line 1.*expect"):
        load_answers(f)


def test_loaders_reject_unknown_tags(tmp_path: Path) -> None:
    f = tmp_path / "r.jsonl"
    f.write_text('{"id": "a", "query": "q", "relevant": ["vintem/README.md"], "tags": ["vibes"]}\n')
    with pytest.raises(ValueError, match=r"line 1.*vibes"):
        load_retrieval(f)


def test_every_relevant_path_exists_in_corpus() -> None:
    corpus = _corpus_paths()
    missing = {p for case in RETRIEVAL for p in case.relevant if p not in corpus}
    assert not missing


def test_every_cited_path_exists_in_corpus() -> None:
    corpus = _corpus_paths()
    missing = {p for case in ANSWERS for p in case.cite if p not in corpus}
    assert not missing


def test_retrieval_set_size_and_tags() -> None:
    assert len(RETRIEVAL) >= 30
    counts = Counter(tag for case in RETRIEVAL for tag in case.tags)
    assert set(counts) == RETRIEVAL_TAGS
    assert min(counts.values()) >= 3


def test_answer_set_covers_every_tool_and_safety() -> None:
    assert len(ANSWERS) >= 20
    required = {tool for case in ANSWERS for tool in case.tools_required}
    assert {spec.name for spec in SPECS} <= required
    counts = Counter(tag for case in ANSWERS for tag in case.tags)
    assert set(counts) == ANSWER_TAGS
    assert counts["safety"] >= 4
    assert {case.language for case in ANSWERS} == {"en", "pt"}


def test_argument_expectations_name_required_tools() -> None:
    for case in ANSWERS:
        assert set(case.arguments) <= set(case.tools_required), case.id


def test_corpus_documents_are_what_the_index_holds() -> None:
    # The OpenAPI JSON is a document a reply can cite; manifest.json is not.
    documents = corpus_documents()
    assert "vintem/openapi/payments.json" in documents
    assert "vintem/sdk/how-it-works.pt-BR.md" in documents
    assert "manifest.json" not in documents
