"""A docs page is short enough to read: what fewer readers need goes in a fold, or on a page under it."""

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
MOST = 2_500  # words in view: ten minutes of reading
REFERENCE = {"calibration-file.md", "cli.md", "models/call.md", "models/spec.md"}  # searched, not read through


def in_view(page: str) -> int:
    page = re.sub(r"(?ms)^(`{3,}).*?^\1\s*$", "", page)  # code, figures and menus
    return len(re.sub(r"(?s)<details>.*?</details>", "", page).split())


def test_what_counts_as_in_view() -> None:
    fold = "<details>\n<summary>More</summary>\n\nfour words are folded\n\n</details>\n"
    assert in_view(f"# One title\n\n```yaml\na: 1\n```\n\nand three words\n\n{fold}") == 6


def test_a_page_is_short_enough_to_read() -> None:
    pages = {
        p.relative_to(DOCS).as_posix(): in_view(p.read_text(encoding="utf-8"))
        for p in DOCS.glob("**/*.md")
        if "_generated" not in p.parts
    }
    assert set(pages) >= REFERENCE, "a page of REFERENCE is not there"
    long = {name: words for name, words in pages.items() if words > MOST and name not in REFERENCE}
    assert not long, f"over {MOST:,} words in view, so move some to a fold or to a page of its own: {long}"
