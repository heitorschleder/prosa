"""The documents the assistant answers from: `<corpus>/<source>/**/*.md`."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path


@dataclass(frozen=True)
class SourceDocument:
    source: str
    path: str
    title: str
    text: str

    @cached_property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def load_corpus(root: Path) -> list[SourceDocument]:
    """Read every markdown file under each source directory of `root`, sorted by source and path."""
    docs: list[SourceDocument] = []
    for source_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for file in sorted(source_dir.rglob("*.md")):
            relative = file.relative_to(source_dir).as_posix()
            try:
                text = file.read_text(encoding="utf-8")
            except UnicodeDecodeError as e:
                raise ValueError(f"{source_dir.name}/{relative} is not valid UTF-8: {e}") from e
            docs.append(
                SourceDocument(source=source_dir.name, path=relative, title=_title(text, file), text=text)
            )
    return docs


def _title(text: str, file: Path) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return file.stem
