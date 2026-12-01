import json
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


SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "Vintém Payments API", "version": "v1", "description": "Sandbox payments."},
    "tags": [{"name": "Payments", "description": "Pix charges and card payments."}],
    "paths": {
        "/payments/{id}/refunds": {
            "post": {
                "summary": "Refund part or all of a captured payment",
                "tags": ["Payments"],
                "responses": {"200": {"description": "The payment"}},
            }
        }
    },
}


def test_load_corpus_renders_openapi_json(tmp_path: Path) -> None:
    (tmp_path / "vintem" / "openapi").mkdir(parents=True)
    (tmp_path / "vintem" / "openapi" / "payments.json").write_text(json.dumps(SPEC), encoding="utf-8")

    [doc] = load_corpus(tmp_path)

    assert (doc.source, doc.path, doc.title, doc.language) == (
        "vintem",
        "openapi/payments.json",
        "Vintém Payments API",
        "english",
    )
    assert doc.text.startswith("# Vintém Payments API\n")
    assert "### POST /payments/{id}/refunds" in doc.text


def test_portuguese_guide_language(tmp_path: Path) -> None:
    (tmp_path / "balaio").mkdir()
    (tmp_path / "balaio" / "README.md").write_text("# Balaio\n", encoding="utf-8")
    (tmp_path / "balaio" / "how-it-works.pt-BR.md").write_text("# Como funciona\n", encoding="utf-8")

    languages = {d.path: d.language for d in load_corpus(tmp_path)}

    assert languages == {"README.md": "english", "how-it-works.pt-BR.md": "portuguese"}


@pytest.mark.parametrize("content", ["{}", "not json", "[1, 2]"])
def test_load_corpus_rejects_non_openapi_json(tmp_path: Path, content: str) -> None:
    (tmp_path / "vintem").mkdir()
    (tmp_path / "vintem" / "data.json").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=r"vintem/data\.json"):
        load_corpus(tmp_path)


@pytest.mark.parametrize(
    "spec",
    [
        {"openapi": "3.1.0", "paths": []},
        {"openapi": "3.1.0", "tags": [{"description": "no name"}], "paths": {}},
        {"openapi": "3.1.0", "paths": {"/x": {"get": {"parameters": [{"in": "query"}]}}}},
    ],
)
def test_a_malformed_openapi_document_fails_naming_the_file(tmp_path: Path, spec: dict[str, object]) -> None:
    (tmp_path / "vintem" / "openapi").mkdir(parents=True)
    (tmp_path / "vintem" / "openapi" / "payments.json").write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ValueError, match=r"vintem/openapi/payments\.json"):
        load_corpus(tmp_path)
