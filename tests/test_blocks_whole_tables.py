"""A run in blocks where a step touches a table that every block holds whole (zones, trucks), or the choice log, of which a
block holds its own share: the run is the run of one process, or it is refused with the step named."""

from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from blockdata import ENTITIES, city_project, plan_of, shadow_with_tours, whole_run, workplaces
from choicegraph.cli import main
from choicegraph.core.launch import RunRequest
from choicegraph.core.packages.phases import COMBINE, ONCE, SHARED
from choicegraph.core.parallel import blocks
from choicegraph.core.project import load
from choicegraph.core.world.layout import Layout
from choicegraph.errors import SpecError
from citydata import copy_city, copy_loop
from sequence_project import SCHEDULE


def edit(path: Path, *pairs: tuple[str, str], more: str = "") -> None:
    """Put each new text in the place of the old one in the file, and `more` at its end."""
    text = path.read_text(encoding="utf-8")
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new)
    path.write_text(text.rstrip() + "\n" + more, encoding="utf-8")


def in_blocks(project, out, n=3, at_once=2):
    """The run in n blocks, and what it says it did."""
    plan = plan_of(project)
    assert not plan.problems, plan.problems
    outcome = blocks.run(RunRequest(project, quiet=True), plan, n, at_once, out=out)
    return load(out), outcome


def assert_same_choices(one, many) -> None:
    key = ["model", "key"]
    a, b = (run.log.choices().sort(key).drop("run") for run in (one, many))
    assert a.height and a.equals(b)


def no_accessibility(city: Path) -> Path:
    """The test city's travel package without its last step, which reads the log and publishes a measure of the zones."""
    package = city / "packages" / "travel" / "package.yaml"
    text = package.read_text(encoding="utf-8").replace("publishes:\n  logsum: {key: zones, by: [purpose]}\n", "")
    package.write_text(text[: text.index("  - python: steps.accessibility")], encoding="utf-8")
    return city


# ------------------------------------------------------------------ trip matrices
TRUCKS = """

_people = build


def build(world, **given):
    _people(world, **given)
    keys = np.arange(1, 101)
    world.add("trucks", pl.DataFrame({"truck_id": keys, "period": ["AM"] * 100, "kind": ["truck"] * 100}))
    world.link("trucks.from_zone", keys, np.array(ZONES)[keys % len(ZONES)])
    world.link("trucks.to_zone", keys, np.array(ZONES)[keys * 7 % len(ZONES)])
"""

FREIGHT = """  - od_matrices:
      name: freight
      from: trucks
      mode_column: kind
      origin: from_zone
      destination: to_zone
      period: period
      classes: supply.yaml#trucks
"""

ASSIGN_WITH_TRUCKS = '''

def assign(step):
    """Car time to a zone rises with the cars and the trucks arriving there."""
    demand, freight = step.matrices("demand"), step.matrices("freight")
    step.report(trucks=freight.total())
    trucks = {period: freight.dense((cls, period)) for cls, period in freight.keys()}
    with step.write_skims() as w:
        for cls, period in demand.keys():
            trips = demand.dense((cls, period)) + trucks.get(period, 0)
            w.add("car_time", period, np.broadcast_to(6 + 0.3 * trips.sum(axis=0), trips.shape))
'''


@pytest.mark.slow
def test_trips_of_a_whole_table_are_counted_once(tmp_path):
    project = copy_loop(tmp_path / "city", passes=2)
    travel = project / "packages" / "travel"
    trucks = "  trucks: {key: truck_id, attrs: [period, kind], links: {from_zone: {to: zones}, to_zone: {to: zones}}}\n"
    edit(travel / "entities.yaml", more=trucks)
    edit(project / "data.py", more=TRUCKS)
    edit(travel / "supply.yaml", more="trucks:\n  truck: {modes: [truck]}\n")
    at = "  - python: steps.assign"
    edit(
        travel / "package.yaml",
        (at, FREIGHT + at),
        ("reads: [od_matrices.demand]", "reads: [od_matrices.demand, od_matrices.freight]"),
    )
    edit(travel / "steps.py", more=ASSIGN_WITH_TRUCKS)
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many")
    assert one.log.loops["trucks"].unique().to_list() == [100.0]
    assert many.log.loops["trucks"].to_list() == one.log.loops["trucks"].to_list()
    assert_same_choices(one, many)


@pytest.mark.slow
def test_a_block_may_have_no_trip_for_a_matrix(tmp_path):
    """The model whose trips are summed chooses for one tour, which only one of the blocks holds."""
    project = city_project(tmp_path)
    travel = project / "packages" / "travel"
    tour = whole_run(project, tmp_path / "all").log.choices("tour_mode")["key"].min()
    edit(travel / "models" / "tour_mode.yaml", ("unit: tours\n", f"unit: tours\nfilter: chooser.tour_id == {tour}\n"))
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many")
    assert many.log.choices("tour_mode")["key"].to_list() == [tour]
    assert_same_choices(one, many)
    notes = [(tmp_path / run / "note.txt").read_text() for run in ("one", "many")]
    assert notes[0] == notes[1]


# ------------------------------------------------------------------ what a pass writes to the zones
FEES = '''

def fees(step):
    """Parking costs 20 everywhere, from the first pass on."""
    step.world.update("zones", step.table("zones").select("zone_id", parking_cost=pl.lit(20.0)))


def assign(step):
    """Car time to a zone rises with the cars arriving there and with the zone's fee."""
    demand = step.matrices("demand")
    fee = step.table("zones").sort("zone_id")["parking_cost"].to_numpy()
    step.report(fee=fee.mean())
    with step.write_skims() as w:
        for cls, period in demand.keys():
            trips = demand.dense((cls, period))
            w.add("car_time", period, np.broadcast_to(6 + 0.3 * trips.sum(axis=0) + fee, trips.shape))
'''

FEES_STEP = """  - stage: demand_supply
    python: steps.fees
    description: a parking fee for every zone
    reads: [zones]
    writes: [zones.parking_cost]
  - model:"""


@pytest.mark.slow
def test_the_step_that_runs_once_a_pass_reads_the_zones_as_the_pass_left_them(tmp_path):
    project = copy_loop(tmp_path / "city", passes=2)
    travel = project / "packages" / "travel"
    edit(
        travel / "package.yaml",
        ("  - stage: demand_supply\n    model:", FEES_STEP),
        ("reads: [od_matrices.demand]", "reads: [od_matrices.demand, zones]"),
    )
    edit(travel / "steps.py", more=FEES)
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many")
    assert one.log.loops["fee"].unique().to_list() == [20.0]
    assert many.log.loops["fee"].to_list() == one.log.loops["fee"].to_list()
    assert_same_choices(one, many)


# ------------------------------------------------------------------ a sequence that goes on in the blocks
TOURS = "\n  tours: {key: tour_id, attrs: [kind, tour_num], links: {person: {to: persons}}}\n"

THREE_TOURS = """    persons = persons.join(pl.DataFrame({"tour_num": [1, 2, 3], "kind": ["work", "work", "other"]}), how="cross")
    tours = persons.with_columns(tour_id=pl.col("person_id") * 10 + pl.col("tour_num"))
    world.add("tours", tours.select("tour_id", "kind", "tour_num"))
    world.link("tours.person", tours["tour_id"], tours["person_id"])
"""


@pytest.mark.slow
def test_tours_scheduled_in_the_blocks_go_on_from_those_scheduled_together(tmp_path):
    """The work tours are scheduled before the shadow prices, so together, and the others after them, in the blocks. An
    other tour that starts before the person's last work tour ended is unlikely (b_late)."""
    project = workplaces(tmp_path / "project", "ctramp")
    work = project / "packages" / "work"
    (work / "entities.yaml").write_text(ENTITIES.rstrip() + TOURS, encoding="utf-8")
    edit(project / "data.py", more=THREE_TOURS)
    for kind in ("work", "other"):
        spec = SCHEDULE.format(name=f"{kind}_schedule", kind=kind)
        (work / "models" / f"{kind}_schedule.yaml").write_text(spec, encoding="utf-8")
    coefficients = "name,index,value,note\nb_dur,*,0.4,\nb_late,*,-3.0,\nb_free,*,0.1,\n"
    (work / "models" / "coef.csv").write_text(coefficients, encoding="utf-8")
    edit(
        work / "package.yaml",
        ("steps:\n", "steps:\n  - model: models/work_schedule.yaml\n"),
        more="  - model: models/other_schedule.yaml\n",
    )
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many")
    assert one.log.choices("other_schedule")["option"].n_unique() > 5
    assert_same_choices(one, many)
    assert many._held.chains == one._held.chains
    assert many.log.models == one.log.models  # with who was in which round, which explain checks before it answers
    assert_frame_equal(many.model("work_schedule").shares(), one.model("work_schedule").shares())


# ------------------------------------------------------------------ the choices of a whole table
@pytest.mark.slow
def test_the_choices_of_a_whole_table_are_logged_once(tmp_path):
    project = no_accessibility(copy_city(tmp_path / "city"))
    travel = project / "packages" / "travel"
    # before tour_mode but after make_tours: every block runs it
    edit(
        travel / "package.yaml",
        ("  - model: models/tour_mode.yaml\n", "  - model: models/zone_kind.yaml\n  - model: models/tour_mode.yaml\n"),
    )
    spec = "model: zone_kind\nunit: zones\nalternatives: [quiet, busy]\ncoefficients: zone_kind.csv\n"
    (travel / "models" / "zone_kind.yaml").write_text(spec + "utilities:\n  - p.asc[alt]\n", encoding="utf-8")
    (travel / "models" / "zone_kind.csv").write_text("name,index,value,quiet,busy\nasc,,,0.2,\n", encoding="utf-8")
    one = whole_run(project, tmp_path / "one")
    many, outcome = in_blocks(project, tmp_path / "many")
    assert many.log.choices("zone_kind").height == many.view("zones").height
    assert_same_choices(one, many)
    assert many.log.reasons.height == one.log.reasons.height
    assert outcome.rows == one.log.count() == many.log.count()
    steps = pl.read_csv(Layout(tmp_path / "many").steps)
    assert dict(steps.select("name", "rows").iter_rows())["zone_kind"] == many.view("zones").height


FIRMS = "\n  firms: {key: firm_id, attrs: [seg], links: {workplace_zone_id: {to: zones}}}\n"


def firms_choose(path: Path, method: str) -> Path:
    """shadow_with_tours with 480 firms choosing a zone in the place of the persons, by shadow prices too."""
    project = shadow_with_tours(path, method)
    work = project / "packages" / "work"
    edit(work / "entities.yaml", more=FIRMS)
    edit(
        project / "data.py", more='    world.add("firms", pl.DataFrame({"firm_id": range(1, 481), "seg": [1] * 480}))\n'
    )
    for spec in ("workplace_location.yaml", "workplace_location_sample.yaml"):
        edit(work / "models" / spec, ("unit: persons", "unit: firms"))
    return project


@pytest.mark.parametrize("method", ["expected", "ctramp"])  # the core's way of finding the prices, and a kind's
def test_firms_that_share_prices_choose_in_one_process(tmp_path, method):
    """Each process would hold every firm, and the demand added up over them would count a firm once a process."""
    plan = plan_of(firms_choose(tmp_path / "project", method))
    assert not plan.problems and [s.why for s in plan.in_phase(SHARED)] == ["shadow pricing"]
    assert plan.shared_processes(4) == 1 and "no step in it has households meet" in plan.shared_alone


# ------------------------------------------------------------------ rows of no household
@pytest.mark.slow
@pytest.mark.parametrize("blocks_at_once", [(3, 1), (4, 2)])  # the shared phase on one process, and on two
def test_persons_of_no_household_are_in_the_run_once(tmp_path, blocks_at_once):
    """Every tenth person has none, and chooses a workplace beside the others, then the mode of the tour it makes."""
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    edit(
        project / "data.py",
        ("[(i + 1) // 2 for i in", "[(i + 1) // 2 if i % 10 else None for i in"),
        (
            'is_in(hh["household_id"].implode()))',
            'is_in(hh["household_id"].implode()) | pl.col("household_id").is_null())',
        ),
        ('world.link("persons', 'persons = persons.drop_nulls()\n    world.link("persons'),
    )
    entities = project / "packages" / "work" / "entities.yaml"
    edit(entities, ("household: {to: households}", "household: {to: households, missing: ok}"))
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", *blocks_at_once)
    for run in (one, many):
        assert run.view("persons")["household"].null_count() == 100 and run.view("tours").height == 1000
    assert_same_choices(one, many)
    prices = [pl.read_parquet(Layout(tmp_path / run).shadow / "workplace_location.parquet") for run in ("one", "many")]
    assert prices[0].equals(prices[1])


# ------------------------------------------------------------------ the choice log, and what a hook is handed
CAR_TOURS = '''

def car_tours(step):
    """How many tours drive alone."""
    n = step.log.choices("tour_mode").filter(pl.col("option") == 0).height
    step.attach("zones", step.table("zones").select("zone_id", car_tours=pl.lit(n)))
'''


def with_step(tmp_path, step: str, code: str = CAR_TOURS) -> Path:
    """The test city with one more step after its mode choice."""
    project = no_accessibility(copy_city(tmp_path / "city"))
    edit(project / "packages" / "travel" / "package.yaml", more=step)
    edit(project / "packages" / "travel" / "steps.py", more=code)
    return project


def test_a_step_that_counts_the_log_into_the_zones_is_refused(tmp_path):
    step = "  - python: steps.car_tours\n    reads: [log, zones]\n    writes: [zones.car_tours]\n"
    [problem] = plan_of(with_step(tmp_path, step)).problems
    assert "travel.car_tours reads log" in problem and "writes zones" in problem and "summary" in problem


def test_a_step_that_publishes_a_measure_from_the_log_is_refused(tmp_path):
    problems = plan_of(copy_city(tmp_path / "city")).problems  # its accessibility step
    assert any("travel.accessibility reads log, tours" in p and "travel.logsum" in p for p in problems), problems


def test_a_step_that_reads_the_log_alone_and_changes_nothing_waits_for_every_block(tmp_path):
    step = "  - python: steps.car_tours\n    reads: [log]\n    writes: []\n"
    plan = plan_of(with_step(tmp_path, step, "\n\ndef car_tours(step):\n    step.log.choices('tour_mode')\n"))
    assert not plan.problems and [s.label for s in plan.in_phase(COMBINE)] == ["car_tours"]


KEEP = """

{top}


def keep(step):
    chosen = {chosen}
    drives = pl.col("commute_mode") == 0
    step.attach("tours", step.table("tours").select("tour_id", drives=drives, chosen=pl.lit(chosen)))
"""


WORK, NAMES = "the choices of workplace_location", 'NAMES = {"commute_mode": "mode to work"}'
READS_THE_LOG = {  # what is at the top of the file, what the step reads of the log, and what blocks say of it
    "constant": ('OF = ["workplace_location"]', "sum(step.log.where(model=m).count() for m in OF)", WORK),
    "constant of constants": ('A, B = "workplace_location", 1\nOF = [A]', "step.log.choices(OF[0]).height", WORK),
    "function": ('def f(log):\n    return log.choices("workplace_location").height', "f(step.log)", WORK),
    "every model": ("", "sum(step.log.where(model=m).count() for m in step.log.models)", "the choice log"),
    "count": (NAMES, "step.log.count()", "the choice log"),
    "all choices": (NAMES, 'step.log.choices().with_columns(pl.col("model").replace(NAMES)).height', "the choice log"),
    "frame": (NAMES, 'step.log.frame.group_by("model").len()["model"].replace(NAMES).len()', "the choice log"),
    "query of no model": (NAMES, "step.log.where(run=step.run).count()", "the choice log"),
    "function given the log": ("def f(of):\n    return of.count()", "f(step.log)", "the choice log"),
    "lambda given the log": ("", "(lambda of: of.choices().height)(of=step.log)", "the choice log"),
    "name for the log": ("", "[of := step.log, of.reasons.height][1]", "the choice log"),
    "name put together": ("", 'step.log.view(f"{step.run}_location").height', "the choice log"),
    "all but one": ("", 'step.log.frame.filter(pl.col("model") != "commute_mode").height', "the choice log"),
    "one put together": ("", 'step.log.frame.filter(pl.col("model").eq(f"{step.run}_mode")).height', "the choice log"),
    "each of all": (
        "",
        'len([p.height for p in step.log.frame.partition_by("model", as_dict=True).values()])',
        "the choice",
    ),
    "a block's own": ("", 'len(step.log.models["commute_mode"].labels)', None),
    "a block's own, by a name": ('OF = "commute_mode"', "step.log.where(model=OF).frame.height", None),
    "a block's own, of all": ("", 'step.log.frame.filter(pl.col("model") == "commute_mode").height', None),
    "a block's own, of a run": ("", "step.log.where(run=step.run).where(model='commute_mode').count()", None),
    "eq": ("", 'step.log.frame.filter(pl.col("model").eq("commute_mode")).height', None),
    "bare col": ("from polars import col", 'step.log.frame.filter(col("model") == "commute_mode").height', None),
    "attribute": ("", 'step.log.frame.filter(pl.col.model == "commute_mode").height', None),
    "cast": ("", 'step.log.frame.filter(pl.col("model").cast(pl.String) == "commute_mode").height', None),
    "name of the column": ('OF = "model"', 'step.log.frame.filter(pl.col(OF) == "commute_mode").height', None),
    "partition_by": ("", 'step.log.frame.partition_by("model", as_dict=True)[("commute_mode",)].height', None),
    "unpacked": ('OF = {"model": "commute_mode"}', "step.log.where(**OF).count()", None),
    "query": ("", """pl.sql("from f where model = 'commute_mode'", f=step.log.frame).collect().height""", None),
}


@pytest.mark.parametrize("how", READS_THE_LOG)
def test_a_step_that_reads_a_model_of_the_shared_phase_is_refused_however_it_names_it(tmp_path, how):
    """The one name in the function itself is of a column, which has the name of the model that makes it."""
    top, chosen, refused = READS_THE_LOG[how]
    work = shadow_with_tours(tmp_path / "project", "ctramp") / "packages" / "work"
    step = "  - python: steps.keep\n    reads: [log, tours]\n    writes: [tours.drives, tours.chosen]\n"
    edit(work / "package.yaml", more=step)
    edit(work / "steps.py", more=KEEP.format(top=top, chosen=chosen))
    problems = plan_of(work.parent.parent).problems
    assert len(problems) == (refused is not None), problems
    assert all(f"work.keep reads {refused}" in p and "workplace_location" in p for p in problems), problems
    assert ('step.log.choices("commute_mode")' in "".join(problems)) == (refused not in (None, WORK))


COUNTS = """

def car_tours(step):
    counted = step.log.choices("tour_mode").height, step.table("zones").height
    with open(step.options["file"], "w", encoding="utf-8") as f:
        f.write(repr(counted))
"""


@pytest.mark.slow
@pytest.mark.parametrize("saved", [True, False])
def test_the_step_that_waits_reads_every_choice_also_of_a_run_that_is_not_saved(tmp_path, saved):
    file = tmp_path / "counted.txt"
    step = f"  - python: steps.car_tours\n    reads: [log, zones]\n    writes: []\n    with: {{file: '{file.as_posix()}'}}\n"
    project = with_step(tmp_path, step, COUNTS)
    out = tmp_path / "many" if saved else None
    outcome = blocks.run(RunRequest(project, quiet=True), plan_of(project), 3, 2, out=out)
    assert file.read_text(encoding="utf-8") == repr((outcome.rows, 25))


@pytest.mark.parametrize("writes", ["[]", "[skims.car_time]"])
def test_a_step_of_a_loop_that_runs_once_a_pass_cannot_read_the_log(tmp_path, writes):
    """The process that runs it holds the matrices the blocks added up, and none of their choices."""
    project = copy_loop(tmp_path / "city")
    package = project / "packages" / "travel" / "package.yaml"
    assert any(s.phase == ONCE for s in plan_of(project).steps)
    edit(
        package,
        ("reads: [od_matrices.demand]", "reads: [od_matrices.demand, log]"),
        ("writes: [skims.car_time]", f"writes: {writes}"),
    )
    problems = plan_of(project).problems
    assert any("travel.assign" in p and "reads log, which blocks divide between them" in p for p in problems), problems


# ------------------------------------------------------------------ what one process gives for the whole run
FILE = """

def car_tours(step):
    tours = step.table("tours")
    step.attach("tours", tours.select("tour_id", late=pl.lit(True)))
    tours.write_parquet(step.outputs / "tours.parquet")
"""


def test_a_step_that_writes_a_file_and_changes_the_households_rows_is_refused(tmp_path):
    step = "  - python: steps.car_tours\n    reads: [tours]\n    writes: [tours.late]\n"
    [problem] = plan_of(with_step(tmp_path, step, FILE)).problems
    assert "travel.car_tours writes files (step.outputs) and changes tours, and every block runs it" in problem
    assert "a python step of its own with `writes: []`, which runs once after the blocks" in problem


def test_a_hook_that_writes_a_file_is_refused(tmp_path):
    project = no_accessibility(copy_city(tmp_path / "city"))
    travel = project / "packages" / "travel"
    step = "  - model: models/tour_mode.yaml\n"
    edit(travel / "package.yaml", (step, step + "    then: steps.list_them\n    reads: []\n    writes: []\n"))
    edit(travel / "steps.py", more='\n\ndef list_them(step, result):\n    print(step.outputs / "x")\n')
    [problem] = plan_of(project).problems
    assert "travel.tour_mode has a then: hook that writes files (step.outputs), and every block runs it" in problem


def test_a_step_that_reports_a_number_of_the_pass_from_a_block_is_refused(tmp_path):
    project = copy_loop(tmp_path / "city")
    travel = project / "packages" / "travel"
    step = "  - python: steps.car_tours\n    reads: [tours]\n    writes: [tours.late]\n"
    edit(travel / "package.yaml", ("  - od_matrices:", step + "  - od_matrices:"))
    edit(
        travel / "steps.py",
        more=FILE.replace('tours.write_parquet(step.outputs / "tours.parquet")', "step.report(n=1)"),
    )
    problems = plan_of(project).problems
    said = "travel.car_tours gives numbers for the pass (step.report) and changes tours"
    assert any(said in p for p in problems), problems


HELPER = """

def folder_of(step):
    return step.outputs


def car_tours(step):
    step.attach("tours", step.table("tours").select("tour_id", late=pl.lit(True)))
    folder_of(step)
"""


@pytest.mark.slow
def test_a_file_that_the_plan_does_not_see_stops_the_block_that_writes_it(tmp_path):
    step = "  - python: steps.car_tours\n    reads: [tours]\n    writes: [tours.late]\n"
    with pytest.raises(SpecError, match="travel.car_tours writes files .step.outputs., and every block runs it"):
        in_blocks(with_step(tmp_path, step, HELPER), tmp_path / "many", n=2)


TRUCK_TOURS = """

def truck_tours(step):
    keys = 10**9 + step.table("zones")["zone_id"]
    step.world.add_rows("tours", pl.DataFrame({"tour_id": keys, "period": "AM"}))
"""


@pytest.mark.slow
@pytest.mark.parametrize(
    "late, reads, blocks_at_once",
    [
        (False, "zones", (3, 2)),
        (True, "zones", (3, 1)),  # late: before the shadow pricing, which is shared: by one process, or by two
        (True, "zones", (4, 2)),
        (True, "zones, persons", (4, 2)),
    ],
)
def test_tours_that_a_step_makes_from_the_zones_are_in_the_run_once(tmp_path, blocks_at_once, late, reads):
    project = shadow_with_tours(tmp_path / "project", "ctramp", late=late)
    work = project / "packages" / "work"
    made = "    writes: [tours]\n"
    step = made + f"  - python: steps.truck_tours\n    reads: [{reads}]\n" + made
    edit(work / "package.yaml", (made, step))
    edit(work / "steps.py", ('.filter(pl.col("workplace_zone_id").is_not_null())', ""), more=TRUCK_TOURS)
    edit(work / "models" / "commute_mode.yaml", ("  - p.b_seg[alt] * chooser.seg\n", ""))
    edit(work / "models" / "commute_mode.csv", ("b_seg,,,,0.2,0.5\n", ""))
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", *blocks_at_once)
    for run in (one, many):
        assert run.view("tours").height == 1005 and run.view("tours")["person"].null_count() == 5
    assert_same_choices(one, many)


SURVEY_TOURS = """

def survey_tours(step):
    persons = pl.Series(range(10, 1001, 10))
    tours = pl.DataFrame({"tour_id": 10**9 + persons, "period": "AM"})
    step.world.add_rows("tours", tours, {"person": persons})
"""


@pytest.mark.slow
@pytest.mark.parametrize(
    "late", [False, True]
)  # before the shadow pricing, which two processes share, or in the blocks
def test_tours_that_a_step_adds_for_known_persons_are_where_the_persons_are(tmp_path, late):
    """The step reads no table that the blocks divide: it takes the persons from a list of its own."""
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    after = "  - model: models/commute_mode.yaml\n" if late else ""
    step = "  - python: steps.survey_tours\n    reads: [zones]\n    writes: [tours]\n"
    edit(project / "packages/work/package.yaml", (after or "steps:\n", step + after if late else "steps:\n" + step))
    edit(project / "packages/work/steps.py", more=SURVEY_TOURS)
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", 4, 2)
    for run in (one, many):
        assert run.view("tours").height == 1100 and run.view("tours")["person"].null_count() == 0
    assert_same_choices(one, many)


# ------------------------------------------------------------------ keys of new rows
MOVE_OUT = """

def car_tours(step):
    movers = step.table("persons").filter(pl.col("age") < 30)
    keys = step.world.new_keys("households", movers.height)
    step.world.add_rows("households", pl.DataFrame({"hh_id": keys, "income": 30000, "cars": 0}))
    step.world.link("persons.household", movers["person_id"], keys)
"""
MOVES = "    reads: [persons]\n    writes: [households, persons.household]\n"


def test_a_step_that_numbers_new_households_from_the_last_key_is_refused(tmp_path):
    """Each block would count from its own last key, and the first new household of two blocks would be one."""
    [problem] = plan_of(with_step(tmp_path, "  - python: steps.car_tours\n" + MOVES, MOVE_OUT)).problems
    assert "travel.car_tours numbers new rows of households from the last key (step.world.new_keys)" in problem
    assert "step.new_keys" in problem


def test_a_hook_that_numbers_new_households_from_the_last_key_is_refused(tmp_path):
    project = with_step(tmp_path, "", MOVE_OUT.replace("(step)", "(step, result)"))
    step = "  - model: models/tour_mode.yaml\n"
    edit(project / "packages/travel/package.yaml", (step, step + "    then: steps.car_tours\n" + MOVES))
    [problem] = plan_of(project).problems
    assert "travel.tour_mode has a then: hook that numbers new rows of households from the last key" in problem


def test_one_block_runs_in_one_piece_a_project_that_blocks_cannot_run(tmp_path, capsys):
    """As every message says that refuses a run in blocks: one process of every household has one last key."""
    project = with_step(tmp_path, "  - python: steps.car_tours\n" + MOVES, MOVE_OUT)
    run = ["run", str(project), "--no-compile", "--out"]
    assert main([*run, str(tmp_path / "two"), "--blocks", "2"]) == 2
    assert "blocks cannot run this project, so nothing was run" in capsys.readouterr().err
    for more in ([], ["--workers", "2"]):
        assert main([*run, str(tmp_path / f"one{len(more)}"), "--blocks", "1", *more]) == 0
        assert "--blocks 1: blocks cannot run this project, so it runs in one piece" in capsys.readouterr().out
        households = load(tmp_path / f"one{len(more)}").view("households")
        assert households["hh_id"].n_unique() == households.height > 0 and households.filter(income=30000).height


def test_a_step_that_numbers_new_rows_from_the_last_key_keeps_the_shared_phase_in_one_process(tmp_path):
    project = shadow_with_tours(tmp_path / "project", "expected", late=True)
    assert plan_of(project).shared_processes(3) == 3
    keys = 'step.new_keys("tours", p["person_id"])'
    edit(project / "packages/work/steps.py", (keys, 'step.world.new_keys("tours", p.height)'))
    plan = plan_of(project)
    assert not plan.problems and plan.shared_processes(3) == 1
    assert "work.make_tours numbers new rows of tours from the last key" in plan.shared_alone


def test_a_table_that_every_block_holds_whole_may_number_its_new_rows(tmp_path):
    step = "  - python: steps.car_tours\n    reads: [zones]\n    writes: [zones]\n"
    code = '\n\ndef car_tours(step):\n    step.world.new_keys("zones", 1)\n'
    assert not plan_of(with_step(tmp_path, step, code)).problems


OWN_HOUSEHOLDS = """

def start_households(step):
    movers = step.table("persons").filter(pl.col("seg") == 2)
    keys = 10**9 + movers["person_id"]
    step.world.add_rows("households", pl.DataFrame({"household_id": keys}))
    step.world.link("persons.household", movers["person_id"], keys)
"""


@pytest.mark.slow
@pytest.mark.parametrize("blocks_at_once", [(3, 1), (4, 2)])  # the shared phase on one process, and on two
def test_the_households_that_persons_start_in_the_shared_phase_are_in_the_run(tmp_path, blocks_at_once):
    """The key of a new one is of another process as often as not, and each block goes on from one process's save."""
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    step = "steps:\n  - python: steps.start_households\n" + MOVES
    edit(project / "packages/work/package.yaml", ("steps:\n", step))
    edit(project / "packages/work/steps.py", more=OWN_HOUSEHOLDS)
    one = whole_run(project, tmp_path / "one")
    many, _ = in_blocks(project, tmp_path / "many", *blocks_at_once)
    for run in (one, many):
        assert run.view("households").height == 900 and run.view("persons").height == run.view("tours").height == 1000
    assert_same_choices(one, many)


# ------------------------------------------------------------------ measures from pass to pass
COUNT_PASSES = """

def count(step):
    before = step.world.measure("travel.passes")
    n = 0.0 if before is None else before["value"][0]
    step.publish("travel.passes", step.table("zones").select(key="zone_id", value=pl.lit(n + 1)))
"""


@pytest.mark.slow
def test_a_measure_of_the_pass_before_stands_until_it_is_published_again(tmp_path):
    project = copy_loop(tmp_path / "city", passes=3)
    travel = project / "packages" / "travel"
    count = "    python: steps.count\n    reads: [zones, travel.passes]\n    writes: [travel.passes]\n"
    model = "model: models/tour_mode.yaml"
    edit(
        travel / "package.yaml",
        ("steps:\n", "publishes:\n  passes: {key: zones}\nsteps:\n"),
        (f"  - stage: demand_supply\n    {model}", f"  - stage: demand_supply\n{count}  - {model}"),
    )
    edit(travel / "steps.py", more=COUNT_PASSES)
    one = whole_run(project, tmp_path / "one")
    many, outcome = in_blocks(project, tmp_path / "many")
    counted = [run.world.measure("travel.passes")["value"].unique().to_list() for run in (one, many)]
    assert counted == [[outcome.loop_passes]] * 2


def test_a_hook_that_writes_the_zones_from_the_choices_is_refused(tmp_path):
    project = no_accessibility(copy_city(tmp_path / "city"))
    travel = project / "packages" / "travel"
    step = "  - model: models/tour_mode.yaml\n"
    hook = "    then: steps.count_cars\n    reads: [zones]\n    writes: [zones.car_tours]\n"
    edit(travel / "package.yaml", (step, step + hook))
    edit(travel / "steps.py", more="\n\ndef count_cars(step, result):\n    pass\n")
    [problem] = plan_of(project).problems
    assert "travel.tour_mode has a then: hook that reads tours" in problem and "writes zones" in problem
    edit(travel / "package.yaml", ("[zones.car_tours]", "[tours.by_car]"))  # its own households' rows
    assert not plan_of(project).problems


def test_a_choice_among_the_rows_that_blocks_divide_is_refused(tmp_path):
    project = no_accessibility(copy_city(tmp_path / "city"))
    travel = project / "packages" / "travel"
    edit(travel / "package.yaml", more="  - model: models/guest.yaml\n")
    spec = "model: guest\nunit: zones\nalternatives: [host]\nalternatives_from: households\ncoefficients: guest.csv\n"
    (travel / "models" / "guest.yaml").write_text(spec + "utilities:\n  - p.b * dest.cars\n", encoding="utf-8")
    (travel / "models" / "guest.csv").write_text("name,index,value\nb,,0.1\n", encoding="utf-8")
    [problem] = plan_of(project).problems
    assert "travel.guest has zones choose among households, which blocks divide between them" in problem
