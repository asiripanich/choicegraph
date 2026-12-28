"""Steps of one run in blocks that are not divided alike: every household together where households meet or a step asks for
it (blocks: 1), and a number of blocks of its own (blocks: 3). The run is the run of one process."""

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import pnr_capacity_project
from blockdata import (
    MODE,
    MOVES,
    OWN_HOUSEHOLDS,
    TRUCK_TOURS,
    assert_same_choices,
    check_loop_run,
    check_same_run,
    city_project,
    edit,
    in_blocks,
    loop_with_shared_phase,
    plan_of,
    shadow_with_tours,
    whole_run,
)
from choicegraph.core.launch import RunRequest
from choicegraph.core.packages.phases import SHARED
from choicegraph.core.parallel import blocks, budget
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.world.layout import WORKING, Layout
from choicegraph.core.world.share import overlap
from choicegraph.errors import DataError, SpecError

# a number that every tour takes part in, the choices of a model that ran before, and what a zone gets from every tour
MORE_STEPS = '''

def crowding(step):
    """Whether each tour goes by bus, less the share of all that do, and how many tours go to each zone."""
    tours = step.table("tours").select("tour_id", "commute_mode", person_id="person")
    tours = tours.join(step.table("persons").select("person_id", zone_id="workplace_zone_id"), on="person_id")
    step.attach("tours", tours.select("tour_id", gap=(pl.col("commute_mode") == "bus") - (pl.col("commute_mode") == "bus").mean()))
    step.attach("zones", tours.group_by("zone_id").agg(tours_to=pl.len().cast(pl.Int64)))


def look_back(step):
    """What the log says of a tour's person and mode, whichever phase of the run chose it, and what its zone has."""
    place = step.log.choices("workplace_location").select(person_id="key", zone_id="option")
    mode = step.log.choices("commute_mode").select(tour_id="key", mode="option")
    tours = step.table("tours").select("tour_id", person_id="person").join(mode, on="tour_id").join(place, on="person_id")
    tours = tours.join(step.table("zones").select("zone_id", seen="tours_to"), on="zone_id")
    step.attach("tours", tours.select("tour_id", "seen", back=pl.col("zone_id") * 10 + pl.col("mode")))
'''
STEPS = """  - python: steps.crowding
    reads: [tours, persons]
    writes: [tours.gap, zones.tours_to]
  - python: steps.look_back
    reads: [log, tours, persons, zones]
    writes: [tours.back, tours.seen]
  - model: models/way_back.yaml
"""


def with_steps(path, method="ctramp", late=False, **asked):
    """shadow_with_tours and three steps more. asked: the blocks each step asks for, by its name."""
    project = shadow_with_tours(path, method, late=late)
    work = project / "packages" / "work"
    edit(work / "package.yaml", more=STEPS)
    edit(work / "steps.py", more=MORE_STEPS)
    (work / "models" / "way_back.yaml").write_text(MODE.replace("model: commute_mode", "model: way_back"))
    if asked:
        edit(
            project / "project.yaml",
            more="steps:\n" + "".join(f"  work.{s}: {{blocks: {n}}}\n" for s, n in asked.items()),
        )
    return project


def parts(plan, where="before"):
    return [(p.name, [s.label for s in p.steps]) for p in plan.parts(where)]


# ------------------------------------------------------------------ the plan
def test_a_step_runs_together_between_blocks_and_others_in_their_own_number(tmp_path):
    plan = plan_of(with_steps(tmp_path / "project", crowding=1, look_back=3))
    assert not plan.problems, plan.problems
    assert [str(s) for s in plan.in_phase(SHARED)] == ["work.workplace_location"]
    assert parts(plan) == [
        ("blocks", ["make_tours", "commute_mode"]),
        ("together", ["crowding"]),
        ("3 blocks", ["look_back"]),
        ("blocks", ["way_back"]),
    ]
    assert plan.lines()[1:] == [
        "blocks: from work.make_tours to work.commute_mode",
        "together: work.crowding (blocks: 1)",
        "3 blocks: work.look_back",
        "blocks: from work.way_back on",
    ]


def test_a_step_where_households_meet_after_the_tours_are_made_runs_together(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp", late=True))
    assert not plan.problems and not plan.in_phase(SHARED) and not plan.made
    [first, meeting, rest] = plan.parts()
    assert (first.name, meeting.name, rest.name) == ("blocks", "together", "blocks")
    assert meeting.processes(4) == 4  # which add up the households at each zone
    assert "together: work.workplace_location (shadow pricing)" in plan.lines()


def test_what_a_block_cannot_do_a_step_can_do_on_every_household_together(tmp_path):
    [problem] = plan_of(with_steps(tmp_path / "project")).problems  # crowding writes the zones from the tours
    assert "work.crowding" in problem and "With blocks: 1 in its settings" in problem


@pytest.mark.parametrize(
    "asked, said",
    [
        ({"workplace_location": 4}, "asks for blocks: 4, and households meet in it (shadow pricing)"),
        ({"commute_mode": 0}, "a whole number from 1 (1: every household together), not 0"),
    ],
)
def test_blocks_that_a_step_cannot_run_in_are_refused(tmp_path, asked, said):
    project = with_steps(tmp_path / "project", crowding=1, **asked)
    try:
        said_of = "\n".join(plan_of(project).problems)
    except SpecError as exc:
        said_of = str(exc)
    assert said in said_of


def test_the_blocks_of_a_step_change_nothing_that_a_run_is_compared_by(tmp_path):
    one, two = (
        Project(ProjectDecl.load(with_steps(tmp_path / f"p{k}", **asked)), build=False).declarations.packages["work"]
        for k, asked in enumerate(({}, {"crowding": 1, "way_back": 3}))
    )
    assert [s.blocks for s in one.steps] == [None] * 6 and [s.blocks for s in two.steps] == [None] * 3 + [1, None, 3]
    assert [s.settings() for s in one.steps] == [s.settings() for s in two.steps]


def test_a_step_with_few_blocks_runs_fewer_at_once_when_they_would_not_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "FIGURES", budget.figures("linux"))  # the numbers below, whatever the test runs on
    plan = plan_of(with_steps(tmp_path / "project", crowding=1, look_back=2))
    given = budget.Budget(16.0, "asked for", True)
    pick = budget.pick(2_000_000, given, plan=plan, blocks=16, at_once=4)
    assert (pick.blocks, pick.at_once, pick.own) == (16, 4, {2: 2})
    assert pick.phases["blocks"] == pytest.approx(budget.blocks_gb(2_000_000, 2, 2)) and "together" in pick.phases
    tight = budget.pick(2_000_000, budget.Budget(8.0, "asked for", True), plan=plan, blocks=16, at_once=4)
    assert tight.own == {2: 1} and not tight.notes
    over = budget.pick(2_000_000, budget.Budget(3.0, "asked for", True), plan=plan, blocks=16, at_once=1)
    assert any("steps that ask for 2 blocks" in n for n in over.notes)
    assert any("the steps that run together" in n and "work.crowding" in n for n in over.notes)


# ------------------------------------------------------------------ the shares that a block reads
def test_a_share_overlaps_those_it_has_households_of_whatever_their_number():
    assert [list(overlap(k, 4, 8)) for k in range(4)] == [[0, 1], [2, 3], [4, 5], [6, 7]]
    assert [list(overlap(k, 4, 3)) for k in range(4)] == [[0], [0, 1], [1, 2], [2]]
    assert list(overlap(0, 1, 5)) == [0, 1, 2, 3, 4]
    for of, others in ((3, 7), (7, 3), (5, 5), (49, 10)):  # both ways round
        pairs = {(k, j) for k in range(of) for j in overlap(k, of, others)}
        assert pairs == {(k, j) for j in range(others) for k in overlap(j, others, of)}


# ------------------------------------------------------------------ the runs
@pytest.mark.slow
@pytest.mark.parametrize(
    "asked, n, k",
    [
        ({"crowding": 1, "look_back": 3}, 4, 2),
        ({"crowding": 1, "look_back": 1, "way_back": 5}, 3, 2),
        ({"make_tours": 2, "commute_mode": 5, "crowding": 1}, 2, 2),
    ],
)
def test_a_run_whose_steps_have_their_own_blocks_is_the_run_of_one_process(tmp_path, asked, n, k):
    project = with_steps(tmp_path / "project", **asked)
    one = whole_run(project, tmp_path / "one")
    many, outcome = in_blocks(project, tmp_path / "many", n, k)
    tables = [("persons", "person_id"), ("tours", "tour_id"), ("zones", "zone_id")]
    check_same_run(one, many, tables)
    assert_same_choices(one, many)
    assert outcome.rows == one.log.count() and many.view("tours")["back"].null_count() == 0
    assert not [name for name in WORKING if (tmp_path / "many" / name).exists()]
    ran = pl.read_csv(Layout(tmp_path / "many").steps)["name"].to_list()
    assert sorted(ran) == sorted(s.label for s in plan_of(project).steps)  # each step once


@pytest.mark.slow
@pytest.mark.parametrize("method", ["ctramp", "expected"])
def test_shadow_prices_after_the_tours_are_those_of_one_process(tmp_path, method):
    project = shadow_with_tours(tmp_path / "project", method, late=True)
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", 4, 2)
    key = ["model", "key"]  # what several processes add up is rounded in another order
    assert_frame_equal(*(run.log.choices().sort(key).drop("run") for run in (one, many)))
    prices = [pl.read_parquet(Layout(tmp_path / run).shadow / "workplace_location.parquet") for run in ("one", "many")]
    assert_frame_equal(*prices)
    assert_frame_equal(one.log.shadow_rounds, many.log.shadow_rounds)


@pytest.mark.slow
def test_the_steps_of_a_loop_and_after_it_have_their_own_blocks(tmp_path):
    project = loop_with_shared_phase(tmp_path)
    asked = "steps:\n  travel.tour_mode: {blocks: 1}\n  travel.od_matrices.all_trips: {blocks: 2}\n"
    edit(project / "project.yaml", more=asked)
    plan = plan_of(project)
    assert not plan.problems, plan.problems
    assert parts(plan, "in") == [
        ("blocks", ["make_tours"]),
        ("together", ["tour_mode"]),
        ("blocks", ["od_matrices.demand"]),
    ]
    assert parts(plan, "after") == [("2 blocks", ["od_matrices.all_trips"])]
    one = whole_run(project, tmp_path / "one")
    outcome = blocks.run(RunRequest(project, quiet=True), plan, 3, 2, out=tmp_path / "many")
    many = load(tmp_path / "many")
    assert outcome.loop_passes == 2 and outcome.rows == one.log.count()
    check_loop_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    assert_same_choices(one, many)
    assert (tmp_path / "one" / "note.txt").read_text() == (tmp_path / "many" / "note.txt").read_text()


@pytest.mark.slow
def test_a_loop_that_starts_with_the_tours_made_has_its_prices_from_pass_to_pass(tmp_path):
    """The work location is not the first step of the pass, so it runs together after blocks, on the prices of the pass
    before, which go by the name of the model and not of its file."""
    project = loop_with_shared_phase(tmp_path)
    models = project / "packages" / "travel" / "models"
    (models / "work_location.yaml").rename(models / "where_to.yaml")
    edit(project / "project.yaml", more="steps:\n  travel.make_tours: {blocks: 3}\n")
    package = project / "packages" / "travel" / "package.yaml"
    start = "  - stage: demand_supply\n    use: activitysim.workplace_location\n    spec: models/work_location.yaml\n"
    note = "  - python: steps.greet\n    reads: [persons]\n    writes: [persons.greeted]\n    blocks: 3\n"
    edit(
        package,
        (
            start,
            note.replace("- python", "- stage: demand_supply\n    python")
            + start.replace("- stage: demand_supply\n    use", "- use").replace("work_location.yaml", "where_to.yaml"),
        ),
    )
    edit(
        project / "packages/travel/steps.py",
        more="""

def greet(step):
    step.attach("persons", step.table("persons").select("person_id", greeted=pl.lit(1)))
""",
    )
    plan = plan_of(project)
    assert not plan.problems, plan.problems
    assert parts(plan, "in")[:2] == [("3 blocks", ["greet"]), ("together", ["where_to"])]
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", 2, 2)
    check_loop_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    assert_same_choices(one, many)
    assert_frame_equal(one.log.shadow_rounds, many.log.shadow_rounds)


KEEP = """

def {name}(step):
    n = (step.kept() or 0) + 1
    step.keep(n)
    step.attach("{table}", step.table("{table}").select("{key}", {name}=pl.lit(n)))
"""


@pytest.mark.slow
@pytest.mark.parametrize("first", ["shared", "together"])
def test_what_a_step_keeps_for_the_next_pass_is_there_beside_what_another_keeps(tmp_path, first):
    project = loop_with_shared_phase(tmp_path)
    travel = project / "packages" / "travel"
    persons, tours = (
        f"  - python: steps.{name}\n    reads: [{table}]\n    writes: [{table}.{name}]\n    blocks: 1\n"
        for name, table in (("passes_a", "persons"), ("passes_b", "tours"))
    )
    location = (
        "  - stage: demand_supply\n    use: activitysim.workplace_location\n    spec: models/work_location.yaml\n"
    )
    mode = "  - model: models/tour_mode.yaml\n    as: tour_mode\n"
    before = (location, location + persons) if first == "shared" else (mode, persons + mode)
    edit(travel / "package.yaml", before)
    edit(travel / "package.yaml", (mode, mode + tours))
    code = [
        KEEP.format(name=name, table=table, key=key)
        for name, table, key in (("passes_a", "persons", "person_id"), ("passes_b", "tours", "tour_id"))
    ]
    edit(travel / "steps.py", more="".join(code))
    plan = plan_of(project)
    assert not plan.problems and (first == "shared") == ("passes_a" in [s.label for s in plan.in_phase(SHARED)])
    many, _ = in_blocks(project, tmp_path / "many", 2, 1)
    assert many.view("persons")["passes_a"].unique().to_list() == [2]
    assert many.view("tours")["passes_b"].unique().to_list() == [2]


@pytest.mark.slow
def test_the_log_has_the_choices_of_the_households_that_a_step_made_whichever_process_did(tmp_path):
    project = with_steps(tmp_path / "project", crowding=1, look_back=7)
    work = project / "packages" / "work"
    edit(work / "package.yaml", ("steps:\n", "steps:\n  - python: steps.start_households\n" + MOVES))
    edit(work / "steps.py", more=OWN_HOUSEHOLDS)
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", 4, 2)
    check_same_run(one, many, [("tours", "tour_id"), ("households", "household_id")])
    assert many.view("tours")["back"].null_count() == 0


@pytest.mark.slow
def test_a_row_that_every_block_makes_stops_the_run_when_a_model_chose_for_it_in_each(tmp_path):
    """The next part would hold it once, and the log one choice of it from every block."""
    project = with_steps(tmp_path / "project", crowding=1)
    work = project / "packages" / "work"
    made = "    writes: [tours]\n"
    edit(work / "package.yaml", (made, f"{made}  - python: steps.truck_tours\n    reads: [zones, persons]\n{made}"))
    edit(work / "steps.py", ('.filter(pl.col("workplace_zone_id").is_not_null())', ""), more=TRUCK_TOURS)
    edit(work / "models" / "commute_mode.yaml", ("  - p.b_seg[alt] * chooser.seg\n", ""))
    edit(work / "models" / "commute_mode.csv", ("b_seg,,,,0.2,0.5\n", ""))
    with pytest.raises(DataError, match="two blocks gave 5 rows the same tour_id.*blocks: 1"):
        in_blocks(project, tmp_path / "many", 2, 1)


def test_a_step_that_reads_what_a_later_one_changes_does_not_wait_for_the_end_of_the_run(tmp_path):
    project = city_project(tmp_path)
    travel = project / "packages" / "travel"
    note = "  - python: steps.zones_out\n    reads: [zones]\n    writes: []\n"
    dear = "  - python: steps.dear\n    reads: [tours, zones]\n    writes: [zones.parking_cost]\n    blocks: 1\n"
    edit(travel / "package.yaml", more=note + dear)
    edit(travel / "steps.py", more="\n\ndef zones_out(step):\n    pass\n\n\ndef dear(step):\n    pass\n")
    plan = plan_of(project)
    assert not plan.problems and parts(plan)[-1] == ("together", ["zones_out", "dear"])
    [waits] = [s for s in plan.steps if s.label == "zones_out"]
    assert waits.why == "reads zones.parking_cost before travel.dear changes it"


@pytest.mark.slow
def test_a_car_park_fills_up_with_the_cars_of_every_block(tmp_path):
    """Its spaces go to who comes first of the whole region, and the tours that find none choose again."""
    project = pnr_capacity_project.make(tmp_path / "project", pnr_capacity_project.PNR % "latest")
    edit(project / "project.yaml", more="steps:\n  trips.lots: {blocks: 3}\n")
    plan = plan_of(project)
    assert not plan.problems and parts(plan) == [
        ("3 blocks", ["lots"]),
        ("together", ["tour_mode_choice"]),
    ]
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", 2, 2)
    check_same_run(one, many, [("tours", "tour_id"), ("zones", "zone_id")])
    assert_same_choices(one, many)
