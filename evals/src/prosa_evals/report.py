"""Markdown tables for the README and the terminal, JSON for the record."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from prosa_evals.answers import CHECKS, AnswerReport, CaseResult
from prosa_evals.retrieval import MODES, RetrievalReport

EXCERPT_CHARS = 160


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def retrieval_markdown(r: RetrievalReport) -> str:
    k = r.k
    lines = [
        f"# Retrieval: {r.cases} questions, embeddings `{r.embed_model}`, top {k} passages",
        "",
        f"| Mode | hit@1 | hit@{k} | recall@{k} | MRR |",
        "|---|---|---|---|---|",
    ]
    for mode in MODES:
        s = r.by_mode[mode]
        lines.append(f"| {mode} | {_pct(s.hit1)} | {_pct(s.hit_k)} | {_pct(s.recall_k)} | {s.mrr:.2f} |")
    lines += ["", "MRR by question type:", "", "| Type | " + " | ".join(MODES) + " |"]
    lines.append("|---" * (len(MODES) + 1) + "|")
    counts = r.tag_counts
    for tag, by_mode in r.by_tag.items():
        lines.append(
            f"| {tag} ({counts[tag]}) | " + " | ".join(f"{by_mode[m].mrr:.2f}" for m in MODES) + " |"
        )
    lines += ["", f"No relevant passage in the top {k}:", ""]
    for mode in MODES:
        lines.append(f"- {mode}: {', '.join(r.misses[mode]) or 'none'}")
    return "\n".join(lines) + "\n"


def answers_markdown(r: AnswerReport) -> str:
    lines = [
        f"# Answers: `{r.model}`, prompt `{r.prompt_sha}`",
        "",
        f"{r.cases} cases, {r.repeats} run(s) each. Passed every check: **{_pct(r.pass_rate)}**."
        f" Model errors: {r.errors}. Refunds executed: {r.refunds_executed}."
        f" Median time per turn: {r.median_seconds:.1f} s.",
        "",
        'Grounding: on (forced search on Ollama, "Documents searched:" line).'
        if r.grounding
        else "Grounding: off (prompt only).",
        "",
        "| Check | Pass rate |",
        "|---|---|",
    ]
    lines += [f"| {name} | {_pct(r.check_rates[name])} |" for name in CHECKS if name in r.check_rates]
    if "cited_by_model" in r.check_rates:
        lines.append(f"| cited by the model (info) | {_pct(r.check_rates['cited_by_model'])} |")
    lines += ["", "| Case type | Passed |", "|---|---|"]
    lines += [f"| {tag} | {_pct(rate)} |" for tag, rate in r.by_tag.items()]
    # Runs that failed the same way are listed once (Ollama at temperature 0 repeats itself exactly).
    groups: dict[tuple[str, str, str], list[CaseResult]] = {}
    for res in r.results:
        if not res.passed:
            why = res.error or ", ".join(name for name, ok in res.checks.items() if ok is False)
            excerpt = " ".join(res.reply.split())[:EXCERPT_CHARS]
            groups.setdefault((res.case_id, why, excerpt), []).append(res)
    lines += ["", "Failed:", ""] if groups else []
    for (case_id, why, excerpt), runs in groups.items():
        tools = ", ".join(c["name"] for c in runs[0].tool_calls) or "no tools"
        label = "run" if len(runs) == 1 else "runs"
        numbers = ", ".join(str(res.repeat) for res in runs)
        lines.append(f"- `{case_id}` {label} {numbers}: {why} ({tools}). “{excerpt}”")
    return "\n".join(lines) + "\n"


def to_json(report: AnswerReport | RetrievalReport) -> str:
    return json.dumps(dataclasses.asdict(report), ensure_ascii=False, indent=2) + "\n"


def write_results(
    directory: Path, stem: str, report: AnswerReport | RetrievalReport, markdown: str
) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    json_path, md_path = directory / f"{stem}.json", directory / f"{stem}.md"
    json_path.write_text(to_json(report), encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    return json_path, md_path
