"""School escorting: the participants step and the three MTC specs."""

import re
import types
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.errors import SpecError
from choicegraph.extensions.activitysim import escorting
from choicegraph.extensions.activitysim.steps import STEPS
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec

MODELS = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/mtc/packages/activitysim/models"


class World:
    def __init__(self):
        self.links: dict[str, dict[int, int]] = {}

    def link(self, name, frm, to):
        self.links.setdefault(name, {}).update(zip(frm.tolist(), to.tolist(), strict=True))


def run(persons, **options):
    world = World()
    ctx = types.SimpleNamespace(table=lambda name: persons, world=world, options=options)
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


def test_who_is_escorted_and_by_whom_can_be_set():
    """ActivitySim's cut-off ages and weights (school_escorting.yaml)."""
    links = run(PERSONS, escortee_age_cutoff=9, chaperone_age_cutoff=43, person_weight=-1, gender_weight=3).links
    assert links == {  # 9 and older are too old, and so are 40 and younger; now the retired person comes last
        "households.child1": {1: 2},
        "households.child2": {1: 4},
        "households.chauf1": {1: 7},
        "households.chauf2": {1: 8},
    }
    for given, why in ({"age_wieght": 1}, "unknown: age_wieght"), ({"age_weight": "1"}, "is a number, not '1'"):
        with pytest.raises(SpecError, match=why):
            STEPS["school_escort_participants"].options(given, lambda name: None, "here")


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


def test_a_chauffeur_is_over_18():
    aged = lambda age: PERSONS.with_columns(age=pl.when(pl.col("person_id") == 8).then(age).otherwise("age"))
    assert run(aged(18)).links["households.chauf1"] == {1: 6}  # the next adult
    assert run(aged(19)).links["households.chauf1"] == {1: 8}


def test_children_are_dropped_off_nearest_school_first_and_picked_up_farthest_first():
    """One chauffeur takes three children both ways, 5, 20 and 10 minutes from home to school in the morning; the first
    one's school is 15 minutes away in the evening, which orders the pick-ups."""
    tables = {
        "households": pl.DataFrame({"hh": [1], "chauf1": [6], "chauf2": [7]}).with_columns(
            pl.Series(f"child{i}", [i]) for i in (1, 2, 3)
        ),
        "escort_alts": pl.DataFrame({"Alt": [9], "nbundles": [1]}).with_columns(
            pl.Series(name, [value]) for i in (1, 2, 3) for name, value in ((f"bundle{i}", 1), (f"chauf{i}", 2))
        ),
    }
    tables["households"] = tables["households"].with_columns(pl.lit(9).alias(link) for _, link in escorting.STAGES)
    keys = {"households": "hh", "tours": "tour", "escort_alts": "Alt"}
    ctx = types.SimpleNamespace(table=tables.__getitem__, key=keys.__getitem__)
    tours = pl.DataFrame({"tour": [11, 12, 13], "person": [1, 2, 3], "destination": [21, 22, 23]}).with_columns(
        tour_type=pl.lit("school"), tour_category=pl.lit("mandatory"), tour_num=1, start=8, end=15
    )
    times = pl.DataFrame({"child": [1, 2, 3], "outbound": [5.0, 20.0, 10.0], "inbound": [15.0, 20.0, 10.0]})
    b = escorting._bundles(ctx, times, tours)
    assert dict(b.select("direction", "escortees").iter_rows()) == {"outbound": [1, 3, 2], "inbound": [2, 1, 3]}


def test_missing_person_columns_are_named():
    with pytest.raises(SpecError, match="sex"):
        run(PERSONS.drop("sex"))


@pytest.mark.parametrize("stage", ["outbound", "inbound", "outbound_cond"])
def test_mtc_specs_compile(stage):
    model = load_spec(MODELS / f"school_escorting_{stage}.yaml")
    assert model.alternatives_from == "escort_alts"
    compile_model(model)


def _inbound_availability(text: str, **chooser) -> np.ndarray:
    """The inbound availability text bound to one household: a (157,) mask over escort_alts."""
    alts = pl.read_csv(MODELS / "school_escorting_alts.csv", comment_prefix="#").drop("Description")
    spec = parse_spec(
        {
            "model": "m",
            "unit": "households",
            "alternatives_from": "escort_alts",
            "alternatives": ["alt"],
            "utilities": ["alt.nbundles"],
            "availability": {"alt": text},
        }
    )
    columns = set(re.findall(r"chooser\.(\w+)", text))
    # a household whose two chauffeurs are workers at home, every other clause passing
    row = dict.fromkeys(columns, 0) | {
        "num_children_going_to_school": 3,
        "num_potential_chauffeurs": 2,
        "cdap_chauf1": "M",
        "cdap_chauf2": "M",
        "ptype_chauf1": 1,
        "ptype_chauf2": 1,
        "avail_multiple_bundles": True,
    }
    row |= chooser
    hh = pl.DataFrame({"household_id": [1], **{k: [v] for k, v in row.items()}})
    ctx = DataContext({"households": hh, "escort_alts": alts}, {"households": "household_id", "escort_alts": "Alt"})
    empty = pl.DataFrame({"name": [], "value": []}, schema={"name": pl.String, "value": pl.Float64})
    return compile_model(spec, empty).bind(ctx)._accumulate()[2][0]


def test_inbound_pure_escort_cannot_end_before_the_same_chauffeurs_ride_share():
    """Household 2612751 on full MTC: a ride share stretches the chauffeur's work tour to the later
    school end (19), so the pure escort that ends at 18 sat inside it and had no window."""
    source = load_spec(MODELS / "school_escorting_inbound.yaml").alternatives[0].available.source
    clauses = [
        f"not ((alt.chauf{i} == {ride} and alt.chauf{j} == {pure})"
        f" and chooser.pref_depart_time_school{j} < chooser.pref_depart_time_school{i})"
        for ride, pure in ((1, 2), (3, 4))
        for i in (1, 2, 3)
        for j in (1, 2, 3)
        if i != j
    ]
    assert len(clauses) == 12
    assert all(c in source for c in clauses)
    without = source
    for c in clauses:
        without = without.replace(f" and ({c})", "")
    assert len(without) < len(source)
    # child 1 rides along to a school that ends at 19 (the chauffeur works until 16, then 134 minutes away),
    # children 2 and 3 are pure-escort candidates with school ends at 18
    household = {
        "pref_depart_time_chauf1": 16,
        "pref_depart_time_chauf2": 16,
        "time_mand1_to_school1": 134,
        "time_mand2_to_school1": 134,
        "pref_depart_time_school1": 19,
        "pref_depart_time_school2": 18,
        "pref_depart_time_school3": 18,
    }
    alts = pl.read_csv(MODELS / "school_escorting_alts.csv", comment_prefix="#")
    chauf = alts.select("chauf1", "chauf2", "chauf3").to_numpy()
    before, after = _inbound_availability(without, **household), _inbound_availability(source, **household)
    removed = before & ~after
    assert removed.any() and not (after & ~before).any()
    for c in chauf[removed]:  # child 1 (school ends last) rides with a chauffeur who also pure-escorts child 2 or 3
        assert (c[0], c[1]) in ((1, 2), (3, 4)) or (c[0], c[2]) in ((1, 2), (3, 4))
    # the pure escort ending at 18 beside the ride share ending at 19 is out; the same hour is allowed
    out = [(r.tolist()) for r in chauf[removed]]
    assert [1, 2, 0] in out
    same = household | {"pref_depart_time_school2": 19, "pref_depart_time_school3": 19}
    assert np.array_equal(_inbound_availability(without, **same), _inbound_availability(source, **same))
