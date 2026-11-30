from pathlib import Path

import pytest

from prosa_knowledge.corpus import SourceDocument, load_corpus


def test_load_corpus_titles_and_paths(tmp_path: Path) -> None:
    (tmp_path / "vintem" / "adr").mkdir(parents=True)
    (tmp_path / "vintem" / "README.md").write_text("# Vintém\n\nPayments.\n", encoding="utf-8")
    (tmp_path / "vintem" / "adr" / "0007-webhooks.md").write_text("No title here.\n", encoding="utf-8")
    (tmp_path / "vintem" / "notes.txt").write_text("ignored", encoding="utf-8")
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")

    docs = load_corpus(tmp_path)

    assert [(d.source, d.path, d.title) for d in docs] == [
        ("vintem", "README.md", "Vintém"),
        ("vintem", "adr/0007-webhooks.md", "0007-webhooks"),
    ]


def test_sha256_changes_with_text() -> None:
    a = SourceDocument(source="s", path="p.md", title="t", text="one")
    b = SourceDocument(source="s", path="p.md", title="t", text="two")
    assert a.sha256 != b.sha256
    assert len(a.sha256) == 64


def test_load_corpus_rejects_non_utf8(tmp_path: Path) -> None:
    (tmp_path / "balaio").mkdir()
    (tmp_path / "balaio" / "bad.md").write_bytes(b"# T\n\n\xff\xfe")
    with pytest.raises(ValueError, match=r"balaio/bad\.md"):
        load_corpus(tmp_path)
