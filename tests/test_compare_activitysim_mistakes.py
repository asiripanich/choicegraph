"""choicegraph compare activitysim: what a user can do wrong in a project, and that no such mistake passes for a fault of
ActivitySim's, for nothing, or for a model that could not be compared. Each test makes one in a small project."""

import pytest

from choicegraph.errors import DataError
from choicegraph.extensions.activitysim.compare.comparison import compare
from compared_project import N, make, write_run

TRAVEL = "packages/travel/"
MEMBERS = "[(i + 1) // 2 for i in people]"  # in data.py: the household of each person


def _change(folder, *changes):
    """The project with each (file, old, new) done in it."""
    for file, old, new in changes:
        text = (folder / file).read_text()
        assert text.count(old) == 1, (file, old)
        (folder / file).write_text(text.replace(old, new))
    return folder


def _differing(found) -> dict[str, int]:
    return {m.step: m.faults for m in found.models if m.differs}


# ---------------------------------------------------------------- the inputs
def test_a_wrong_home_and_a_wrong_household_show_in_their_links(tmp_path):
    """The tables take the links from ActivitySim before the first model, so that no choice would show them."""
    project = _change(
        make(tmp_path / "p"),
        ("data.py", "[zones[i % 4] for i in ids]", "[zones[(i + 1) % 4] for i in ids]"),
        ("data.py", MEMBERS, f"[{N} + 1 - (i + 1) // 2 for i in people]"),
    )
    found = compare(write_run(tmp_path / "run"), project)
    assert {(c.table, c.column): c.differ.height for c in found.columns} == {
        ("households", "home_zone_id"): N,
        ("persons", "household"): 2 * N,
    }
    assert found.unexplained and not _differing(found)


@pytest.mark.parametrize(
    "changes, said",
    [
        (
            [
                ("list(range(1, 2 * 120 + 1))", "list(range(1, 2 * 120 + 2))"),
                (MEMBERS, f"[min((i + 1) // 2, {N}) for i in people]"),
            ],
            "1 persons of its households in .* such as 241",
        ),
        (
            [("zones = [11, 12, 13, 14]", "zones = [11, 12, 13, 14, 15]"), ("[1, 2, 3, 4]", "[1, 2, 3, 4, 5]")],
            "1 zones in the project's inputs .* such as 15",
        ),
    ],
)
def test_persons_and_zones_that_the_run_does_not_have_are_refused(tmp_path, changes, said):
    """They would be gone without a word when the tables are set to ActivitySim's."""
    project = _change(make(tmp_path / "p"), *(("data.py", *change) for change in changes))
    with pytest.raises(DataError, match=said):
        compare(write_run(tmp_path / "run"), project)
