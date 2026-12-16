"""activitysim.generation: a frequency choice that makes tour rows."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

ALTS = "  mtf_alts: {key: row, attrs: [alt, work, school]}\n"  # the counts table

ENTITIES = (
    """
entities:
  persons: {key: person_id, attrs: [worker]}
  tours:   {key: tour_id, attrs: [tour_type, tour_category, tour_num, tour_count, tour_type_num, tour_type_count, label], links: {person: {to: persons}}}
"""
    + ALTS
)

SPEC = """
model: mandatory_tour_frequency
unit: persons
alternatives: [none, work1, work_and_school]
attributes:
  work1: {is_work1: 1}
  work_and_school: {is_work_and_school: 1}
utilities:
  - is_work1 * p.b_work * chooser.worker
  - is_work_and_school * p.b_both * chooser.worker
coefficients: coef.csv
"""

COUNTS = "alt,work,school\nnone,0,0\nwork1,1,0\nwork_and_school,1,1\n"

WITH = (
    "{makes: tours, link: person, counts: mtf_alts, types: [work, school], "
    "columns: {type: tour_type, num: tour_num, count: tour_count, type_num: tour_type_num, "
    "type_count: tour_type_count}, set: {tour_category: mandatory}}"
)

READ_ALTS = """    from pathlib import Path
    from choicegraph.extensions.activitysim.inputs import read_alternatives
    read_alternatives(world, Path(__file__).parent, {"mtf_alts": "packages/travel/models/counts.csv"})
"""

DATA = (
    """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "worker": [1, 1, 1, 0]}))
"""
    + READ_ALTS
)


def make(tmp_path, with_=WITH):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nseed: 1\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        f"package: travel\nsteps:\n  - model: models/mtf.yaml\n    kind: activitysim.generation\n    with: {with_}\n"
    )
    (pkg / "models" / "mtf.yaml").write_text(SPEC)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_work,*,3.0,\nb_both,*,2.0,\n")
    (pkg / "models" / "counts.csv").write_text(COUNTS)
    return tmp_path


def test_micro_makes_a_row_per_count(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    chosen = dict(
        cg.log.frame.filter(pl.col("model") == "mandatory_tour_frequency").select("key", "option").iter_rows()
    )  # options: 0 none, 1 work1, 2 work_and_school
    tours = cg.view("tours").sort("person", "tour_num")
    assert tours.group_by("person").len().sort("person").rows() == sorted((p, o) for p, o in chosen.items() if o)
    assert set(tours["tour_category"]) <= {"mandatory"}
    for _, g in tours.group_by("person"):
        assert g["tour_num"].to_list() == list(range(1, g.height + 1))
        assert g["tour_type"].to_list()[0] == "work"  # types in the listed order
        assert (g["tour_count"] == g.height).all()
        assert (g["tour_type_num"] == 1).all() and (g["tour_type_count"] == 1).all()


def test_a_rows_key_is_its_choosers_key_and_its_place_among_the_types(tmp_path):
    # person * 1000 + the step's digit * 100 + the row's number: work tours take 1 to 49,
    # school tours 50 to 98, so a person's work tour has one key whatever else is made
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    tours = cg.view("tours")
    place = {"work": 1, "school": 50}
    assert tours.height and all(
        key == person * 1000 + place[kind]
        for key, person, kind in tours.select("tour_id", "person", "tour_type").rows()
    )
    # a second step that makes tours takes the next digit, and a re-run makes the same keys
    root = make(tmp_path / "two")
    pkg = root / "packages" / "travel"
    step = (pkg / "package.yaml").read_text().split("steps:\n")[1]
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n" + step + step.replace("mtf.yaml", "again.yaml"))
    (pkg / "models" / "again.yaml").write_text(SPEC.replace("mandatory_tour_frequency", "again"))
    two = choicegraph.open(root)
    two.simulate()
    digits = two.view("tours").select(digit=pl.col("tour_id") % 1000 // 100)["digit"]
    assert set(digits) == {0, 1}


def test_a_chooser_with_more_rows_of_a_type_than_the_keys_hold_is_refused(tmp_path):
    root = make(tmp_path)
    (root / "packages" / "travel" / "models" / "counts.csv").write_text(COUNTS.replace("work1,1,0", "work1,50,0"))
    with pytest.raises(choicegraph.data.DataError, match="99 rows a chooser, shared evenly by the types"):
        choicegraph.open(root).simulate()


def test_links_follow_the_choosers_links_by_type(tmp_path):
    # tours get a destination from the person's work or school zone, and unscheduled
    # columns the tours declare (start) start empty
    root = make(
        tmp_path,
        WITH.replace(
            "set: {tour_category: mandatory}}",
            "set: {tour_category: mandatory}, links: {destination: {work: work_zone, school: school_zone}}}",
        ),
    )
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        "entities:\n"
        "  zones: {key: zone_id, attrs: []}\n"
        "  persons: {key: person_id, attrs: [worker], links: {work_zone: {to: zones}, school_zone: {to: zones}}}\n"
        "  tours: {key: tour_id, attrs: [tour_type, tour_category, tour_num, tour_count, tour_type_num, "
        "tour_type_count, start], links: {person: {to: persons}, destination: {to: zones}}}\n" + ALTS
    )
    (root / "data.py").write_text(
        DATA
        + """    world.add("zones", pl.DataFrame({"zone_id": [7, 8]}))
    world.link("persons.work_zone", [1, 2, 3, 4], [7, 7, 8, 7])
    world.link("persons.school_zone", [1, 2, 3, 4], [8, 8, 7, 8])
"""
    )
    cg = choicegraph.open(root)
    cg.simulate()
    t = cg.view("tours")
    zone = {("work", 1): 7, ("work", 2): 7, ("work", 3): 8, ("work", 4): 7}
    zone |= {("school", 1): 8, ("school", 2): 8, ("school", 3): 7, ("school", 4): 8}
    for typ, person, dest in t.select("tour_type", "person", "destination").iter_rows():
        assert dest == zone[(typ, person)]
    assert t["start"].null_count() == t.height


def test_add_gives_each_type_more_rows_than_its_count(tmp_path):
    # stop frequency's trips: a tour leg has one trip more than it has stops
    cg = choicegraph.open(make(tmp_path, WITH.replace("counts: mtf_alts", "counts: mtf_alts, add: 1")))
    cg.simulate()
    chosen = dict(
        cg.log.frame.filter(pl.col("model") == "mandatory_tour_frequency").select("key", "option").iter_rows()
    )
    tours = cg.view("tours")
    per = dict(tours.group_by("person").len().iter_rows())
    assert per == {p: 2 + (o == 1) + 2 * (o == 2) for p, o in chosen.items()}
    for (_, typ), g in tours.group_by("person", "tour_type"):
        assert g["tour_type_num"].sort().to_list() == list(range(1, g.height + 1))
        assert (g["tour_type_count"] == g.height).all()


def test_last_row_of_each_type_takes_a_chooser_column(tmp_path):
    # stop frequency: the last trip of each direction takes the tour's purpose
    cg = choicegraph.open(
        make(tmp_path, WITH.replace("counts: mtf_alts", "counts: mtf_alts, add: 1, last: {label: {work: worker}}"))
    )
    cg.simulate()
    tours = cg.view("tours")
    last = (pl.col("tour_type") == "work") & (pl.col("tour_type_num") == pl.col("tour_type_count"))
    worker = {1: 1, 2: 1, 3: 1, 4: 0}
    assert all(label == worker[p] for p, label in tours.filter(last).select("person", "label").iter_rows())
    assert tours.filter(~last)["label"].null_count() == tours.filter(~last).height


def test_fractional_rows_carry_choice_weights(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.run("travel", mode="fractional")
    tours = cg.view("tours")
    log = cg.log.frame.filter(pl.col("model") == "mandatory_tour_frequency")
    expected_work = log.filter(pl.col("option") != 0)["weight"].sum()
    assert tours.filter(pl.col("tour_type") == "work")["weight"].sum() == pytest.approx(expected_work)


def test_lints_clean(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems


@pytest.mark.parametrize(
    "with_, msg",
    [
        ("{makes: tours}", "needs"),
        (WITH.replace("link: person", "link: nobody"), "link must name"),
        (WITH.replace("counts: mtf_alts", "counts: nmtf_alts"), "not declared"),
        (WITH.replace("[work, school]", "[work, escort]"), "lacks columns"),
        (WITH[:-1] + ", nope: 1}", "unknown"),
        (WITH[:-1] + ", add: -1}", "add:"),
        (WITH[:-1] + ", last: {nope: {work: worker}}}", "not a column of tours"),
        (WITH[:-1] + ", last: {label: {work: age}}}", "needs a type in types: and a column"),
    ],
)
def test_errors(tmp_path, with_, msg):
    with pytest.raises(SpecError, match=msg):
        choicegraph.open(make(tmp_path, with_)).simulate()


def test_rows_can_link_to_a_choosers_column(tmp_path):
    # a household's joint tours belong to its point person, a column of the household
    root = make(tmp_path, WITH.replace("link: person", "link: {person: point_person}"))
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        "entities:\n"
        "  households: {key: household_id, attrs: [worker, lead]}\n"
        "  persons: {key: person_id, attrs: []}\n"
        "  tours: {key: tour_id, attrs: [tour_type, tour_category, tour_num, tour_count, tour_type_num, "
        "tour_type_count], links: {person: {to: persons}}}\n" + ALTS
    )
    (pkg / "models" / "mtf.yaml").write_text(
        SPEC.replace("unit: persons", "unit: households") + "prepare:\n  derived:\n    point_person: lead * 10\n"
    )
    (root / "data.py").write_text(
        """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1, 2, 3], "worker": [1, 1, 1], "lead": [1, 2, 3]}))
    world.add("persons", pl.DataFrame({"person_id": [10, 20, 30]}))
"""
        + READ_ALTS
    )
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    chosen = dict(cg.log.frame.select("key", "option").iter_rows())
    t = cg.view("tours")
    assert t.height and sorted(set(t["person"])) == sorted(10 * h for h, o in chosen.items() if o)


def test_counts_from_an_alternatives_table_and_extend(tmp_path):
    # counts come from the spec's alternatives table; extend: adds two more tours of a
    # type at its most when the probabilities file says so (here always)
    with_ = (
        "{makes: tours, link: person, types: [escort, shopping], "
        "columns: {type: tour_type, num: tour_num, count: tour_count, type_num: tour_type_num, "
        "type_count: tour_type_count}, set: {tour_category: non_mandatory}, "
        "extend: {probs: probs.csv, by: [worker]}}"
    )
    root = make(tmp_path, with_)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(ENTITIES + "  freq_alts: {key: alt, attrs: [escort, shopping]}\n")
    (pkg / "models" / "mtf.yaml").write_text(
        "model: non_mandatory_tour_frequency\nunit: persons\nalternatives_from: freq_alts\n"
        "coefficients: coef.csv\nalternatives: [alt]\n"
        "utilities:\n  - p.b_work * 10 * (alt.escort == chooser.worker) * (alt.shopping == 0)\n"
    )
    (pkg / "probs.csv").write_text(
        "worker,nonmandatory_tour_type,0_tours,1_tours,2_tours\n1,1,0,0,1\n1,2,0,0,1\n0,1,1,1,1\n0,2,1,1,1\n"
    )
    (root / "data.py").write_text(
        DATA
        + '    world.add("freq_alts", pl.DataFrame({"alt": [0, 1, 2], "escort": [0, 1, 0], "shopping": [0, 0, 1]}))\n'
    )
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    t = cg.view("tours").sort("person", "tour_num")
    assert t.group_by("person").len().sort("person").rows() == [(1, 3), (2, 3), (3, 3)]
    assert set(t["tour_type"]) == {"escort"} and (t["tour_type_count"] == 3).all()
    assert t.filter(pl.col("person") == 1)["tour_type_num"].to_list() == [1, 2, 3]


def test_order_numbers_the_rows_by_the_projects_own_order_of_types(tmp_path):
    cg = choicegraph.open(make(tmp_path, WITH[:-1] + ", order: [school, work]}"))
    cg.simulate()
    t = cg.view("tours").filter(pl.col("tour_count") == 2).sort("person", "tour_num")
    assert t.height and t["tour_type"].to_list() == ["school", "work"] * (t.height // 2)


def test_order_lists_every_type(tmp_path):
    with pytest.raises(SpecError, match="order: lists every one of types"):
        choicegraph.open(make(tmp_path, WITH[:-1] + ", order: [work]}")).simulate()


def test_extend_needs_probs_for_each_group(tmp_path):
    root = make(tmp_path, WITH[:-1] + ", extend: {probs: probs.csv, by: [worker]}}")
    (root / "packages" / "travel" / "probs.csv").write_text(
        "worker,nonmandatory_tour_type,0_tours,1_tours,2_tours\n1,1,0,0,1\n"
    )
    with pytest.raises(SpecError, match="has no row for some (work|school) choosers"):
        choicegraph.open(root).simulate()


SLOTS = (
    "{makes: tours, link: person, set: {tour_category: joint}, "
    "columns: {type: tour_type, num: tour_num, count: tour_count, type_num: tour_type_num, "
    "type_count: tour_type_count}, "
    "slots: {tour_type: {columns: [purpose1, purpose2], values: {5: shopping, 6: othmaint}}, "
    "composition: {columns: [party1, party2], values: {1: adults, 2: children, 3: mixed}}}}"
)


def make_slots(tmp_path, with_=SLOTS):
    # each person picks the alternative whose code is its worker value: 1 one shopping tour
    # of adults, 2 two shopping tours (adults, then mixed), 3 othmaint (children) then shopping
    root = make(tmp_path, with_)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        ENTITIES.replace("label]", "label, composition]")
        + "  jtfc_alts: {key: alt, attrs: [code, purpose1, purpose2, party1, party2]}\n"
    )
    (pkg / "models" / "mtf.yaml").write_text(
        "model: joint_tour_frequency_composition\nunit: persons\nalternatives_from: jtfc_alts\n"
        "coefficients: coef.csv\nalternatives: [alt]\n"
        "utilities:\n  - p.b_work * 10 * (alt.code == chooser.worker)\n"
    )
    (root / "data.py").write_text(
        DATA.replace('"worker": [1, 1, 1, 0]', '"worker": [1, 2, 3, 3]')
        + '    world.add("jtfc_alts", pl.DataFrame({"alt": [1, 2, 3], "code": [1, 2, 3], "purpose1": [5, 5, 6], '
        '"purpose2": [0, 5, 5], "party1": [1, 1, 2], "party2": [0, 3, 1]}))\n'
    )
    return root


def test_slots_make_a_row_per_filled_slot_in_slot_order(tmp_path):
    root = make_slots(tmp_path)
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    t = cg.view("tours").sort("person", "tour_num")
    cols = ["person", "tour_type", "composition", "tour_num", "tour_count", "tour_type_num", "tour_type_count"]
    assert t.select(cols).rows() == [
        (1, "shopping", "adults", 1, 1, 1, 1),
        (2, "shopping", "adults", 1, 2, 1, 2),
        (2, "shopping", "mixed", 2, 2, 2, 2),
        (3, "othmaint", "children", 1, 2, 1, 1),
        (3, "shopping", "adults", 2, 2, 1, 1),
        (4, "othmaint", "children", 1, 2, 1, 1),
        (4, "shopping", "adults", 2, 2, 1, 1),
    ]
    assert set(t["tour_category"]) == {"joint"}


@pytest.mark.parametrize(
    "with_, msg",
    [
        (SLOTS.replace("link: person", "link: person, types: [shopping]"), "not both"),
        (SLOTS.replace("tour_type: {columns", "kind: {columns"), "one of them 'tour_type'"),
        (SLOTS.replace("[party1, party2]", "[party1]"), "same number of columns"),
        (SLOTS.replace("values: {1: adults", "codes: {1: adults"), "needs columns"),
        (SLOTS.replace("link: person", "link: person, add: 1"), "work with types"),
    ],
)
def test_slot_errors(tmp_path, with_, msg):
    with pytest.raises(SpecError, match=msg):
        choicegraph.open(make_slots(tmp_path, with_)).simulate()


def test_read_alternatives_keys_and_columns(tmp_path):
    from types import SimpleNamespace

    from choicegraph.extensions.activitysim.inputs import read_alternatives

    (tmp_path / "a.csv").write_text("Alt,x,note\n3,1.5,three\n5,2.5,five\n")
    (tmp_path / "b.csv").write_text("# a comment\nalt,x\nfirst,1\nsecond,2\n")
    added = {}
    world = SimpleNamespace(
        decl=SimpleNamespace(
            entities={
                "a_alts": SimpleNamespace(key="Alt", attrs=["x"]),
                "b_alts": SimpleNamespace(key="row", attrs=["alt", "x"]),
            }
        ),
        add=lambda name, df: added.__setitem__(name, df),
    )
    read_alternatives(world, tmp_path, {"a_alts": "a.csv", "b_alts": "b.csv"})
    assert added["a_alts"].rows() == [(3, 1.5), (5, 2.5)]  # the file's own key, declared columns only
    assert added["b_alts"].rows() == [(0, "first", 1), (1, "second", 2)]  # rows numbered from 0
    with pytest.raises(SpecError, match="not a table"):
        read_alternatives(world, tmp_path, {"c_alts": "a.csv"})
    world.decl.entities["a_alts"].attrs = ["x", "y"]
    with pytest.raises(SpecError, match=r"lacks a_alts's columns \['y'\]"):
        read_alternatives(world, tmp_path, {"a_alts": "a.csv"})


def test_counts_table_rows_follow_the_spec_labels(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    assert cg.view("mtf_alts")["alt"].to_list() == ["none", "work1", "work_and_school"]


def logged_probabilities(cg, model):
    """The probability of each chooser's logged choice, as a run recorded it."""
    return cg.log.choices(model).select("key", "prob").sort("key")


def called_probability_of_choice(cg, model):
    probs = cg.model(model).probabilities()
    probs = probs.with_columns(option=pl.int_range(pl.len()).over("key"))
    chosen = cg.log.choices(model).select("key", "option")
    return chosen.join(probs, on=["key", "option"]).select("key", "prob").sort("key")


def test_a_frequency_choice_is_called_as_the_plain_choice_it_makes_under_its_rows(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    called = called_probability_of_choice(cg, "mandatory_tour_frequency")
    assert called.height == 4 and called.equals(logged_probabilities(cg, "mandatory_tour_frequency"))
    rows = cg.view("tours").height
    cg.model("mandatory_tour_frequency").shares()
    assert cg.view("tours").height == rows  # no rows were made by the call


def test_a_frequency_choice_over_an_alternatives_table_is_called_the_same_way(tmp_path):
    with_ = (
        "{makes: tours, link: person, types: [escort, shopping], "
        "columns: {type: tour_type, num: tour_num, count: tour_count, type_num: tour_type_num, "
        "type_count: tour_type_count}, set: {tour_category: non_mandatory}}"
    )
    root = make(tmp_path, with_)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(ENTITIES + "  freq_alts: {key: alt, attrs: [escort, shopping]}\n")
    (pkg / "models" / "mtf.yaml").write_text(
        "model: non_mandatory_tour_frequency\nunit: persons\nalternatives_from: freq_alts\n"
        "coefficients: coef.csv\nalternatives: [alt]\n"
        "utilities:\n  - p.b_work * 10 * (alt.escort == chooser.worker) * (alt.shopping == 0)\n"
    )
    (root / "data.py").write_text(
        DATA
        + '    world.add("freq_alts", pl.DataFrame({"alt": [0, 1, 2], "escort": [0, 1, 0], "shopping": [0, 0, 1]}))\n'
    )
    cg = choicegraph.open(root)
    cg.simulate()
    p = cg.model("non_mandatory_tour_frequency").probabilities()
    assert p.group_by("key").agg(pl.col("prob").sum()).select((pl.col("prob") - 1).abs().max()).item() < 1e-9
    called = called_probability_of_choice(cg, "non_mandatory_tour_frequency")
    assert called.equals(logged_probabilities(cg, "non_mandatory_tour_frequency"))


def test_rows_are_numbered_within_each_choice_and_each_type():
    """make_rows against the plain loop it replaced: type, number, count, type number and type count per row."""
    from types import SimpleNamespace

    import importlib

    make_rows = importlib.import_module("choicegraph.extensions.activitysim.generation").make_rows
    per = np.array([[2, 0, 1], [0, 0, 0], [1, 3, 0]])
    result = SimpleNamespace(keys=np.array([10, 20, 30]), weight=np.array([1.0, 2.0, 3.0]))
    cols = {"type": "kind", "num": "n", "count": "c", "type_num": "tn", "type_count": "tc"}
    df = make_rows(result, per, {"types": ["a", "b", "c"], "columns": cols})
    expected = []  # (parent, kind, n, c, tn, tc)
    for key, row in zip(result.keys, per, strict=True):
        n = 0
        for kind, count in zip("abc", row, strict=True):
            for t in range(1, count + 1):
                n += 1
                expected.append((key, kind, n, row.sum(), t, count))
    got = list(zip(df["_parent"], df["kind"], df["n"], df["c"], df["tn"], df["tc"], strict=True))
    assert got == expected
    assert df["_last"].to_list() == [tn == tc for *_, tn, tc in expected]
    assert df["weight"].to_list() == [1.0, 1.0, 1.0, 3.0, 3.0, 3.0, 3.0]
    assert make_rows(result, np.zeros((3, 3), dtype=int), {"types": ["a", "b", "c"], "columns": cols}).height == 0
