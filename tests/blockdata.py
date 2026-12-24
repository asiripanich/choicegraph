"""Small projects for the tests of runs in blocks (test_blocks.py, test_budget.py): a workplace choice with shadow prices,
and the test city with a step that writes a file; the plan of a run in blocks, and stand-ins for its processes."""

from pathlib import Path

from choicegraph.core.launch import RunRequest
from choicegraph.core.lint.graph import describe
from choicegraph.core.parallel import blocks
from choicegraph.core.parallel.block_plan import Plan, make_plan
from choicegraph.core.parallel.hub import Outcome
from choicegraph.core.parallel.processes import Job
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_decl import ProjectDecl
from citydata import copy_city
from shadow_project import core, make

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
