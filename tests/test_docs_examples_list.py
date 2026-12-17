"""Every runnable example folder under examples/ is explained on docs/examples.md."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_example_is_on_the_examples_page() -> None:
    folders = sorted(p.name for p in (ROOT / "examples").iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
    page = (ROOT / "docs" / "examples.md").read_text()
    missing = [name for name in folders if f"## {name}" not in page]
    assert folders, "no examples found"
    assert not missing, f"docs/examples.md has no section for: {missing}"


def test_each_example_section_has_the_four_parts() -> None:
    page = (ROOT / "docs" / "examples.md").read_text()
    for part in ("**What it shows.**", "**What to look at.**", "**How to run it.**", "**Expected output.**"):
        assert page.count(part) >= len(list((ROOT / "examples").glob("*/"))), part
