"""Every runnable example folder under examples/ is explained on docs/examples.md and linked by examples/README.md."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def examples() -> list[str]:
    """Each example's folder under examples/: the MTC ones are a level down, in examples/mtc."""
    folders = sorted(p for p in (ROOT / "examples").iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
    return [
        inner.relative_to(ROOT / "examples").as_posix()
        for folder in folders
        for inner in (sorted(p for p in folder.iterdir() if p.is_dir()) if folder.name == "mtc" else [folder])
    ]


def test_every_example_is_on_the_examples_page() -> None:
    page = (ROOT / "docs" / "examples.md").read_text(encoding="utf-8")
    missing = [name for name in examples() if f"\n## {name}\n" not in page]
    assert examples(), "no examples found"
    assert not missing, f"docs/examples.md has no section for: {missing}"


def test_the_readme_of_the_examples_folder_links_every_example() -> None:
    readme = (ROOT / "examples" / "README.md").read_text(encoding="utf-8")
    missing = [name for name in examples() if f"]({name})" not in readme]
    assert not missing, f"examples/README.md does not link: {missing}"


def test_each_example_section_has_the_four_parts() -> None:
    page = (ROOT / "docs" / "examples.md").read_text(encoding="utf-8")
    for part in ("**What it shows.**", "**What to look at.**", "**How to run it.**", "**Expected output.**"):
        assert page.count(part) >= len(examples()), part
