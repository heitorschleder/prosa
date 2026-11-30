from pathlib import Path

import psycopg
import pytest
from fakes import HashingEmbedder

from prosa_knowledge import cli


@pytest.fixture
def env(pg_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, conn: psycopg.Connection) -> Path:
    (tmp_path / "vintem").mkdir()
    (tmp_path / "vintem" / "README.md").write_text(
        "# Vintém\n\n## Refunds\n\nA captured card payment can be refunded in part.\n", encoding="utf-8"
    )
    monkeypatch.setenv("DATABASE_URL", pg_url)
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path))
    return tmp_path


def test_cli_ingest_then_search(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "make_embedder", lambda settings: HashingEmbedder())
    assert cli.main(["migrate"]) == 0
    assert cli.main(["ingest"]) == 0
    assert "added 1, updated 0, unchanged 0, removed 0 (1 chunks written)" in capsys.readouterr().out
    assert cli.main(["search", "refund a card payment", "-k", "1"]) == 0
    out = capsys.readouterr().out
    assert "vintem/README.md" in out
    assert "Vintém > Refunds" in out


def test_cli_ingest_exit_1_when_ollama_down(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("EMBED_TIMEOUT_S", "1")
    assert cli.main(["ingest"]) == 1
    assert "Ollama at http://127.0.0.1:9" in capsys.readouterr().err


def test_cli_without_database_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert cli.main(["migrate"]) == 2
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_cli_ingest_empty_corpus_exit_1(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "make_embedder", lambda settings: HashingEmbedder())
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cli.main(["ingest", "--corpus", str(empty)]) == 1
    assert "corpus is empty" in capsys.readouterr().err
