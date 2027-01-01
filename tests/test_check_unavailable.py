"""`choicegraph check` points at a coefficient of -999 or lower that a spec uses: such a term computes
utilities for an alternative that can never win, where `availability:` skips it."""

from choicegraph.core.check.graph import describe
from citydata import copy_with_destination


def _notes(g) -> list[str]:
    return [n for n in g.notes if "at or below -999" in n]


def test_check_notes_a_used_coefficient_at_minus_999(tmp_path):
    proj = copy_with_destination(tmp_path / "proj")
    assert not _notes(describe(proj))
    csv = proj / "packages" / "travel" / "models" / "tour_destination.csv"
    csv.write_text("name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,-999,\nb_cbd,x,-1000,\nunused,*,-999,\n")
    g = describe(proj)
    (note,) = _notes(g)  # none on a coefficient that the spec does not use
    assert "tour_destination: coefficient b_cbd is at or below -999 in 2 rows of tour_destination.csv" in note
    assert "availability:" in note and not g.problems
