"""windows.household_overlaps: ActivitySim's time-window overlaps for joint tour models."""
from types import SimpleNamespace

import polars as pl

from choicegraph.extensions.activitysim.windows import household_overlaps, tour_overlaps


def ctx(persons, tours):
    tables = {"persons": persons, "tours": tours,
              "tdd_alts": pl.DataFrame({"start": [5, 5], "end": [5, 23]})}
    decl = SimpleNamespace(entities={n: SimpleNamespace(key=f"{n[:-1]}_id") for n in ("households", "persons", "tours")})
    return SimpleNamespace(table=tables.__getitem__, project=SimpleNamespace(declarations=decl))


def test_longest_hours_both_members_are_free():
    persons = pl.DataFrame({"person_id": [1, 2, 3, 4, 5], "household": [1, 1, 1, 2, 3],
                            "adult": [True, True, False, True, True]})
    # person 1 works 8-17: hours 9..16 are taken, so 5..8 (4 hours) and 17..23 (7 hours) are free
    # person 3 is at school 7-15: 8..14 taken
    tours = pl.DataFrame({"tour_id": [1, 2], "person": [1, 3], "start": [8, 7], "end": [17, 15]})
    c = ctx(persons, tours)
    out = household_overlaps(c, pl.DataFrame({"household_id": [1, 2, 3]})).sort("household_id")
    assert out.rows() == [
        (1, 7, 0, 9),     # adults 1,2: 17..23; adult-child: 2 with 3 has 15..23 (9 hours)
        (2, 0, 0, 0),     # one member: no pairs
        (3, 0, 0, 0),
    ]
    # a tour takes its person's household's values
    joint = pl.DataFrame({"tour_id": [7, 8], "person": [2, 4]})
    assert tour_overlaps(c, joint).rows() == [(7, 7, 0, 9), (8, 0, 0, 0)]
