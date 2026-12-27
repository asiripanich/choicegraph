"""activitysim.generation: a frequency choice that makes tour rows."""

import shutil

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError
from choicegraph.testing import LOG_DIGITS
from generation_project import ALTS, COUNTS, DATA, ENTITIES, SPEC, WITH, make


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


def test_a_column_of_random_draws_holds_draws_on_the_new_rows(tmp_path):
    proj = make(tmp_path)
    entities = proj / "packages" / "travel" / "entities.yaml"
    attrs = "tour_type, tour_category, tour_num, tour_count, tour_type_num, tour_type_count, label"
    drawn = f"attrs: {{{attrs}, luck: {{draw: {{uniform: luck}}}}}}"
    entities.write_text(entities.read_text().replace(f"attrs: [{attrs}]", drawn))
    cg = choicegraph.open(proj)
    cg.simulate()
    tours = cg.view("tours")
    assert tours.height and tours["label"].null_count() == tours.height  # a column with no draw waits for its step
    assert np.array_equal(tours["luck"], cg.world.draw("luck", tours["tour_id"]))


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


def test_a_count_can_be_a_derived_column_or_one_that_an_earlier_step_made(tmp_path):
    root = make(tmp_path, WITH.replace("[work, school]", "[both, twice]"))
    package = root / "packages" / "travel"
    entities = package / "entities.yaml"
    entities.write_text(entities.read_text().replace(ALTS, ALTS.replace("]}", "], derived: {both: work + school}}")))
    steps = package / "package.yaml"
    twice = "  - python: steps.twice\n    reads: [mtf_alts]\n    writes: [mtf_alts.twice]\n"
    steps.write_text(steps.read_text().replace("steps:\n", f"steps:\n{twice}"))
    (package / "steps.py").write_text(
        "def twice(mtf_alts):\n    return mtf_alts.with_columns(twice=mtf_alts['school'] * 2)\n"
    )
    assert describe(root).problems == []
    cg = choicegraph.open(root)
    cg.simulate()
    chosen = cg.log.view("mandatory_tour_frequency")["mandatory_tour_frequency"].to_list()
    made = cg.view("tours")["tour_type"].to_list()
    work, school = chosen.count("work1") + chosen.count("work_and_school"), chosen.count("work_and_school")
    assert school and made.count("both") == work + school and made.count("twice") == 2 * school


def test_set_can_give_the_new_rows_a_weight(tmp_path):
    root = make(tmp_path, WITH.replace("set: {", "set: {weight: 2.0, "))
    assert describe(root).problems == []
    cg = choicegraph.open(root)
    cg.simulate()
    assert set(cg.view("tours")["weight"]) == {2.0}


def test_type_values_store_another_value_than_the_types_name(tmp_path):
    # stop frequency's out and in are stored as trips.outbound, a boolean
    named = choicegraph.open(make(tmp_path / "named"))
    named.simulate()
    coded = choicegraph.open(
        make(tmp_path / "coded", WITH.replace("types:", "type_values: {work: true, school: false}, types:"))
    )
    coded.simulate()
    was = named.view("tours").sort("tour_id")
    got = coded.view("tours").sort("tour_id")
    assert got["tour_type"].dtype == pl.Boolean
    assert got["tour_type"].to_list() == (was["tour_type"] == "work").to_list()
    assert got["tour_id"].to_list() == was["tour_id"].to_list()  # the keys come from the types, not the values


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
    cg.run_package("travel", mode="fractional")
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
        (WITH.replace("types:", "type_values: {work: 1}, types:"), "type_values:"),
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
    )
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    chosen = dict(cg.log.frame.select("key", "option").iter_rows())
    t = cg.view("tours")
    assert t.height and sorted(set(t["person"])) == sorted(10 * h for h, o in chosen.items() if o)


def extend_project(tmp_path):
    """counts come from the spec's alternatives table; extend: adds two more tours of a type at its most
    when the probabilities file says so (here always)"""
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
    return root


def test_counts_from_an_alternatives_table_and_extend(tmp_path):
    root = extend_project(tmp_path)
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    t = cg.view("tours").sort("person", "tour_num")
    assert t.group_by("person").len().sort("person").rows() == [(1, 3), (2, 3), (3, 3)]
    assert set(t["tour_type"]) == {"escort"} and (t["tour_type_count"] == 3).all()
    assert t.filter(pl.col("person") == 1)["tour_type_num"].to_list() == [1, 2, 3]


def test_the_probabilities_of_extend_may_be_whole_numbers_in_a_hundred_rows_before_one_that_is_not(tmp_path):
    root = extend_project(tmp_path)
    with (root / "packages" / "travel" / "probs.csv").open("a") as f:
        f.write("".join(f"{w},1,0,0,1\n" for w in range(2, 102)) + "102,1,0.5,0.25,0.25\n")
    cg = choicegraph.open(root)
    cg.simulate()
    assert cg.view("tours").height == 9  # as without these rows, which no person is in


def test_extend_finds_its_file_in_the_parent_project_when_the_child_overlays_only_package_yaml(tmp_path):
    base = extend_project(tmp_path / "base")
    child = tmp_path / "child"
    (child / "packages" / "travel").mkdir(parents=True)
    (child / "project.yaml").write_text("name: child\nextends: ../base\n")
    shutil.copy(base / "packages" / "travel" / "package.yaml", child / "packages" / "travel" / "package.yaml")
    cg = choicegraph.open(child)
    cg.simulate()
    assert cg.view("tours").height == 9  # three tours for each of the three persons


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


def test_slots_that_nobody_fills_leave_columns_of_the_same_types(tmp_path):
    root = make_slots(tmp_path)
    data = root / "data.py"
    nobody = data.read_text().replace('"purpose1": [5, 5, 6]', '"purpose1": [0, 0, 0]')
    data.write_text(nobody.replace('"purpose2": [0, 5, 5]', '"purpose2": [0, 0, 0]'))
    cg = choicegraph.open(root)
    cg.simulate()
    tours = cg.view("tours")
    assert tours.height == 0
    assert tours.schema["composition"] == pl.String  # a column of objects cannot be written to a file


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
    assert called.height == 4
    assert_frame_equal(called, logged_probabilities(cg, "mandatory_tour_frequency"), rel_tol=LOG_DIGITS)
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
    assert_frame_equal(called, logged_probabilities(cg, "non_mandatory_tour_frequency"), rel_tol=LOG_DIGITS)


def test_rows_are_numbered_within_each_choice_and_each_type():
    """make_rows against the plain loop it replaced: type, number, count, type number and type count per row."""
    import importlib
    from types import SimpleNamespace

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


def test_model_files_read_once_and_must_agree(tmp_path):
    from types import SimpleNamespace

    from choicegraph.core.world.model_files import model_files

    a, b = str(tmp_path / "a.csv"), str(tmp_path / "b.csv")
    spec = lambda files: SimpleNamespace(files=files)  # a stand-in model
    found = model_files([("m1.yaml", spec({"a_alts": a})), ("m2.yaml", spec({"a_alts": a, "b_alts": b}))])
    assert found == {"a_alts": (a, "m1.yaml"), "b_alts": (b, "m2.yaml")}  # a file two models name, once
    with pytest.raises(SpecError, match=r"m2.yaml: files: reads a_alts from .*b.csv, but m1.yaml reads it from"):
        model_files([("m1.yaml", spec({"a_alts": a})), ("m2.yaml", spec({"a_alts": b}))])


@pytest.mark.parametrize("with_", [WITH, WITH.replace("tour_category: mandatory", "weight: 2.0")])
def test_a_table_of_no_choosers_makes_no_rows(tmp_path, with_):
    """As a block or a small sample may have: the steps after it read an empty table of the right types."""
    root = make(tmp_path, with_)
    data = root / "data.py"
    data.write_text(
        data.read_text().replace("[1, 2, 3, 4]", "pl.Series([], dtype=pl.Int64)").replace("[1, 1, 1, 0]", "[]")
    )
    cg = choicegraph.open(root)
    cg.simulate()
    tours = cg.view("tours")
    assert tours.height == 0 and tours["person"].dtype == pl.Int64 and tours["tour_num"].dtype.is_integer()
