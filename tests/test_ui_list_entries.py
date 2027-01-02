"""`ui/list_entries.py`: an entry put into a list of a settings file, or taken out, with every other line as it was."""

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui.list_entries import with_entry, without_entry

FILE = """# what it is for
description: two
parameters:   # what may move
  # the trains
  - rows: {tour_mode: "asc[*/train]"}   # one cell
    group: alt

  # the buses,
  # all of them
  - rows:
      tour_mode: "asc[*/bus]"
    move: [-2, 2]
    # as far as they go

# how
passes: 3
"""
ENTRY = {"rows": {"tour_mode": "asc[*/bike]"}, "keep_sign": True}
SAID = ['  - rows: {tour_mode: "asc[*/bike]"}\n', "    keep_sign: true\n"]


def test_an_entry_goes_in_at_its_place_and_the_other_lines_stay():
    for at, before in ((None, "\n# how"), (0, "  # the trains"), (1, "  # the buses,")):
        out = with_entry(FILE, ("parameters",), ENTRY, at)
        cut = FILE.index(before)
        said = "".join(s.replace('"asc[*/bike]"', "'asc[*/bike]'") for s in SAID)
        assert out.replace('"asc[*/bike]"', "'asc[*/bike]'") == FILE[:cut] + said + FILE[cut:]


def test_an_entry_goes_out_with_the_comments_above_it():
    out = without_entry(FILE, ("parameters",), 0)
    assert "train" not in out and "# the buses,\n  # all of them\n  - rows:\n" in out and "passes: 3" in out
    out = without_entry(FILE, ("parameters",), 1)
    assert "bus" not in out and "as far" not in out and "# the trains" in out and "# how\npasses: 3" in out


def test_a_list_that_is_not_there_is_made_and_one_that_is_empty_goes():
    made = with_entry("description: a\n# last\n", ("parameters",), ENTRY)
    assert made.startswith("description: a\n# last\n\nparameters:\n  - rows: ")
    assert load_yaml(without_entry(made, ("parameters",), 0)) == {"description": "a"}
    assert with_entry("a: 1\nwatch: []\nb: 2\n", ("watch",), "modes") == "a: 1\nwatch:\n  - modes\nb: 2\n"


def test_a_list_on_one_line_and_an_entry_by_itself():
    assert with_entry("watch: [a, b]  # why\n", ("watch",), "c", 1) == "watch: [a, c, b]  # why\n"
    assert without_entry("watch: [a, b]\n", ("watch",), 0) == "watch: [b]\n"
    alone = "parameters:\n  rows: {m: a}\npasses: 2\n"
    assert load_yaml(with_entry(alone, ("parameters",), {"rows": {"m": "b"}})) == {
        "parameters": [{"rows": {"m": "a"}}, {"rows": {"m": "b"}}],
        "passes": 2,
    }


def test_a_list_inside_an_entry_of_a_list():
    run = "run:\n- accessibility\n- loop: feedback\n  steps:\n  - trips   # all\n  - assign\n- report\n"
    out = with_entry(run, ("run", 1, "steps"), "skims")
    assert out == run.replace("  - assign\n", "  - assign\n  - skims\n")
    assert without_entry(out, ("run", 1, "steps"), 2) == run
    assert with_entry(run, ("run",), "check", 1) == run.replace("- loop", "- check\n- loop")


def test_what_is_not_there_is_refused():
    for wrong in (
        lambda: without_entry(FILE, ("parameters",), 2),
        lambda: with_entry(FILE, ("parameters",), ENTRY, 3),
        lambda: with_entry(FILE, ("run", "steps"), "a"),
        lambda: with_entry("a: [", ("a",), "a"),
    ):
        with pytest.raises(EditError):
            wrong()
