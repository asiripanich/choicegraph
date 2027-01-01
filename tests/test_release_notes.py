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
        ("[Full changelog]", "## 🙏 Thanks\n\n- Ann repaired the table.\n\n[Full changelog]", "a line of thanks"),
        ("## ⚠️", "## ⚡ Speed and memory\n\nFast.\n\n## ⚠️", "needs a table"),
    ],
)
def test_what_is_not_in_the_layout_is_said(old, new, said):
    assert old in GOOD
    assert any(said in problem for problem in notes.problems("0.9.1", GOOD.replace(old, new)))


def test_a_contributor_is_thanked_by_name_with_the_pull_request():
    line = "- **@ann-b** repaired the table ([#12](https://github.com/asiripanich/choicegraph/pull/12))"
    text = GOOD.replace("[Full changelog]", f"## 🙏 Thanks\n\n{line}\n\n[Full changelog]")
    assert notes.problems("0.9.1", text) == []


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


class GitHub:
    """main, newest commit first, as (commit, version, what passed on it), and what is sent to GitHub."""

    def __init__(self, monkeypatch, main, tags=(), releases=(), event="push"):
        self.main, self.tags, self.releases, self.event, self.sent = main, tags, list(releases), event, []
        monkeypatch.setattr(notes, "github", self.answer)
        monkeypatch.setattr(notes, "git", self.git)
        monkeypatch.setattr(notes, "read", lambda version: GOOD)

    def git(self, command, *arguments):
        if command == "rev-list":
            return "\n".join(commit for commit, _, _ in self.main)
        version = next(v for commit, v, _ in self.main if arguments == (f"{commit}:pyproject.toml",))
        return f'[project]\nversion = "{version}"'

    def answer(self, path, method="GET", data=None):
        if method != "GET":
            self.sent.append((method, data))
            return {"html_url": "the address"}
        if "/releases?" in path:
            return self.releases
        if "/matching-refs/" in path:
            return [{"ref": f"refs/tags/v{version}"} for version in self.tags]
        workflow, commit = re.search(r"workflows/(.+)/runs\?head_sha=(\w+)&", path).groups()
        done = next(done for name, _, done in self.main if name == commit)
        return {"workflow_runs": [{"event": self.event}] if workflow in done else []}


OURS = notes.our_version((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
ALL = notes.WORKFLOWS


@pytest.mark.parametrize(
    "main, commit",
    [
        ([("b", OURS, ALL), ("a", "0.0.1", ALL)], "b"),
        ([("c", OURS, ()), ("b", OURS, ALL), ("a", "0.0.1", ALL)], "b"),  # only documentation after it, or a red test
        ([("c", OURS, ALL), ("b", OURS, ALL), ("a", "0.0.1", ALL)], "c"),  # a repair moves the draft
        ([("b", OURS, ALL[:1]), ("a", "0.0.1", ALL)], None),  # the browser tests are not done
        ([("b", OURS, ()), ("a", "0.0.1", ALL)], None),  # never a commit of another version
    ],
)
def test_the_draft_is_of_the_newest_commit_with_the_version_that_passed(monkeypatch, main, commit):
    github = GitHub(monkeypatch, main)
    said = notes.draft_ours()
    if commit is None:
        assert github.sent == [] and said.startswith("No draft")
        with pytest.raises(SystemExit, match="start them on main"):
            notes.draft_named(OURS, GOOD)
    else:
        assert [(method, data["target_commitish"], data["draft"]) for method, data in github.sent] == [
            ("POST", commit, True)
        ]
        assert "the address" in said


def test_nothing_is_done_once_the_version_is_out(monkeypatch):
    github = GitHub(monkeypatch, [("b", OURS, ALL)], tags=[OURS])
    assert notes.draft_ours() == f"Nothing to do: {OURS} is out."
    with pytest.raises(SystemExit, match="a tag v"):
        notes.draft_named(OURS, GOOD)
    assert github.sent == []


def test_the_tests_of_a_pull_request_are_not_enough(monkeypatch):
    github = GitHub(monkeypatch, [("b", OURS, ALL)], event="pull_request")
    assert notes.draft_ours().startswith("No draft") and github.sent == []


def test_a_named_version_must_be_ours_or_out(monkeypatch):
    github = GitHub(monkeypatch, [("b", OURS, ALL)], releases=[{"tag_name": "v0.0.1", "id": 1, "draft": False}])
    with pytest.raises(SystemExit, match="pyproject.toml has version"):
        notes.draft_named("9.9.9", GOOD)
    notes.draft_named("0.0.1", GOOD)
    assert github.sent == [("PATCH", {"body": GOOD})]
