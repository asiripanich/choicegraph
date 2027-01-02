"""Each pull request writes its changes in a file of its own, and a release joins them (see scripts/changes.py)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("changes", ROOT / "scripts" / "changes.py")
changes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changes)


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def city(root):
    write(
        root,
        {
            "CHANGELOG.md": "# Changelog\n\nAll changes.\n\n## 0.8.0 (2027-01-02)\n\n### Python\n\n- **Old.** Was there.\n",
            "changes/README.md": "# How\n",
            "changes/b-map.md": "### The app\n\n- **A map.** See [it](docs/ui.md).\n\n### Repairs\n\n- **A fix.** Done.\n",
            "changes/a-bus.md": "### The app\n\n- **A bus.** It runs,\n  and stops.\n\n### Results that change\n\n- **More trips.** By 1%.\n",
            "docs/whats-new/next-map.md": "## A map\n\nLook at it.\n",
        },
    )


def test_every_file_can_be_joined_and_nobody_writes_in_the_changelog():
    found = [
        f"{p.name}: {said}" for p in changes.change_files() + changes.feature_files() for said in changes.problems(p)
    ]
    assert not found, "\n".join(found)
    assert "## Unreleased" not in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), (
        "write your change in a file of its own in changes/, not in CHANGELOG.md (changes/README.md)"
    )


@pytest.mark.parametrize(
    "name, text, said",
    [
        ("My_map.md", "### The app\n\n- **A map.**\n", "small letters"),
        ("map.md", "- **A map.**\n", "start with a section"),
        ("map.md", "### The app\n\n- **A map.**\n\n## 0.9\n", "no larger heading"),
        ("map.md", "### The app\n\nA map.\n", '"The app" must be a list'),
        ("next-map.md", "# A map\n\nLook.\n", "own `## Heading`"),
    ],
)
def test_what_cannot_be_joined_is_said(tmp_path, name, text, said):
    write(tmp_path, {name: text})
    assert any(said in problem for problem in changes.problems(tmp_path / name))


def test_a_release_moves_every_file_into_the_changelog_and_whats_new(tmp_path):
    city(tmp_path)
    said = changes.release("0.9.0", "2027-02-01", tmp_path)
    assert said.startswith("2 changes and 1 features") and "index.md" in said
    assert (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8") == (
        "# Changelog\n\nAll changes.\n\n## 0.9.0 (2027-02-01)\n\n### Results that change\n\n- **More trips.** By 1%.\n\n"
        "### The app\n\n- **A bus.** It runs,\n  and stops.\n- **A map.** See [it](docs/ui.md).\n\n"
        "### Repairs\n\n- **A fix.** Done.\n\n## 0.8.0 (2027-01-02)\n\n### Python\n\n- **Old.** Was there.\n"
    )
    page = tmp_path / "docs" / "whats-new" / "0.9.md"
    assert page.read_text(encoding="utf-8") == "# What's new in 0.9\n\n## A map\n\nLook at it.\n"
    assert changes.change_files(tmp_path) == changes.feature_files(tmp_path) == []
    with pytest.raises(SystemExit, match="nothing to release"):
        changes.release("0.9.1", "2027-02-02", tmp_path)

    # a later one adds to the page that is there
    write(
        tmp_path,
        {"changes/c.md": "### Python\n\n- **New.** Yes.\n", "docs/whats-new/next-c.md": "## New in Python\n\nYes.\n"},
    )
    assert "index.md" not in changes.release("0.9.1", "2027-02-02", tmp_path)
    assert page.read_text(encoding="utf-8").endswith("Look at it.\n\n## New in Python\n\nYes.\n")


def test_the_docs_of_main_show_what_is_not_released(tmp_path):
    index = (ROOT / "docs" / "whats-new" / "index.md").read_text(encoding="utf-8")
    assert changes.into_docs("whats-new/index", index, tmp_path) == index
    assert changes.into_docs("whats-new/changelog", "old", tmp_path) == "old"
    city(tmp_path)
    shown = changes.into_docs("whats-new/index", index, tmp_path)
    assert "[what comes next](next.md)" in shown and ":hidden:\n\nNext <next>\n" in shown
    page = (ROOT / "docs" / "whats-new" / "changelog.md").read_text(encoding="utf-8")
    log = changes.into_docs("whats-new/changelog", page, tmp_path)
    above, _, rest = log.partition("## Not released yet\n\n### Results that change")
    assert ":end-line: 4\n" in above and ":start-line: 4\n" in rest and "[it](../ui.md)" in rest
    assert changes.into_docs("whats-new/next", "What comes next\n", tmp_path).endswith("## A map\n\nLook at it.")
