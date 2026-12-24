"""`choicegraph lint` points at a coefficient of -999 or lower that a spec uses: such a term computes
utilities for an alternative that can never win, where `availability:` skips it."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph.core.lint.graph import describe  # noqa: E402
from test_core_logsums import project  # noqa: E402


def _notes(g) -> list[str]:
    return [n for n in g.notes if "at or below -999" in n]


def test_lint_notes_a_used_coefficient_at_minus_999(tmp_path):
    proj = project(tmp_path)
    assert not _notes(describe(proj))
    csv = proj / "packages" / "travel" / "models" / "tour_destination.csv"
    csv.write_text("name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,-999,\nb_cbd,x,-1000,\n")
    g = describe(proj)
    (note,) = _notes(g)
    assert "tour_destination: coefficient b_cbd is at or below -999 in 2 rows of tour_destination.csv" in note
    assert "availability:" in note and not g.problems


def test_lint_ignores_a_coefficient_the_spec_does_not_use(tmp_path):
    proj = project(tmp_path)
    csv = proj / "packages" / "travel" / "models" / "tour_destination.csv"
    csv.write_text("name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,0.0,\nunused,*,-999,\n")
    assert not _notes(describe(proj))
