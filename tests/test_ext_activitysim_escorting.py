"""School escorting: the participants step and the three MTC specs."""

import types
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph import compile_model, load_spec
from choicegraph.extensions.activitysim import escorting
from choicegraph.spec import SpecError

MODELS = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/mtc/packages/activitysim/models"


class World:
    def __init__(self):
        self.links: dict[str, dict[int, int]] = {}
        self.closed: dict[str, set[int]] = {}

    def link(self, name, frm, to, year):
        self.links.setdefault(name, {}).update(zip(frm.tolist(), to.tolist(), strict=True))

    def unlink(self, name, frm, year):
        self.closed.setdefault(name, set()).update(frm.tolist())


def run(persons):
    world = World()
    ctx = types.SimpleNamespace(table=lambda name: persons, world=world, year=2025)
    escorting.participants(ctx)
    return world


PERSONS = pl.DataFrame(
    {
        # household 1: three children to escort plus an older one, two parents and a grandparent
        # household 2: a child who stays home (cdap H), so no links
        "person_id": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
        "household": [1, 1, 1, 1, 1, 1, 1, 1, 2, 2],
        "is_student": [True, True, True, True, True, False, False, False, True, False],
        "age": [12, 7, 9, 7, 16, 40, 44, 70, 8, 35],
        "cdap_activity": ["M", "M", "M", "M", "M", "M", "H", "H", "H", "M"],
        "ptype": [7, 7, 7, 7, 6, 1, 1, 5, 7, 1],
        "sex": [1, 2, 1, 2, 1, 2, 1, 1, 1, 2],
    }
)


def test_children_youngest_first_and_chauffeurs_by_type_sex_and_age():
    w = run(PERSONS)
    # 7 and 7 (person 2 before 4), then 9; 12 is a fourth child and 16 is too old
    assert {k: v for k, v in w.links.items() if k.startswith("households.child")} == {
        "households.child1": {1: 2},
        "households.child2": {1: 4},
        "households.child3": {1: 3},
    }
    # weights: person 8 (retired) 100*5+10+1 = 511, person 6 (woman) 100+20+1 = 121, person 7 (man) 111;
    # the 16-year-old is not over 18
    assert w.links["households.chauf1"] == {1: 8}
    assert w.links["households.chauf2"] == {1: 6}
    assert w.closed["households.child1"] == {1}  # links last for the year


def test_missing_person_columns_are_named():
    with pytest.raises(SpecError, match="sex"):
        run(PERSONS.drop("sex"))


@pytest.mark.parametrize("stage", ["outbound", "inbound", "outbound_cond"])
def test_mtc_specs_compile(stage):
    model = load_spec(MODELS / f"school_escorting_{stage}.yaml")
    assert model.alternatives_from == "escort_alts"
    compile_model(model)
