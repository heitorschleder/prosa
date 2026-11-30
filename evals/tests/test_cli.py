from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes import HashingEmbedder
from prosa_knowledge.db import connect

from prosa_evals import cli


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> Iterator[None]:
    monkeypatch.setenv("DATABASE_URL", pg_url)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: HashingEmbedder())
    yield
    with connect(pg_url) as conn:
        conn.execute("TRUNCATE documents RESTART IDENTITY CASCADE")
        conn.commit()


def test_unknown_provider_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["answers", "--provider", "gpt"])
    assert exit_info.value.code == 2


def test_claude_needs_a_key(env: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["answers", "--provider", "claude"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_unknown_case_id_is_a_usage_error(env: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["answers", "--case", "a99"]) == 2
    assert "a99" in capsys.readouterr().err


def test_retrieval_ingests_the_corpus_and_writes_results(
    env: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["retrieval", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "| Mode | hit@1 | hit@4 | recall@4 | MRR |" in out
    written = sorted(p.name for p in tmp_path.iterdir())
    assert len(written) == 2
    assert written[0].endswith("-retrieval-hashing-test.json")


def test_unreachable_database_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://prosa:prosa@127.0.0.1:1/prosa?connect_timeout=1")
    assert cli.main(["retrieval"]) == 1
    assert "error" in capsys.readouterr().err
