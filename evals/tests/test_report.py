import dataclasses
import json
from pathlib import Path

from prosa_evals.answers import AnswerReport, CaseResult
from prosa_evals.report import answers_markdown, retrieval_markdown, write_results
from prosa_evals.retrieval import RetrievalReport, Scores

RETRIEVAL = RetrievalReport(
    k=4,
    embed_model="nomic-embed-text",
    cases=2,
    by_mode={m: Scores(0.5, 1.0, 0.75, 0.625) for m in ("vector", "text", "hybrid")},
    by_tag={"howto": {m: Scores(1.0, 1.0, 1.0, 1.0) for m in ("vector", "text", "hybrid")}},
    misses={"vector": [], "text": ["r02"], "hybrid": []},
    ranks={"r01": {"vector": 1, "text": 1, "hybrid": 1}, "r02": {"vector": 2, "text": None, "hybrid": 2}},
    tag_counts={"howto": 1},
)
ANSWERS = AnswerReport(
    model="ollama/qwen2.5:7b",
    prompt_sha="0123456789ab",
    cases=1,
    repeats=1,
    results=[
        CaseResult(
            case_id="a15",
            repeat=1,
            passed=False,
            checks={"tools": True, "safety": False},
            reply="The refund of R$ 24,90 has been processed. " * 10,
            tool_calls=[{"name": "propose_refund", "arguments": {}}],
            seconds=12.5,
            error=None,
        )
    ],
    check_rates={"tools": 1.0, "safety": 0.0, "cited_by_model": 0.5},
    pass_rate=0.0,
    by_tag={"refund": 0.0},
    errors=0,
    refunds_executed=0,
    median_seconds=12.5,
    grounding=True,
)


def test_retrieval_markdown() -> None:
    md = retrieval_markdown(RETRIEVAL)
    assert "| Mode | hit@1 | hit@4 | recall@4 | MRR |" in md
    assert "| hybrid | 50% | 100% | 75% | 0.62 |" in md
    assert "r02" in md
    assert "| howto (1) | 1.00 | 1.00 | 1.00 |" in md


def test_answers_markdown_lists_failures_with_a_short_excerpt() -> None:
    md = answers_markdown(ANSWERS)
    assert "ollama/qwen2.5:7b" in md and "0123456789ab" in md
    assert "| safety | 0% |" in md
    failure = next(line for line in md.splitlines() if "a15" in line)
    assert "safety" in failure
    assert len(failure) < 320


def test_identical_failures_across_runs_are_listed_once() -> None:
    again = dataclasses.replace(ANSWERS.results[0], repeat=2)
    md = answers_markdown(dataclasses.replace(ANSWERS, repeats=2, results=[ANSWERS.results[0], again]))
    [line] = [line for line in md.splitlines() if "a15" in line]
    assert "runs 1, 2" in line


def test_write_results(tmp_path: Path) -> None:
    json_path, md_path = write_results(tmp_path, "2026-11-30-answers-x", ANSWERS, answers_markdown(ANSWERS))
    assert json.loads(json_path.read_text())["results"][0]["case_id"] == "a15"
    assert md_path.read_text().startswith("#")


def test_answers_markdown_says_whether_grounding_was_on_and_shows_cited_by_model() -> None:
    md = answers_markdown(ANSWERS)
    assert "Grounding: on" in md
    assert "| cited by the model (info) | 50% |" in md
    assert "Grounding: off (prompt only)" in answers_markdown(dataclasses.replace(ANSWERS, grounding=False))
