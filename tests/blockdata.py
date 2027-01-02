"""Small projects for the tests of runs in blocks (test_blocks.py, test_budget.py): a workplace choice with shadow prices,
and the test city with a step that writes a file; the plan of a run in blocks, and stand-ins for its processes."""

import re
from pathlib import Path

from polars.testing import assert_frame_equal

from choicegraph.core.check.graph import describe
from choicegraph.core.parallel import blocks
from choicegraph.core.parallel.block_manager import Outcome
from choicegraph.core.parallel.block_plan import Plan, make_plan
from choicegraph.core.parallel.processes import Job
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.start_run import RunRequest
from choicegraph.core.status import status
from choicegraph.core.world.run_folder_layout import Layout
from citydata import copy_city, copy_loop
from shadow_project import core, make, solved

# ------------------------------------------------------------------ shadow_project's workplace choice, with households
ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs1, jobs2, pull]}
  households: {key: household_id}
  persons:
    key: person_id
    attrs: [seg]
    links:
      household: {to: households}
      workplace_zone_id: {to: zones}
"""

DATA = """
import polars as pl

def build(world, households=None, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5],
        "jobs1": [100.0, 150.0, 200.0, 50.0, 100.0], "jobs2": [40.0, 60.0, 100.0, 150.0, 50.0],
        "pull": [0, 0, 0, 0, 1]}))
    n = 1000
    hh = pl.DataFrame({"household_id": list(range(1, n // 2 + 1))})
    hh = world.sample("households", hh, households)
    world.add("households", hh)
    persons = pl.DataFrame({"person_id": list(range(1, n + 1)), "seg": [1] * 600 + [2] * 400,
        "household_id": [(i + 1) // 2 for i in range(1, n + 1)]})
    persons = persons.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    world.add("persons", persons.drop("household_id"))
    world.link("persons.household", persons["person_id"], persons["household_id"])
"""


def workplaces(path: Path, method: str) -> Path:
    """shadow_project's workplace choice, its workers two to a household, with its prices found by `method`."""
    if method == "expected":  # the core's method, on a step of the core's
        core(path)
    else:
        make(path, f"method: {method}, max_iterations: 8, target_threshold: 0")
    (path / "data.py").write_text(DATA)
    (path / "packages" / "work" / "entities.yaml").write_text(ENTITIES)
    return path


TOURS = """
  tours:
    key: tour_id
    attrs: [period]
    links: {person: {to: persons}}
    derived: {seg: person.seg}
"""

MAKE_TOURS = """
import numpy as np
import polars as pl


def make_tours(step):
    p = step.table("persons").filter(pl.col("workplace_zone_id").is_not_null())
    keys = step.new_keys("tours", p["person_id"])
    am = step.draw("period", p["person_id"]) < 0.6
    step.world.add("tours", pl.DataFrame({"tour_id": keys, "period": np.where(am, "AM", "IP")}))
    step.world.link("tours.person", keys, p["person_id"].to_numpy())
"""

MODE = """model: commute_mode
unit: tours
coefficients: commute_mode.csv
alternatives: [car, bus, walk]
utilities:
  - p.asc[alt]
  - p.b_seg[alt] * chooser.seg
"""

MODE_CSV = "name,index,value,car,bus,walk\nasc,,,,0.3,-0.4\nb_seg,,,,0.2,0.5\n"

SUMMARY = "summaries:\n  mode_share: {from: tours, share_of: commute_mode}\n"


def shadow_with_tours(path, method, late=False):
    """Shadow priced workplace choice, then tours that choose a mode. late: the tours come first."""
    project = workplaces(path, method)
    pkg = project / "packages" / "work"
    (pkg / "entities.yaml").write_text(ENTITIES.rstrip() + TOURS)
    (pkg / "steps.py").write_text(MAKE_TOURS)
    (pkg / "models" / "commute_mode.yaml").write_text(MODE)
    (pkg / "models" / "commute_mode.csv").write_text(MODE_CSV)
    (pkg / "models" / "summaries.yaml").write_text(SUMMARY)
    shadow = (pkg / "package.yaml").read_text().split("steps:\n")[1]
    tours = "  - python: steps.make_tours\n    description: a tour for every worker\n    reads: [persons]\n    writes: [tours]\n"
    mode = "  - model: models/commute_mode.yaml\n    as: commute_mode\n"
    steps = tours + shadow + mode if late else shadow + tours + mode
    (pkg / "package.yaml").write_text(f"package: work\nsteps:\n{steps}")
    return project


# ------------------------------------------------------------------ the test city
CITY_STEPS = """package: travel
description: tours, their modes, matrices, and a step that writes a file
steps:
  - python: steps.make_tours
    description: one work tour per worker
    reads: [persons]
    writes: [tours]
  - model: models/tour_mode.yaml
    as: tour_mode
  - od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.note
    description: writes the trips of all the households to a file
    reads: [od_matrices.demand]
    writes: []
"""

NOTE = '''

def note(step):
    """Writes what it was given: a file in the run folder, once."""
    demand = step.matrices("demand")
    step.project.run_dir.mkdir(parents=True, exist_ok=True)
    with open(step.project.run_dir / "note.txt", "a") as f:
        f.write(f"{demand.total()}\\n")
'''


def city_project(tmp_path):
    project = copy_city(tmp_path / "city")
    travel = project / "packages" / "travel"
    (travel / "package.yaml").write_text(CITY_STEPS)
    (travel / "supply.yaml").write_text(
        "classes:\n  car: {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}}\n"
    )
    with (travel / "steps.py").open("a") as f:
        f.write(NOTE)
    with (travel / "models" / "summaries.yaml").open("a") as f:
        f.write("  mode_share: {from: tours, share_of: tour_mode}\n")
    return project


def again_model(project):
    """A second mode choice (models/mode_again.yaml), for a step the test city's travel package does not have."""
    models = project / "packages" / "travel" / "models"
    (models / "mode_again.yaml").write_text(
        (models / "tour_mode.yaml").read_text().replace("model: tour_mode", "model: mode_again")
    )


SECOND_LOOP = """  - stage: second
    model: models/mode_again.yaml
  - od_matrices:
      name: demand_again
      from: tours
      mode: mode_again
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
"""


def two_loops(project):
    """The test city's loop, and a second loop after it: blocks run one."""
    again_model(project)
    package = project / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text() + SECOND_LOOP)
    run = project / "project.yaml"
    run.write_text(
        run.read_text() + "  - loop:\n      name: second\n      max_iterations: 2\n      steps: [travel.second]\n"
    )
    return project


# ------------------------------------------------------------------ steps that are not divided alike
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


# ------------------------------------------------------------------ the plan, and the processes
def plan_of(project, **options):
    return make_plan(Project(ProjectDecl.load(project), None, build=False, options=options), describe(project, None))


def whole_run(project, out, **options):
    """The run of one process, saved to out."""
    cg = Project(ProjectDecl.load(project), run_dir=out, options=options)
    cg.log._stream_to(out / "state" / "log")
    cg.simulate()
    cg.save(out)
    return load(out)


def empty_job(folder, **given):
    """A job of no project, for work that asks for none."""
    return Job(RunRequest(project="p"), Plan(graph=None), folder, run_id="run", name="run", **given)


def fake_blocks(monkeypatch):
    """`blocks.run` stands in for the three phases: what it was asked for, and what a run says after."""
    asked = []

    def run(request, plan, nblocks, at_once, **kw):
        asked.append((nblocks, at_once))
        return Outcome(
            nblocks,
            at_once,
            rows=0,
            skipped={"households": 0, "share": 0.0},
            phase_peaks_gb={"shared": 0.5, "blocks": 0.6, "combine": 0.4},
            block_peaks_gb=[0.6] * nblocks,
            block_households=[100_000 // nblocks] * nblocks,
        )

    monkeypatch.setattr(blocks, "run", run)
    return asked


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


# ------------------------------------------------------------------ a loop in blocks
TABLES = [("persons", "person_id"), ("tours", "tour_id"), ("zones", "zone_id")]


def outputs(folder):
    """The files that a run gives, but for loop.parquet, which has its name, and the list of the skipped households."""
    files = [p for p in Layout(folder).outputs.rglob("*") if p.is_file() and p.suffix != ".parquet"]
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in files}


def assert_same_run(one, folder, tables=TABLES, exact=True):
    many = load(folder)
    if exact:
        assert_same_choices(one, many)
    else:  # what several processes add up is rounded in another order
        assert_frame_equal(*(cg.log.choices().sort("model", "key").drop("run") for cg in (one, many)))
    for table, key in tables:
        assert_frame_equal(one.view(table).sort(key), many.view(table).sort(key))
    a, b = outputs(one.run_dir), outputs(folder)
    assert a.keys() == b.keys() and [name for name in a if a[name] != b[name]] == []
    assert one._skip.summary() == many._skip.summary()
    assert not status(folder).stale


def check_same_run(one, many, tables):
    for table, key in tables:
        assert_frame_equal(one.view(table).sort(key), many.view(table).sort(key))


WORK_LOCATION = """model: work_location
unit: persons
alternatives_from: zones
coefficients: work_location.csv
sample: {size: 4, spec: work_location_sample.yaml}
shadow_pricing:
  segment: chooser.has_licence
  supply: WORK_TARGET
alternatives: [zone]
utilities:
  - log(1 + WORK_TARGET)
  - p.cbd * dest.is_cbd
availability:
  zone: WORK_TARGET > 0
""".replace("WORK_TARGET", "(20 + 100 * dest.is_cbd)")

WORK_LOCATION_SAMPLE = (
    (WORK_LOCATION.split("sample:")[0] + "alternatives: [zone]" + WORK_LOCATION.split("alternatives: [zone]")[1])
    .replace("model: work_location\n", "model: work_location_sample\n")
    .replace("shadow_pricing:\n  segment: chooser.has_licence\n  supply: (20 + 100 * dest.is_cbd)\n", "")
)

LOOP_WITH_PART_1 = """package: travel
description: a work location with shadow prices, then the tours' modes, in a demand and supply loop
steps:
  - stage: demand_supply
    use: activitysim.workplace_location
    spec: models/work_location.yaml
  - python: steps.make_tours
    description: one work tour per worker
    reads: [persons]
    writes: [tours]
  - model: models/tour_mode.yaml
    as: tour_mode
  - od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.assign
    description: car time to a zone rises with the cars arriving there
    reads: [od_matrices.demand]
    writes: [skims.car_time]
  - stage: outputs
    od_matrices:
      name: all_trips
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.note
    description: writes the trips of all the households to a file
    reads: [od_matrices.all_trips]
    writes: []
"""


LOOP_RUN = """run:
  - loop:
      name: demand_supply
      max_iterations: 2
      until: {demand_change: 0.05}
      steps: [travel.demand_supply]
  - travel.outputs
"""


def loop_with_shared_phase(tmp_path, method="ctramp"):
    """The test city's loop with a shadow priced work location first in it, and trip matrices and a note after it."""
    project = copy_loop(tmp_path / "city")
    travel = project / "packages" / "travel"
    for f in [
        project / "data.py",
        *travel.glob("*.py"),
        *travel.glob("*.yaml"),
    ]:  # the extension's link is persons.workplace_zone_id
        f.write_text(re.sub(r"\bwork_zone\b", "workplace_zone_id", f.read_text()))
    (travel / "package.yaml").write_text(LOOP_WITH_PART_1)
    run = project / "project.yaml"
    head = run.read_text().split("run:")[0]
    run.write_text(head + LOOP_RUN)
    (travel / "models" / "work_location.yaml").write_text(
        solved(WORK_LOCATION, f"method: {method}, max_iterations: 8, target_threshold: 0")
    )
    (travel / "models" / "work_location_sample.yaml").write_text(WORK_LOCATION_SAMPLE)
    (travel / "models" / "work_location.csv").write_text("name,index,value\ncbd,,0.4\n")
    with (travel / "steps.py").open("a") as f:
        f.write(NOTE.replace('step.matrices("demand")', 'step.matrices("all_trips")'))
    return project


def check_loop_run(one, many, tables):
    """A run of a loop in blocks is the run of one process: the loop's rows, the choices and the tables."""
    assert_frame_equal(one.log.loops, many.log.loops)
    assert_frame_equal(one.log.demand.sort(one.log.demand.columns), many.log.demand.sort(many.log.demand.columns))
    for table, key in tables:
        assert_frame_equal(one.world.snapshot().raw(table).sort(key), many.world.snapshot().raw(table).sort(key))
    assert [v["iteration"] for v in many.world.skim_catalog.version_records()] == [
        v["iteration"] for v in one.world.skim_catalog.version_records()
    ]


# steps that make rows of their own: households that persons start, and the tours of trucks, of no household
MOVES = "    reads: [persons]\n    writes: [households, persons.household]\n"
OWN_HOUSEHOLDS = """

def start_households(step):
    movers = step.table("persons").filter(pl.col("seg") == 2)
    keys = 10**9 + movers["person_id"]
    step.world.add_rows("households", pl.DataFrame({"household_id": keys}))
    step.world.link("persons.household", movers["person_id"], keys)
"""
TRUCK_TOURS = """

def truck_tours(step):
    keys = 10**9 + step.table("zones")["zone_id"]
    step.world.add_rows("tours", pl.DataFrame({"tour_id": keys, "period": "AM"}))
"""
