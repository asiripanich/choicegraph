"""windows.household_overlaps: ActivitySim's time-window overlaps for joint tour models."""

from types import SimpleNamespace

import polars as pl

from choicegraph.extensions.activitysim.windows import household_overlaps, person_windows, tour_overlaps


def ctx(persons, tours, **more):
    extra = list(more)
    tables = {**more, "persons": persons, "tours": tours, "tdd_alts": pl.DataFrame({"start": [5, 5], "end": [5, 23]})}
    decl = SimpleNamespace(
        entities={n: SimpleNamespace(key=f"{n[:-1]}_id") for n in ("households", "persons", "tours", *extra)}
    )
    return SimpleNamespace(table=tables.__getitem__, project=SimpleNamespace(declarations=decl))


def test_longest_hours_both_members_are_free():
    persons = pl.DataFrame(
        {"person_id": [1, 2, 3, 4, 5], "household": [1, 1, 1, 2, 3], "adult": [True, True, False, True, True]}
    )
    # person 1 works 8-17: hours 9..16 are taken, so 5..8 (4 hours) and 17..23 (7 hours) are free
    # person 3 is at school 7-15: 8..14 taken
    tours = pl.DataFrame({"tour_id": [1, 2], "person": [1, 3], "start": [8, 7], "end": [17, 15]})
    c = ctx(persons, tours)
    out = household_overlaps(c, pl.DataFrame({"household_id": [1, 2, 3]})).sort("household_id")
    assert out.rows() == [
        (1, 7, 0, 9),  # adults 1,2: 17..23; adult-child: 2 with 3 has 15..23 (9 hours)
        (2, 0, 0, 0),  # one member: no pairs
        (3, 0, 0, 0),
    ]
    # a tour takes its person's household's values
    joint = pl.DataFrame({"tour_id": [7, 8], "person": [2, 4]})
    assert tour_overlaps(c, joint).rows() == [(7, 7, 0, 9), (8, 0, 0, 0)]


def test_person_windows_count_the_joint_tours_a_person_goes_on():
    # person 1 works 8-17; person 2 goes on joint tour 9 (10-14) that person 1 leads, and
    # has nothing else; person 3 has no tours: the whole day 5..23 (19 hours)
    persons = pl.DataFrame({"person_id": [1, 2, 3]})
    tours = pl.DataFrame({"tour_id": [1, 9], "person": [1, 1], "start": [8, 10], "end": [17, 14]})
    participants = pl.DataFrame({"tour_participant_id": [1, 2], "tour": [9, 9], "person": [1, 2]})
    c = ctx(persons, tours, tour_participants=participants)
    assert person_windows(c, persons).rows() == [(1, 7), (2, 10), (3, 19)]  # 2: 14..23
