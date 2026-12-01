"""The documents the assistant answers from: `<corpus>/<source>/**/*.md` and OpenAPI `*.json`.

A JSON file must be an OpenAPI document; it is rendered to markdown on load (`openapi.py`), and keeps
its own path, so citations name the file that is really in the corpus. A `*.pt-BR.md` file is
Portuguese, which picks its full-text configuration; everything else is English.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Literal

from prosa_knowledge.openapi import render_openapi

Language = Literal["english", "portuguese"]


@dataclass(frozen=True)
class SourceDocument:
    source: str
    path: str
    title: str
    text: str
    language: Language = "english"

    @cached_property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def load_corpus(root: Path) -> list[SourceDocument]:
    """Read every markdown and OpenAPI file under each source directory of `root`, sorted by path."""
    docs: list[SourceDocument] = []
    for source_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        files = sorted(
            (f for f in source_dir.rglob("*") if f.is_file() and f.suffix in (".md", ".json")),
            key=lambda f: f.relative_to(source_dir).as_posix(),
        )
        for file in files:
            relative = file.relative_to(source_dir).as_posix()
            name = f"{source_dir.name}/{relative}"
            try:
                raw = file.read_text(encoding="utf-8")
            except UnicodeDecodeError as e:
                raise ValueError(f"{name} is not valid UTF-8: {e}") from e
            text = _openapi_markdown(raw, name) if file.suffix == ".json" else raw
            language: Language = "portuguese" if file.name.endswith(".pt-BR.md") else "english"
            docs.append(
                SourceDocument(
                    source=source_dir.name,
                    path=relative,
                    title=_title(text, file),
                    text=text,
                    language=language,
                )
            )
    return docs


def _openapi_markdown(raw: str, name: str) -> str:
    try:
        spec = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"{name} is not valid JSON: {e}") from e
    if not isinstance(spec, dict) or "openapi" not in spec or "paths" not in spec:
        raise ValueError(f"{name} is not an OpenAPI document (no `openapi` and `paths`)")
    try:
        return render_openapi(spec)
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"{name} is not an OpenAPI document this loader can render: {e!r}") from e


def _title(text: str, file: Path) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return file.stem
