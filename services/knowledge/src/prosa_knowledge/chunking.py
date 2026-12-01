"""Markdown-aware chunking: one chunk per heading section, long sections split on paragraphs."""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    heading: str
    text: str


def chunk_markdown(markdown: str, *, title: str, max_chars: int = 1500) -> list[Chunk]:
    """Split a markdown document into chunks that carry their heading path.

    The first level-1 heading is the document's own title, so the path starts from `title`; a later
    one starts a part (study guides have one per service) that heads the path; deeper headings
    (`##` to `####`) extend it, e.g. ``"Vintém README > Running locally > Ports"``.
    Headings inside fenced code are text. A section longer than `max_chars` is split between
    paragraphs; a fenced code block is never split, even when it alone exceeds `max_chars`.
    """
    chunks: list[Chunk] = []
    for path, lines in _sections(markdown):
        heading = " > ".join([title, *path])
        for piece in _pack(_blocks(lines), max_chars):
            chunks.append(Chunk(ordinal=len(chunks), heading=heading, text=piece))
    return chunks


def _sections(markdown: str) -> list[tuple[list[str], list[str]]]:
    sections: list[tuple[list[str], list[str]]] = [([], [])]
    part: list[str] = []  # a later level-1 heading: one part of a multi-part guide
    path: list[str] = []
    seen_title = False
    in_fence = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match:
            level = len(match.group(1))
            if level == 1:
                part = [match.group(2)] if seen_title else []
                seen_title = True
                path = []
            else:
                path = [*path[: level - 2], match.group(2)]
            sections.append(([*part, *path], []))
        else:
            sections[-1][1].append(line)
    return sections


def _blocks(lines: list[str]) -> list[tuple[str, bool]]:
    """Paragraphs and fenced code blocks, as (text, is_fence)."""
    blocks: list[tuple[str, bool]] = []
    current: list[str] = []
    in_fence = False

    def flush(is_fence: bool) -> None:
        text = "\n".join(current).strip()
        if text:
            blocks.append((text, is_fence))
        current.clear()

    for line in lines:
        if _FENCE.match(line):
            if in_fence:
                current.append(line)
                flush(True)
            else:
                flush(False)
                current.append(line)
            in_fence = not in_fence
        elif not in_fence and not line.strip():
            flush(False)
        else:
            current.append(line)
    flush(in_fence)
    return blocks


def _pack(blocks: list[tuple[str, bool]], max_chars: int) -> list[str]:
    pieces: list[str] = []
    current = ""
    for text, is_fence in blocks:
        parts = [text] if is_fence or len(text) <= max_chars else _hard_split(text, max_chars)
        for part in parts:
            if current and len(current) + 2 + len(part) <= max_chars:
                current += "\n\n" + part
            else:
                if current:
                    pieces.append(current)
                current = part
    if current:
        pieces.append(current)
    return pieces


def _hard_split(text: str, max_chars: int) -> list[str]:
    """Split an oversize paragraph on line breaks, then on spaces, then anywhere."""
    out: list[str] = []
    current = ""
    for line in text.splitlines():
        while len(line) > max_chars:
            cut = line.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            if current:
                out.append(current)
                current = ""
            out.append(line[:cut].rstrip())
            line = line[cut:].lstrip()
        if current and len(current) + 1 + len(line) <= max_chars:
            current += "\n" + line
        else:
            if current:
                out.append(current)
            current = line
    if current:
        out.append(current)
    return out
