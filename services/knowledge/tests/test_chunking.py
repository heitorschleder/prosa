from prosa_knowledge.chunking import Chunk, chunk_markdown


def test_heading_path() -> None:
    md = "# Vintem\n\nIntro.\n\n## Running\n\nRun it.\n\n### Ports\n\n3400.\n\n## Tests\n\nGradle.\n"
    chunks = chunk_markdown(md, title="Vintem README")
    assert [c.heading for c in chunks] == [
        "Vintem README",
        "Vintem README > Running",
        "Vintem README > Running > Ports",
        "Vintem README > Tests",
    ]
    assert [c.ordinal for c in chunks] == [0, 1, 2, 3]
    assert chunks[2].text == "3400."


def test_preamble_before_first_heading() -> None:
    chunks = chunk_markdown("Some preamble.\n\n## Usage\n\nUse it.\n", title="Doc")
    assert chunks[0] == Chunk(ordinal=0, heading="Doc", text="Some preamble.")
    assert chunks[1].heading == "Doc > Usage"


def test_heading_inside_code_fence_is_not_a_split() -> None:
    md = "## Run\n\n```bash\n# start the stack\ndocker compose up\n```\n"
    chunks = chunk_markdown(md, title="Doc")
    assert len(chunks) == 1
    assert "# start the stack" in chunks[0].text


def test_long_section_splits_on_paragraphs() -> None:
    paragraphs = [c * 700 for c in "abc"]
    md = "## Long\n\n" + "\n\n".join(paragraphs) + "\n"
    chunks = chunk_markdown(md, title="Doc", max_chars=1500)
    assert len(chunks) == 2
    assert {c.heading for c in chunks} == {"Doc > Long"}
    assert all(len(c.text) <= 1500 for c in chunks)
    assert "".join(c.text for c in chunks).replace("\n", "") == "".join(paragraphs)


def test_oversize_fence_kept_whole() -> None:
    fence = "```\n" + "\n\n".join(["x" * 600] * 4) + "\n```"
    md = "## Code\n\nBefore.\n\n" + fence + "\n\nAfter.\n"
    chunks = chunk_markdown(md, title="Doc", max_chars=1500)
    assert any(c.text == fence for c in chunks)
    assert all(c.text.count("```") in (0, 2) for c in chunks)


def test_empty_sections_dropped() -> None:
    chunks = chunk_markdown("# Title\n\n## Empty\n\n## Full\n\nText.\n", title="Doc")
    # A level-1 heading is the document's own title: the path starts again from `title`.
    assert [c.heading for c in chunks] == ["Doc > Full"]


def test_oversize_paragraph_is_wrapped_on_spaces() -> None:
    words = " ".join(["ledger"] * 400)  # one 2799-char paragraph, no blank lines
    chunks = chunk_markdown("## Wall\n\n" + words + "\n", title="Doc", max_chars=1000)
    assert len(chunks) == 3
    assert all(len(c.text) <= 1000 for c in chunks)
    assert " ".join(c.text for c in chunks).split() == words.split()


def test_later_level1_headings_start_a_new_part() -> None:
    # Study guides have one "# Part" per service; the first level-1 heading is the title.
    markdown = "# Guide\n\nintro\n\n# Payments\n\nabout\n\n## States\n\nx\n\n# Wallet\n\n## States\n\ny\n"
    headings = [c.heading for c in chunk_markdown(markdown, title="Guide")]
    assert headings == [
        "Guide",
        "Guide > Payments",
        "Guide > Payments > States",
        "Guide > Wallet > States",
    ]
