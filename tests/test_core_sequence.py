"""sequence: on the core - scheduling round by round on a person's time windows."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError
from choicegraph.spec import parse_spec

ENTITIES = """
entities:
  persons: {key: person_id, attrs: [worker]}
  tours:   {key: tour_id, attrs: [kind, tour_num], links: {person: {to: persons}}}
"""

SCHEDULE = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
utilities:
  - p.b_dur * alt.duration
  - p.b_late * (alt.start < chooser.end_previous)
  - p.b_free * tt.adjacent_before
availability:
  tdd: tt.fits
sequence: {{rounds: tour_num, timetable: person, carry: [start, end]}}
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3], "worker": [1, 1, 0]}))
    world.add("tours", pl.DataFrame({"tour_id": [10, 11, 12, 20, 30, 31, 32],
                                     "kind": ["work", "work", "other", "work", "other", "other", "work"],
                                     "tour_num": [1, 2, 3, 1, 1, 2, 1]}))
    world.link("tours.person", [10, 11, 12, 20, 30, 31, 32], [1, 1, 1, 2, 3, 3, 3])
"""


def make(tmp_path, kinds=("work", "other")):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 3\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    steps = "".join(f"  - model: models/{k}_schedule.yaml\n" for k in kinds)
    (pkg / "package.yaml").write_text(f"package: travel\nsteps:\n{steps}")
    for k in kinds:
        (pkg / "models" / f"{k}_schedule.yaml").write_text(SCHEDULE.format(name=f"{k}_schedule", kind=k))
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_dur,*,0.4,\nb_late,*,-3.0,\nb_free,*,0.1,\n")
    return tmp_path


def chosen(cg, model):
    f = cg.log.frame.filter(pl.col("model") == model)
    alts = cg._compiled(next(s for _, s, m in cg.models() if m.name == model))[0].alternatives_table
    return f.select(pl.col("key").alias("tour_id"), pl.col("option").cast(pl.Int64).alias("tdd")).join(alts, on="tdd")


def test_rounds_fill_windows_across_steps(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    work, other = chosen(cg, "work_schedule"), chosen(cg, "other_schedule")
    assert sorted(work["tour_id"]) == [10, 11, 20, 32] and sorted(other["tour_id"]) == [12, 30, 31]
    person = {10: 1, 11: 1, 12: 1, 20: 2, 30: 3, 31: 3, 32: 3}
    both = pl.concat([work, other]).with_columns(person=pl.col("tour_id").replace_strict(person))
    for _, g in both.group_by("person"):  # no hour is the middle of two tours
        busy = np.zeros(16, dtype=int)
        for s, e in zip(g["start"], g["end"]):
            busy[s + 1 : e] += 1
        assert busy.max() <= 1
        spans = sorted(zip(g["start"], g["end"]))
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            assert s2 >= e1  # later tours start where earlier ones end
    windows = cg._held.timetables[("persons", "tdd")]
    assert (windows.windows[windows.rows([2])] > 0).sum() > 0


def test_a_round_whose_reasons_are_not_kept_leaves_the_others(tmp_path):
    # only tour 10 (round 1) is kept, so round 2 keeps none
    cg = choicegraph.open(make(tmp_path), options={"save.reasons": {"tours": [10]}})
    cg.simulate()
    assert cg.log.reasons["key"].unique().to_list() == [10]
    assert "(from the 1 of 4 choices" in cg.log.where(model="work_schedule").explain().text
    assert "rerun with --option save.reasons=" in cg.log.where(model="other_schedule").explain().text


def test_a_later_step_continues_the_chain(tmp_path):
    # person 1: work tours 10 and 11 in the first step, then tour 12 in the second; its
    # end_previous is tour 11's end, so with a large penalty it starts after tour 11 ends
    root = make(tmp_path)
    (root / "packages" / "travel" / "models" / "coef.csv").write_text(
        "name,index,value,note\nb_dur,*,0.4,\nb_late,*,-50.0,\nb_free,*,0.1,\n"
    )
    cg = choicegraph.open(root)
    cg.simulate()
    t = pl.concat([chosen(cg, "work_schedule"), chosen(cg, "other_schedule")])
    end = dict(zip(t["tour_id"], t["end"]))
    start = dict(zip(t["tour_id"], t["start"]))
    assert start[11] >= end[10] and start[12] >= end[11]
    assert start[30] >= end[32]  # person 3: the work tour came first


def test_rounds_choose_among_a_declared_table(tmp_path):
    # alternatives_from names a table the inputs load (ActivitySim's tdd_alts), not a grid
    root = make(tmp_path)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        ENTITIES + "  tdds:    {key: tdd, attrs: [start, end], derived: {duration: end - start}}\n"
    )
    (root / "data.py").write_text(
        DATA
        + """    se = [(s, e) for s in range(8, 15) for e in range(s, 15)]
    world.add("tdds", pl.DataFrame({"tdd": list(range(len(se))), "start": [a for a, _ in se], "end": [b for _, b in se]}))
"""
    )
    for k in ("work", "other"):
        f = pkg / "models" / f"{k}_schedule.yaml"
        f.write_text(
            f.read_text().replace(
                "alternatives_from:\n  grid: {start: 8..14, end: start..14}\n  columns: {duration: end - start}\n",
                "alternatives_from: tdds\n",
            )
        )
    cg = choicegraph.open(root)
    cg.simulate()
    rec = cg.log.frame.filter(pl.col("model") == "work_schedule")
    assert sorted(rec["key"].to_list()) == [10, 11, 20, 32]
    assert cg._held.timetables[("persons", "tdds")] is not None


def test_sequence_lints_clean(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems
    assert any("in rounds by tour_num" in d for n in g.nodes.values() for d in n.detail)


def test_sequence_is_micro_only(tmp_path):
    cg = choicegraph.open(make(tmp_path, kinds=("work",)))
    with pytest.raises(SpecError, match="micro mode"):
        cg.run_package("travel", mode="fractional")


@pytest.mark.parametrize(
    "seq, msg",
    [
        ({"rounds": "tour_num", "previous_by": "person"}, "need timetable"),
        ({"rounds": "tour_num", "timetable": "person", "carry": ["begin"]}, "not columns"),
        ({"rounds": "tour_num", "timetable": "person", "order": 1}, "unknown keys"),
    ],
)
def test_sequence_errors(seq, msg):
    raw = {
        "model": "s",
        "unit": "tours",
        "alternatives": ["tdd"],
        "utilities": ["p.b * alt.start"],
        "alternatives_from": {"grid": {"start": "8..9", "end": "start..9"}},
        "sequence": seq,
    }
    with pytest.raises(SpecError, match=msg):
        parse_spec(raw)


def test_sequence_needs_alternatives_table():
    with pytest.raises(SpecError, match="alternatives table"):
        parse_spec(
            {
                "model": "s",
                "unit": "tours",
                "alternatives": ["a", "b"],
                "utilities": ["is_a * p.b * chooser.x"],
                "attributes": {"a": {"is_a": 1}},
                "sequence": {"rounds": "tour_num", "timetable": "person"},
            }
        )


# ---- joint tours, at-work subtours and kept times ---------------------------------
GROUP_ENTITIES = """
entities:
  households: {key: household_id, attrs: []}
  persons: {key: person_id, attrs: [], links: {household: {to: households}}}
  tours:
    key: tour_id
    attrs: [kind, tour_num]
    links:
      person: {to: persons}
      tour_household: {to: households}
      participants: {to: persons, many: true}
      parent_tour: {to: tours}
"""

GROUP_SPEC = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
utilities:
  - p.b_dur * alt.duration
  - p.b_free * tt.adjacent_before
availability:
  tdd: tt.fits
sequence: {seq}
coefficients: coef.csv
"""

GROUP_DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2]}))
    world.link("persons.household", [1, 2], [1, 1])
    world.add("tours", pl.DataFrame({"tour_id": [10, 50, 60], "kind": ["work", "joint", "atwork"],
                                     "tour_num": [1, 1, 1]}))
    world.link("tours.person", [10, 60], [1, 1])
    world.link("tours.tour_household", [50], [1])
    world.link("tours.participants", [50, 50], [1, 2])
    world.link("tours.parent_tour", [60], [10])
"""

GROUP_STEPS = {
    "work": "{rounds: tour_num, timetable: person, keep: [start, end]}",
    "joint": "{rounds: tour_num, timetable: participants, previous_by: tour_household, keep: [start, end]}",
    "atwork": "{rounds: tour_num, timetable: parent_tour, inside: [start, end], keep: [start, end]}",
}


def make_group(tmp_path, kinds=("work", "joint", "atwork")):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 5\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(GROUP_DATA)
    (pkg / "entities.yaml").write_text(GROUP_ENTITIES)
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n" + "".join(f"  - model: models/{k}.yaml\n" for k in kinds)
    )
    for k in kinds:
        (pkg / "models" / f"{k}.yaml").write_text(GROUP_SPEC.format(name=k, kind=k, seq=GROUP_STEPS[k]))
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_dur,*,0.6,\nb_free,*,0.1,\n")
    return tmp_path


def test_joint_tours_read_and_fill_every_participant(tmp_path):
    cg = choicegraph.open(make_group(tmp_path, kinds=("work", "joint")))
    cg.simulate()
    tours = cg.view("tours").sort("tour_id")
    (ws, we), (js, je) = [(r["start"], r["end"]) for r in tours.filter(pl.col("tour_id") < 60).iter_rows(named=True)]
    assert js >= we or je <= ws  # the joint tour fits around person 1's work tour
    tt = cg._held.timetables[("persons", "tdd")]
    w1, w2 = (tt.windows[tt.rows([p])][0] for p in (1, 2))
    assert (w2 > 0).sum() > 0  # person 2's windows were filled by the joint tour
    assert (w1 > 0).sum() > (w2 > 0).sum()  # person 1 has both tours


def test_atwork_subtours_stay_inside_the_parent(tmp_path):
    cg = choicegraph.open(make_group(tmp_path))
    cg.simulate()
    t = {r["tour_id"]: (r["start"], r["end"]) for r in cg.view("tours").iter_rows(named=True)}
    (ws, we), (ss, se) = t[10], t[60]
    assert ws <= ss and se <= we  # only the work tour's span was free
    assert t[50][0] is not None  # earlier kept times survive later keeps


def test_joint_tours_need_previous_by(tmp_path):
    GROUP_STEPS_BAD = dict(GROUP_STEPS, joint="{rounds: tour_num, timetable: participants}")
    root = make_group(tmp_path, kinds=("joint",))
    (root / "packages/travel/models/joint.yaml").write_text(
        GROUP_SPEC.format(name="joint", kind="joint", seq=GROUP_STEPS_BAD["joint"])
    )
    with pytest.raises(SpecError, match="previous_by"):
        choicegraph.open(root).simulate()


def test_inside_needs_two_columns():
    with pytest.raises(SpecError, match="start and end"):
        parse_spec(
            {
                "model": "s",
                "unit": "tours",
                "alternatives": ["tdd"],
                "utilities": ["p.b * alt.start"],
                "alternatives_from": {"grid": {"start": "8..9", "end": "start..9"}},
                "sequence": {"rounds": "r", "timetable": "parent_tour", "inside": ["start"]},
            }
        )


def test_group_sequences_lint_clean(tmp_path):
    g = describe(make_group(tmp_path))
    assert not g.problems, g.problems
    details = [d for n in g.nodes.values() for d in n.detail]
    assert "keeps start, end" in details and "inside the parent_tour's start..end" in details


# ---------------------------------------------------------------- rounds without a timetable
VEHICLE_ENTITIES = """
entities:
  households:
    key: household_id
    derived:
      n_vans: count(vehicles, kind == 1)
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, kind]
    links: {household: {to: households, back: vehicles}}
    derived: {hh_vans: household.n_vans}
"""

VEHICLE_SPEC = """
model: vehicle_kind
unit: vehicles
alternatives: [vk]
alternatives_from:
  grid: {{kind: 0..1}}
prepare:
  derived: {{has_van: hh_vans > 0}}
utilities:
  - p.b_van * alt.kind
  - -p.b_second_van * alt.kind * chooser.has_van
sequence: {seq}
coefficients: coef.csv
"""

VEHICLE_DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1, 2, 3]}))
    world.add("vehicles", pl.DataFrame({"vehicle_id": [10, 11, 20, 30, 31, 32],
                                        "vehicle_num": [1, 2, 1, 1, 2, 3],
                                        "kind": pl.Series([None] * 6, dtype=pl.Int64)}))
    world.link("vehicles.household", [10, 11, 20, 30, 31, 32], [1, 1, 2, 3, 3, 3])
"""


KIND_TABLE = """
  kinds: {key: kind_id, attrs: [kind]}
"""


def make_vehicles(tmp_path, seq="{rounds: vehicle_num, keep: [kind]}", table=False):
    pkg = tmp_path / "packages" / "cars"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 2\ndata: data.py:build\nrun: [cars]\n")
    (tmp_path / "data.py").write_text(VEHICLE_DATA)
    spec = VEHICLE_SPEC.format(seq=seq)
    if table:  # the alternatives are a declared table, not a grid
        (tmp_path / "data.py").write_text(
            VEHICLE_DATA + '    world.add("kinds", pl.DataFrame({"kind_id": [7, 8], "kind": [0, 1]}))\n'
        )
        spec = spec.replace("alternatives_from:\n  grid: {kind: 0..1}", "alternatives_from: kinds")
    (pkg / "entities.yaml").write_text(VEHICLE_ENTITIES + (KIND_TABLE if table else ""))
    (pkg / "package.yaml").write_text("package: cars\nsteps:\n  - model: models/vehicle_kind.yaml\n")
    (pkg / "models" / "vehicle_kind.yaml").write_text(spec)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_van,*,30,\nb_second_van,*,60,\n")
    return tmp_path


@pytest.mark.parametrize("table", [False, True])
def test_each_round_sees_the_vehicles_chosen_before(tmp_path, table):
    cg = choicegraph.open(make_vehicles(tmp_path, table=table))
    cg.simulate()
    v = cg.view("vehicles").sort("vehicle_id")
    # the first vehicle of each household is a van; later ones see it through count(vehicles, ...)
    assert v["kind"].to_list() == [1, 0, 1, 1, 0, 0]
    hh = cg.view("households").sort("household_id")
    assert hh["n_vans"].to_list() == [1, 1, 1]  # stored in the world, not only for the step
    rec = cg.log.frame.filter(pl.col("model") == "vehicle_kind")
    assert sorted(rec["key"].to_list()) == [10, 11, 20, 30, 31, 32]  # the rounds are one record


def test_rounds_without_a_timetable_take_no_window_keys():
    with pytest.raises(SpecError, match="need timetable"):
        parse_spec(
            {
                "model": "s",
                "unit": "vehicles",
                "alternatives": ["vk"],
                "utilities": ["p.b * alt.kind"],
                "alternatives_from": {"grid": {"kind": "0..1"}},
                "sequence": {"rounds": "vehicle_num", "carry": ["kind"]},
            }
        )


def test_rounds_without_a_timetable_lint_clean(tmp_path):
    g = describe(make_vehicles(tmp_path))
    assert not g.problems, g.problems
    details = [d for n in g.nodes.values() for d in n.detail]
    assert "in rounds by vehicle_num, each seeing the rounds before" in details and "keeps kind" in details


def test_rounds_keep_the_margin_of_error_term_choices(tmp_path):
    root = make(tmp_path)
    (root / "project.yaml").write_text((root / "project.yaml").read_text().rstrip("\n") + "\nmethod: eet\n")
    cg = choicegraph.open(root)
    cg.simulate()
    log = cg.log.frame
    assert log.height and log["margin"].null_count() == 0


def test_a_step_may_read_a_column_that_rounds_before_it_kept(tmp_path):
    pkg = make_vehicles(tmp_path) / "packages" / "cars"
    entities = (pkg / "entities.yaml").read_text()
    entities = entities.replace("[vehicle_num, kind]", "[vehicle_num]").replace("kind == 1", "vehicle_num == 1")
    (pkg / "entities.yaml").write_text(entities)
    package = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(package + "  - {python: steps.note, reads: [vehicles.kind], writes: []}\n")
    (pkg / "steps.py").write_text('def note(step):\n    step.table("vehicles")\n')
    assert describe(tmp_path).problems == []
