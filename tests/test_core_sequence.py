"""sequence: on the core - scheduling round by round on a person's time windows."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import DataError, SpecError
from choicegraph.spec import parse_spec
from projects import write_project
from sequence_project import DATA, ENTITIES, GROUP_SPEC, GROUP_STEPS, make, make_group, make_vehicles

WITH_TIMES = ENTITIES.replace("attrs: [kind, tour_num]", "attrs: [kind, tour_num, start, end, duration]")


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
    assert "from the 1 of 4 choices" in cg.log.where(model="work_schedule").explain().text
    assert "run with --option save.reasons=" in cg.log.where(model="other_schedule").explain().text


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


@pytest.mark.parametrize(
    "make, name, table, column, others",
    [(make, "work_schedule", "tours", "tour_num", 3), (make_vehicles, "vehicle_kind", "vehicles", "vehicle_num", 5)],
)
def test_a_chooser_without_the_number_of_its_round_stops_the_run(tmp_path, make, name, table, column, others):
    """It made no choice and nothing said so, with a timetable and without."""
    root = make(tmp_path)
    data = root / "data.py"
    data.write_text(data.read_text().replace(f'"{column}": [1, 2,', f'"{column}": [1, None,'))
    said = f"{name}: {column} is empty for 1 row of {table} that would choose, .* `filter: not isnull"
    with pytest.raises(DataError, match=said):
        choicegraph.open(root).simulate()
    (spec,) = (f for f in root.rglob("models/*.yaml") if f"model: {name}\n" in f.read_text())
    text, numbered = spec.read_text(), f"not isnull(chooser.{column})"
    if "\nfilter: " in text:
        text = text.replace("\nfilter: ", f"\nfilter: {numbered} and ")
    else:
        text += f"filter: {numbered}\n"
    spec.write_text(text)
    cg = choicegraph.open(root)
    cg.simulate()  # the filter leaves it out
    assert cg.log.frame.filter(pl.col("model") == name).height == others


def test_sequence_lints_clean(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems
    assert any("in rounds by tour_num" in d for n in g.nodes.values() for d in n.detail)


@pytest.mark.parametrize("rounds, before", [("zinc", "iron"), ("iron", "zinc")])
def test_the_columns_a_sequence_lacks_are_named_in_the_order_it_names_them(tmp_path, rounds, before):
    root = make(tmp_path, kinds=("work",))
    spec = root / "packages" / "travel" / "models" / "work_schedule.yaml"
    spec.write_text(spec.read_text().replace("rounds: tour_num", f"rounds: {rounds}, previous_by: {before}"))
    found = [p for p in describe(root).problems if "sequence reads" in p]
    assert [p.split("tours.")[1].split(",")[0] for p in found] == [rounds, before]


def test_the_scheduling_example_of_the_docs_stores_what_it_chooses(tmp_path):
    page = Path(__file__).parent.parent / "docs" / "models" / "group-and-scheduling.md"
    fences = page.read_text(encoding="utf-8").split("```yaml\n")[1:]
    models = {
        "work_tour_schedule.yaml": next(f for f in fences if f.startswith("# work_tour_schedule.yaml")).split("```")[0],
        "work_tour_schedule.csv": "name,index,value\nduration,,0.1\nadjacent,,0.1\n",
    }
    unscheduled = DATA.replace('world.add("tours"', 'world.add_rows("tours"')  # with the declared columns empty
    unscheduled = unscheduled.replace("[1, 2, 3, 1, 1, 2, 1]", "[1, 2, 3, 1, 1, 2, 3]")  # one tour a person and round
    path = write_project(tmp_path, unscheduled, WITH_TIMES, "  - model: models/work_tour_schedule.yaml\n", models)
    assert describe(path).problems == describe(path).notes == []
    cg = choicegraph.open(path)
    cg.simulate()
    tours = cg.view("tours")
    assert tours.select("start", "end", "duration").null_count().row(0) == (0, 0, 0)
    assert (tours["duration"] == tours["end"] - tours["start"]).all()


def test_lint_notes_a_schedule_that_no_column_keeps(tmp_path):
    """The run goes well and tours.start, which the project declares, stays empty."""
    path = make(tmp_path / "bare", ["work"])
    assert describe(path).notes == []  # tours has no column for it: only the choice log is wanted
    (path / "packages" / "travel" / "entities.yaml").write_text(WITH_TIMES, encoding="utf-8")
    (note,) = describe(path).notes
    assert "work_schedule: only the choice log gets the columns start, end and duration" in note
    assert "write keep: [start, end, duration]" in note
    spec = path / "packages" / "travel" / "models" / "work_schedule.yaml"
    text = spec.read_text(encoding="utf-8")
    spec.write_text(text.replace("carry: [start, end]", "keep: [start]"), encoding="utf-8")
    assert describe(path).notes == []  # a project may keep what it needs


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


@pytest.mark.parametrize("table", [False, True])
def test_rounds_that_nobody_is_in_log_the_same_alternatives(tmp_path, table):
    """As in a small block: explain reads what the options are called from any block's log."""
    root = make_vehicles(tmp_path, table=table)
    some, none = choicegraph.open(root), choicegraph.open(root)
    none.world.remove("vehicles", [10, 11, 20, 30, 31, 32])
    some.simulate()
    none.simulate()
    a, b = (cg.log.models["vehicle_kind"] for cg in (some, none))
    assert none.log.count() == 0
    assert (
        (a.labels, a.alternatives) == (b.labels, b.alternatives) == ((None, "kinds") if table else (["0", "1"], None))
    )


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
    (root / "project.yaml").write_text(
        (root / "project.yaml").read_text().rstrip("\n") + "\nmethod: eet\nsave: {margin: true}\n"
    )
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
