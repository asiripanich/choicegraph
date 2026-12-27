"""The notes of every release follow one layout, and putting them on GitHub never publishes (see scripts/release_notes.py)."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

GOOD = """Fixes a table.

## 🐛 Fixes

- **Compare:** the table is right.

## ⚠️ Results that can change

- None. Runs are not affected.

[Full changelog](https://github.com/asiripanich/choicegraph/blob/v0.9.1/CHANGELOG.md)
"""


@pytest.mark.parametrize("version", notes.versions())
def test_the_notes_of_a_release_follow_the_layout(version):
    assert notes.problems(version, (notes.NOTES / f"{version}.md").read_text(encoding="utf-8")) == []


def test_every_release_of_the_changelog_has_notes():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    dated = re.findall(r"^## (\d+\.\d+\.\d+) \(\d{4}-\d\d-\d\d\)", changelog, flags=re.M)
    assert dated and set(dated) == set(notes.versions())


def test_the_template_has_every_section_in_order():
    template = (notes.NOTES / "TEMPLATE.md").read_text(encoding="utf-8")
    assert tuple(re.findall(r"^## (.+)", template, flags=re.M)) == notes.SECTIONS
    # but for what is left to fill in, it is as the check wants it
    assert notes.problems("X.Y.Z", template) == ["a comment or an X.Y of the template is left"]


def test_good_notes_pass():
    assert notes.problems("0.9.1", GOOD) == []


@pytest.mark.parametrize(
    "old, new, said",
    [
        ("Fixes a table.", "Fixes a table. And more.", "start with one sentence"),
        ("## 🐛 Fixes", "## Fixes", '"Fixes" is not a section'),
        ("## 🐛 Fixes", "## 🚧 Known problems", "in this order"),
        ("- **Compare:** the table is right.\n", "", "is empty"),
        ("the table is right.", "the table\n  is right.", "line 6 goes on"),
        ("## ⚠️ Results that can change\n\n- None. Runs are not affected.\n\n", "", "also when none can"),
        ("blob/v0.9.1", "blob/v0.9.0", "the last line"),
        ("the table is right.", "the table is right ([how](docs/ui.md)).", "whole https:// address"),
        (
            "the table is right.",
            "is right ([how](https://cg.amarin.dev/stable/ui.html)).",
            "a page of https://cg.amarin.dev/0.9.1/",
        ),
        ("## 🐛 Fixes", "## ✨ Highlights", "links to its guide"),
        ("## ⚠️", "## ⚡ Speed and memory\n\nFast.\n\n## ⚠️", "needs a table"),
    ],
)
def test_what_is_not_in_the_layout_is_said(old, new, said):
    assert old in GOOD
    assert any(said in problem for problem in notes.problems("0.9.1", GOOD.replace(old, new)))


def test_seven_highlights_are_too_many():
    bullet = "- **Compare:** the table is right ([how](https://cg.amarin.dev/0.9.1/ui.html))\n"
    text = GOOD.replace("## 🐛 Fixes", "## ✨ Highlights\n\n" + bullet * 7 + "\n## 🐛 Fixes")
    assert [p for p in notes.problems("0.9.1", text) if "7 highlights are too many" in p]


def test_a_new_release_is_a_draft_and_one_that_is_out_changes_only_its_text():
    out = {"tag_name": "v0.9.0", "id": 1, "draft": False}
    method, path, data = notes.request("0.9.1", GOOD, "abc", [out])
    assert (method, path) == ("POST", "repos/asiripanich/choicegraph/releases")
    assert data["draft"] is True and data["target_commitish"] == "abc" and data["tag_name"] == "v0.9.1"

    waiting = {"tag_name": "v0.9.1", "id": 2, "draft": True}
    method, path, data = notes.request("0.9.1", GOOD, "abc", [out, waiting])
    assert (method, path) == ("PATCH", "repos/asiripanich/choicegraph/releases/2")
    assert data == {"body": GOOD, "target_commitish": "abc"}

    assert notes.request("0.9.0", GOOD, "abc", [out])[2] == {"body": GOOD}


@pytest.mark.parametrize(
    "version, tags, passed, said",
    [
        ("9.9.9", [], 1, "pyproject.toml has version"),
        (None, ["v"], 1, "a tag v"),
        (None, [], 0, "have not passed"),
        (None, [], 1, None),
    ],
)
def test_a_draft_waits_for_the_version_and_the_tests(monkeypatch, version, tags, passed, said):
    ours = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), flags=re.M).group(1)

    def github(path, method="GET", data=None):
        assert method == "GET"
        return {"total_count": passed} if "/actions/" in path else [{"ref": f"refs/tags/{t}{ours}"} for t in tags]

    monkeypatch.setattr(notes, "github", github)
    if said is None:
        return notes.ready_to_release(ours, "abc")
    with pytest.raises(SystemExit, match=said):
        notes.ready_to_release(version or ours, "abc")
